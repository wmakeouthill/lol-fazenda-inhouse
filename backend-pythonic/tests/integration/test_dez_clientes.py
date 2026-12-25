"""
Dez jogadores simulados contra o servidor real e um Postgres descartável.

Critérios CA1, CA2, CA3 e CA9 a CA14 de docs/specs/matchmaking-draft-confiavel.md.
Rodar: pytest tests/integration/test_dez_clientes.py --no-cov
"""

from __future__ import annotations

import asyncio
import ctypes
import importlib
import json
import os
import pkgutil
import re
import signal
import socket
import shutil
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import asyncpg
import grpc
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from tests.integration.cliente_simulado import Cliente, esperar
from tests.integration.conftest import indices_das_migracoes

import app.application.services.draft_confirmation_service as modulo_da_confirmacao
import app.application.services.draft_service as modulo_do_draft
import app.domain.entities
from app.application.services.draft_persistence_service import DraftPersistenceService
from app.application.services.match_history_service import MatchHistoryService
from app.domain.entities.match import Match
from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.draft_action_type import DraftActionType
from app.domain.exceptions import InvalidDraftActionError, NotYourTurnError
from app.infrastructure.cache.state_manager import DraftState, state_manager
from app.infrastructure.database.base import Base
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.queue_player_repository_impl import (
    SQLAlchemyQueuePlayerRepository,
)

BACKEND = Path(__file__).resolve().parents[2]
PG = {"host": "127.0.0.1", "port": 55439, "user": "postgres", "password": "teste",
      "database": os.environ.get("PG_TEST_DATABASE", "lol_teste")}
T_ACEITE = 30  # o mesmo de produção: com 10 s a máquina carregada vencia o aceite
T_DRAFT = 8
LIMITE_DE_SUBIDA = 120  # já levou 72 s para subir com a máquina carregada
EVENTOS_DE_ESTADO = ("draft_draft_started", "draft_draft_action", "draft_draft_completed")


for _modulo in pkgutil.iter_modules(app.domain.entities.__path__):
    importlib.import_module(f"app.domain.entities.{_modulo.name}")


# --- infraestrutura -------------------------------------------------------------------


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _porta_aberta(porta: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", porta)) == 0


@pytest.fixture(scope="session")
def postgres() -> None:
    if not _porta_aberta(PG["port"]):
        subprocess.run(
            ["docker", "compose", "-f", str(BACKEND / "docker-compose.test.yml"),
             "up", "-d", "--wait"],
            check=True,
        )


URL_DO_BANCO = "postgresql+asyncpg://{user}:{password}@{host}:{port}/{database}".format(**PG)


@pytest.fixture
async def banco(postgres: None) -> None:
    motor = create_async_engine(URL_DO_BANCO)
    async with motor.begin() as conexao:
        await conexao.execute(text("drop schema public cascade"))
        await conexao.execute(text("create schema public"))
        await conexao.run_sync(Base.metadata.create_all)
        for indice in indices_das_migracoes():
            await conexao.execute(text(indice))
    await motor.dispose()


class Servidor:
    def __init__(self, pasta: Path, nome: str = "servidor", **env: str):
        self.porta = _porta_livre()
        self.porta_grpc = _porta_livre()
        self.pasta = pasta
        self.log = pasta / f"{nome}.log"
        self.extra = env
        self.processo: subprocess.Popen | None = None

    def disparar(self) -> subprocess.Popen:
        ambiente = {
            **os.environ,
            "PYTHONPATH": str(BACKEND / "src"),
            "PYTHONUTF8": "1",
            "ENVIRONMENT": "test",
            "SECRET_KEY": "ficticia-so-para-teste-local-0123456789",
            "DATABASE_URL": "",
            "POSTGRES_HOST": PG["host"],
            "POSTGRES_PORT": str(PG["port"]),
            "POSTGRES_USER": PG["user"],
            "POSTGRES_PASSWORD": PG["password"],
            "POSTGRES_DB": PG["database"],
            "DISCORD_BOT_TOKEN": "",
            "DISCORD_GUILD_ID": "",
            "DISCORD_QUEUE_CHANNEL_ID": "",
            "PORT": str(self.porta),
            "GRPC_PORT": str(self.porta_grpc),
            "T_ACEITE": str(T_ACEITE),
            "T_DRAFT": str(T_DRAFT),
            "DRAFT_ACTION_TIMEOUT_SECONDS": str(T_DRAFT),
            "DRAFT_BOT_ACTION_DELAY_SECONDS": "2",
            "MATCH_ACCEPTANCE_BOT_DELAY_SECONDS": "3",
            **self.extra,
        }
        with self.log.open("ab") as saida:
            # cwd = pasta temporária: nenhum .env do repositório é lido
            self.processo = subprocess.Popen(
                [sys.executable, str(BACKEND / "tests" / "integration" / "servidor_teste.py")],
                cwd=self.pasta, env=ambiente, stdout=saida, stderr=subprocess.STDOUT,
            )
        return self.processo

    async def iniciar(self) -> None:
        self.disparar()
        fim = time.monotonic() + LIMITE_DE_SUBIDA
        while time.monotonic() < fim:
            assert self.processo.poll() is None, f"servidor morreu:\n{self.final_do_log()}"
            if _porta_aberta(self.porta) and _porta_aberta(self.porta_grpc):
                return
            await asyncio.sleep(0.2)
        self.parar()  # vivo, ele segura a trava do banco e derruba os testes seguintes
        raise AssertionError(f"servidor não subiu:\n{self.final_do_log()}")

    def parar(self) -> None:
        if self.processo and self.processo.poll() is None:
            self.processo.kill()
            self.processo.wait(timeout=10)
        # no Windows o python do venv é um lançador: o servidor de verdade morre um instante depois
        fim = time.monotonic() + 30
        while _porta_aberta(self.porta) or _porta_aberta(self.porta_grpc):
            assert time.monotonic() < fim, "o servidor não morreu"
            time.sleep(0.05)

    async def reiniciar(self) -> None:
        self.parar()
        await self.iniciar()

    def final_do_log(self) -> str:
        return "\n".join(self.log.read_text("utf-8", "replace").splitlines()[-40:])


@pytest.fixture
def prazo_da_jogada() -> int:
    return T_DRAFT


@pytest.fixture
async def servidor(banco: None, tmp_path: Path, prazo_da_jogada: int):
    prazo = str(prazo_da_jogada)
    s = Servidor(tmp_path, T_DRAFT=prazo, DRAFT_ACTION_TIMEOUT_SECONDS=prazo)
    await s.iniciar()
    yield s
    s.parar()


@pytest.fixture
async def novos(servidor: Servidor):
    """Fábrica de clientes conectados; fecha todos no fim."""
    criados: list[Cliente] = []

    async def criar(*nomes: str) -> list[Cliente]:
        lote = [Cliente(n, servidor.porta, servidor.porta_grpc) for n in nomes]
        criados.extend(lote)
        await asyncio.gather(*[c.conectar() for c in lote])
        return lote

    yield criar
    await asyncio.gather(*[c.fechar() for c in criados], return_exceptions=True)


def _nomes(quantos: int = 10) -> list[str]:
    marca = uuid.uuid4().hex[:4]
    # um dos nomes tem acento: o JSON do banco o guarda escapado
    return [f"{'João' if i == 1 else 'Jog'}{marca}n{i}#BR1" for i in range(quantos)]


# --- passos ---------------------------------------------------------------------------


async def consultar(sql: str, *argumentos: Any) -> list[asyncpg.Record]:
    conexao = await asyncpg.connect(**PG)
    try:
        return await conexao.fetch(sql, *argumentos)
    finally:
        await conexao.close()


async def partida_no_banco(match_id: int) -> tuple[str, dict[str, Any]]:
    linha = (await consultar(
        "select status, pick_ban_data from custom_matches where id = $1", match_id
    ))[0]
    dados = linha["pick_ban_data"]
    return linha["status"], json.loads(dados) if isinstance(dados, str) else dados


async def entrar_na_fila(clientes: list[Cliente]) -> None:
    await asyncio.gather(*[c.entrar_na_fila() for c in clientes])


async def partida_encontrada(clientes: list[Cliente], anterior: int = 0) -> int:
    def avisados() -> list[Cliente]:
        return [
            c for c in clientes
            if any(p.get("matchId", 0) > anterior for p in c.recebidos("match_found"))
        ]

    assert await esperar(lambda: len(avisados()) == len(clientes), 20), (
        f"match_found chegou a {len(avisados())} de {len(clientes)}"
    )
    ids = {
        p["matchId"]
        for c in clientes
        for p in c.recebidos("match_found")
        if p["matchId"] > anterior
    }
    assert len(ids) == 1, f"mais de uma partida para os mesmos jogadores: {ids}"
    return ids.pop()


async def aceitar_todos(clientes: list[Cliente], match_id: int) -> None:
    respostas = await asyncio.gather(*[c.aceitar(match_id) for c in clientes])
    recusados = {
        c.nome: f"{r.status_code} {r.text[:120]}"
        for c, r in zip(clientes, respostas, strict=True) if r.status_code != 200
    }
    assert not recusados, f"aceite recusado: {recusados}"


async def ate_o_draft(clientes: list[Cliente]) -> int:
    await entrar_na_fila(clientes)
    match_id = await partida_encontrada(clientes)
    await aceitar_todos(clientes, match_id)
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_started", match_id) for c in clientes), 15
    ), "draft_started não chegou aos 10"
    return match_id


