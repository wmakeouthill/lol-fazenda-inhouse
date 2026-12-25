"""
Um jogador simulado: canal gRPC de eventos + as rotas REST que a tela usa.

O id de sessão tem o mesmo formato do Electron (`buildCustomSessionId`).
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from typing import Any

import grpc
import httpx
from tests.integration.conftest import nome_no_cabecalho

import app.interfaces.grpc.server  # noqa: F401  # ajusta o sys.path dos pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import (
    match_pb2,
    match_pb2_grpc,
    queue_pb2,
    queue_pb2_grpc,
    session_pb2,
    session_pb2_grpc,
)


PRAZO_DO_PEDIDO = 45  # a tela não põe prazo no pedido: o que importa é caber na vez


def _normalizar(nome: str) -> str:
    return re.sub(r"\W", "_", nome, flags=re.ASCII).lower()  # como o Electron


async def esperar(condicao, limite: float, intervalo: float = 0.05) -> bool:
    fim = asyncio.get_running_loop().time() + limite
    while asyncio.get_running_loop().time() < fim:
        if condicao():
            return True
        await asyncio.sleep(intervalo)
    return bool(condicao())


class Cliente:
    def __init__(self, nome: str, porta_http: int, porta_grpc: int, instalacao: str | None = None):
        self.nome = nome
        self.instalacao = instalacao or f"install_{uuid.uuid4().hex[:8]}"
        self.sid = self.novo_sid()
        self.base = f"http://127.0.0.1:{porta_http}/api"
        self.alvo_grpc = f"127.0.0.1:{porta_grpc}"
        self.eventos: list[tuple[str, dict[str, Any]]] = []
        self.crus: list[dict[str, str]] = []  # como o app recebe, para o E367
        self._canal: grpc.aio.Channel | None = None
        self._leitura: asyncio.Task | None = None
        self.canal_encerrado: grpc.StatusCode | None = None  # o servidor fechou o canal

    def novo_sid(self) -> str:
        """Mesmo PC e mesmo nome, processo novo do app."""
        return (
            f"player_{_normalizar(self.nome)}__{self.instalacao}__session_{uuid.uuid4().hex[:8]}"
        )

    @property
    def _metadados(self):
        return (("x-custom-session-id", self.sid),)

    async def conectar(self) -> None:
        await self.fechar()
        self._canal = grpc.aio.insecure_channel(
            self.alvo_grpc, options=[("grpc.use_local_subchannel_pool", 1)]
        )
        antes = len(self.recebidos("connected"))
        self._leitura = asyncio.create_task(self._ler(self._canal))
        assert await esperar(lambda: len(self.recebidos("connected")) > antes, 10), (
            f"{self.nome} não conectou"
        )

    async def _ler(self, canal: grpc.aio.Channel) -> None:
        stub = session_pb2_grpc.SessionServiceStub(canal)
        pedido = session_pb2.OpenEventStreamRequest(
            summoner_name=self.nome, custom_session_id=self.sid
        )
        try:
            async for evento in stub.OpenEventStream(pedido, metadata=self._metadados):
                self.crus.append(
                    {"event_type": evento.event_type, "payload_json": evento.payload_json}
                )
                tipo = evento.event_type.lower().replace(".", "_")
                self.eventos.append((tipo, json.loads(evento.payload_json or "{}")))
        except grpc.aio.AioRpcError as erro:
            self.canal_encerrado = erro.code()  # servidor caiu ou o canal foi fechado

    async def fechar(self) -> None:
        if self._canal is not None:
            await self._canal.close()
            self._canal = None
        if self._leitura is not None:
            self._leitura.cancel()
            await asyncio.gather(self._leitura, return_exceptions=True)
            self._leitura = None

    def recebidos(self, tipo: str, match_id: int | None = None) -> list[dict[str, Any]]:
        return [
            p
            for t, p in self.eventos
            if t == tipo and (match_id is None or p.get("matchId") == match_id)
        ]

    async def confirmar_identidade(self, *, entrou_no_lol: bool = False) -> Any:
        """
        O que o Electron pede; devolve True ou o código de erro.
        `entrou_no_lol`: o primeiro pedido depois de o LoL entrar na conta (E293).
        """
        stub = session_pb2_grpc.SessionServiceStub(self._canal)
        pedido = session_pb2.ConfirmIdentityRequest(summoner_name=self.nome, token=self.sid)
        try:
            marca = (("x-lol-login", "1"),) if entrou_no_lol else ()
            resposta = await stub.ConfirmIdentity(
                pedido, metadata=self._metadados + marca, timeout=10
            )
        except grpc.aio.AioRpcError as erro:
            return erro.code()
        return resposta.success

    async def reabrir(self) -> str:
        """Fecha e abre o app no mesmo PC; devolve a sessão antiga."""
        antiga, self.sid = self.sid, self.novo_sid()
        await self.conectar()
        return antiga

    async def partida_ativa(self) -> Any:
        resposta = await self.get("queue/my-active-match", summonerName=self.nome)
        assert resposta.status_code == 200, resposta.text
        return resposta.json()

    async def entrar_na_fila(self, rota: str = "fill", reserva: str = "fill") -> None:
        stub = queue_pb2_grpc.QueueServiceStub(self._canal)
        resposta = await stub.JoinQueue(
            queue_pb2.JoinQueueRequest(
                summoner_name=self.nome, primary_lane=rota, secondary_lane=reserva, region="br1"
            ),
            metadata=self._metadados,
            timeout=20,
        )
        assert resposta.success, f"{self.nome} não entrou na fila: {resposta.message}"

    def _cabecalhos(self) -> dict[str, str | bytes]:
        return {
            "Idempotency-Key": uuid.uuid4().hex,
            "X-Custom-Session-Id": self.sid,
            "X-Summoner-Name": nome_no_cabecalho(self.nome),
        }

    async def post(self, caminho: str, corpo: dict[str, Any]) -> httpx.Response:
        async with httpx.AsyncClient(timeout=PRAZO_DO_PEDIDO) as http:
            return await http.post(
                f"{self.base}/{caminho}", json=corpo, headers=self._cabecalhos()
            )

    async def get(self, caminho: str, **params: Any) -> httpx.Response:
        async with httpx.AsyncClient(timeout=PRAZO_DO_PEDIDO) as http:
            return await http.get(
                f"{self.base}/{caminho}", params=params, headers=self._cabecalhos()
            )

    async def aceitar(self, match_id: int) -> httpx.Response:
        return await self.post("match/accept", {"matchId": match_id, "summonerName": self.nome})

    async def agir(
        self, match_id: int, indice: int, tipo: str, campeao: int
    ) -> httpx.Response:
        return await self.post(
            "match/draft-action",
            {
                "matchId": match_id,
                "playerId": self.nome,
                "championId": campeao,
                "action": tipo,
                "actionIndex": indice,
            },
        )

    async def escolher(self, match_id: int, escolha: str | None) -> httpx.Response:
        """O voto à mão da tela nova: "blue", "red", "cancel" ou None para retirar (P24h)."""
        return await self.post(f"match/{match_id}/vote", {"summonerName": self.nome, "choice": escolha})

    async def cancelar_como_app_antigo(self, match_id: int) -> tuple[bool, str]:
        """O botão "Cancelar Partida" de d4603a0: gRPC CancelMatch. (deu certo, texto do erro)"""
        stub = match_pb2_grpc.MatchServiceStub(self._canal)
        pedido = match_pb2.CancelMatchRequest(
            match_id=match_id, summoner_name=self.nome, reason="cancelled_in_progress"
        )
        try:
            resposta = await stub.CancelMatch(pedido, metadata=self._metadados, timeout=20)
        except grpc.aio.AioRpcError as erro:
            return False, erro.details() or ""
        return resposta.success, ""

    async def recusar(self, match_id: int) -> httpx.Response:
        return await self.post("match/decline", {"matchId": match_id, "summonerName": self.nome})

    async def confirmar(self, match_id: int) -> httpx.Response:
        return await self.post(f"match/{match_id}/confirm-final-draft", {"playerId": self.nome})
