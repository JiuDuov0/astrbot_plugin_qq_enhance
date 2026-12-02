"""Session eligibility across AstrBot's legacy and effective-config APIs."""

try:
    from astrbot.core.star.session_llm_manager import SessionServiceManager
except ModuleNotFoundError as exc:
    if exc.name != "astrbot.core.star.session_llm_manager":
        raise
    SessionServiceManager = None

try:
    from astrbot.core.star.session_plugin_manager import SessionPluginManager
except ModuleNotFoundError as exc:
    if exc.name != "astrbot.core.star.session_plugin_manager":
        raise
    SessionPluginManager = None


async def llm_enabled(context, event):
    config = context.get_config(umo=event.unified_msg_origin)
    if not config.get("provider_settings", {}).get("enable", True):
        return False
    if SessionServiceManager is not None:
        return await SessionServiceManager.should_process_llm_request(event)
    return True


async def plugin_enabled(context, umo, name):
    config = context.get_config(umo=umo)
    plugin_set = config.get("plugin_set", ["*"])
    if ("*" not in plugin_set and name not in plugin_set) or name in config.get(
        "disabled_plugins", []
    ):
        return False
    if SessionPluginManager is not None:
        return await SessionPluginManager.is_plugin_enabled_for_session(umo, name)
    return True
