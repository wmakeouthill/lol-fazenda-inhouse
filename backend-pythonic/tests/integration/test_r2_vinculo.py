"""
Vínculo só no banco, confirmado pelo app (D2, E176, E180, E181, E187, E189, E196, E197,
E203, E204, E234). O bot é chamado pelos próprios comandos, sem Discord.
"""

import unicodedata
from types import SimpleNamespace
from typing import Any

import pytest

from conftest import Api, consultar
from test_r2_admin import _como, _conectar, _lista

from app.infrastructure.external import discord_service as ds

ANA, BIA, CHEFE = "Ana#BR1", "Bia#BR1", "Chefe#BR1"
D_ANA, D_BIA, D_NOVO = "111111111111111111", "222222222222222222", "333333333333333333"


@pytest.fixture(autouse=True)
def todos_no_canal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fila passou a exigir presença no canal (D3): aqui todos estão nele, só o vínculo varia."""
    from app.interfaces.discord import runtime

    monkeypatch.setattr(runtime, "in_queue_channel", lambda _: True)


async def _exigir_vinculo() -> None:
    await consultar(
        "insert into settings (settings_key, value) values ('discord_token', 'token-ficticio') "
        "on conflict (settings_key) do update set value = excluded.value"
    )


def _bot(monkeypatch, *, existe: bool | None = True) -> ds.DiscordService:
    from app.interfaces.discord import runtime

    async def verificar(*_: Any) -> bool | None:
        return existe

    monkeypatch.setattr(ds.DiscordService, "_verify_summoner", verificar)
    servico = ds.DiscordService("token-ficticio")
    servico.set_link_callbacks(
        on_create=runtime._link_create, on_delete=runtime._link_delete, on_get=runtime._link_get
    )
    return servico


async def _adiar(**_: Any) -> None:
    """O bot adia antes de perguntar à Riot (E188)."""


async def _comando(servico: ds.DiscordService, nome: str, discord_id: str, *args: str) -> Any:
    respostas: list[Any] = []

    async def responder(texto: str | None = None, **extra: Any) -> None:
        respostas.append(texto if texto is not None else extra.get("embed"))

    interacao = SimpleNamespace(
        user=SimpleNamespace(
            id=int(discord_id), name="usuario", display_avatar=SimpleNamespace(url="http://x")
        ),
        response=SimpleNamespace(
            send_message=responder, defer=_adiar, is_done=lambda: False
        ),
        followup=SimpleNamespace(send=responder),
    )
    await getattr(servico, f"_handle_{nome}_command")(interacao, *args)
    assert len(respostas) == 1, respostas
    return respostas[0]


async def _confirmar(api: Api, jogador: str, discord_id: str) -> Any:
    await _conectar(jogador)
    return await _como(
        api, jogador, "POST",
        f"/discord/auto-link?discord_id={discord_id}&discord_username=usuario&summoner_name=x",
    )


async def _vinculos() -> list[tuple[str, str, bool, bool]]:
    linhas = await consultar(
        "select discord_id, summoner_name, verified, active from discord_lol_links order by id"
    )
    return [tuple(linha.values()) for linha in linhas]


async def test_d2_vincular_no_bot_e_pedido_e_o_app_confirma(api: Api, monkeypatch) -> None:
    await _exigir_vinculo()

    resposta = await _comando(_bot(monkeypatch), "vincular", D_ANA, ANA)

    assert "confirmar" in resposta and "Vincular" in resposta, resposta
    assert await _vinculos() == [(D_ANA, ANA, False, True)]
    antes = await api.entrar(ANA)
    assert antes.status_code != 201 and "incular" in antes.text, antes.text

    confirmado = await _confirmar(api, ANA, D_ANA)

    assert confirmado.status_code == 200, confirmado.text
    assert await _vinculos() == [(D_ANA, ANA, True, True)]
    assert (await api.entrar(ANA)).status_code == 201


async def test_e176_conta_que_nao_existe_e_recusada(api: Api, monkeypatch) -> None:
    resposta = await _comando(_bot(monkeypatch, existe=False), "vincular", D_ANA, "NaoExiste#XYZ")

    assert resposta.startswith("❌"), resposta
    assert await _vinculos() == []


async def test_d2_quem_ja_confirmou_nao_vira_pedido_de_novo(api: Api, monkeypatch) -> None:
    await _confirmar(api, ANA, D_ANA)
    bot = _bot(monkeypatch)

    for comando in ("vincular", "alterar"):
        resposta = await _comando(bot, comando, D_ANA, ANA)
        assert resposta.startswith("❌") and "já está vinculado" in resposta, resposta

    assert await _vinculos() == [(D_ANA, ANA, True, True)]


async def test_e176_e_e234_ninguem_pega_o_vinculo_de_outra_pessoa(api: Api, monkeypatch) -> None:
    assert (await _confirmar(api, ANA, D_ANA)).status_code == 200
    bot = _bot(monkeypatch)

    # outro Discord pedindo a conta da Ana, pelo bot
    assert (await _comando(bot, "vincular", D_BIA, "ana#br1")).startswith("❌")
    # a Ana confirmando um segundo Discord
    segundo = await _confirmar(api, ANA, D_NOVO)
    assert segundo.status_code == 409, segundo.text
    # a Bia clicando na linha do Discord da Ana
    roubo = await _confirmar(api, BIA, D_ANA)
    assert roubo.status_code == 409, roubo.text

    assert await _vinculos() == [(D_ANA, ANA, True, True)]


async def test_e176_pedido_de_outro_nao_impede_o_dono_de_confirmar(api: Api, monkeypatch) -> None:
    await _exigir_vinculo()
    await _comando(_bot(monkeypatch), "vincular", D_BIA, ANA)  # pedido alheio, sem confirmação

    assert (await _confirmar(api, ANA, D_ANA)).status_code == 200

    assert await _vinculos() == [(D_BIA, ANA, False, False), (D_ANA, ANA, True, True)]
    assert (await api.entrar(ANA)).status_code == 201


async def test_e180_troca_de_discord(api: Api, monkeypatch) -> None:
    await _exigir_vinculo()
    await _confirmar(api, ANA, D_ANA)
    await _comando(_bot(monkeypatch), "desvincular", D_ANA)

    assert (await _confirmar(api, ANA, D_NOVO)).status_code == 200

    assert (await api.entrar(ANA)).status_code == 201


@pytest.mark.parametrize(
    "digitado, sessao",
    [
        (" Ana#BR1 ", "Ana#BR1"),
        ("Bia #BR1", "Bia#BR1"),
        (unicodedata.normalize("NFD", "João#BR1"), "João#BR1"),
        ("ΣΟΦΟΣ#BR1", "σοφος#br1"),
    ],
)
async def test_e181_o_nome_digitado_vale_como_o_do_lol(
    api: Api, monkeypatch, digitado: str, sessao: str
) -> None:
    await _exigir_vinculo()

    resposta = await _comando(_bot(monkeypatch), "vincular", D_ANA, digitado)
    assert not resposta.startswith("❌"), resposta
    assert (await _confirmar(api, sessao, D_ANA)).status_code == 200

    assert (await api.entrar(sessao)).status_code == 201


@pytest.mark.parametrize("digitado", ["#BR1", "SemTag", "Ana#", "Ana#TAGMUITOLONGA", "a#b#c"])
async def test_e181_nome_sem_formato_e_recusado_com_o_exemplo(
    api: Api, monkeypatch, digitado: str
) -> None:
    resposta = await _comando(_bot(monkeypatch), "vincular", D_ANA, digitado)

    assert resposta.startswith("❌") and "Nome#TAG" in resposta, resposta
    assert await _vinculos() == []


async def test_e312_nome_sem_tag_nao_ganha_br1_no_vinculo(api: Api) -> None:
    recusa = await _confirmar(api, "SemTag", D_ANA)

    assert recusa.status_code == 409 and "Nome#TAG" in recusa.json()["detail"], recusa.text
    assert await _vinculos() == []


async def test_e187_alterar_que_falha_nao_perde_o_vinculo(api: Api, monkeypatch) -> None:
    from app.infrastructure.repositories import SQLAlchemyDiscordLolLinkRepository as Repo

    await _confirmar(api, ANA, D_ANA)
    bot = _bot(monkeypatch)

    async def quebra(*_: Any, **__: Any) -> None:
        raise RuntimeError("banco caiu")

    monkeypatch.setattr(Repo, "update", quebra)
    resposta = await _comando(bot, "alterar", D_ANA, BIA)

    assert resposta.startswith("❌"), resposta
    assert await _vinculos() == [(D_ANA, ANA, True, True)]


async def test_e196_e_e197_alterar_vira_pedido_e_o_perfil_le_o_banco(api: Api, monkeypatch) -> None:
    await _exigir_vinculo()
    await _confirmar(api, ANA, D_ANA)
    bot = _bot(monkeypatch)
    assert (await _comando(bot, "perfil", D_ANA)).title.endswith(ANA)

    await _comando(bot, "alterar", D_ANA, BIA)

    assert await _vinculos() == [(D_ANA, BIA, False, True)]  # a nova não nasce confirmada
    perfil = await _comando(bot, "perfil", D_ANA)
    assert perfil.title.endswith(BIA), perfil.title
    # E204: a tabela não guarda a data do vínculo
    assert [campo.name for campo in perfil.fields] == ["Confirmado no app"]
    await _conectar(BIA)
    assert (await api.entrar(BIA)).status_code != 201


async def test_e189_a_conta_e_conferida_pelo_riot_id(monkeypatch) -> None:
    pedidos: list[tuple[str, str]] = []

    class Riot:
        async def get_account_by_riot_id(self, nome: str, tag: str) -> Any:
            pedidos.append((nome, tag))
            return None if nome == "Ninguem" else object()

    monkeypatch.setattr(ds, "get_riot_api_service", lambda: Riot())
    servico = ds.DiscordService("token-ficticio")

    assert await servico._verify_summoner("Faker", "KR1") is True
    assert await servico._verify_summoner("Ninguem", "KR1") is False
    assert pedidos == [("Faker", "KR1"), ("Ninguem", "KR1")]


async def test_e203_desvincular_de_novo_diz_que_nao_ha_vinculo(api: Api) -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)
    await _confirmar(api, ANA, D_ANA)
    url = "/discord/link/Ana%23BR1"

    assert (await _como(api, CHEFE, "DELETE", url)).status_code == 200
    repetido = await _como(api, CHEFE, "DELETE", url)

    assert repetido.status_code == 404, repetido.text
    assert await _vinculos() == [(D_ANA, ANA, True, False)]


async def test_d2_a_lista_do_lobby_so_mostra_vinculado_o_que_foi_confirmado(
    api: Api, monkeypatch
) -> None:
    await _comando(_bot(monkeypatch), "vincular", D_ANA, ANA)
    await _confirmar(api, BIA, D_BIA)

    resposta = await _como(api, BIA, "GET", "/discord/users?force_refresh=true")

    assert resposta.status_code == 200, resposta.text
    assert [usuario["id"] for usuario in resposta.json()["users"]] == [D_BIA]
