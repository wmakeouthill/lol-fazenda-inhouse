"""Elo parado: E212 e E229 a E233 (lado do servidor)."""
import asyncio
import json

from tests.integration.conftest import Api, consultar, nomes, sessao_de

CHEFE = "Chefe#BR1"
OURO = {"tier": "GOLD", "division": "IV", "lp": 0}  # 1400


async def _login(api: Api, nome: str, **elo) -> int:
    resposta = await api.pedir(
        "/player/save-on-login", {"summoner_name": nome, "puuid": "p" * 78, **elo}, nome
    )
    assert resposta.json()["success"], resposta.text
    return resposta.json()["player"]["current_mmr"]


async def _cadastro(nome: str) -> tuple[int, int, int]:
    linha = (await consultar(
        "select current_mmr, custom_mmr, custom_peak_mmr from players where summoner_name = $1", nome
    ))[0]
    return linha["current_mmr"], linha["custom_mmr"], linha["custom_peak_mmr"]


async def _virar_admin(nome: str) -> None:
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    await consultar(
        "insert into settings (settings_key, value) values ('special_users', $1) "
        "on conflict (settings_key) do update set value = excluded.value",
        json.dumps([nome]),
    )
    await grpc_event_emitter.register_listener(nome, asyncio.Queue(), sessao_de(nome))


async def test_e212_sem_elo_o_salvo_fica(api: Api) -> None:
    assert await _login(api, "Ouro#BR1", **OURO) == 1400

    # app antigo com o elo sem resposta, jogador sem elo e formatos vazios do LoL
    for sem_elo in ({}, {"tier": ""}, {"tier": "NONE", "division": "NA"}, {"tier": "UNRANKED"}):
        assert await _login(api, "Ouro#BR1", **sem_elo) == 1400, sem_elo

    assert (await _cadastro("Ouro#BR1"))[:2] == (1400, 1400)


async def test_e212_e230_novo_comeca_em_1200_e_o_elo_lido_vale_na_fila(api: Api) -> None:
    dez = nomes()
    assert await _login(api, dez[0]) == 1200  # ainda sem elo: provisório
    await api.enfileirar(dez)

    assert await _login(api, dez[0], **OURO) == 1400  # leu depois, já na fila

    fila = (await api.pedir("/queue/status", nome=dez[0], metodo="GET")).json()
    na_tela = {p["summonerName"]: p["customMmr"] for p in fila["playersInQueueList"]}
    assert na_tela[dez[0]] == 1400

    partida = await api.formar()
    linha = await consultar("select participants_data from custom_matches where id = $1", partida)
    participantes = json.loads(linha[0]["participants_data"])
    mmr = {p["summonerName"]: p["mmr"] for p in participantes}
    assert mmr[dez[0]] == 1400, mmr


async def test_e212_quem_a_fila_cadastra_tambem_comeca_em_1200(api: Api) -> None:
    await api.enfileirar(["Novato#BR1"])  # sem save-on-login antes

    assert await _cadastro("Novato#BR1") == (1200, 1200, 1200)


async def test_e232_zerar_estatisticas_volta_ao_elo_salvo(api: Api) -> None:
    for nome in (CHEFE, "Ouro#BR1"):
        await _login(api, nome, **OURO)
    await _virar_admin(CHEFE)
    await consultar("update players set custom_lp = 300, custom_mmr = 1700, custom_peak_mmr = 1900")

    um = await api.pedir("/Ouro%23BR1/reset-stats", nome=CHEFE)
    assert um.status_code == 200, um.text
    assert await _cadastro("Ouro#BR1") == (1400, 1400, 1400)

    todos = await api.pedir("/admin/players/reset-all-stats?confirm=true", nome=CHEFE)
    assert todos.status_code == 200, todos.text
    assert await _cadastro(CHEFE) == (1400, 1400, 1400)


async def test_partida_inteira_sem_elo_nenhum_com_novos_e_antigos(api: Api) -> None:
    dez = nomes()
    antigos, novos = dez[:5], dez[5:]
    for nome in antigos:
        await _login(api, nome, **OURO)  # elo salvo de uma sessão anterior
    for nome in dez:
        await _login(api, nome)  # hoje o elo do LoL não responde a ninguém

    partida = await api.ate_o_draft(dez)  # fila, partida encontrada e aceite
    await api.jogar(partida)
    for nome in dez:
        resposta = await api.confirmar(partida, nome)
        assert resposta.status_code == 200, f"{nome}: {resposta.text}"

    linha = (await consultar(
        "select status, participants_data from custom_matches where id = $1", partida
    ))[0]
    assert linha["status"] == "in_progress"
    mmr = {p["summonerName"]: p["mmr"] for p in json.loads(linha["participants_data"])}
    assert mmr == {**dict.fromkeys(antigos, 1400), **dict.fromkeys(novos, 1200)}
    for nome in antigos:
        assert (await _cadastro(nome))[:2] == (1400, 1400)
