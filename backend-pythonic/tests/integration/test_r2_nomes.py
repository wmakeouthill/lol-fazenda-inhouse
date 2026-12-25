"""Uma regra só para nomes no servidor (E87, E99, E104, E106, E107, E111, E123)."""

from __future__ import annotations

import asyncio
import unicodedata

import pytest

from tests.integration.conftest import Api, ate, consultar, nomes, sessao_de

ESTRANHOS = ["İlker#TR1", "ΑΡΗΣ#EUW", "Łukasz#BR1", "김#KR1", "Ana🔥#BR1", "Ana  Dois#BR1",
             "100%41#BR1", "João#BR1"]


async def _bots_sem_sessao() -> None:
    """Bot de verdade entra pela rota administrativa, sem sessão de app."""
    await consultar("update queue_players set custom_session_id = null"
                    " where summoner_name like 'Bot%'")


async def _na_fila() -> list[str]:
    return [r["summoner_name"] for r in await consultar("select summoner_name from queue_players")]


async def test_e87_nomes_que_o_python_e_o_banco_minusculam_diferente_formam_partida(
    api: Api,
) -> None:
    doze = ["İlker#TR1", "ΑΡΗΣ#EUW", *nomes(10)]
    await api.enfileirar(doze)

    await api.formar()

    assert sorted(await _na_fila()) == sorted(doze[10:])
    estados = await consultar(
        "select state from players where summoner_name = any($1::text[])", doze[:2]
    )
    assert [r["state"] for r in estados] == ["accepting_match", "accepting_match"]


async def test_e87_reabrir_na_fila_troca_a_sessao_desses_nomes(api: Api) -> None:
    from app.application.services.session_takeover_service import take_over_session

    dois = ["İlker#TR1", "ΑΡΗΣ#EUW"]
    await api.enfileirar(dois)

    for nome in dois:
        nova = sessao_de(nome)[:-4] + "__s2"
        assert await take_over_session(nome, nova)
        gravada = await consultar(
            "select custom_session_id from queue_players where summoner_name = $1", nome
        )
        assert gravada[0]["custom_session_id"] == nova


async def test_e106_a_mesma_pessoa_escrita_de_outro_jeito_nao_ocupa_duas_vagas(api: Api) -> None:
    juntas = await asyncio.gather(api.entrar("Caixa#BR1"), api.entrar("caixa#br1"))
    assert sorted(r.status_code for r in juntas) == [201, 409], [r.text for r in juntas]

    assert (await api.entrar(" Esp#BR1 ")).status_code == 201
    assert (await api.entrar("Esp#BR1")).status_code == 409

    composto = "Jose\u0301#BR1"
    assert (await api.entrar(unicodedata.normalize("NFC", composto))).status_code == 201
    assert (await api.entrar(composto)).status_code == 409

    assert len(await _na_fila()) == 3
    assert "Esp#BR1" in await _na_fila()


async def test_e123_nome_codificado_no_cabecalho_entra_e_sai_e_o_cru_segue_cru(api: Api) -> None:
    for nome in ESTRANHOS:
        entrada = await api.entrar(nome)
        assert entrada.status_code == 201, f"{nome}: {entrada.text}"
    assert sorted(await _na_fila()) == sorted(ESTRANHOS)

    for nome in ESTRANHOS:
        saida = await api.pedir("/queue/leave", {}, nome)
        assert saida.status_code == 200, f"{nome}: {saida.text}"
    assert await _na_fila() == []


async def test_e104_nomes_que_so_mudam_no_espaco_do_meio_sao_duas_pessoas(api: Api) -> None:
    dez = ["A B#BR1", "AB#BR1", *nomes(8)]
    partida = await api.ate_o_draft(dez)

    await api.jogar(partida)

    for nome in dez:
        resposta = await api.confirmar(partida, nome)
        assert resposta.status_code == 200, f"{nome}: {resposta.text}"
    assert resposta.json()["confirmedCount"] == 10


