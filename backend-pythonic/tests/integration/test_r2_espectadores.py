"""
Mutar espectadores (docs/specs/mutar-espectadores.md). O servidor do Discord é de mentira; as
rotas, a ponte, o serviço e o banco são os de verdade.
"""

# ruff: noqa: F811 - a fixture importada de test_r2_canais volta como parâmetro

import asyncio
from types import SimpleNamespace

import pytest
from conftest import Api, consultar, nomes, sessao_de
from test_r2_admin import _conectar, _lista
from test_r2_canais import _em_dia, _id, _partida, _recusa, discord_de_mentira  # noqa: F401

from app.infrastructure.external import discord_service as ds

FORA, ADMIN_DISCORD = _id(70), _id(71)


def _preparar(cena, partida: int) -> None:
    """Dá aos canais dos times as permissões por pessoa, que o falso de canais não tem."""
    for canal in cena.guilda.voice_channels:
        if not canal.name.endswith(f"#{partida}"):
            continue
        canal.falas = {}

        async def permitir(alvo, *, _canal=canal, **opcoes):
            if cena.guilda.sem_permissao:
                raise _recusa()
            if cena.portao:
                await cena.portao.wait()
            permissao = opcoes.get("overwrite", opcoes)
            if permissao is None:
                _canal.falas.pop(alvo.id, None)
            else:
                _canal.falas[alvo.id] = opcoes.get("speak")

        canal.set_permissions = permitir
        canal.overwrites_for = lambda alvo, _canal=canal: SimpleNamespace(
            speak=_canal.falas.get(alvo.id), is_empty=lambda: _canal.falas.get(alvo.id) is None
        )


def _assistindo(cena, partida: int, discord_id: str, *, admin: bool = False):
    membro = cena.guilda.entrar(discord_id)
    membro.bot = False
    membro.guild_permissions = SimpleNamespace(administrator=admin)
    membro.display_name = f"pessoa-{discord_id[-2:]}"
    azul = next(c for c in cena.guilda.voice_channels if c.name == f"🔵 Time Azul #{partida}")
    cena.guilda.lobby.members.remove(membro)
    azul.members.append(membro)
    membro.voice = SimpleNamespace(channel=azul)
    return membro


async def _cena(api: Api, cena) -> tuple[int, list[str], list[str]]:
    cena.portao = None
    cena.guilda.owner_id = 1
    jogadores = nomes()
    partida, ids = await _partida(api, cena, jogadores)
    await _em_dia()
    _preparar(cena, partida)
    for membro in cena.guilda.membros.values():
        membro.bot, membro.guild_permissions = False, SimpleNamespace(administrator=False)
    _assistindo(cena, partida, FORA)
    await _conectar(jogadores[0])
    return partida, jogadores, ids


async def _pedir(api: Api, nome: str | None, partida: int, alvo: str, acao: str, **extra):
    url = f"/discord/match/{partida}/spectator/{alvo}/{acao}"
    return await api.pedir(url, {}, nome, sessao=extra.get("sessao", sessao_de(nome or "x")))


async def _lista_de(api: Api, nome: str, partida: int):
    return await api.pedir(
        f"/discord/match/{partida}/spectators", None, nome, metodo="GET", sessao=sessao_de(nome)
    )


def _falas(cena, partida: int, alvo: str) -> list:
    return [c.falas.get(int(alvo)) for c in cena.guilda.voice_channels if c.name.endswith(f"#{partida}")]


async def test_um_dos_10_muta_o_espectador_nos_dois_canais(api: Api, discord_de_mentira) -> None:
    cena = discord_de_mentira
    partida, jogadores, _ = await _cena(api, cena)

    antes = await _lista_de(api, jogadores[0], partida)
    resposta = await _pedir(api, jogadores[0], partida, FORA, "mute")
    depois = await _lista_de(api, jogadores[0], partida)
    repetida = await _pedir(api, jogadores[0], partida, FORA, "mute")

    assert [e["discordId"] for e in antes.json()["spectators"]] == [FORA], antes.text
    assert antes.json()["spectators"][0]["channelName"] == f"🔵 Time Azul #{partida}"
    assert resposta.status_code == repetida.status_code == 200, resposta.text
    assert _falas(cena, partida, FORA) == [False, False]
    assert depois.json()["spectators"][0]["isMuted"] is True
    # a permissão vale ao entrar: o bot leva ao lobby e traz de volta
    assert [canal for quem, canal in cena.guilda.pedidos if quem == str(int(FORA))][:2] == [
        "Lobby", f"🔵 Time Azul #{partida}",
    ]
    avisos = [d for e, d in api.eventos if e == "discord.spectator_muted"]
    assert avisos and sorted(avisos[0]["recipients"]) == sorted(jogadores)

    volta = await _pedir(api, jogadores[0], partida, FORA, "unmute")

    assert volta.status_code == 200, volta.text
    assert _falas(cena, partida, FORA) == [None, None]


