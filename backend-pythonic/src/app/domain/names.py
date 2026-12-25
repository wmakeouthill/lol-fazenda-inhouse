"""
Uma regra só para nomes de jogador.

Caixa, acento composto ou decomposto e espaço nas pontas não mudam quem é a pessoa.
Comparação feita aqui nunca se mistura com o lower() do banco, que minuscula
"İ" e "Σ" de outro jeito.
"""

import unicodedata
from typing import Any, Iterable, Optional


def clean_name(value: Any) -> str:
    """A forma em que o nome é gravado."""
    return unicodedata.normalize("NFC", str(value or "")).strip()


def normalize_identity(value: Any) -> str:
    """A forma em que dois nomes são comparados (só em Python)."""
    return clean_name(value).lower().replace("ς", "σ")


def stored_name(names: Iterable[str], wanted: str) -> Optional[str]:
    """O nome como está gravado em `names`, ou None."""
    target = normalize_identity(wanted)
    return next((name for name in names if normalize_identity(name) == target), None)