async def test_e99_a_mesma_pessoa_com_a_caixa_trocada_confirma_uma_vez_so(api: Api) -> None:
    dez = nomes()
    partida = await api.ate_o_draft(dez)
    await api.jogar(partida)

    await api.confirmar(partida, dez[0])
    repetida = await api.confirmar(partida, dez[0].lower(), sessao=sessao_de(dez[0]))

    assert repetida.status_code == 200, repetida.text
    assert repetida.json()["confirmedCount"] == 1


async def test_e107_caixa_trocada_vale_no_aceite_na_vez_e_na_edicao(api: Api) -> None:
    dez = nomes()
    await api.enfileirar(dez)
    partida = await api.formar()

    for nome in dez:
        aceite = await api.pedir(
            "/match/accept", {"matchId": partida, "summonerName": nome.upper()},
            nome.upper(), sessao=sessao_de(nome),
        )
        assert aceite.status_code == 200, f"{nome}: {aceite.text}"

    async def comecou() -> bool:
        from app.application.services.draft_service import get_draft_service

        return partida in get_draft_service()._active_timers

    assert await ate(comecou)
    await api.jogar(partida)

    primeiro = next(
        a["byPlayer"] for a in (await api.dados_do_draft(partida))["actions"] if a["type"] == "pick"
    )
    edicao = await api.pedir(
        f"/draft/{partida}/changePick", {"playerId": primeiro.upper(), "championId": 100},
        primeiro.upper(), sessao=sessao_de(primeiro),
    )
    assert edicao.status_code == 200, edicao.text


@pytest.mark.parametrize("acao", ["accept", "decline"])
async def test_e111_ninguem_de_fora_responde_pelo_bot(
    api: Api, acao: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.infrastructure.config.settings import settings

    monkeypatch.setattr(settings, "MATCH_ACCEPTANCE_BOT_DELAY_SECONDS", 30)
    await api.enfileirar(["Bot1", *nomes(9)])
    await _bots_sem_sessao()
    formando = asyncio.create_task(api.formar())

    async def aceite_aberto() -> bool:
        return any(e == "match.found" for e, _ in api.eventos)

    assert await ate(aceite_aberto)
    partida = (await consultar("select max(id) from custom_matches"))[0][0]

    sem_sessao = await api.pedir(f"/match/{acao}", {"matchId": partida, "summonerName": "Bot1"})

    assert sem_sessao.status_code == 403, sem_sessao.text
    estado = await consultar("select status from custom_matches where id = $1", partida)
    assert estado[0]["status"] == "accepting"
    formando.cancel()


async def test_e111_o_servidor_segue_jogando_e_confirmando_pelos_bots(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.draft_service import get_draft_service
    from app.infrastructure.config.settings import settings

    monkeypatch.setattr(settings, "MATCH_ACCEPTANCE_BOT_DELAY_SECONDS", 0)
    monkeypatch.setattr(settings, "DRAFT_BOT_ACTION_DELAY_SECONDS", 0, raising=False)
    humanos = nomes(1)
    bots = [f"Bot{i}" for i in range(1, 10)]
    await api.enfileirar([*humanos, *bots])
    await _bots_sem_sessao()
    partida = await api.formar()
    assert (await api.aceitar(partida, humanos[0])).status_code == 200

    async def comecou() -> bool:
        return partida in get_draft_service()._active_timers

    assert await ate(comecou), "os bots não aceitaram"

    de_fora = await api.confirmar(partida, "Bot1", sessao="qualquer")
    assert de_fora.status_code in (403, 409), de_fora.text

    async def acabou() -> bool:
        dados = await api.dados_do_draft(partida)
        if dados["currentIndex"] >= 20:
            return True
        if dados["currentPlayer"] == humanos[0]:
            await api.agir(partida, humanos[0])
        return False

    assert await ate(acabou, 90), "o draft com bots parou"

    async def bots_confirmaram() -> bool:
        return len((await api.dados_do_draft(partida)).get("confirmations") or []) == 9

    assert await ate(bots_confirmaram, 30), (await api.dados_do_draft(partida)).get("confirmations")
    assert (await api.confirmar(partida, "Bot1", sessao="qualquer")).status_code == 403
