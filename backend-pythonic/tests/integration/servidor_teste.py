"""
Sobe o backend real para o teste de 10 clientes.

Só muda o que o teste não pode esperar ou depender: tempos curtos e uma lista
local de campeões no lugar do Data Dragon (CAMPEOES_FORA=1 simula ele fora do ar).
"""

import os
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import uvicorn

from app.application.services import draft_service, match_acceptance_service
from app.infrastructure.external import champion_service, lcu_service

# o servidor de teste não lê o LoL da máquina: nem o lockfile, nem o processo (E345)
lcu_service.LcuService.DEFAULT_INSTALL_PATHS = []
lcu_service.LcuService._find_credentials_from_process = lambda _: None

TEMPO_ACEITE = int(os.environ["T_ACEITE"])
TEMPO_DRAFT = int(os.environ["T_DRAFT"])


async def _campeoes_locais(self: champion_service.ChampionService) -> int:
    if os.environ.get("CAMPEOES_FORA") == "1":
        raise ConnectionError("Data Dragon fora do ar (simulado)")
    self._champions = {
        i: champion_service.Champion(i, f"C{i}", f"Campeao {i}", "", [], "", "")
        for i in range(1, 171)
    }
    self._last_refresh = datetime.now(UTC)
    return len(self._champions)


champion_service.ChampionService.refresh = _campeoes_locais

_criar_aceite = match_acceptance_service.MatchAcceptanceService.create_acceptance


async def _aceite_curto(self, *args, **kwargs):  # o orquestrador passa 30 s fixos
    kwargs["timeout_seconds"] = TEMPO_ACEITE
    return await _criar_aceite(self, *args, **kwargs)


match_acceptance_service.MatchAcceptanceService.create_acceptance = _aceite_curto
draft_service._draft_service = draft_service.DraftService(timer_seconds=TEMPO_DRAFT)

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.environ["PORT"]), log_level="info")
