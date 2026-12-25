"""Quem é o jogador: troca de conta no mesmo PC (E138) e o LoL do servidor (E139)."""

from __future__ import annotations

from types import SimpleNamespace

from tests.integration.conftest import Api, consultar


def _sessao(nome: str, pc: str) -> str:
    return f"player_{nome.split('#')[0].lower()}__install_{pc}__session_1"


async def _na_fila() -> list[str]:
    linhas = await consultar("select summoner_name from queue_players order by summoner_name")
    return [r["summoner_name"] for r in linhas]


async def test_e138_conta_trocada_no_mesmo_pc_tira_a_antiga_da_fila(api: Api) -> None:
    from app.application.services.session_takeover_service import take_over_session

    await api.entrar("Antiga#BR1", sessao=_sessao("Antiga#BR1", "a"))
    await api.entrar("Vizinha#BR1", sessao=_sessao("Vizinha#BR1", "b"))

    assert await take_over_session("Nova#BR1", _sessao("Nova#BR1", "a"))

    assert await _na_fila() == ["Vizinha#BR1"]
    estado = await consultar("select state from players where summoner_name = 'Antiga#BR1'")
    assert estado[0]["state"] == "idle"
    aviso = [d for e, d in api.eventos if e == "queue.queue_update"][-1]
    assert [p["summonerName"] for p in aviso["data"]] == ["Vizinha#BR1"]
    assert "Antiga#BR1" in aviso["recipients"]


async def test_e138_a_antiga_sai_mesmo_quando_a_nova_e_recusada(api: Api) -> None:
    from app.application.services.session_takeover_service import take_over_session

    await api.entrar("Antiga#BR1", sessao=_sessao("Antiga#BR1", "a"))
    await api.entrar("Ocupada#BR1", sessao=_sessao("Ocupada#BR1", "b"))

    assert not await take_over_session("Ocupada#BR1", _sessao("Ocupada#BR1", "a"))

    assert await _na_fila() == ["Ocupada#BR1"]


async def test_e138_reabrir_com_a_mesma_conta_mantem_a_vaga(api: Api) -> None:
    from app.application.services.session_takeover_service import take_over_session

    await api.entrar("Antiga#BR1", sessao=_sessao("Antiga#BR1", "a"))

    assert await take_over_session("antiga#br1", "player_antiga__install_a__session_2")

    assert await _na_fila() == ["Antiga#BR1"]


class _LolDoServidor:
    """O servidor roda no PC de um jogador: o LoL dele está aberto ali."""

    async def get_current_summoner(self):
        return SimpleNamespace(
            display_name="Dono#BR1", puuid="p" * 78, summoner_id=7, profile_icon_id=99
        )

    async def get_ranked_stats(self):
        return {"queues": [{"queueType": "RANKED_SOLO_5x5", "tier": "CHALLENGER",
                            "division": "I", "leaguePoints": 900}]}


async def test_e139_quem_pede_vale_mais_que_o_lol_do_servidor(api: Api) -> None:
    from app.infrastructure.external.lcu_service import get_lcu_service
    from app.main import app as aplicacao

    await api.entrar("Outro#BR1")
    await consultar("update players set current_mmr = 2000, custom_mmr = 2000"
                    " where summoner_name = 'Outro#BR1'")
    aplicacao.dependency_overrides[get_lcu_service] = _LolDoServidor
    try:
        resposta = await api.pedir("/player/current-details", nome="Outro#BR1", metodo="GET")
        sem_nome = await api.pedir("/player/current-details", metodo="GET")
    finally:
        aplicacao.dependency_overrides.pop(get_lcu_service)

    jogador = resposta.json()["player"]
    assert (jogador["summonerName"], jogador["puuid"]) == ("Outro#BR1", "")
    salvo = await consultar(
        "select current_mmr, puuid from players where summoner_name = 'Outro#BR1'"
    )
    # sem o LoL de quem pediu não há elo: o que estava salvo continua
    assert (salvo[0]["current_mmr"], salvo[0]["puuid"]) == (2000, None)
    # sem nome no pedido continua como era
    assert sem_nome.json()["player"]["summonerName"] == "Dono#BR1"