async def no_indice(match_id: int, indice: int, limite: float = T_DRAFT + 6) -> dict[str, Any]:
    fim = time.monotonic() + limite
    while True:
        _, dados = await partida_no_banco(match_id)
        if dados.get("currentIndex", 0) >= indice:
            return dados
        assert time.monotonic() < fim, f"draft parou na ação {dados.get('currentIndex')}"
        await asyncio.sleep(0.05)


def campeao_livre(dados: dict[str, Any], a_partir_de: int = 1) -> int:
    usados = {a.get("championId") for a in dados["actions"]}
    return next(i for i in range(a_partir_de, 171) if i not in usados)


async def jogar(
    clientes: list[Cliente], match_id: int, inicio: int = 0, fim: int = 20,
    todos_clicam: bool = False,
) -> dict[int, tuple[str, int]]:
    """Executa as ações [inicio, fim) e devolve o que cada jogador da vez escolheu."""
    escolhas: dict[int, tuple[str, int]] = {}
    for indice in range(inicio, fim):
        dados = await no_indice(match_id, indice)
        assert dados["currentIndex"] == indice, f"ação {indice} foi feita sem o jogador"
        da_vez = next(c for c in clientes if c.nome == dados["currentPlayer"])
        tipo = dados["actions"][indice]["type"]
        campeao = campeao_livre(dados)
        quem = clientes if todos_clicam else [da_vez]
        outros = iter(range(campeao + 1, 171))
        respostas = await asyncio.gather(*[
            c.agir(match_id, indice, tipo,
                   campeao if c is da_vez else campeao_livre(dados, next(outros)))
            for c in quem
        ])
        for c, r in zip(quem, respostas, strict=True):
            esperado = 200 if c is da_vez else 400
            assert r.status_code == esperado, (
                f"ação {indice}, {c.nome} (vez de {da_vez.nome}): {r.status_code} {r.text[:150]}"
            )
        escolhas[indice] = (da_vez.nome, campeao)
    return escolhas


def acoes(dados: dict[str, Any]) -> list[tuple[int, str, int | None]]:
    return [(a["index"], a["byPlayer"], a.get("championId")) for a in dados["actions"]]


def tela(cliente: Cliente, match_id: int) -> dict[str, Any]:
    """Último estado do draft que o jogador recebeu, pela maior version."""
    estados = [p for t, p in cliente.eventos
               if t in EVENTOS_DE_ESTADO and p.get("matchId") == match_id]
    return max(estados, key=lambda p: (p.get("version") or 0, p.get("currentIndex") or 0))


def conferir_versoes(cliente: Cliente, match_id: int) -> None:
    """RF3: todo evento leva matchId, version e actionIndex, e a version só cresce."""
    anterior = 0
    for tipo, p in cliente.eventos:
        if tipo not in (*EVENTOS_DE_ESTADO, "draft_timer") or p.get("matchId") != match_id:
            continue
        assert isinstance(p.get("version"), int), f"{tipo} sem version"
        assert "actionIndex" in p, f"{tipo} sem actionIndex"
        if tipo in EVENTOS_DE_ESTADO:
            assert p["version"] > anterior, f"{tipo} com version {p['version']} <= {anterior}"
            anterior = p["version"]


# --- critérios de aceite --------------------------------------------------------------


async def test_ca1_dez_na_fila_formam_uma_partida(novos) -> None:
    clientes = await novos(*_nomes())
    await entrar_na_fila(clientes)
    match_id = await partida_encontrada(clientes)
    await asyncio.sleep(6)  # mais um ciclo do orquestrador
    assert [m["id"] for m in await consultar("select id from custom_matches")] == [match_id]


# 45 s como em produção: 10 cliques juntos fazem fila e, com a máquina carregada, passam de 8 s
@pytest.mark.parametrize("prazo_da_jogada", [45])
async def test_ca2_todos_clicam_e_so_o_da_vez_vale(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    escolhas = await jogar(clientes, match_id, todos_clicam=True)

    _, dados = await partida_no_banco(match_id)
    assert {i: (quem, campeao) for i, quem, campeao in acoes(dados)} == escolhas
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_completed", match_id) for c in clientes), 8
    ), "draft_completed não chegou aos 10"
    for c in clientes:
        assert acoes(tela(c, match_id)) == acoes(dados), f"tela de {c.nome} diverge do banco"
        conferir_versoes(c, match_id)

    retrato = (await clientes[0].get(f"match/{match_id}/draft-session")).json()
    assert isinstance(retrato["version"], int) and retrato["actionIndex"] == 20, retrato
    sem_indice = await clientes[0].post("match/draft-action", {
        "matchId": match_id, "playerId": clientes[0].nome, "championId": 1, "action": "ban",
    })
    assert sem_indice.status_code in (400, 422), sem_indice.text


async def test_e02_fila_travada_nao_e_lida_por_duas_transacoes(banco: None) -> None:
    motor = create_async_engine(URL_DO_BANCO)
    sessoes = async_sessionmaker(motor)
    async with sessoes() as sessao:
        sessao.add_all(
            [QueuePlayer(summoner_name=n, primary_lane="fill", secondary_lane="fill",
                         active=True) for n in _nomes()]
        )
        await sessao.commit()
    async with sessoes() as primeira, sessoes() as segunda:
        assert len(await SQLAlchemyQueuePlayerRepository(primeira).get_ready_players()) == 10
        assert not await SQLAlchemyQueuePlayerRepository(segunda).get_ready_players()
    await motor.dispose()


async def test_ca3_segundo_processo_se_recusa_a_subir(servidor: Servidor, novos) -> None:
    segundo = Servidor(servidor.pasta, "segundo")
    processo = segundo.disparar()
    try:
        fim = time.monotonic() + LIMITE_DE_SUBIDA
        while processo.poll() is None and time.monotonic() < fim:
            await asyncio.sleep(0.2)
        assert processo.poll() not in (None, 0), "o segundo processo continuou no ar"
        assert "outro processo" in segundo.log.read_text("utf-8", "replace")
    finally:
        segundo.parar()
    # o primeiro segue formando uma única partida
    clientes = await novos(*_nomes())
    await entrar_na_fila(clientes)
    await partida_encontrada(clientes)


TRAVA = (
    "select pid from pg_locks where locktype = 'advisory' and objid = 7710001 and granted "
    "and database = (select oid from pg_database where datname = current_database())"
)


async def derrubar_a_trava() -> int:
    """Só a conexão que segura a trava, só no banco deste teste."""
    (linha,) = await consultar(TRAVA)
    await consultar("select pg_terminate_backend($1, 5000)", linha["pid"])
    return linha["pid"]


def congelar(servidor: Servidor, parado: bool) -> None:
    """Para ou solta o processo do servidor (o `Popen` é só o lançador do venv)."""
    registro = servidor.log.read_text("utf-8", "replace")
    pid = int(re.search(r"Started server process \[(\d+)\]", registro).group(1))
    if os.name != "nt":
        os.kill(pid, signal.SIGSTOP if parado else signal.SIGCONT)
        return
    nucleo, ntdll = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
    nucleo.OpenProcess.restype = ctypes.c_void_p
    processo = ctypes.c_void_p(nucleo.OpenProcess(0x0800, False, pid))  # SUSPEND_RESUME
    assert processo.value, f"não abriu o processo {pid}"
    (ntdll.NtSuspendProcess if parado else ntdll.NtResumeProcess)(processo)
    nucleo.CloseHandle(processo)


async def test_e369_o_banco_derruba_a_trava_e_o_servidor_a_retoma(novos) -> None:
    clientes = await novos(*_nomes())
    antiga = await derrubar_a_trava()

    await entrar_na_fila(clientes)
    await partida_encontrada(clientes)

    donos = [linha["pid"] for linha in await consultar(TRAVA)]
    assert len(donos) == 1 and donos != [antiga], f"serviu sem a trava: {donos}"