async def test_nunca_contra_um_dos_10_nem_contra_quem_esta_fora(api: Api, discord_de_mentira) -> None:
    cena = discord_de_mentira
    partida, jogadores, ids = await _cena(api, cena)
    # trocar o vínculo no meio não transforma jogador em espectador
    await consultar("update discord_lol_links set active = false where discord_id = $1", ids[1])

    jogador = await _pedir(api, jogadores[0], partida, ids[1], "mute")
    de_fora = await _pedir(api, jogadores[0], partida, _id(99), "mute")
    lista = await _lista_de(api, jogadores[0], partida)

    assert jogador.status_code == 409, jogador.text
    assert de_fora.status_code == 409, de_fora.text
    assert [e["discordId"] for e in lista.json()["spectators"]] == [FORA], lista.text


async def test_so_os_10_ou_a_lista_com_a_propria_sessao(api: Api, discord_de_mentira) -> None:
    cena = discord_de_mentira
    partida, jogadores, _ = await _cena(api, cena)
    await _conectar("Zed#BR1")

    estranho = await _pedir(api, "Zed#BR1", partida, FORA, "mute")
    # sessão que o servidor não conhece (o ajudante troca "" pela sessão verdadeira)
    sem_sessao = await _pedir(api, jogadores[0], partida, FORA, "mute", sessao="sem-sessao")
    de_outro = await _pedir(api, jogadores[1], partida, FORA, "mute", sessao=sessao_de(jogadores[0]))
    await _lista("Zed#BR1")
    da_lista = await _pedir(api, "Zed#BR1", partida, FORA, "mute")

    assert estranho.status_code == 403, estranho.text
    assert sem_sessao.status_code == 401, sem_sessao.text
    assert de_outro.status_code == 403, de_outro.text
    assert da_lista.status_code == 200, da_lista.text


async def test_dono_do_servidor_e_bot_sem_permissao_dizem_o_motivo(api: Api, discord_de_mentira) -> None:
    cena = discord_de_mentira
    partida, jogadores, _ = await _cena(api, cena)
    _assistindo(cena, partida, ADMIN_DISCORD, admin=True)

    admin = await _pedir(api, jogadores[0], partida, ADMIN_DISCORD, "mute")
    cena.guilda.sem_permissao = True
    sem_permissao = await _pedir(api, jogadores[0], partida, FORA, "mute")

    assert admin.status_code == 409 and "administrador" in admin.text, admin.text
    assert sem_permissao.status_code == 409 and "permissão" in sem_permissao.text, sem_permissao.text
    assert _falas(cena, partida, FORA) == [None, None]


async def test_bot_fora_ou_partida_encerrada_recusa(api: Api, discord_de_mentira) -> None:
    cena = discord_de_mentira
    partida, jogadores, _ = await _cena(api, cena)

    cena.servico._status = ds.BotStatus.DISCONNECTED
    bot_fora = await _pedir(api, jogadores[0], partida, FORA, "mute")
    cena.servico._status = ds.BotStatus.CONNECTED
    await consultar("update custom_matches set status = 'cancelled' where id = $1", partida)
    encerrada = await _pedir(api, jogadores[0], partida, FORA, "mute")

    assert bot_fora.status_code == 503, bot_fora.text
    assert encerrada.status_code == 409, encerrada.text
    assert _falas(cena, partida, FORA) == [None, None]


async def test_fim_da_partida_junto_com_o_pedido_nao_deixa_canal_nem_bloqueio(
    api: Api, discord_de_mentira
) -> None:
    from app.interfaces.discord import event_bridge as ponte

    cena = discord_de_mentira
    partida, jogadores, _ = await _cena(api, cena)
    cena.portao = asyncio.Event()

    pedido = asyncio.create_task(_pedir(api, jogadores[0], partida, FORA, "mute"))
    await asyncio.sleep(0.3)
    await consultar("update custom_matches set status = 'cancelled' where id = $1", partida)
    ponte._close(partida)
    await asyncio.sleep(0.3)
    antes_de_soltar = cena.guilda.da_partida(partida)
    cena.portao.set()
    await pedido
    await _em_dia()

    assert len(antes_de_soltar) == 2, "a limpeza espera o pedido que já está mexendo"
    assert cena.guilda.da_partida(partida) == []


