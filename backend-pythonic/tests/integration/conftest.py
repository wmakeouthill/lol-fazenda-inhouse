"""
App em processo (ASGI) sobre o Postgres descartável, para provar corrida e falha de banco.

Banco próprio (<PG_TEST_DATABASE>_r2), recriado a cada teste. O pool é o de produção.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import json
import os
import pkgutil
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import asyncpg
import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

import app.domain.entities
from app.infrastructure.cache.concurrency import DistributedLock, event_bus
from app.infrastructure.cache.state_manager import state_manager
from app.infrastructure.config.settings import settings
from app.infrastructure.database import session as sessao_do_app
from app.infrastructure.database.base import Base

for _modulo in pkgutil.iter_modules(app.domain.entities.__path__):
    importlib.import_module(f"app.domain.entities.{_modulo.name}")

PG = {"host": "127.0.0.1", "port": 55439, "user": "postgres", "password": "teste"}
BANCO = os.environ.get("PG_TEST_DATABASE", "lol_teste") + "_r2"



def indices_das_migracoes() -> list[str]:
    """Índices únicos lidos das próprias migrações: o `create_all` não os conhece."""
    achados: list[str] = []

    def criar_tabela(tabela: str, *partes: Any, **_: Any) -> None:
        for regra in sa.Table(tabela, sa.MetaData(), *partes).constraints:
            if isinstance(regra, sa.UniqueConstraint):
                colunas = ", ".join(c.name for c in regra.columns)
                achados.append(f"create unique index {regra.name} on {tabela} ({colunas})")

    def criar_indice(
        nome: str, tabela: str, colunas: list[str], unique: bool = False,
        postgresql_where: Any = None,
    ) -> None:
        if unique:
            filtro = f" where {postgresql_where.text}" if postgresql_where is not None else ""
            achados.append(
                f"create unique index {nome} on {tabela} ({', '.join(colunas)}){filtro}"
            )

    pasta = Path(__file__).resolve().parents[2] / "migrations" / "versions"
    for arquivo in sorted(pasta.glob("20260128_00*.py")):
        spec = importlib.util.spec_from_file_location(f"migracao_{arquivo.stem}", arquivo)
        migracao = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migracao)
        migracao.op = SimpleNamespace(
            create_table=criar_tabela, create_index=criar_indice, add_column=lambda *_: None
        )
        migracao.upgrade()
    assert len(achados) == 4, achados
    return achados


def sessao_de(nome: str) -> str:
    return f"player_x__inst_{nome.encode().hex()[:48]}__s1"


def nomes(quantos: int = 10, base: str = "Jog") -> list[str]:
    return [f"{base}{i}#BR1" for i in range(quantos)]


def nome_no_cabecalho(nome: str) -> bytes:
    """Como o app manda: cru quando cabe em Latin-1, codificado quando não cabe (E123)."""
    try:
        return nome.encode("latin-1")
    except UnicodeEncodeError:
        return f"utf-8''{quote(nome)}".encode("ascii")


class Api:
    """Cliente REST em processo, mais os eventos publicados pelo servidor."""

    def __init__(self, http: httpx.AsyncClient):
        self.http = http
        self.eventos: list[tuple[str, Any]] = []

    async def pedir(
        self,
        url: str,
        corpo: dict[str, Any] | None = None,
        nome: str | None = None,
        *,
        metodo: str = "POST",
        sessao: str | None = None,
        chave: str | None = None,
    ) -> httpx.Response:
        cabecalhos = {"Idempotency-Key": chave or uuid.uuid4().hex}
        if nome:
            cabecalhos["X-Summoner-Name"] = nome_no_cabecalho(nome)
            cabecalhos["X-Custom-Session-Id"] = sessao or sessao_de(nome)
        return await self.http.request(metodo, url, json=corpo or {}, headers=cabecalhos)

    async def entrar(self, nome: str, **extra: Any) -> httpx.Response:
        return await self.pedir(
            "/queue/join",
            {"summonerName": nome, "customSessionId": sessao_de(nome)}, nome, **extra,
        )

    async def enfileirar(self, lista: list[str]) -> None:
        for nome in lista:
            resposta = await self.entrar(nome)
            assert resposta.status_code == 201, resposta.text

    async def formar(self) -> int:
        from app.infrastructure.tasks.matchmaking_orchestrator_task import (
            MatchmakingOrchestratorTask,
        )

        await MatchmakingOrchestratorTask().execute()
        return (await consultar("select max(id) from custom_matches"))[0][0]

    async def aceitar(self, partida: int, nome: str, **extra: Any) -> httpx.Response:
        return await self.pedir(
            "/match/accept", {"matchId": partida, "summonerName": nome}, nome, **extra
        )

    async def dados_do_draft(self, partida: int) -> dict[str, Any]:
        linha = await consultar("select pick_ban_data from custom_matches where id = $1", partida)
        dados = linha[0]["pick_ban_data"]
        return json.loads(dados) if isinstance(dados, str) else dados

    async def ate_o_draft(self, dez: list[str]) -> int:
        from app.application.services.draft_service import get_draft_service

        await self.enfileirar(dez)
        partida = await self.formar()
        for nome in dez:
            resposta = await self.aceitar(partida, nome)
            assert resposta.status_code == 200, f"{nome}: {resposta.text}"

        async def comecou() -> bool:
            return partida in get_draft_service()._active_timers

        assert await ate(comecou), "o draft não começou"
        return partida

    async def agir(self, partida: int, nome: str, **extra: Any) -> httpx.Response:
        dados = await self.dados_do_draft(partida)
        indice = dados["currentIndex"]
        return await self.pedir(
            "/match/draft-action",
            {"matchId": partida, "playerId": nome, "championId": indice + 1,
             "action": dados["actions"][indice]["type"], "actionIndex": indice},
            nome, **extra,
        )

    async def jogar(self, partida: int, ate_o_indice: int = 20) -> None:
        while (dados := await self.dados_do_draft(partida))["currentIndex"] < ate_o_indice:
            resposta = await self.agir(partida, dados["currentPlayer"])
            assert resposta.status_code == 200, f"{dados['currentPlayer']}: {resposta.text}"

    async def confirmar(self, partida: int, nome: str, **extra: Any) -> httpx.Response:
        return await self.pedir(
            f"/match/{partida}/confirm-final-draft", {"playerId": nome}, nome, **extra
        )


async def consultar(sql: str, *argumentos: Any) -> list[asyncpg.Record]:
    conexao = await asyncpg.connect(database=BANCO, **PG)
    try:
        return await conexao.fetch(sql, *argumentos)
    finally:
        await conexao.close()


async def ate(condicao, limite: float = 15) -> bool:
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if await condicao():
            return True
        await asyncio.sleep(0.05)
    return False


async def _campeoes_locais(self: Any) -> int:
    from app.infrastructure.external import champion_service

    self._champions = {
        i: champion_service.Champion(i, f"C{i}", f"Campeao {i}", "", [], "", "")
        for i in range(1, 171)
    }
    self._last_refresh = datetime.now(UTC)
    return len(self._champions)


async def _preparar_banco() -> None:
    conexao = await asyncpg.connect(database="postgres", **PG)
    try:
        if not await conexao.fetchval("select 1 from pg_database where datname = $1", BANCO):
            await conexao.execute(f'create database "{BANCO}"')
    finally:
        await conexao.close()


@pytest.fixture
async def api(monkeypatch: pytest.MonkeyPatch):
    # importados só aqui: o app carrega o gRPC gerado, que testes de unidade trocam por dublê
    from app.application.services import draft_service, match_acceptance_service
    from app.infrastructure.external import champion_service
    from app.main import app as aplicacao

    await _preparar_banco()
    url = "postgresql+asyncpg://{user}:{password}@{host}:{port}/".format(**PG) + BANCO
    motor = create_async_engine(
        url, pool_size=settings.DATABASE_POOL_SIZE, max_overflow=settings.DATABASE_MAX_OVERFLOW,
        pool_pre_ping=True,
    )
    async with motor.begin() as conexao:
        await conexao.execute(text("drop schema public cascade"))
        await conexao.execute(text("create schema public"))
        await conexao.run_sync(Base.metadata.create_all)
        for indice in indices_das_migracoes():
            await conexao.execute(text(indice))

    # estado global do processo: cada teste começa como um servidor recém-ligado
    sessao_do_app.AsyncSessionLocal.configure(bind=motor)
    state_manager.__init__()
    DistributedLock._locks.clear()
    monkeypatch.setattr(draft_service, "_draft_service", None)
    monkeypatch.setattr(match_acceptance_service, "_acceptance_service", None)
    monkeypatch.setattr(champion_service.ChampionService, "refresh", _campeoes_locais)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=aplicacao, raise_app_exceptions=False),
        base_url="http://teste/api",
        timeout=100,
    ) as http:
        cliente = Api(http)
        publicar = event_bus.publish

        async def publicar_e_guardar(evento: str, dados: Any = None, *args: Any, **kwargs: Any):
            cliente.eventos.append((evento, dados))
            return await publicar(evento, dados, *args, **kwargs)

        monkeypatch.setattr(event_bus, "publish", publicar_e_guardar)
        yield cliente

        # cronômetros soltos não podem seguir para o próximo teste
        soltas = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for tarefa in soltas:
            tarefa.cancel()
        await asyncio.gather(*soltas, return_exceptions=True)

    sessao_do_app.AsyncSessionLocal.configure(bind=sessao_do_app.engine)
    await motor.dispose()


async def entregar_fila(api: "Api", ouvintes: list[str]) -> dict[str, list[dict[str, Any]]]:
    """O que o app de cada um recebe, pelo canal de verdade, das atualizações de fila publicadas."""
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    caixas: dict[str, asyncio.Queue] = {nome: asyncio.Queue() for nome in ouvintes}
    for nome, caixa in caixas.items():
        await grpc_event_emitter.register_listener(nome, caixa, sessao_de(nome))
    for evento, dados in api.eventos:
        if evento == "queue.queue_update":
            await grpc_event_emitter.emit(evento, dados)
    recebido = {
        nome: [json.loads(caixa.get_nowait().payload_json) for _ in range(caixa.qsize())]
        for nome, caixa in caixas.items()
    }
    for nome, caixa in caixas.items():
        await grpc_event_emitter.unregister_listener(nome, caixa, sessao_de(nome))
    return recebido
