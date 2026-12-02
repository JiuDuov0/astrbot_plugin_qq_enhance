"""Use AstrBot's native history serializer for each supported release."""

from astrbot.core.agent import message

if hasattr(message, "dump_messages_with_checkpoints"):
    dump_messages_with_checkpoints = message.dump_messages_with_checkpoints
else:
    dump_messages_with_checkpoints = message.dump_messages
