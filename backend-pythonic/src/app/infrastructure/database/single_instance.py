"""Um processo do servidor por banco (RF1), garantido por trava consultiva do Postgres."""

import asyncio
import logging
import os
import sys

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.orm import Session
from sqlalchemy.util import await_only

from app.infrastructure.database.session import engine

logger = logging.getLogger(__name__)

_CHAVE = 7_710_001  # inteiro fixo que identifica o servidor do inhouse
VIGIA = 1.0  # segundos entre as conferências sem ninguém pedindo nada
_OCUPADO = (
    "Já existe outro processo do servidor usando este banco. "
    "A fila e o draft só funcionam com um processo (uvicorn --workers 1)."
)
# pergunta pela trava desta sessão: a conexão reaberta sozinha responde, mas sem a trava
_AINDA_MINHA = text(
    "select 1 from pg_locks where locktype = 'advisory' and granted "
    "and pid = pg_backend_pid() and classid = 0 and objid = :key"
)
_QUEM_SOU = text(
    "select pid, backend_start from pg_stat_activity where pid = pg_backend_pid()"
)
# derruba quem segura a trava só se for a nossa conexão antiga; o início do processo no banco
# impede confundir com outro que herdou o mesmo número depois de um reinício
_DERRUBAR_A_VELHA = text(
    "select pg_terminate_backend(a.pid, 5000) from pg_locks l "
    "join pg_stat_activity a on a.pid = l.pid "
    "where l.locktype = 'advisory' and l.granted and l.classid = 0 and l.objid = :key "
    "and a.datname = current_database() and a.pid = :pid and a.backend_start = :inicio"
)

_atual: "SingleInstanceLock | None" = None


def _exit() -> None:
    """Sem desligamento gentil: nada mais pode mexer na fila enquanto o outro serve."""
    logging.shutdown()
    os._exit(1)


Segurando = tuple[AsyncConnection, dict]  # a conexão da trava e quem ela é no banco


async def _pegar() -> Segurando | None:
    """Conexão nova segurando a trava; `None` se outro processo está com ela."""
    connection = await engine.connect()
    try:
        await connection.execution_options(isolation_level="AUTOCOMMIT")
        if await connection.scalar(text("select pg_try_advisory_lock(:key)"), {"key": _CHAVE}):
            pid, inicio = (await connection.execute(_QUEM_SOU)).one()
            return connection, {"pid": pid, "inicio": inicio}
    except BaseException:
        await connection.close()
        raise
    await connection.close()
    return None


async def _derrubar(velha: dict) -> bool:
    """Encerra no banco a nossa conexão antiga, se é ela que segura a trava."""
    async with engine.connect() as connection:
        await connection.execution_options(isolation_level="AUTOCOMMIT")
        return bool(await connection.scalar(_DERRUBAR_A_VELHA, {"key": _CHAVE, **velha}))


class SingleInstanceLock:
    """
    Segura a trava enquanto o processo viver. Se a conexão cair (Postgres reiniciado),
    retoma antes da próxima transação; se outro processo a pegou, encerra este (E369).
    """

    _try_take = staticmethod(_pegar)

    def __init__(self, connection: AsyncConnection, quem: dict) -> None:
        self._connection = connection
        self._quem = quem
        self._vez = asyncio.Lock()
        self._fechada = False
        self._em_curso: set[asyncio.Task] = set()
        self._vigia = asyncio.create_task(self._vigiar())

    async def ensure(self) -> None:
        # em tarefa própria: quem pediu pode desistir, a conferência não (E423)
        conferencia = asyncio.create_task(self._conferir())
        self._em_curso.add(conferencia)
        conferencia.add_done_callback(self._em_curso.discard)
        await asyncio.shield(conferencia)

    async def _conferir(self) -> None:
        async with self._vez:
            if self._fechada:
                return
            try:
                if await self._connection.scalar(_AINDA_MINHA, {"key": _CHAVE}):
                    return
            except Exception:
                logger.warning("[Trava] A conexão da trava caiu", exc_info=True)
            try:
                nova = await self._try_take()
                # a anterior pode ter caído só do nosso lado e ainda segurar a trava no banco
                if nova is None and await _derrubar(self._quem):
                    nova = await self._try_take()
            except Exception as erro:
                raise RuntimeError("Sem a trava de servidor único: o banco não responde") from erro
            if nova is None:
                print(f"{_OCUPADO} Encerrando.", file=sys.stderr, flush=True)
                logger.critical("[Trava] %s Encerrando.", _OCUPADO)
                _exit()
                return
            velha, (self._connection, self._quem) = self._connection, nova
            logger.warning("[Trava] Trava de servidor único retomada")
            await velha.invalidate()
            await velha.close()

    async def _vigiar(self) -> None:
        while True:
            await asyncio.sleep(VIGIA)
            try:
                await self.ensure()
            except Exception:
                logger.warning("[Trava] Ainda sem a trava", exc_info=True)

    async def close(self) -> None:
        global _atual
        _atual = None
        self._vigia.cancel()
        async with self._vez:  # depois da conferência em curso; as que vierem não retomam
            if self._fechada:
                return
            self._fechada = True
            await self._connection.invalidate()  # devolvida ao pool, seguiria com a trava
            await self._connection.close()


async def acquire_single_instance_lock() -> SingleInstanceLock:
    global _atual
    segurando = await _pegar()
    if segurando is None:
        raise RuntimeError(_OCUPADO)
    _atual = SingleInstanceLock(*segurando)
    return _atual


@event.listens_for(Session, "after_begin")
def _so_com_a_trava(*_: object) -> None:
    """Toda transação do servidor passa por aqui: sem a trava, o banco não é tocado."""
    if _atual is not None:
        await_only(_atual.ensure())