async def test_e369_outro_processo_assume_e_o_primeiro_encerra(servidor: Servidor, novos) -> None:
    (cliente,) = await novos(*_nomes(1))
    segundo = Servidor(servidor.pasta, "segundo")
    congelar(servidor, True)  # o primeiro não vê a trava cair antes de o segundo subir
    try:
        await derrubar_a_trava()
        await segundo.iniciar()
        (dono,) = await consultar(TRAVA)
        pedido = asyncio.create_task(cliente.entrar_na_fila())  # espera no primeiro, parado
        congelar(servidor, False)
        await asyncio.gather(pedido, return_exceptions=True)

        assert await esperar(lambda: servidor.processo.poll() is not None, 30), (
            "o primeiro continuou no ar sem a trava"
        )
        assert servidor.processo.poll() != 0
        assert "outro processo" in servidor.log.read_text("utf-8", "replace")
        assert await fila_no_banco() == set(), "o primeiro mexeu na fila sem a trava"
        assert segundo.processo.poll() is None
        assert [linha["pid"] for linha in await consultar(TRAVA)] == [dono["pid"]]
    finally:
        if servidor.processo.poll() is None:
            congelar(servidor, False)
        segundo.parar()


async def test_ca9_clique_junto_com_o_tempo_grava_uma_so(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    # cliques logo antes, em cima e logo depois do prazo
    for indice, folga in enumerate((-0.10, -0.03, 0.0, 0.02, 0.05, 0.12)):
        dados = await no_indice(match_id, indice)
        da_vez = next(c for c in clientes if c.nome == dados["currentPlayer"])
        tipo = dados["actions"][indice]["type"]
        campeao = campeao_livre(dados)
        prazo = dados["lastActionStartMs"] / 1000 + T_DRAFT + folga
        await asyncio.sleep(max(0, prazo - time.time()))
        resposta = await da_vez.agir(match_id, indice, tipo, campeao)

        dados = await no_indice(match_id, indice + 1)
        gravada = dados["actions"][indice]
        assert dados["currentIndex"] == indice + 1, "a ação seguinte foi consumida"
        assert dados["actions"][indice + 1].get("championId") is None
        assert gravada["byPlayer"] == da_vez.nome
        assert resposta.status_code in (200, 400), resposta.text
        assert (gravada["championId"] == campeao) == (resposta.status_code == 200), (
            f"ação {indice}: resposta {resposta.status_code} e gravado {gravada['championId']}"
        )


async def fila_no_banco() -> set[tuple[str, str, str, str, str]]:
    """(nome, sessão, rota, rota reserva, estado do jogador) de quem está na fila."""
    linhas = await consultar(
        "select q.summoner_name, q.custom_session_id, q.primary_lane, q.secondary_lane, p.state"
        " from queue_players q join players p on p.summoner_name = q.summoner_name"
        " where q.is_active"
    )
    return {tuple(linha) for linha in linhas}


async def test_ca10_um_nao_aceita_e_nove_voltam_a_fila(novos) -> None:
    clientes = await novos(*_nomes())
    await clientes[0].entrar_na_fila("mid", "top")
    await entrar_na_fila(clientes[1:])
    match_id = await partida_encontrada(clientes)
    await aceitar_todos(clientes[:9], match_id)
    assert await esperar(
        lambda: all(c.recebidos("match_cancelled", match_id) for c in clientes), T_ACEITE + 8
    ), f"match_cancelled chegou a {sum(bool(c.recebidos('match_cancelled')) for c in clientes)}"

    assert await fila_no_banco() == {
        (c.nome, c.sid, *(("mid", "top") if c is clientes[0] else ("fill", "fill")), "in_queue")
        for c in clientes[:9]
    }

    (novato,) = await novos(*_nomes(1))
    await novato.entrar_na_fila()
    segunda = [*clientes[:9], novato]
    match_id_2 = await partida_encontrada(segunda, anterior=match_id)
    await aceitar_todos(segunda, match_id_2)
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_started", match_id_2) for c in segunda), 15
    )


async def test_recusa_devolve_quem_aceitou_a_fila(novos) -> None:
    clientes = await novos(*_nomes())
    await entrar_na_fila(clientes)
    match_id = await partida_encontrada(clientes)
    await aceitar_todos(clientes[:3], match_id)
    assert (await clientes[3].recusar(match_id)).status_code == 200

    assert await esperar(
        lambda: all(c.recebidos("match_cancelled", match_id) for c in clientes), 8
    )
    assert {(nome, sid, estado) for nome, sid, _, _, estado in await fila_no_banco()} == {
        (c.nome, c.sid, "in_queue") for c in clientes[:3]
    }


async def test_fila_avisa_quem_ficou(novos) -> None:
    clientes = await novos(*_nomes(11))
    await entrar_na_fila(clientes[:10])
    await clientes[10].entrar_na_fila()
    await partida_encontrada(clientes[:10])
    assert await esperar(
        lambda: [p["playersInQueue"] for p in clientes[10].recebidos("queue_queue_update")][-1:]
        == [1],
        5,
    ), clientes[10].recebidos("queue_queue_update")[-1:]


async def test_reinicio_durante_o_aceite(servidor: Servidor, novos) -> None:
    clientes = await novos(*_nomes())
    await entrar_na_fila(clientes)
    match_id = await partida_encontrada(clientes)
    await aceitar_todos(clientes[:4], match_id)

    await servidor.reiniciar()
    await asyncio.gather(*[c.conectar() for c in clientes])
    await aceitar_todos(clientes[4:], match_id)
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_started", match_id) for c in clientes), 15
    )


async def test_ca11_ultimo_pick_por_tempo_avisa_os_10(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    await jogar(clientes, match_id, fim=19)
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_completed", match_id) for c in clientes),
        T_DRAFT + 6,
    ), (
        "draft_completed chegou a "
        f"{sum(bool(c.recebidos('draft_draft_completed')) for c in clientes)} de 10"
    )
    _, dados = await partida_no_banco(match_id)
    assert dados["actions"][19]["championId"]
    assert dados["actions"][19].get("automatic") is True
    assert not any(a.get("automatic") for a in dados["actions"][:19])


