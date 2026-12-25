from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC_PATH = Path(__file__).resolve().parents[1] / "src"
if str(SRC_PATH) not in sys.path:
    sys.path.insert(0, str(SRC_PATH))


@pytest.fixture(autouse=True)
def sem_discord_de_verdade(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nenhum teste fala com o Discord: esquecer de simular falha aqui, não lá."""
    from discord.http import HTTPClient

    async def recusar(*_: object, **__: object) -> None:
        raise RuntimeError("teste tentou falar com o Discord")

    monkeypatch.setattr(HTTPClient, "static_login", recusar)
    monkeypatch.setattr(HTTPClient, "request", recusar)


@pytest.fixture(autouse=True)
def sem_lol_de_verdade(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nenhum teste lê o LoL da máquina: nem o lockfile, nem o processo do cliente (E345)."""
    from app.infrastructure.external.lcu_service import LcuService

    monkeypatch.setattr(LcuService, "DEFAULT_INSTALL_PATHS", [])
    monkeypatch.setattr(LcuService, "_find_credentials_from_process", lambda _: None)
