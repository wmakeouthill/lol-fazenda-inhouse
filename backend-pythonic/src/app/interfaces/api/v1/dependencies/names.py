"""
Nome do jogador no cabeçalho X-Summoner-Name.

Cabeçalho HTTP só leva Latin-1: o app codifica o que não cabe como utf-8''<nome em %XX>.
O app antigo manda o nome cru, que segue intocado mesmo com "%".
"""

from typing import Optional
from urllib.parse import unquote

from fastapi import Header

from app.domain.names import clean_name

_CODIFICADO = "utf-8''"


def decode_name_header(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    if value.startswith(_CODIFICADO):
        value = unquote(value[len(_CODIFICADO):])
    return clean_name(value)


def summoner_name_header(
    value: Optional[str] = Header(None, alias="X-Summoner-Name"),
) -> Optional[str]:
    return decode_name_header(value)


def required_summoner_name_header(value: str = Header(..., alias="X-Summoner-Name")) -> str:
    return decode_name_header(value) or ""
