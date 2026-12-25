"""
E283: o LoL pode devolver o nome com o acento separado da letra (NFD); é a mesma pessoa.

A tela pergunta `sync/check` com o nome assim: a resposta "nenhuma fila" trazia o botão de entrar
de volta para quem estava dentro.
"""

import unicodedata
from urllib.parse import quote

from conftest import Api, sessao_de

COMPOSTO = "João#BR1"
DECOMPOSTO = unicodedata.normalize("NFD", COMPOSTO)


async def test_e283_nome_decomposto_segue_na_fila_para_a_conferencia(api: Api) -> None:
    assert COMPOSTO != DECOMPOSTO
    assert (await api.entrar(DECOMPOSTO)).status_code == 201

    for nome in (COMPOSTO, DECOMPOSTO):
        resposta = await api.pedir(
            f"/sync/check?identifier={quote(nome)}",
            nome=nome, metodo="GET", sessao=sessao_de(DECOMPOSTO),
        )
        assert resposta.json() == {"status": "in_queue"}, f"{ascii(nome)}: {resposta.text}"


async def test_e283_os_cadastros_acham_o_nome_decomposto(api: Api) -> None:
    from app.infrastructure.database.session import AsyncSessionLocal
    from app.infrastructure.repositories import (
        SQLAlchemyPlayerRepository,
        SQLAlchemyQueuePlayerRepository,
    )

    assert (await api.entrar(COMPOSTO)).status_code == 201

    async with AsyncSessionLocal() as session:
        fila = SQLAlchemyQueuePlayerRepository(session)
        assert await fila.is_in_queue(DECOMPOSTO)
        assert await fila.get_by_summoner_name(DECOMPOSTO)
        assert await SQLAlchemyPlayerRepository(session).get_by_summoner_name(DECOMPOSTO)