async def test_ca12_dez_confirmam_juntos(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    await jogar(clientes, match_id)

    respostas = await asyncio.gather(*[c.confirmar(match_id) for c in clientes])
    assert [r.status_code for r in respostas] == [200] * 10, [r.text[:120] for r in respostas
                                                              if r.status_code != 200]
    situacao, dados = await partida_no_banco(match_id)
    assert sorted(dados["confirmations"]) == sorted(c.nome for c in clientes)
    assert situacao == "in_progress"
    assert await esperar(
        lambda: all(c.recebidos("game_started", match_id) for c in clientes), 8
    )
    await asyncio.sleep(2)
    assert [len(c.recebidos("game_started", match_id)) for c in clientes] == [1] * 10
    for c in clientes:
        avisos = c.recebidos("draft_confirmation_update", match_id) + c.recebidos(
            "game_started", match_id
        )
        assert all(isinstance(a.get("version"), int) for a in avisos), avisos


async def test_e50_reabrir_depois_do_ultimo_pick_volta_a_confirmacao(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    await jogar(clientes, match_id)
    respostas = await asyncio.gather(*[c.confirmar(match_id) for c in clientes[:9]])
    assert [r.status_code for r in respostas] == [200] * 9

    ultimo = clientes[9]
    await ultimo.reabrir()
    retrato = await ultimo.partida_ativa()
    assert retrato["status"] == "draft", retrato["status"]
    assert len(retrato["confirmations"]) == 9 and len(retrato["actions"]) == 20
    assert (await ultimo.confirmar(match_id)).status_code == 200
    assert (await partida_no_banco(match_id))[0] == "in_progress"


async def test_e39_trocar_o_campeao_pela_rota_da_tela(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    escolhas = await jogar(clientes, match_id)
    nome = escolhas[19][0]
    dono = next(c for c in clientes if c.nome == nome)
    _, antes = await partida_no_banco(match_id)
    novo = campeao_livre(antes, 100)

    resposta = await dono.post(f"draft/{match_id}/changePick", {"playerId": nome, "championId": novo})

    assert resposta.status_code == 200, resposta.text[:200]
    _, depois = await partida_no_banco(match_id)
    assert str(depois["actions"][19]["championId"]) == str(novo)
    assert depois["version"] > antes["version"]
    # a tela lê o campeão em quatro lugares do retrato: todos têm de acompanhar
    retrato = (await dono.get(f"match/{match_id}/draft-session")).json()
    lado = next(
        t for t in retrato["teams"].values() if any(j["summonerName"] == nome for j in t["players"])
    )
    jogador = next(j for j in lado["players"] if j["summonerName"] == nome)
    assert [str(a["championId"]) for a in jogador["actions"] if a["type"] == "pick"] == [str(novo)]
    assert str(retrato["phases"][19]["championId"]) == str(novo), "phases ficou velho"
    assert str(novo) in [str(c) for c in lado["allPicks"]], "allPicks ficou velho"


async def test_ca13_reinicio_no_meio_do_draft(servidor: Servidor, novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    await jogar(clientes, match_id, fim=7)

    servidor.parar()
    await asyncio.sleep(T_DRAFT)  # fora do ar por uma vez inteira
    await servidor.iniciar()
    subiu = time.monotonic()
    await asyncio.gather(*[c.conectar() for c in clientes])
    # o tempo fora do ar não é da vez de quem joga: a primeira automática vem com o prazo cheio
    await no_indice(match_id, 8)
    assert time.monotonic() - subiu >= T_DRAFT - 2, "o tempo fora do ar foi descontado da vez"
    # duas ações vencem sozinhas depois do reinício; o resto é clicado
    dados = await no_indice(match_id, 9, limite=2 * T_DRAFT + 8)
    assert dados["currentIndex"] == 9
    await jogar(clientes, match_id, inicio=9)

    _, dados = await partida_no_banco(match_id)
    campeoes = [a["championId"] for a in dados["actions"]]
    assert all(campeoes) and len(set(campeoes)) == 20, campeoes
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_completed", match_id) for c in clientes), 8
    )


async def test_ca14_caio_tem_o_tempo_inteiro(novos) -> None:
    clientes = await novos("Caio#BR1", *_nomes(9))
    match_id = await ate_o_draft(clientes)
    _, dados = await partida_no_banco(match_id)
    indice = next(a["index"] for a in dados["actions"] if a["byPlayer"] == "Caio#BR1")
    await jogar(clientes, match_id, fim=indice)

    await no_indice(match_id, indice)
    await asyncio.sleep(T_DRAFT - 3)
    _, dados = await partida_no_banco(match_id)
    assert dados["currentIndex"] == indice, "o servidor escolheu pelo Caio antes do tempo"
    resposta = await clientes[0].agir(
        match_id, indice, dados["actions"][indice]["type"], campeao_livre(dados)
    )
    assert resposta.status_code == 200, resposta.text


async def test_acoes_seguidas_por_tempo_avisam_os_10(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    await no_indice(match_id, 2, limite=2 * T_DRAFT + 6)
    assert await esperar(
        lambda: all(tela(c, match_id).get("currentIndex") == 2 for c in clientes), 3
    ), [tela(c, match_id).get("currentIndex") for c in clientes]
    _, dados = await partida_no_banco(match_id)
    assert [a.get("automatic") for a in dados["actions"][:2]] == [True, True]


async def test_data_dragon_fora_do_ar_nao_trava_o_draft(banco: None, tmp_path: Path) -> None:
    servidor = Servidor(tmp_path, CAMPEOES_FORA="1")
    await servidor.iniciar()
    clientes = [Cliente(n, servidor.porta, servidor.porta_grpc) for n in _nomes()]
    try:
        await asyncio.gather(*[c.conectar() for c in clientes])
        match_id = await ate_o_draft(clientes)
        await jogar(clientes, match_id, fim=2)
        dados = await no_indice(match_id, 4, limite=2 * T_DRAFT + 6)
        campeoes = [a["championId"] for a in dados["actions"][:4]]
        assert len(set(campeoes)) == 4, campeoes
    finally:
        await asyncio.gather(*[c.fechar() for c in clientes], return_exceptions=True)
        servidor.parar()


NOMES_DIFICEIS = (
    "Łukasz#BR1", "홍길동#KR1", "İlker#TR1", "Ana🔥#BR1", "João Ção#BR1",
    "Zé  Duplo#BR1", "100% Raiz#BR1", "Jog_x#BR1", "A B#BR1", "AB#BR1",
)


async def test_nomes_dificeis_vao_da_fila_ate_o_jogo(novos) -> None:
    clientes = await novos(*NOMES_DIFICEIS)
    match_id = await ate_o_draft(clientes)
    escolhas = await jogar(clientes, match_id)
    assert {nome for nome, _ in escolhas.values()} == set(NOMES_DIFICEIS)
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_completed", match_id) for c in clientes), 8
    )
    for c in clientes:
        assert (await c.partida_ativa())["status"] == "draft", c.nome
        resposta = await c.confirmar(match_id)
        assert resposta.status_code == 200, f"{c.nome}: {resposta.text[:150]}"

    situacao, dados = await partida_no_banco(match_id)
    assert situacao == "in_progress"
    assert sorted(dados["confirmations"]) == sorted(NOMES_DIFICEIS)
    assert await esperar(
        lambda: all(c.recebidos("game_started", match_id) for c in clientes), 8
    )


async def test_reabrir_no_instante_da_formacao(novos) -> None:
    clientes = await novos(*_nomes())
    await entrar_na_fila(clientes)

    async def reabrir_como_o_app(cliente: Cliente) -> None:
        await cliente.reabrir()
        assert await cliente.confirmar_identidade() is True

    # um reabre assim que o 10º entra, outro assim que o primeiro aviso de partida chega
    await reabrir_como_o_app(clientes[0])
    assert await esperar(lambda: any(c.recebidos("match_found") for c in clientes), 20)
    await reabrir_como_o_app(clientes[1])

    match_id = (await consultar("select max(id) from custom_matches"))[0][0]
    await aceitar_todos(clientes, match_id)

    assert await esperar(
        lambda: all(c.recebidos("draft_draft_started", match_id) for c in clientes), 15
    ), [c.nome for c in clientes if not c.recebidos("draft_draft_started", match_id)]


async def test_reabrir_na_passagem_para_o_jogo(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    await jogar(clientes, match_id)
    respostas = await asyncio.gather(*[c.confirmar(match_id) for c in clientes[:9]])
    assert [r.status_code for r in respostas] == [200] * 9

    ultima, _ = await asyncio.gather(clientes[9].confirmar(match_id), clientes[0].reabrir())

    assert ultima.status_code == 200, ultima.text
    assert (await clientes[0].partida_ativa())["status"] == "in_progress"
    assert (await partida_no_banco(match_id))[0] == "in_progress"


# --- o serviço do draft direto no banco (corridas que o teste de fora não força) ------


@pytest.fixture
async def servico(banco: None, monkeypatch: pytest.MonkeyPatch):
    motor = create_async_engine(URL_DO_BANCO)
    sessoes = async_sessionmaker(motor, expire_on_commit=False)
    monkeypatch.setattr(modulo_do_draft, "AsyncSessionLocal", sessoes)
    monkeypatch.setattr(modulo_da_confirmacao, "AsyncSessionLocal", sessoes)
    azul = ["Ana#123", "Ana#BR1", "Edu#BR1", "Gil#BR1", "Ivo#BR1"]
    vermelho = [f"Ver{i}#BR1" for i in range(5)]
    async with sessoes() as sessao:
        partida = Match(status="draft", team1_players_json=azul, team2_players_json=vermelho)
        sessao.add(partida)
        await sessao.commit()
        dados = await DraftPersistenceService(sessao).create_initial_pick_ban_data(
            partida.id, azul, vermelho, phase="draft"
        )
    draft = modulo_do_draft.DraftService(timer_seconds=45)
    await draft.restore_draft(partida.id, dados)
    yield draft, partida.id, dados
    await draft.cancel_draft(partida.id, broadcast=False)
    await motor.dispose()


async def _banir(draft, match_id: int, nome: str, campeao: int, indice: int | None = 0):
    return await draft.process_action(
        match_id, nome, DraftActionType.BAN, campeao, action_index=indice,
        _bypass_session_check=True,
    )


async def test_nome_igual_com_outra_tag_nao_passa(servico) -> None:
    draft, match_id, dados = servico
    da_vez = dados["actions"][0]["byPlayer"]
    outro = "Ana#BR1" if da_vez == "Ana#123" else "Ana#123"
    with pytest.raises(NotYourTurnError):
        await _banir(draft, match_id, outro, 10)


async def test_escolha_automatica_vencida_e_descartada(servico) -> None:
    draft, match_id, dados = servico
    await _banir(draft, match_id, dados["actions"][0]["byPlayer"], 10)
    await draft.auto_pick_random(match_id, action_index=0)
    _, depois = await partida_no_banco(match_id)
    assert depois["currentIndex"] == 1
    assert depois["actions"][1]["championId"] is None


async def test_clique_e_automatica_juntos_gravam_uma_so(servico) -> None:
    draft, match_id, dados = servico
    da_vez = dados["actions"][0]["byPlayer"]
    resultados = await asyncio.gather(
        _banir(draft, match_id, da_vez, 10),
        draft.auto_pick_random(match_id, action_index=0),
        return_exceptions=True,
    )
    assert all(not isinstance(r, Exception) or isinstance(r, InvalidDraftActionError)
               for r in resultados), resultados
    _, depois = await partida_no_banco(match_id)
    assert depois["currentIndex"] == 1
    assert depois["actions"][1]["championId"] is None


async def test_falha_ao_gravar_nao_avanca_o_draft(servico, monkeypatch) -> None:
    draft, match_id, dados = servico

    async def falhar(*_args, **_kwargs):
        raise ConnectionError("banco caiu")

    monkeypatch.setattr(DraftPersistenceService, "_update_pick_ban_data", falhar)
    with pytest.raises(ConnectionError):
        await _banir(draft, match_id, dados["actions"][0]["byPlayer"], 10)
    assert (await draft.get_draft_state(match_id)).current_action_index == 0
    _, depois = await partida_no_banco(match_id)
    assert depois["currentIndex"] == 0


async def test_tempo_so_vence_no_prazo_cheio() -> None:
    inicio = datetime.now(UTC) - timedelta(milliseconds=500)
    estado = DraftState(match_id=1, timer_seconds=1, timer_started_at=inicio)
    assert estado.timer_remaining == 1


async def test_escolha_automatica_que_falha_tenta_de_novo(servico, monkeypatch) -> None:
    draft, match_id, _ = servico
    gravar = DraftPersistenceService._update_pick_ban_data
    falhas = []

    async def falhar_uma_vez(*args, **kwargs):
        if not falhas:
            falhas.append(1)
            raise ConnectionError("banco caiu")
        return await gravar(*args, **kwargs)

    monkeypatch.setattr(DraftPersistenceService, "_update_pick_ban_data", falhar_uma_vez)
    estado = await state_manager.get_draft_state(match_id)
    estado.timer_started_at = datetime.now(UTC) - timedelta(seconds=60)
    await draft._activate_timer_task(match_id)
    assert await esperar(lambda: estado.current_action_index == 1, 6), falhas
    assert falhas
    _, dados = await partida_no_banco(match_id)
    assert dados["currentIndex"] == 1, "a memória avançou sem o banco"


async def test_editar_o_pick_nao_apaga_confirmacao(servico, monkeypatch) -> None:
    draft, match_id, dados = servico
    for acao in dados["actions"]:
        await draft.process_action(
            match_id, acao["byPlayer"], DraftActionType(acao["type"]), acao["index"] + 1,
            action_index=acao["index"], _bypass_session_check=True,
        )

    async def sem_checar(*_args, **_kwargs) -> None:
        return None

    confirmacao = modulo_da_confirmacao.DraftConfirmationService()
    monkeypatch.setattr(confirmacao, "_ensure_confirmation_session_owner", lambda *_, **__: None)
    monkeypatch.setattr(draft, "_ensure_player_session_owner", sem_checar)
    gravar = DraftPersistenceService._update_pick_ban_data

    async def gravar_devagar(self, partida, novo):
        if "confirmations" not in novo and any(
            a.get("championId") == 99 for a in novo["actions"]
        ):
            await asyncio.sleep(0.5)  # a confirmação chega no meio da edição
        await gravar(self, partida, novo)

    monkeypatch.setattr(DraftPersistenceService, "_update_pick_ban_data", gravar_devagar)
    quem_escolheu = next(a["byPlayer"] for a in dados["actions"] if a["type"] == "pick")
    edicao = asyncio.create_task(draft.change_pick(match_id, quem_escolheu, 99))
    await asyncio.sleep(0.2)
    await confirmacao.confirm(match_id, "Ver1#BR1")
    await edicao

    _, depois = await partida_no_banco(match_id)
    assert depois["confirmations"] == ["Ver1#BR1"]
    assert any(a["championId"] == 99 for a in depois["actions"])


# --- reconexão e identidade -------------------------------------------------------


async def test_ca4_reabrir_no_mesmo_pc_retoma_a_vaga(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    _, dados = await partida_no_banco(match_id)
    da_vez = next(c for c in clientes if c.nome == dados["actions"][0]["byPlayer"])

    antiga = await da_vez.reabrir()
    inicio = time.monotonic()
    retrato = await da_vez.partida_ativa()
    assert time.monotonic() - inicio < 5  # o prazo é a regra do CA4: retrato em até 5 s
    assert retrato and retrato["matchId"] == match_id, retrato
    assert isinstance(retrato["version"], int) and retrato["actionIndex"] == 0

    nova, da_vez.sid = da_vez.sid, antiga
    assert (await da_vez.agir(match_id, 0, "ban", 10)).status_code == 403, "sessão antiga vale"
    da_vez.sid = nova
    assert (await da_vez.agir(match_id, 0, "ban", 10)).status_code == 200
    assert await esperar(
        lambda: any(a.get("actionIndex") == 1
                    for a in da_vez.recebidos("draft_draft_action", match_id)), 5
    ), "o app reaberto não recebe os eventos"


async def test_e49_nome_com_acento_continua_na_partida(novos) -> None:
    clientes = await novos("João#BR1", *_nomes(9))
    joao = clientes[0]
    await entrar_na_fila(clientes)
    match_id = await partida_encontrada(clientes)

    async def continua_na_partida(estado: str) -> None:
        await joao.reabrir()
        assert await joao.confirmar_identidade() is True
        retrato = await joao.partida_ativa()
        assert retrato and (retrato["matchId"], retrato["status"]) == (match_id, estado), retrato
        with pytest.raises(grpc.aio.AioRpcError) as fila:  # não volta à fila
            await joao.entrar_na_fila()
        assert fila.value.code() == grpc.StatusCode.FAILED_PRECONDITION

    await continua_na_partida("accepting")
    await aceitar_todos(clientes, match_id)
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_started", match_id) for c in clientes), 15
    )
    await continua_na_partida("draft")


async def test_e49_buscas_por_nome_acham_o_acento(banco: None) -> None:
    motor = create_async_engine(URL_DO_BANCO)
    async with async_sessionmaker(motor)() as sessao:
        sessao.add(Match(
            status="completed", completed_at=datetime.now(UTC),
            team1_players_json=["João#BR1"], team2_players_json=["Ana#BR1"],
        ))
        await sessao.commit()
        historico = MatchHistoryService(sessao)
        assert len(await SQLAlchemyMatchRepository(sessao).get_by_player("joão#br1")) == 1
        assert (await historico.get_player_history("João#BR1")).total == 1
        assert (await historico.get_stats("João#BR1"))["total_games"] == 1
    await motor.dispose()


async def test_ca5_outra_instalacao_nao_age(servidor: Servidor, novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    _, antes = await partida_no_banco(match_id)
    dono = next(c for c in clientes if c.nome == antes["actions"][0]["byPlayer"])
    intruso = Cliente(dono.nome, servidor.porta, servidor.porta_grpc, "install_outro_pc")
    try:
        await intruso.conectar()
        assert await intruso.confirmar_identidade() == grpc.StatusCode.PERMISSION_DENIED
        assert await intruso.partida_ativa() is None
        resposta = await intruso.agir(match_id, 0, "ban", 10)
        assert resposta.status_code == 403, resposta.text
        confirmacao = await intruso.confirmar(match_id)
        assert confirmacao.status_code == 403, confirmacao.text
        sorteio = await intruso.post(
            f"draft/{match_id}/randomize?summoner_name={quote(dono.nome)}", {}
        )
        assert sorteio.status_code == 403, sorteio.text
        _, depois = await partida_no_banco(match_id)
        assert depois["version"] == antes["version"] and depois["currentIndex"] == 0
        assert (await dono.agir(match_id, 0, "ban", 10)).status_code == 200
    finally:
        await intruso.fechar()


async def test_reabrir_no_aceite_so_com_a_identidade_confirmada(novos) -> None:
    clientes = await novos(*_nomes())
    await entrar_na_fila(clientes)
    match_id = await partida_encontrada(clientes)
    reaberto = clientes[0]

    await reaberto.reabrir()
    assert await reaberto.confirmar_identidade() is True
    resposta = await reaberto.aceitar(match_id)
    assert resposta.status_code == 200, resposta.text


async def test_queda_no_aceite_mostra_o_estado_real_ao_voltar(novos) -> None:
    clientes = await novos(*_nomes())
    await entrar_na_fila(clientes)
    match_id = await partida_encontrada(clientes)
    caiu = clientes[0]
    await caiu.fechar()
    for c in clientes[1:4]:
        assert (await c.aceitar(match_id)).status_code == 200

    await caiu.conectar()
    retrato = await caiu.partida_ativa()
    assert retrato["status"] == "accepting", retrato["status"]
    assert retrato["acceptedCount"] == 3 and 0 < retrato["secondsRemaining"] <= T_ACEITE, retrato

    await caiu.fechar()  # agora o tempo acaba com ele fora
    assert await esperar(
        lambda: clientes[1].recebidos("match_cancelled", match_id), T_ACEITE + 10
    ), "o aceite não foi cancelado"
    await caiu.conectar()
    assert await caiu.partida_ativa() is None


async def test_reabrir_na_fila_recebe_a_partida(novos) -> None:
    clientes = await novos(*_nomes())
    primeiro = clientes[0]
    await primeiro.entrar_na_fila("mid", "top")
    await primeiro.reabrir()
    assert await primeiro.confirmar_identidade() is True
    await entrar_na_fila(clientes[1:])
    match_id = await partida_encontrada(clientes)
    assert (await primeiro.aceitar(match_id)).status_code == 200


async def test_partida_de_nome_parecido_nao_e_minha(banco: None) -> None:
    motor = create_async_engine(URL_DO_BANCO)
    sessoes = async_sessionmaker(motor, expire_on_commit=False)
    async with sessoes() as sessao:
        minha = Match(status="draft", team1_players_json=["Ana#BR1"], team2_players_json=[])
        sessao.add(minha)
        await sessao.commit()
        outra = Match(status="draft", team1_players_json=["Joana#BR1"], team2_players_json=[])
        sessao.add(outra)
        await sessao.commit()
        achada = await SQLAlchemyMatchRepository(sessao).get_current_match_for_player("Ana#BR1")
        assert achada and achada.id == minha.id, achada
    await motor.dispose()


async def test_servidor_que_nao_sobe_a_tempo_e_derrubado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys.modules[__name__], "LIMITE_DE_SUBIDA", 0.2)
    servidor = Servidor(tmp_path)
    try:
        with pytest.raises(AssertionError, match="não subiu"):
            await servidor.iniciar()
        assert servidor.processo.poll() is not None, "ficou vivo e vai segurar o banco"
    finally:
        servidor.parar()


async def test_parar_so_volta_depois_que_o_servidor_morreu(servidor: Servidor) -> None:
    servidor.parar()
    abertas = [p for p in (servidor.porta, servidor.porta_grpc) if _porta_aberta(p)]
    assert not abertas, "o servidor antigo ainda responde: o reinício falaria com ele"


@pytest.mark.parametrize(
    ("etapa", "aviso"),
    [
        ("aceite", "match_cancelled"),
        ("draft", "draft_cancelled"),
        ("confirmacao", "draft_cancelled"),
        ("partida", "game_cancelled"),
    ],
)
async def test_e279_cancelar_tira_os_10_em_cada_etapa(novos, etapa: str, aviso: str) -> None:
    clientes = await novos(*_nomes())
    if etapa == "aceite":
        await entrar_na_fila(clientes)
        match_id = await partida_encontrada(clientes)
    else:
        match_id = await ate_o_draft(clientes)
    if etapa in ("confirmacao", "partida"):
        await jogar(clientes, match_id)
    if etapa == "partida":
        respostas = await asyncio.gather(*[c.confirmar(match_id) for c in clientes])
        assert [r.status_code for r in respostas] == [200] * 10
        assert await esperar(
            lambda: all(c.recebidos("game_started", match_id) for c in clientes), 8
        )

    if etapa == "partida":  # P24h: em andamento são 6 votos, e o 6º é o que tira os 10
        for c in clientes[4:9]:
            assert (await c.post(f"match/{match_id}/cancel", {})).status_code == 409
    resposta = await clientes[3].post(f"match/{match_id}/cancel", {})

    assert resposta.status_code == 200, resposta.text
    assert await esperar(
        lambda: all(c.recebidos(aviso, match_id) for c in clientes), 8
    ), f"{aviso} chegou a {sum(bool(c.recebidos(aviso, match_id)) for c in clientes)} de 10"


async def test_e293_vale_o_pc_em_que_o_lol_acabou_de_entrar(novos, servidor: Servidor) -> None:
    nome = _nomes(1)[0]
    recusado = grpc.StatusCode.PERMISSION_DENIED
    (pc1,) = await novos(nome)
    assert await pc1.confirmar_identidade(entrou_no_lol=True) is True
    pc2 = Cliente(nome, servidor.porta, servidor.porta_grpc, "install_outro_pc")
    try:
        await pc2.conectar()
        assert await pc2.confirmar_identidade(entrou_no_lol=True) is True
        assert await esperar(lambda: pc1.canal_encerrado == recusado, 8), pc1.canal_encerrado

        # voltou ao PC 1 com o app do PC 2 ainda aberto
        assert await pc1.confirmar_identidade(entrou_no_lol=True) is True
        pc1.canal_encerrado = None
        await pc1.conectar()
        assert await esperar(lambda: pc2.canal_encerrado == recusado, 8), pc2.canal_encerrado

        # LoL respondendo nos dois: a insistência, sem marca, não toma de volta
        assert await pc2.confirmar_identidade() == recusado
        assert await pc1.confirmar_identidade() is True
        assert await pc2.confirmar_identidade() == recusado
        assert pc1.canal_encerrado is None
    finally:
        await pc2.fechar()


@pytest.mark.parametrize("app_novo", [True, False])
async def test_e303_o_pc_que_volta_da_rede_nao_toma_a_conta_aberta_depois(
    novos, servidor: Servidor, app_novo: bool
) -> None:
    nome = _nomes(1)[0]
    recusado = grpc.StatusCode.PERMISSION_DENIED
    (pc1,) = await novos(nome)
    assert await pc1.confirmar_identidade(entrou_no_lol=app_novo) is True

    async def caiu_a_rede() -> None:
        quedas = lambda: servidor.log.read_text("utf-8", "replace").count(
            f"Listener unregistered for {nome}"
        )
        antes = quedas()
        await pc1.fechar()
        assert await esperar(lambda: quedas() > antes, 10), servidor.final_do_log()

    # queda curta sem ninguém abrir a conta: volta como antes
    await caiu_a_rede()
    await pc1.conectar()
    assert await pc1.confirmar_identidade() is True

    await caiu_a_rede()
    pc2 = Cliente(nome, servidor.porta, servidor.porta_grpc, "install_outro_pc")
    try:
        await pc2.conectar()
        assert await pc2.confirmar_identidade(entrou_no_lol=app_novo) is True

        # o PC 1 volta: o canal e a insistência, sem marca, são recusados
        with pytest.raises(AssertionError):
            await pc1.conectar()
        assert pc1.canal_encerrado == recusado
        assert await pc1.confirmar_identidade() == recusado
        assert pc2.canal_encerrado is None
    finally:
        await pc2.fechar()


async def test_e293_a_marca_nao_toma_a_vaga_de_quem_esta_na_fila(
    novos, servidor: Servidor
) -> None:
    nome = _nomes(1)[0]
    recusado = grpc.StatusCode.PERMISSION_DENIED
    (pc1,) = await novos(nome)
    assert await pc1.confirmar_identidade(entrou_no_lol=True) is True
    pc2 = Cliente(nome, servidor.porta, servidor.porta_grpc, "install_outro_pc")
    try:
        await pc2.conectar()
        assert await pc2.confirmar_identidade(entrou_no_lol=True) is True
        await pc2.entrar_na_fila()

        assert await pc1.confirmar_identidade(entrou_no_lol=True) == recusado
        assert pc2.canal_encerrado is None

        # saiu da fila: o LoL tinha entrado no PC 1, a insistência dele já vale
        saida = await pc2.post("queue/leave", {})
        assert saida.status_code == 200, saida.text
        assert await pc1.confirmar_identidade() is True
    finally:
        await pc2.fechar()


async def test_e293_a_marca_nao_toma_a_vaga_de_quem_esta_em_partida(
    novos, servidor: Servidor
) -> None:
    clientes = await novos(*_nomes(10))
    await asyncio.gather(*[c.confirmar_identidade(entrou_no_lol=True) for c in clientes])
    await ate_o_draft(clientes)
    pc2 = Cliente(clientes[0].nome, servidor.porta, servidor.porta_grpc, "install_outro_pc")
    try:
        await pc2.conectar()
        resposta = await pc2.confirmar_identidade(entrou_no_lol=True)
        assert resposta == grpc.StatusCode.PERMISSION_DENIED
        assert clientes[0].canal_encerrado is None
    finally:
        await pc2.fechar()


async def confirmar_depois_do_reinicio(cliente: Cliente, **como: bool) -> Any:
    fim = time.monotonic() + 15
    while (r := await cliente.confirmar_identidade(**como)) == grpc.StatusCode.UNAVAILABLE:
        assert time.monotonic() < fim, "o canal não voltou"
        await asyncio.sleep(0.2)
    return r


async def test_e357_o_pc_abandonado_nao_retoma_depois_de_o_servidor_reiniciar(
    novos, servidor: Servidor
) -> None:
    nome = _nomes(1)[0]
    (pc1,) = await novos(nome)
    assert await pc1.confirmar_identidade(entrou_no_lol=True) is True
    pc2 = Cliente(nome, servidor.porta, servidor.porta_grpc, "install_outro_pc")
    try:
        await pc2.conectar()
        assert await pc2.confirmar_identidade(entrou_no_lol=True) is True
        await pc2.fechar()

        await servidor.reiniciar()

        # o dono ainda não voltou a conectar quando o PC abandonado pede
        assert await confirmar_depois_do_reinicio(pc1) == grpc.StatusCode.PERMISSION_DENIED
        await pc2.conectar()
        assert await pc2.confirmar_identidade() is True
        await pc2.fechar()
        # o LoL acabou de entrar na conta no primeiro: aí a conta é dele
        assert await pc1.confirmar_identidade(entrou_no_lol=True) is True
    finally:
        await pc2.fechar()


async def test_e284_quem_perde_a_conta_para_outro_pc_fica_sabendo(novos, servidor: Servidor) -> None:
    nome = _nomes(1)[0]
    (pc1,) = await novos(nome)
    assert await pc1.confirmar_identidade() is True
    pc2 = Cliente(nome, servidor.porta, servidor.porta_grpc, "install_outro_pc")
    try:
        await pc2.conectar()
        assert await pc2.confirmar_identidade() is True

        fechado = grpc.StatusCode.PERMISSION_DENIED
        assert await esperar(lambda: pc1.canal_encerrado == fechado, 8), pc1.canal_encerrado
        # o PC antigo insiste (o app novo e o antigo): não toma a conta de volta
        assert await pc1.confirmar_identidade() == fechado
        pc1.canal_encerrado = None
        with pytest.raises(AssertionError):
            await pc1.conectar()
        assert pc1.canal_encerrado == fechado
        assert pc2.canal_encerrado is None
    finally:
        await pc2.fechar()

    # o outro fechou o app: a conta volta para quem pedir
    fim = asyncio.get_running_loop().time() + 8
    while await pc1.confirmar_identidade() is not True:
        assert asyncio.get_running_loop().time() < fim, "a conta não voltou"
        await asyncio.sleep(0.1)
    await pc1.conectar()


# --- E401: PC suspenso ----------------------------------------------------------------
# para o servidor, o PC que dorme some do canal; ao acordar o app é o mesmo (mesma sessão)


async def acordar(cliente: Cliente) -> Any:
    await cliente.conectar()
    assert await cliente.confirmar_identidade() is True, cliente.nome
    return await cliente.partida_ativa()


async def test_e401_pc_que_dorme_na_fila_acorda_no_aceite_e_entra_no_draft(novos) -> None:
    clientes = await novos(*_nomes())
    dormiu = clientes[0]
    await dormiu.entrar_na_fila()
    await dormiu.fechar()
    await entrar_na_fila(clientes[1:])
    match_id = await partida_encontrada(clientes[1:])
    await aceitar_todos(clientes[1:], match_id)

    await asyncio.sleep(1.2)
    retrato = await acordar(dormiu)

    assert (retrato["matchId"], retrato["status"]) == (match_id, "accepting"), retrato
    assert 0 < retrato["secondsRemaining"] < T_ACEITE
    assert (await dormiu.aceitar(match_id)).status_code == 200
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_started", match_id) for c in clientes[1:]), 15
    )


async def test_e401_pc_que_dorme_o_aceite_inteiro_sai_e_os_nove_voltam_a_fila(novos) -> None:
    clientes = await novos(*_nomes())
    await entrar_na_fila(clientes)
    match_id = await partida_encontrada(clientes)
    dormiu = clientes[0]
    await dormiu.fechar()
    await aceitar_todos(clientes[1:], match_id)
    assert await esperar(
        lambda: all(c.recebidos("match_cancelled", match_id) for c in clientes[1:]), T_ACEITE + 8
    )

    assert not await acordar(dormiu)

    assert {nome for nome, *_ in await fila_no_banco()} == {c.nome for c in clientes[1:]}
    assert (await dormiu.aceitar(match_id)).status_code != 200


async def test_e401_pc_que_dorme_no_draft_acorda_na_acao_em_que_o_draft_esta(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_draft(clientes)
    primeiro = (await no_indice(match_id, 0))["currentPlayer"]
    dormiu = next(c for c in clientes if c.nome == primeiro)
    await dormiu.fechar()
    await no_indice(match_id, 1)  # o tempo escolheu por ele e o draft seguiu

    retrato = await acordar(dormiu)

    assert (retrato["matchId"], retrato["status"]) == (match_id, "draft"), retrato
    _, dados = await partida_no_banco(match_id)
    assert retrato["currentIndex"] >= 1 and retrato["actions"][0]["championId"]
    assert retrato["actions"][0]["championId"] == dados["actions"][0]["championId"]
    # volta a jogar: as ações seguintes, inclusive as dele, são aceitas
    await jogar(clientes, match_id, inicio=dados["currentIndex"])


# --- E367: o app de d4603a0 com o servidor novo ---------------------------------------

APP_ANTIGO = Path(__file__).resolve().parents[3] / "electron" / "test" / "app_antigo.js"
# o que a tela precisa ouvir do começo ao fim: evento do servidor -> canal do app antigo
CAMINHO_DO_JOGO = {
    "match.found": "match-found",
    "match.acceptance_progress": "acceptance-progress",
    "draft.draft_started": "draft-started",
    "draft.draft_action": "draft-updated",
    "draft.timer": "draft-timer",
    "draft.confirmation_update": "draft-confirmation-update",
    "draft.confirmed": "draft-confirmed",
    "game.started": "game-started",
    "match.cancelled": "match-cancelled",
}


def app_antigo(modo: str, entrada: Any, pasta: Path) -> Any:
    arquivo = pasta / f"{modo}.json"
    arquivo.write_text(json.dumps(entrada), "utf-8")
    rodada = subprocess.run(
        ["node", str(APP_ANTIGO), modo, str(arquivo)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert rodada.returncode == 0, rodada.stderr[-2000:]
    return json.loads(rodada.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="sem node nesta máquina")
async def test_e367_o_app_antigo_faz_o_jogo_inteiro_com_o_servidor_novo(
    novos, tmp_path: Path
) -> None:
    clientes = await novos(*_nomes())
    jogador = clientes[0]
    match_id = await ate_o_draft(clientes)
    assert await esperar(lambda: bool(jogador.recebidos("draft_timer", match_id)), 5)
    await jogar(clientes, match_id)
    respostas = await asyncio.gather(*[c.confirmar(match_id) for c in clientes])
    assert [r.status_code for r in respostas] == [200] * 10

    # fim do jogo: a tela nova lê o histórico pelo preload antigo e relata por HTTP
    linha = (await consultar(
        "select team1_players_json, team2_players_json from custom_matches where id = $1", match_id
    ))[0]
    times = [json.loads(linha["team1_players_json"]), json.loads(linha["team2_players_json"])]
    todos = [(nome, lado) for lado, time_ in zip((100, 200), times, strict=True) for nome in time_]
    jogo = {
        "gameId": 2583404284, "gameCreation": int(time.time() * 1000) + 60_000,
        "gameDuration": 1800, "gameType": "CUSTOM_GAME",
        "teams": [{"teamId": 100, "win": "Win"}, {"teamId": 200, "win": "Fail"}],
        "participants": [
            {"participantId": i, "teamId": lado, "championId": i,
             "stats": {"kills": 3, "deaths": 1, "assists": 2}}
            for i, (_, lado) in enumerate(todos, 1)
        ],
        "participantIdentities": [
            {"participantId": i,
             "player": {"gameName": nome.split("#")[0], "tagLine": nome.split("#")[1]}}
            for i, (nome, _) in enumerate(todos, 1)
        ],
    }
    lido = app_antigo("historico", {"jogo": jogo["gameId"], "lol": {
        "/lol-summoner/v1/current-summoner": {"summonerId": 1},
        "/lol-match-history/v1/products/lol/current-summoner/matches": {"games": {"games": [jogo]}},
        f"/lol-match-history/v1/games/{jogo['gameId']}": jogo,
    }}, tmp_path)
    assert lido["jogo"] == jogo and lido["historico"]["games"]["games"] == [jogo]

    for c in clientes[:6]:
        resposta = await c.post(f"match/{match_id}/vote", {
            "summonerName": c.nome, "lcuGameId": jogo["gameId"],
            "result": lido["jogo"], "automatic": True,
        })
        assert resposta.status_code == 200, f"{c.nome}: {resposta.text[:200]}"
    assert (await partida_no_banco(match_id))[0] == "completed"

    # e uma partida cancelada: alguém recusa a seguinte
    await asyncio.sleep(1)
    await entrar_na_fila(clientes)
    outra = await partida_encontrada(clientes, anterior=match_id)
    assert (await jogador.recusar(outra)).status_code == 200
    assert await esperar(lambda: bool(jogador.recebidos("match_cancelled", outra)), 8)

    saida = app_antigo("eventos", {"nome": jogador.nome, "eventos": jogador.crus}, tmp_path)

    assert not saida["falhas"], saida["falhas"][:5]
    canais: dict[str, set[str]] = {}
    for entregue in saida["entregues"]:
        canais.setdefault(entregue["tipo"], set()).update(entregue["canais"])
    for evento, canal in CAMINHO_DO_JOGO.items():
        assert canal in canais.get(evento, set()), (evento, canais.get(evento), sorted(canais))
    ouvidos = set(saida["ouvidos"].values())
    assert set(CAMINHO_DO_JOGO.values()) <= ouvidos, set(CAMINHO_DO_JOGO.values()) - ouvidos
    fora = {tipo: c for tipo, c in canais.items() if not c - {"gateway:event"}}
    print("eventos que o app antigo não leva à tela:", sorted(fora))


# --- P24h: os 10 decidem por voto (matriz V1, V6, V7, V11, V14 e V15) -----------------


async def ate_o_jogo(clientes: list[Cliente]) -> int:
    match_id = await ate_o_draft(clientes)
    await jogar(clientes, match_id)
    respostas = await asyncio.gather(*[c.confirmar(match_id) for c in clientes])
    assert [r.status_code for r in respostas] == [200] * 10
    assert await esperar(lambda: all(c.recebidos("game_started", match_id) for c in clientes), 15)
    assert (await partida_no_banco(match_id))[0] == "in_progress"
    return match_id


async def votar(clientes: list[Cliente], match_id: int, escolha: str | None) -> dict[str, Any]:
    """Um depois do outro, como gente; devolve o último placar."""
    for c in clientes:
        resposta = await c.escolher(match_id, escolha)
        assert resposta.status_code == 200, f"{c.nome}: {resposta.text[:200]}"
    return resposta.json()["decisionVotes"]


async def mesmo_placar_nos_10(clientes: list[Cliente], match_id: int, revisao: int) -> dict[str, Any]:
    def ultimos() -> list[dict[str, Any]]:
        return [
            max((p["decisionVotes"] for p in c.recebidos("match_vote_progress", match_id)),
                key=lambda bloco: bloco["revision"], default={"revision": -1})
            for c in clientes
        ]

    assert await esperar(lambda: all(b["revision"] == revisao for b in ultimos()), 10), (
        [b["revision"] for b in ultimos()]
    )
    blocos = ultimos()
    assert all(bloco == blocos[0] for bloco in blocos), blocos
    return blocos[0]


def quantos(bloco: dict[str, Any]) -> dict[str, int]:
    return {escolha: bloco[escolha]["votes"] for escolha in ("blue", "red", "cancel")}


async def saida_unica(clientes: list[Cliente], match_id: int, aviso: str) -> None:
    """Cada um dos 10 sai da partida por um aviso só."""
    fins = ("match_cancelled", "game_cancelled", "game_ended")

    def recebidos() -> list[dict[str, int]]:
        return [{t: len(c.recebidos(t, match_id)) for t in fins if c.recebidos(t, match_id)}
                for c in clientes]

    assert await esperar(lambda: all(r.get(aviso) for r in recebidos()), 10), recebidos()
    await asyncio.sleep(2)  # um aviso repetido teria chegado
    assert recebidos() == [{aviso: 1}] * 10


async def placar_dos_jogadores(clientes: list[Cliente]) -> tuple[int, int, int]:
    linha = (await consultar(
        "select sum(custom_wins) v, sum(custom_losses) d, count(*) filter (where custom_lp <> 0) lp "
        "from players where summoner_name = any($1::text[])", [c.nome for c in clientes]
    ))[0]
    return linha["v"], linha["d"], linha["lp"]


async def test_p24h_v1_cinco_nao_cancelam_e_o_sexto_cancela_uma_vez(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_jogo(clientes)

    quinto = await votar(clientes[:5], match_id, "cancel")
    visto = await mesmo_placar_nos_10(clientes, match_id, quinto["revision"])
    assert (visto["required"], quantos(visto)["cancel"]) == (6, 5)
    assert (await partida_no_banco(match_id))[0] == "in_progress"

    sexto = await clientes[5].escolher(match_id, "cancel")

    assert sexto.json()["closed"] is True, sexto.text
    await saida_unica(clientes, match_id, "game_cancelled")
    assert (await partida_no_banco(match_id))[0] == "cancelled"
    assert await placar_dos_jogadores(clientes) == (0, 0, 0)


async def test_p24h_v6_cinco_a_cinco_fica_aberta_e_os_10_veem(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_jogo(clientes)

    await votar(clientes[:5], match_id, "blue")
    ultimo = await votar(clientes[5:], match_id, "red")

    visto = await mesmo_placar_nos_10(clientes, match_id, ultimo["revision"])
    assert quantos(visto) == {"blue": 5, "red": 5, "cancel": 0}
    assert (await partida_no_banco(match_id))[0] == "in_progress"


@pytest.mark.parametrize("rodada", [1, 2])
async def test_p24h_v7_sexto_de_cancelar_junto_com_sexto_de_vencedor(novos, rodada: int) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_jogo(clientes)
    await votar(clientes[:5], match_id, "blue")
    await votar(clientes[5:], match_id, "cancel")

    pedidos = [clientes[5].escolher(match_id, "blue"), clientes[0].escolher(match_id, "cancel")]
    respostas = await asyncio.gather(*(pedidos if rodada == 1 else pedidos[::-1]))

    assert sorted(r.status_code for r in respostas) == [200, 409], [r.text for r in respostas]
    situacao_final = (await partida_no_banco(match_id))[0]
    assert situacao_final in ("completed", "cancelled")
    venceu = situacao_final == "completed"
    await saida_unica(clientes, match_id, "game_ended" if venceu else "game_cancelled")
    assert (await placar_dos_jogadores(clientes))[:2] == ((5, 5) if venceu else (0, 0))


async def test_p24h_v11_quem_reabre_o_app_ve_o_placar_e_o_proprio_voto(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_jogo(clientes)
    antes = await votar(clientes[:3], match_id, "cancel")

    await clientes[0].reabrir()
    retrato = await clientes[0].partida_ativa()

    assert retrato["decisionVotes"] == antes
    assert clientes[0].nome in retrato["decisionVotes"]["cancel"]["voters"]
    retirado = await votar(clientes[:1], match_id, None)
    assert quantos(retirado)["cancel"] == 2 and retirado["revision"] > antes["revision"]
    visto = await mesmo_placar_nos_10(clientes, match_id, retirado["revision"])
    assert clientes[0].nome not in visto["cancel"]["voters"]


async def test_p24h_v14_cancelar_direto_em_andamento_vira_um_voto(novos) -> None:
    clientes = await novos(*_nomes())
    match_id = await ate_o_jogo(clientes)
    antigo, clique_atrasado = clientes[0], clientes[1]

    deu_certo, texto = await antigo.cancelar_como_app_antigo(match_id)
    assert (deu_certo, texto) == (False, "Seu voto para cancelar foi registrado: 1 de 6.")
    repetido = await antigo.cancelar_como_app_antigo(match_id)
    assert repetido == (False, texto), "clique repetido não soma"
    atrasado = await clique_atrasado.post(f"match/{match_id}/cancel", {})
    assert atrasado.status_code == 409 and "2 de 6" in atrasado.text, atrasado.text

    assert (await partida_no_banco(match_id))[0] == "in_progress"
    bloco = (await antigo.partida_ativa())["decisionVotes"]
    assert quantos(bloco)["cancel"] == 2
    await mesmo_placar_nos_10(clientes, match_id, bloco["revision"])


@pytest.mark.skipif(shutil.which("node") is None, reason="sem node nesta máquina")
async def test_p24h_v15_sala_mista_com_o_app_antigo(novos, tmp_path: Path) -> None:
    clientes = await novos(*_nomes())
    antigos, novas = clientes[:5], clientes[5:]
    match_id = await ate_o_jogo(clientes)

    for c in antigos[:2]:
        assert (await c.cancelar_como_app_antigo(match_id))[0] is False
    quinto = await votar(novas[:3], match_id, "cancel")
    visto = await mesmo_placar_nos_10(clientes, match_id, quinto["revision"])
    assert quantos(visto) == {"blue": 0, "red": 0, "cancel": 5}

    deu_certo, texto = await antigos[2].cancelar_como_app_antigo(match_id)  # o 6º voto

    assert deu_certo, texto
    await saida_unica(clientes, match_id, "game_cancelled")
    assert (await partida_no_banco(match_id))[0] == "cancelled"
    assert await placar_dos_jogadores(clientes) == (0, 0, 0)
    # o que a tela do app antigo recebeu de fato, pelo main.js de d4603a0
    for c in antigos:
        saida = app_antigo("eventos", {"nome": c.nome, "eventos": c.crus}, tmp_path)
        assert not saida["falhas"], saida["falhas"][:5]
        na_tela = [e["dados"]["decisionVotes"] for e in saida["entregues"] if e.get("dados")]
        assert max(na_tela, key=lambda bloco: bloco["revision"]) == visto
        assert sum("game-cancelled" in e["canais"] for e in saida["entregues"]) == 1
