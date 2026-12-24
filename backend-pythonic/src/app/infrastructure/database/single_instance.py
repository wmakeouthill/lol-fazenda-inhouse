"""Um processo do servidor por banco (RF1), garantido por trava consultiva do Postgres."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.infrastructure.database.session import engine

_CHAVE = 7_710_001  # inteiro fixo que identifica o servidor do inhouse


async def acquire_single_instance_lock() -> AsyncConnection:
    """
    A conexão devolvida segura a trava enquanto o processo viver.

    shortcut: se o Postgres reiniciar, a trava cai e não é retomada; rever se
    um dia houver mais de uma cópia do servidor no ar de propósito.
    """
    connection = await engine.connect()
    await connection.execution_options(isolation_level="AUTOCOMMIT")
    if not await connection.scalar(text("select pg_try_advisory_lock(:key)"), {"key": _CHAVE}):
        await connection.close()
        raise RuntimeError(
            "Já existe outro processo do servidor usando este banco. "
            "A fila e o draft só funcionam com um processo (uvicorn --workers 1)."
        )
    return connection
