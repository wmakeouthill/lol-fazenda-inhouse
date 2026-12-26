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


def parse_riot_id(typed: str) -> tuple[str, str]:
    """Nome e tag digitados por uma pessoa: sem adivinhar o que faltou (E181)."""
    name, _, tag = clean_name(typed).partition("#")
    name, tag = name.strip(), tag.strip()
    if not (1 <= len(name) <= 16 and 2 <= len(tag) <= 5 and "#" not in tag):
        raise ValueError("Use o formato Nome#TAG, como aparece no LoL. Exemplo: Ana#BR1")
    return name, tag


def normalize_identity(value: Any) -> str:
    """A forma em que dois nomes são comparados (só em Python)."""
    return clean_name(value).lower().replace("ς", "σ")


def game_names(game: dict[str, Any]) -> dict[Any, str]:
    """Jogo do LoL: participantId -> nome normalizado `nome#tag`."""
    names: dict[Any, str] = {}
    for identity in game.get("participantIdentities") or []:
        player = identity.get("player") or {}
        game_name, tag = player.get("gameName"), player.get("tagLine")
        name = f"{game_name}#{tag}" if game_name and tag else player.get("summonerName")
        if name:
            names[identity.get("participantId")] = normalize_identity(name)
    return names


def stored_name(names: Iterable[str], wanted: str) -> Optional[str]:
    """O nome como está gravado em `names`, ou None."""
    target = normalize_identity(wanted)
    return next((name for name in names if normalize_identity(name) == target), None)
