"""E355: o banco sai só das migrações, igual ao modelo, com ou sem o que já foi feito à mão."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import asyncpg
import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.infrastructure.database.base import Base
from tests.integration.conftest import BANCO, PG, Api, _preparar_banco, consultar

BACKEND = Path(__file__).resolve().parents[2]


def migrar(alvo: str = "head") -> None:
    """O mesmo comando da implantação, em outro processo."""
    url = "postgresql+asyncpg://{user}:{password}@{host}:{port}/".format(**PG) + BANCO
    feito = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", alvo],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": url, "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert feito.returncode == 0, feito.stdout[-2000:] + feito.stderr[-4000:]


async def executar(*comandos: str) -> None:
    conexao = await asyncpg.connect(database=BANCO, **PG)
    try:
        for comando in comandos:
            await conexao.execute(comando)
    finally:
        await conexao.close()


@pytest.fixture
async def banco_vazio() -> None:
    await _preparar_banco()
    await executar("drop schema public cascade", "create schema public")


def _tipo(tipo: sa.types.TypeEngine) -> str:
    nome = tipo.compile(dialect=postgresql.dialect())
    return "DOUBLE PRECISION" if nome == "FLOAT" else nome  # no Postgres é o mesmo tipo


async def test_e355_so_as_migracoes_dao_tudo_o_que_o_modelo_usa(banco_vazio: None) -> None:
    migrar()

    motor = sa.ext.asyncio.create_async_engine(
        "postgresql+asyncpg://{user}:{password}@{host}:{port}/".format(**PG) + BANCO
    )

    def comparar(conexao: sa.Connection) -> list[str]:
        banco = sa.inspect(conexao)
        difere: list[str] = []
        for tabela in Base.metadata.sorted_tables:
            colunas = {c["name"]: c for c in banco.get_columns(tabela.name)}
            for coluna in tabela.columns:
                no_banco = colunas.get(coluna.name)
                if no_banco is None:
                    difere.append(f"falta {tabela.name}.{coluna.name}")
                    continue
                if _tipo(coluna.type) != _tipo(no_banco["type"]):
                    difere.append(
                        f"{tabela.name}.{coluna.name}: {_tipo(coluna.type)} "
                        f"x {_tipo(no_banco['type'])}"
                    )
                # o contrário (banco aceita vazio onde o modelo não) fica: apertar
                # exigiria reescrever linha antiga em produção
                if coluna.nullable and not no_banco["nullable"]:
                    difere.append(f"{tabela.name}.{coluna.name}: o banco exige valor")
            indices = {i["name"] for i in banco.get_indexes(tabela.name)}
            difere += [
                f"falta o índice {i.name}" for i in tabela.indexes if i.name not in indices
            ]
        return difere

    async with motor.connect() as conexao:
        difere = await conexao.run_sync(comparar)
    await motor.dispose()

    assert difere == []


async def test_e355_banco_que_ja_tem_a_coluna_sobe_sem_perder_nada(banco_vazio: None) -> None:
    migrar("010_queue_players_session_id")
    await executar(
        "alter table players add column custom_loss_streak integer",
        "alter table match_votes add column winner_team integer",
        "insert into players (summoner_name, region, custom_loss_streak) "
        "values ('Ana#BR1', 'br1', 3)",
        "insert into match_votes (match_id, player_id, lcu_game_id, winner_team) "
        "values (1, 1, 42, 2)",
    )

    migrar()

    assert [tuple(x) for x in await consultar("select custom_loss_streak from players")] == [(3,)]
    await executar(
        "insert into match_votes (match_id, player_id, lcu_game_id, winner_team) "
        "values (1, 2, 2583404284, 1)"
    )
    votos = await consultar("select lcu_game_id, winner_team, weight from match_votes order by 1")
    assert [tuple(v) for v in votos] == [(42, 2, 1), (2583404284, 1, 1)]


async def test_e355_partida_inteira_num_banco_feito_so_pelas_migracoes(api: Api) -> None:
    from app.infrastructure.database.session import AsyncSessionLocal

    await executar("drop schema public cascade", "create schema public")
    migrar()
    await AsyncSessionLocal.kw["bind"].dispose()  # planos guardados do esquema anterior
    dez = [f"Mig{i}#BR1" for i in range(10)]

    partida = await api.ate_o_draft(dez)
    await api.jogar(partida)
    for nome in dez:
        resposta = await api.confirmar(partida, nome)
        assert resposta.status_code == 200, resposta.text

    linha = (await consultar("select status from custom_matches where id = $1", partida))[0]
    assert linha["status"] == "in_progress"
