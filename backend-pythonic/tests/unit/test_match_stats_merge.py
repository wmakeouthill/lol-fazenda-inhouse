"""Estatística do LoL vai para a pessoa certa: pelo nome, não pelo campeão do draft."""

from __future__ import annotations

from app.domain.schemas.unified_match_data_mapper import UnifiedMatchDataMapper

CAMPEOES = {10: "Kayle", 20: "Annie", 30: "Ashe", 99: "Lux"}


def draft() -> dict:
    """Ana e Bia no azul, Caio no vermelho."""
    def jogador(nome: str, campeao: int) -> dict:
        return {"summonerName": nome, "championId": campeao, "championName": CAMPEOES[campeao]}

    return {"teams": {
        "blue": {"players": [jogador("Ana#BR1", 10), jogador("Bia#BR1", 20)]},
        "red": {"players": [jogador("Caio#BR1", 30)]},
    }}


def jogo(*linhas: tuple[str | None, int, int, int]) -> dict:
    """(nome no LoL ou None, teamId, championId, abates)."""
    identidades = [
        {"participantId": i, "player": {"gameName": nome.split("#")[0], "tagLine": nome.split("#")[1]}}
        for i, (nome, *_) in enumerate(linhas, 1) if nome
    ]
    return {
        "gameId": 1,
        "participants": [
            {"participantId": i, "teamId": lado, "championId": campeao, "stats": {"kills": abates}}
            for i, (_, lado, campeao, abates) in enumerate(linhas, 1)
        ],
        "participantIdentities": identidades,
    }


def mesclar(dados: dict) -> dict[str, dict]:
    pronto = UnifiedMatchDataMapper.merge_lcu_data(draft(), dados, champion_name=CAMPEOES.get)
    return {
        p["summonerName"]: p
        for lado in pronto["teams"].values() for p in lado["players"]
    }


def test_a_campeao_diferente_do_draft_fica_com_a_estatistica_e_o_campeao_jogado() -> None:
    por_nome = mesclar(jogo(("Ana#BR1", 100, 99, 7), ("Bia#BR1", 100, 20, 1)))

    ana = por_nome["Ana#BR1"]
    assert (ana["kills"], ana["championId"], ana["championName"]) == (7, 99, "Lux")


def test_b_troca_no_mesmo_time_nao_troca_os_numeros() -> None:
    por_nome = mesclar(jogo(("ana#br1", 100, 20, 7), ("Bia#BR1", 100, 10, 1)))

    assert (por_nome["Ana#BR1"]["kills"], por_nome["Ana#BR1"]["championName"]) == (7, "Annie")
    assert (por_nome["Bia#BR1"]["kills"], por_nome["Bia#BR1"]["championName"]) == (1, "Kayle")


def test_c_nome_vale_mesmo_com_o_lado_invertido() -> None:
    por_nome = mesclar(jogo(("Ana#BR1", 200, 10, 7), ("Caio#BR1", 100, 30, 2)))

    assert (por_nome["Ana#BR1"]["kills"], por_nome["Caio#BR1"]["kills"]) == (7, 2)


def test_d_sem_identidade_vale_campeao_e_time() -> None:
    por_nome = mesclar(jogo((None, 100, 10, 7), (None, 200, 30, 2)))

    assert (por_nome["Ana#BR1"]["kills"], por_nome["Caio#BR1"]["kills"]) == (7, 2)


def test_d_quem_nao_e_da_casa_nao_entra_pelo_campeao() -> None:
    por_nome = mesclar(jogo(("Visitante#BR1", 100, 10, 7), ("Bia#BR1", 100, 20, 1)))

    assert "kills" not in por_nome["Ana#BR1"]


def test_d_sem_nome_so_entra_em_quem_ainda_nao_foi_casado() -> None:
    # o participante sem nome tem o campeão que Bia, já casada pelo nome, escolheu no draft
    por_nome = mesclar(jogo(("Bia#BR1", 100, 20, 1), (None, 100, 20, 7)))

    assert por_nome["Bia#BR1"]["kills"] == 1
    assert "kills" not in por_nome["Ana#BR1"]
