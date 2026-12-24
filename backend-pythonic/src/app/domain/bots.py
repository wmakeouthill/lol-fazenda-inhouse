"""Bot é só o nome gerado pelo sistema (RF12): o prefixo seguido de um número."""

import re

BOT_NAME_PREFIX = "Bot"
_BOT_NAME = re.compile(rf"{BOT_NAME_PREFIX}\d+", re.IGNORECASE)


def is_system_bot(name: str) -> bool:
    return _BOT_NAME.fullmatch(str(name or "").strip()) is not None