async def test_pedido_que_demora_vence_e_nao_e_executado_depois(
    api: Api, discord_de_mentira, monkeypatch
) -> None:
    from app.interfaces.discord import event_bridge as ponte

    cena = discord_de_mentira
    partida, jogadores, _ = await _cena(api, cena)
    monkeypatch.setattr(ponte, "_MUTE_SECONDS", 0.3)
    cena.portao = asyncio.Event()

    resposta = await _pedir(api, jogadores[0], partida, FORA, "mute")
    cena.portao.set()
    await asyncio.sleep(0.3)

    assert resposta.status_code == 503 and "demorou" in resposta.text, resposta.text
    assert _falas(cena, partida, FORA) == [None, None]


async def test_servidor_reiniciado_sabe_quem_sao_os_10(api: Api, discord_de_mentira) -> None:
    cena = discord_de_mentira
    partida, jogadores, ids = await _cena(api, cena)
    cena.servico._match_channels.clear()  # o que o processo novo não lembra
    await consultar("update discord_lol_links set active = false where discord_id = $1", ids[1])

    lista = await _lista_de(api, jogadores[0], partida)

    assert [e["discordId"] for e in lista.json()["spectators"]] == [FORA], lista.text


async def test_liberar_limpa_o_canal_que_ficou_calado_sozinho(api: Api, discord_de_mentira) -> None:
    cena = discord_de_mentira
    partida, jogadores, _ = await _cena(api, cena)
    # o prazo venceu entre um canal e outro, ou desfazer falhou: só um ficou calado
    canal = next(c for c in cena.guilda.voice_channels if c.name.endswith(f"#{partida}"))
    canal.falas[int(FORA)] = False

    # um canal calado já é "mutado": o botão da tela vira Desmutar (E319)
    lista = await _lista_de(api, jogadores[0], partida)
    resposta = await _pedir(api, jogadores[0], partida, FORA, "unmute")

    assert lista.json()["spectators"][0]["isMuted"] is True, lista.text
    assert resposta.status_code == 200, resposta.text
    assert _falas(cena, partida, FORA) == [None, None]


def _travar_no_vermelho(cena, partida: int, vezes: int) -> None:
    """O Discord aplica a mudança no segundo canal e não responde (nas primeiras `vezes`)."""
    vermelho = [c for c in cena.guilda.voice_channels if c.name.endswith(f"#{partida}")][1]
    aplicar, restantes = vermelho.set_permissions, [vezes]

    async def aplicar_e_travar(alvo, **opcoes):
        await aplicar(alvo, **opcoes)
        if restantes[0]:
            restantes[0] -= 1
            await asyncio.Event().wait()

    vermelho.set_permissions = aplicar_e_travar


@pytest.mark.parametrize(("acao", "antes"), [("mute", [None, None]), ("unmute", [False, False])])
async def test_prazo_vencido_no_meio_desfaz_o_que_entrou(
    api: Api, discord_de_mentira, monkeypatch, acao, antes
) -> None:
    from app.interfaces.discord import event_bridge as ponte

    cena = discord_de_mentira
    partida, jogadores, _ = await _cena(api, cena)
    if acao == "unmute":
        await _pedir(api, jogadores[0], partida, FORA, "mute")
    monkeypatch.setattr(ponte, "_MUTE_SECONDS", 0.3)
    _travar_no_vermelho(cena, partida, 1)

    resposta = await _pedir(api, jogadores[0], partida, FORA, acao)
    lista = await _lista_de(api, jogadores[0], partida)

    assert resposta.status_code == 503 and "demorou" in resposta.text, resposta.text
    assert _falas(cena, partida, FORA) == antes
    assert lista.json()["spectators"][0]["isMuted"] is (acao == "unmute"), lista.text


async def test_desfazer_que_tambem_trava_tem_prazo_e_a_lista_mostra_o_que_ficou(
    api: Api, discord_de_mentira, monkeypatch
) -> None:
    from app.interfaces.discord import event_bridge as ponte

    cena = discord_de_mentira
    partida, jogadores, _ = await _cena(api, cena)
    monkeypatch.setattr(ponte, "_MUTE_SECONDS", 0.3)
    monkeypatch.setattr(ds, "_UNDO_SECONDS", 0.3, raising=False)
    _travar_no_vermelho(cena, partida, 1)
    vermelho = [c for c in cena.guilda.voice_channels if c.name.endswith(f"#{partida}")][1]
    travando = vermelho.set_permissions

    async def nunca_desfaz(alvo, **opcoes):
        if "speak" not in opcoes:  # o Discord parou de responder: o desfazer não entra
            await asyncio.Event().wait()
        await travando(alvo, **opcoes)

    vermelho.set_permissions = nunca_desfaz

    resposta = await asyncio.wait_for(_pedir(api, jogadores[0], partida, FORA, "mute"), 5)
    lista = await _lista_de(api, jogadores[0], partida)

    assert resposta.status_code == 503, resposta.text
    assert _falas(cena, partida, FORA) == [None, False]
    assert lista.json()["spectators"][0]["isMuted"] is True, lista.text
