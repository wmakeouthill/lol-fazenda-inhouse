"""E369: sem a trava de servidor único, o servidor não mexe no banco."""

from __future__ import annotations

import asyncio

import asyncpg
import pytest
import sqlalchemy as sa

from app.infrastructure.database import single_instance
from app.infrastructure.database.session import AsyncSessionLocal
from tests.integration.conftest import BANCO, PG, Api, ate, consultar

DONO = (
    "select pid from pg_locks where locktype = 'advisory' and objid = 7710001 and granted "
    "and database = (select oid from pg_database where datname = current_database())"
)


class _Saiu(Exception):
    pass


@pytest.fixture
async def trava(api: Api, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(single_instance, "engine", AsyncSessionLocal.kw["bind"])
    monkeypatch.setattr(single_instance, "VIGIA", 3600, raising=False)
    segurando = await single_instance.acquire_single_instance_lock()
    yield segurando
    await segurando.close()


async def derrubar() -> None:
    """Só a conexão da trava, no banco deste teste."""
    (linha,) = await consultar(DONO)
    await consultar("select pg_terminate_backend($1, 5000)", linha["pid"])


async def tentar_entrar(api: Api, nome: str) -> str:
    try:
        return str((await api.entrar(nome)).status_code)
    except Exception as erro:
        return repr(erro)


async def na_fila() -> list[str]:
    return [linha["summoner_name"] for linha in await consultar("select * from queue_players")]


async def test_e369_a_trava_volta_antes_de_a_fila_ser_mexida(api: Api, trava) -> None:
    await derrubar()

    resposta = await api.entrar("Ana#BR1")

    assert resposta.status_code == 201, resposta.text
    assert len(await consultar(DONO)) == 1, "entrou na fila sem a trava"


async def test_e369_a_trava_volta_sozinha_com_o_servidor_parado(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(single_instance, "engine", AsyncSessionLocal.kw["bind"])
    monkeypatch.setattr(single_instance, "VIGIA", 0.05, raising=False)
    segurando = await single_instance.acquire_single_instance_lock()
    try:
        await derrubar()

        async def voltou() -> bool:
            return len(await consultar(DONO)) == 1

        assert await ate(voltou, 10), "outro processo poderia entrar enquanto ninguém pede nada"
    finally:
        await segurando.close()


async def test_e369_sem_conseguir_retomar_nada_e_gravado(
    api: Api, trava, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def banco_fora(*_):
        raise OSError("banco fora (simulado)")

    with monkeypatch.context() as fora:
        fora.setattr(trava, "_try_take", banco_fora, raising=False)
        await derrubar()
        resultado = await tentar_entrar(api, "Ana#BR1")
        assert await na_fila() == [], resultado

    assert (await api.entrar("Ana#BR1")).status_code == 201


async def test_e369_outro_processo_pegou_a_trava_este_encerra_sem_gravar(
    api: Api, trava, monkeypatch: pytest.MonkeyPatch
) -> None:
    saidas: list[str] = []

    def sair() -> None:
        saidas.append("encerrou")
        raise _Saiu

    monkeypatch.setattr(single_instance, "_exit", sair, raising=False)
    outro = await asyncpg.connect(database=BANCO, **PG)
    try:
        # já na fila da trava: ganha no instante em que a conexão do servidor cai
        pegando = asyncio.create_task(outro.execute("select pg_advisory_lock(7710001)"))

        async def esperando() -> bool:
            return bool(await consultar("select 1 from pg_locks where not granted"))

        assert await ate(esperando, 10)
        await derrubar()
        await pegando

        resultado = await tentar_entrar(api, "Ana#BR1")

        assert await na_fila() == [], resultado
        assert saidas, f"o servidor seguiu no ar: {resultado}"
    finally:
        await outro.close()


# a conferência com um portão dentro do próprio comando: só termina quando o teste soltar 4242
COM_PORTAO = sa.text(
    "select 1 from (select pg_advisory_xact_lock(4242)) portao, pg_locks "
    "where locktype = 'advisory' and granted and pid = pg_backend_pid() "
    "and classid = 0 and objid = :key"
)


@pytest.fixture
async def portao(api: Api, monkeypatch: pytest.MonkeyPatch):
    """Fechado até `soltar()`; `dentro()` espera a conferência estar no banco."""
    segura = await asyncpg.connect(database=BANCO, **PG)
    await segura.execute("select pg_advisory_lock(4242)")
    monkeypatch.setattr(single_instance, "_AINDA_MINHA", COM_PORTAO)

    class Portao:
        async def dentro(self) -> None:
            async def parada() -> bool:
                return bool(await consultar("select 1 from pg_locks where not granted"))

            assert await ate(parada, 10)

        async def soltar(self) -> None:
            await segura.execute("select pg_advisory_unlock(4242)")

    yield Portao()
    await segura.close()


async def uma_transacao() -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(sa.text("select 1"))


async def test_e423_pedido_cancelado_na_conferencia_nao_derruba_a_trava(
    trava, portao, monkeypatch: pytest.MonkeyPatch
) -> None:
    retomadas: list[str] = []
    pegar = trava._try_take

    async def contando():
        retomadas.append("retomou")
        return await pegar()

    monkeypatch.setattr(trava, "_try_take", contando)
    (antes,) = await consultar(DONO)
    pedido = asyncio.create_task(uma_transacao())
    await portao.dentro()

    pedido.cancel()
    await asyncio.gather(pedido, return_exceptions=True)
    await portao.soltar()
    await uma_transacao()

    assert retomadas == []
    assert [linha["pid"] for linha in await consultar(DONO)] == [antes["pid"]]


async def test_e423_fechar_no_meio_da_conferencia_nao_retoma_a_trava(trava, portao) -> None:
    primeiro = asyncio.create_task(trava.ensure())
    await portao.dentro()
    fechando = asyncio.create_task(trava.close())
    await asyncio.sleep(0)  # `close` entra na fila da vez antes do segundo
    atrasado = asyncio.create_task(trava.ensure())
    await asyncio.sleep(0)

    await portao.soltar()
    await asyncio.gather(primeiro, fechando, atrasado, return_exceptions=True)

    async def solta() -> bool:
        return not await consultar(DONO)

    assert await ate(solta, 5), "a trava voltou depois de o servidor desligar"


class _SemContato:
    """A conexão que caiu só do nosso lado: aqui dá erro, no banco ela continua."""

    async def scalar(self, *_):
        raise OSError("conexão caída (simulada)")

    async def invalidate(self) -> None: ...

    async def close(self) -> None: ...


async def test_e423_a_nossa_conexao_velha_segurando_a_trava_nao_encerra_o_servidor(
    trava, monkeypatch: pytest.MonkeyPatch
) -> None:
    saidas: list[str] = []
    monkeypatch.setattr(single_instance, "_exit", lambda: saidas.append("encerrou"))
    (antes,) = await consultar(DONO)
    velha, trava._connection = trava._connection, _SemContato()
    try:
        await trava.ensure()

        (depois,) = await consultar(DONO)
        assert saidas == []
        assert depois["pid"] != antes["pid"]
    finally:
        await velha.invalidate()
        await velha.close()
