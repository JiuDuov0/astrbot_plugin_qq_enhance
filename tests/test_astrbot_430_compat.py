"""Compatibility checks that can run without an installed AstrBot checkout."""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]


def package(name):
    module = types.ModuleType(name)
    module.__path__ = []
    return module


def load_module(name, filename, modules):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


def astrbot_packages():
    return {
        name: package(name)
        for name in (
            "astrbot",
            "astrbot.core",
            "astrbot.core.star",
            "astrbot.core.cron",
            "astrbot.core.platform",
            "compat_test",
        )
    }


class SessionCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.event = SimpleNamespace(unified_msg_origin="qq:FriendMessage:123")
        self.config = {}
        self.context = SimpleNamespace(get_config=lambda **kwargs: self.config)

    async def test_effective_config_controls_llm_and_plugin(self):
        compat = load_module(
            "compat_test.session", "session_compat.py", astrbot_packages()
        )
        self.assertTrue(await compat.llm_enabled(self.context, self.event))
        self.assertTrue(
            await compat.plugin_enabled(
                self.context, self.event.unified_msg_origin, "qq"
            )
        )
        for config in ({"provider_settings": {"enable": False}},):
            self.config = config
            self.assertFalse(await compat.llm_enabled(self.context, self.event))
        for config in ({"disabled_plugins": ["qq"]}, {"plugin_set": ["other"]}):
            self.config = config
            self.assertFalse(
                await compat.plugin_enabled(
                    self.context, self.event.unified_msg_origin, "qq"
                )
            )
        self.config = {"plugin_set": ["*", "other"]}
        self.assertTrue(
            await compat.plugin_enabled(
                self.context, self.event.unified_msg_origin, "qq"
            )
        )

    async def test_legacy_managers_remain_authoritative(self):
        modules = astrbot_packages()
        llm = types.ModuleType("astrbot.core.star.session_llm_manager")
        plugin = types.ModuleType("astrbot.core.star.session_plugin_manager")
        llm.SessionServiceManager = SimpleNamespace(
            should_process_llm_request=AsyncMock(return_value=False)
        )
        plugin.SessionPluginManager = SimpleNamespace(
            is_plugin_enabled_for_session=AsyncMock(return_value=False)
        )
        modules[llm.__name__] = llm
        modules[plugin.__name__] = plugin
        compat = load_module("compat_test.session", "session_compat.py", modules)
        self.assertFalse(await compat.llm_enabled(self.context, self.event))
        self.assertFalse(
            await compat.plugin_enabled(
                self.context, self.event.unified_msg_origin, "qq"
            )
        )
        llm.SessionServiceManager.should_process_llm_request.assert_awaited_once_with(
            self.event
        )
        plugin.SessionPluginManager.is_plugin_enabled_for_session.assert_awaited_once_with(
            self.event.unified_msg_origin, "qq"
        )


class MessageCompatibilityTests(unittest.TestCase):
    def test_selects_native_serializer(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                modules = astrbot_packages()
                modules["astrbot.core.agent"] = package("astrbot.core.agent")
                message = types.ModuleType("astrbot.core.agent.message")
                expected = lambda messages: [{"role": "user", "content": "saved"}]
                if legacy:
                    message.dump_messages_with_checkpoints = expected
                else:
                    message.dump_messages = expected
                modules[message.__name__] = message
                compat = load_module(
                    "compat_test.message", "message_compat.py", modules
                )
                self.assertIs(compat.dump_messages_with_checkpoints, expected)
                self.assertEqual(
                    compat.dump_messages_with_checkpoints([]),
                    [{"role": "user", "content": "saved"}],
                )


class ScheduledCompatibilityTests(unittest.TestCase):
    def setUp(self):
        modules = astrbot_packages()
        message = types.ModuleType("astrbot.core.platform.astrbot_message")
        message.Group = lambda **kwargs: SimpleNamespace(**kwargs)
        message.MessageMember = lambda **kwargs: SimpleNamespace(**kwargs)
        message_type = types.ModuleType("astrbot.core.platform.message_type")
        message_type.MessageType = SimpleNamespace(
            GROUP_MESSAGE="group", FRIEND_MESSAGE="friend", OTHER_MESSAGE="other"
        )
        errors = types.ModuleType("compat_test.errors")

        class QQToolError(Exception):
            pass

        errors.QQToolError = QQToolError
        wakeup = types.ModuleType("astrbot.core.platform.agent_wakeup_event")

        class AgentWakeupEvent:
            def is_admin(self):
                return self.role == "admin"

            def get_platform_id(self):
                return "qq"

            def get_extra(self, key, default=None):
                return self._extras.get(key, default)

        wakeup.AgentWakeupEvent = AgentWakeupEvent
        for module in (message, message_type, errors, wakeup):
            modules[module.__name__] = module
        self.scheduled = load_module("compat_test.scheduled", "scheduled.py", modules)
        self.event = AgentWakeupEvent()
        self.event.source = "cron"
        self.event.role = "admin"
        self.event.session = SimpleNamespace(message_type="group", session_id="123_456")
        self.event.message_obj = SimpleNamespace(
            self_id="astrbot", sender=None, group=None, type="group"
        )
        self.event._extras = {}
        self.meta = SimpleNamespace(id="qq", name="aiocqhttp")
        self.context = SimpleNamespace(
            get_platform_inst=lambda _: SimpleNamespace(meta=lambda: self.meta)
        )
        self.config = {"platform": {"platform_id": ""}}
        self.error = QQToolError

    def test_new_cron_binds_qq_without_mutating_source(self):
        self.assertTrue(self.scheduled.is_scheduled_event(self.event))
        bound = self.scheduled.bind_scheduled_event(
            self.event, self.context, self.config
        )
        self.assertEqual(bound.message_obj.group.group_id, "456")
        self.assertEqual(bound.message_obj.self_id, "")
        self.assertEqual(self.event.message_obj.self_id, "astrbot")
        self.assertIsNone(self.event.message_obj.group)

    def test_new_cron_without_verified_caller_is_rejected(self):
        self.event.role = "member"
        with self.assertRaises(self.error):
            self.scheduled.bind_scheduled_event(self.event, self.context, self.config)

    def test_legacy_cron_preserves_verified_non_admin_caller(self):
        class LegacyEvent:
            def is_admin(self):
                return False

            def get_platform_id(self):
                return "qq"

            def get_extra(self, key, default=None):
                return self._extras.get(key, default)

        self.scheduled.CronMessageEvent = LegacyEvent
        event = LegacyEvent()
        event.session = self.event.session
        event.message_obj = self.event.message_obj
        event._extras = {"cron_payload": {"sender_id": "123"}}
        bound = self.scheduled.bind_scheduled_event(event, self.context, self.config)
        self.assertEqual(bound.message_obj.sender.user_id, "123")
        self.assertEqual(bound.message_obj.group.group_id, "456")

    def test_non_cron_wakeup_is_not_rebound(self):
        self.event.source = "plugin"
        self.assertFalse(self.scheduled.is_scheduled_event(self.event))
        self.assertIs(
            self.scheduled.bind_scheduled_event(self.event, self.context, self.config),
            self.event,
        )


if __name__ == "__main__":
    unittest.main()
