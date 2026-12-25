"""
Linhas da matriz do Discord e da presença (specs/matchmaking-draft-matriz.md) que ainda não tinham
teste próprio (P22). O servidor do Discord é de mentira; fila, ponte, serviço e banco são os de verdade.
"""

# ruff: noqa: F811 - as fixtures importadas voltam como parâmetro

from unittest.mock import AsyncMock

import pytest

from conftest import Api, ate, consultar, nomes
from test_r2_canais import _em_dia, _id, _partida, discord_de_mentira  # noqa: F401
from test_r2_estatisticas import _estatisticas
from test_r2_presenca import _na_fila, _presentes, _saidas, _saiu, _varrer, cena  # noqa: F401

from app.application.services.draft_service import get_draft_service
from app.domain.exceptions import DiscordVoiceRequiredError


async def test_pelo_websocket_tambem_e_preciso_estar_no_canal(cena, api: Api) -> None:
    from app.interfaces.websocket.handlers.base import IncomingMessage
    from app.interfaces.websocket.handlers.queue_handler import QueueHandler
    from test_r2_presenca import _vincular

    await _vincular(cena, "Ana#BR1")
    pedido = IncomingMessage("c1", "Ana#BR1", "queue.join", {})

    with pytest.raises(DiscordVoiceRequiredError):
        await QueueHandler(AsyncMock()).handle(pedido)

    assert await _na_fila() == []


async def test_sair_do_canal_no_aceite_e_no_draft_nao_tira_ninguem(cena, api: Api) -> None:
    jogadores = nomes()
    await _presentes(cena, api, jogadores)
    partida = await api.formar()
    estado = "select status from custom_matches where id = $1"
    no_aceite = await consultar(estado, partida)
    for nome in jogadores:
        _saiu(cena, nome)

    await _varrer(cena, 1)
    await _varrer(cena, 120)

    assert await consultar(estado, partida) == no_aceite
    for nome in jogadores:
        aceite = await api.aceitar(partida, nome)
        assert aceite.status_code == 200, aceite.text

    async def comecou() -> bool:
        return partida in get_draft_service()._active_timers

    assert await ate(comecou), "o draft não começou"
    no_draft = await consultar(estado, partida)
    assert no_draft != no_aceite

    await _varrer(cena, 130)
    await _varrer(cena, 260)

    assert await consultar(estado, partida) == no_draft
    assert _saidas(api) == []


async def test_quem_saiu_da_voz_nao_para_os_outros_nos_canais(api: Api, discord_de_mentira) -> None:
    guilda, servico = discord_de_mentira.guilda, discord_de_mentira.servico
    saiu, ficou = guilda.entrar(_id(1)), guilda.entrar(_id(2))
    await servico.create_match_channels("1", 7)
    guilda.lobby.members.remove(saiu)
    saiu.voice = None

    resultado = await servico.move_match_players_to_channels("1", 7, [_id(1), _id(2)], [])

    assert resultado == {_id(1): False, _id(2): True}
    assert ficou.voice.channel.name == "🔵 Time Azul #7"


async def test_fim_repetido_da_partida_nao_muda_nada(api: Api, discord_de_mentira) -> None:
    from app.interfaces.discord import event_bridge as ponte

    cena_ = discord_de_mentira
    partida, ids = await _partida(api, cena_, nomes())
    await _em_dia()
    await consultar("update custom_matches set status = 'cancelled' where id = $1", partida)

    ponte._close(partida)
    await _em_dia()
    pedidos = list(cena_.guilda.pedidos)
    ponte._close(partida)
    await _em_dia()

    assert cena_.guilda.da_partida(partida) == []
    assert cena_.guilda.pedidos == pedidos
    assert {cena_.guilda.onde(i) for i in ids} == {"Lobby"}


async def test_bot_sem_cadastro_diz_que_nao_ha_dados(api: Api) -> None:
    await api.enfileirar(["Jogador10#BR1"])

    corpo = await _estatisticas(api, "Bot1")

    assert corpo == {"success": False, "error": "Sem dados para o jogador 'Bot1'"}
