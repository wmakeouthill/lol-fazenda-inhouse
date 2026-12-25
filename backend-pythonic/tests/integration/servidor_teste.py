"""
Sobe o backend real para o teste de 10 clientes.

Só muda o que o teste não pode esperar ou depender: tempos curtos e uma lista
local de campeões no lugar do Data Dragon (CAMPEOES_FORA=1 simula ele fora do ar).
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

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


def _discord_de_mentira(registro: Path) -> None:
    """O bot fala com o servidor falso de test_r2_canais; cada movimento vai para `registro`."""
    from test_r2_canais import _Guilda, _Membro, _servico

    from app.interfaces.discord import runtime

    guilda = _Guilda()
    mover = _Membro.move_to

    async def mover_e_anotar(membro, canal):
        with registro.open("a", encoding="utf-8") as saida:
            saida.write(json.dumps([str(membro.id), canal and canal.name]) + "\n")
        await mover(membro, canal)

    def jogador(i: int):
        membro = guilda.membros.get(i) or guilda.entrar(str(i))
        membro.bot, membro.guild_permissions = False, SimpleNamespace(administrator=False)
        return membro

    criar_canal = guilda._canal

    def canal_com_falas(canal_id: int, nome: str):
        canal, falas = criar_canal(canal_id, nome), {}

        async def permitir(alvo, **opcoes):
            permissao = opcoes.get("overwrite", opcoes)
            falas.pop(alvo.id, None) if permissao is None else falas.update({alvo.id: opcoes["speak"]})

        canal.set_permissions = permitir
        canal.overwrites_for = lambda alvo: SimpleNamespace(
            speak=falas.get(alvo.id), is_empty=lambda: alvo.id not in falas
        )
        if nome.startswith("🔵"):  # alguém assistindo, de fora dos dez
            quem = 900000000000000000 + int(nome.rsplit("#", 1)[1])
            membro = jogador(quem)
            guilda.lobby.members.remove(membro)
            canal.members.append(membro)
            membro.voice = SimpleNamespace(channel=canal)
        return canal

    guilda._canal, guilda.owner_id, guilda.get_member = canal_com_falas, 1, jogador
    # reinício: o Discord de verdade continua com os canais e as pessoas onde estavam
    if registro.exists():
        for quem, nome in dict(map(json.loads, registro.read_text("utf-8").splitlines())).items():
            membro = jogador(int(quem))
            if nome and nome != "Lobby":
                canal = next((c for c in guilda.voice_channels if c.name == nome), None)
                if canal is None:
                    guilda.criados += 1
                    canal = guilda._canal(1000 + guilda.criados, nome)
                membro.voice.channel.members.remove(membro)
                canal.members.append(membro)
                membro.voice = SimpleNamespace(channel=canal)
    _Membro.move_to = mover_e_anotar
    servico = _servico(guilda)

    async def conectado(*_):
        return servico

    runtime.start = lambda: None
    runtime.current = lambda: servico
    runtime.connected = conectado


def _vazar(tipo: str) -> None:
    """De propósito: o primeiro aviso `tipo` vai também a alguém de fora (prova o verificador)."""
    from app.interfaces.grpc.event_emitter import GrpcEventEmitter

    normalizar = GrpcEventEmitter._normalize_event
    intruso: list[str] = []

    async def com_intruso(self, event_type, payload):
        nome, corpo = await normalizar(self, event_type, payload)
        if nome == tipo and not intruso:
            certos = self._resolve_session_recipients(corpo)
            intruso.extend([s for s in self._listeners if s not in certos][:1])
            corpo = {**corpo, "targetCustomSessionIds": intruso}
        return nome, corpo

    GrpcEventEmitter._normalize_event = com_intruso


if os.environ.get("DISCORD_FALSO"):
    _discord_de_mentira(Path(os.environ["DISCORD_FALSO"]))
if os.environ.get("VAZAR_AVISO"):
    _vazar(os.environ["VAZAR_AVISO"])

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.environ["PORT"]), log_level="info")
