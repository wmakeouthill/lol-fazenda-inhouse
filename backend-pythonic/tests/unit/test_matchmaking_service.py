"""Divisão de lanes (E327, E329, E333): spec matchmaking-draft-confiavel, "Divisão de lanes".

Substitui `test_assign_lanes_prioritizes_higher_mmr_for_primary_then_secondary`, que guardava a
regra antiga (maior MMR escolhe primeiro, e alguém caía no autofill com solução melhor à vista).
O dono trocou a regra em 24/12/2026.
"""

from __future__ import annotations

import itertools
import random
import unicodedata
from datetime import UTC, datetime, timedelta

import pytest

from app.application.services.matchmaking_service import MatchmakingService
from app.domain.entities.player import Player
from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.lane import Lane

ROTAS = ["top", "jungle", "mid", "adc", "support"]
INICIO = datetime(2026, 12, 24, tzinfo=UTC)


class _Jogadores:
    def __init__(self, jogadores: list[Player]):
        self._por_nome = {unicodedata.normalize("NFC", p.summoner_name): p for p in jogadores}

    async def get_by_summoner_name(self, nome: str) -> Player | None:
        return self._por_nome.get(unicodedata.normalize("NFC", nome))

    async def bulk_update_state(self, *_: object) -> None:
        pass


class _Partidas:
    """`historico`: id do jogador -> [(lane dada, 1ª pedida, 2ª pedida)], a mais recente antes."""

    def __init__(self, historico: dict[int, list[tuple[str, str, str]]]):
        self.historico = historico

    async def add(self, partida):
        partida.id = 1
        return partida

    async def update(self, partida):
        return partida

    async def get_recent_lanes(self, ids: list[int], por_jogador: int):
        return {i: self.historico[i][:por_jogador] for i in ids if i in self.historico}


def _fila(nomes_: list[str], pedidos: list[tuple[str, str]]) -> list[QueuePlayer]:
    return [
        QueuePlayer(
            id=i + 1, summoner_name=n, primary_lane=a, secondary_lane=b, custom_lp=0,
            join_time=INICIO + timedelta(seconds=i),
        )
        for i, (n, (a, b)) in enumerate(zip(nomes_, pedidos))
    ]


async def formar(
    nomes_: list[str],
    mmrs: list[int],
    pedidos: list[tuple[str, str]],
    historico: dict[int, list[tuple[str, str, str]]] | None = None,
    embaralhar: random.Random | None = None,
) -> list[dict]:
    """Participantes da partida formada. A posição nas listas é a ordem na fila."""
    jogadores = [
        Player(id=i + 1, summoner_name=n, custom_mmr=m) for i, (n, m) in enumerate(zip(nomes_, mmrs))
    ]
    fila = _fila(nomes_, pedidos)
    chegada = list(nomes_)
    if embaralhar:
        embaralhar.shuffle(fila)
        embaralhar.shuffle(chegada)
    servico = MatchmakingService(_Jogadores(jogadores), _Partidas(historico or {}))
    partida = await servico.create_match(chegada, queue_players=fila)
    return partida.participants_data


def lanes(participantes: list[dict]) -> dict[str, str]:
    return {p["summonerName"]: p["assignedLane"] for p in participantes}


def selos(participantes: list[dict]) -> dict[str, str]:
    return {p["summonerName"]: p["laneBadge"] for p in participantes}


def nomes(quantos: int = 10) -> list[str]:
    return [f"Jog{i}#BR1" for i in range(quantos)]


async def test_duas_pessoas_por_lane_ficam_todas_na_primeira() -> None:
    # MMR alto e baixo alternados em cada par: o snake por MMR os põe no mesmo time
    pedidos = [(ROTAS[i // 2], ROTAS[(i // 2 + 1) % 5]) for i in range(10)]
    mmrs = [1900, 1100, 1100, 1900, 1800, 1200, 1200, 1800, 1500, 1500]

    partida = await formar(nomes(), mmrs, pedidos)

    assert set(selos(partida).values()) == {"primary"}
    for time in (1, 2):
        assert sorted(p["assignedLane"] for p in partida if p["team"] == time) == sorted(ROTAS)


# --- conferência por força bruta, escrita sem usar nada do código conferido ---


def _nivel(pedido: tuple[str, str], lane: str) -> int:
    primeira, segunda = pedido
    if primeira in (lane, "fill"):
        return 0
    return 1 if segunda in (lane, "fill") else 2


def _chave_do_time(time, niveis_por_lane, protecao):
    """(autofill, fora da 1ª, quem caiu no autofill, quem ficou na 2ª), na melhor arrumação."""
    melhor = None
    for ordem in itertools.permutations(time):
        dados = [niveis_por_lane[p][k] for k, p in enumerate(ordem)]
        topo = (dados.count(2), 5 - dados.count(0))
        if melhor is not None and topo > melhor[:2]:  # já perdeu: nem monta o resto
            continue
        niveis = dict(zip(ordem, dados))
        chave = topo + (
            tuple(int(niveis.get(p) == 2) for p in protecao),
            tuple(int(niveis.get(p) == 1) for p in protecao),
        )
        if melhor is None or chave < melhor:
            melhor = chave
    return melhor


def _somar(a, b):
    return (a[0] + b[0], a[1] + b[1]) + tuple(
        tuple(x + y for x, y in zip(u, v)) for u, v in zip(a[2:], b[2:])
    )


def _melhor_possivel(mmrs, pedidos, protecao):
    niveis = [[_nivel(p, lane) for lane in ROTAS] for p in pedidos]
    divisoes = [
        ((0,) + resto, tuple(i for i in range(1, 10) if i not in resto))
        for resto in itertools.combinations(range(1, 10), 4)
    ]

    def dif(a, b):
        return abs(sum(mmrs[i] for i in a) - sum(mmrs[i] for i in b))

    limite = min(dif(a, b) for a, b in divisoes) + 500  # 100 de MMR médio
    memo: dict = {}

    def chave(time):
        if time not in memo:
            memo[time] = _chave_do_time(time, niveis, protecao)
        return memo[time]

    melhor = min(
        _somar(chave(a), chave(b)) + (dif(a, b),) for a, b in divisoes if dif(a, b) <= limite
    )
    return melhor, limite


def _sortear(dado: random.Random):
    pesos = [2, 2.5, 3.5, 2, 1, 0.6]
    opcoes = ROTAS + ["fill"]
    pedidos = []
    for _ in range(10):
        primeira = dado.choices(opcoes, pesos)[0]
        segunda = dado.choice([r for r in opcoes if r != primeira or r == "fill"])
        pedidos.append((primeira, segunda))
    mmrs = [1200] * 10 if dado.random() < 0.2 else [int(dado.gauss(1500, 300)) for _ in range(10)]
    historico = {
        i + 1: [
            (dado.choice(ROTAS), dado.choice(ROTAS), dado.choice(ROTAS))
            for _ in range(dado.randrange(0, 6))
        ]
        for i in range(10)
    }
    return mmrs, pedidos, historico


def _credito(historico) -> int:
    return sum(
        (5 - idade) * _nivel((primeira, segunda), dada)  # autofill 2, segunda 1
        for idade, (dada, primeira, segunda) in enumerate(historico[:5])
    )


async def test_nenhuma_divisao_permitida_e_melhor_que_a_escolhida() -> None:
    dado = random.Random(20261224)
    gente = nomes()
    for rodada in range(250):
        mmrs, pedidos, historico = _sortear(dado)
        protecao = sorted(range(10), key=lambda i: (-_credito(historico[i + 1]), i))

        partida = await formar(gente, mmrs, pedidos, historico)

        por_nome = {p["summonerName"]: p for p in partida}
        assert sorted(por_nome) == sorted(gente), rodada
        times = [[], []]
        niveis = {}
        for i, nome in enumerate(gente):
            pessoa = por_nome[nome]
            times[pessoa["team"] - 1].append(i)
            niveis[i] = _nivel(pedidos[i], pessoa["assignedLane"])
            assert pessoa["laneBadge"] == ["primary", "secondary", "autofill"][niveis[i]], rodada
            assert pessoa["isAutofill"] == (niveis[i] == 2), rodada
        for time in (1, 2):
            dadas = sorted(p["assignedLane"] for p in partida if p["team"] == time)
            assert dadas == sorted(ROTAS), rodada

        esperado, limite = _melhor_possivel(mmrs, pedidos, protecao)
        dif = abs(sum(mmrs[i] for i in times[0]) - sum(mmrs[i] for i in times[1]))
        achado = (
            sum(n == 2 for n in niveis.values()),
            sum(n > 0 for n in niveis.values()),
            tuple(int(niveis[p] == 2) for p in protecao),
            tuple(int(niveis[p] == 1) for p in protecao),
            dif,
        )
        assert dif <= limite, rodada
        assert achado == esperado, (rodada, mmrs, pedidos, historico)


# --- rodízio ---

# cinco querem o meio e há dois; a 2ª (selva) já é a 1ª de dois: três ficam sem as duas
DISPUTA = [("mid", "jungle")] * 5 + [
    ("jungle", "top"), ("top", "adc"), ("adc", "support"), ("adc", "top"), ("support", "top"),
]


async def test_quem_caiu_no_autofill_na_ultima_passa_na_frente_mesmo_com_mmr_menor() -> None:
    mmrs = [1900, 1800, 1700, 1600, 1000, 1500, 1500, 1500, 1500, 1500]
    sem_historico = await formar(nomes(), mmrs, DISPUTA)
    assert lanes(sem_historico)["Jog4#BR1"] != "mid"  # o último da fila, sem crédito

    com_historico = await formar(nomes(), mmrs, DISPUTA, {5: [("support", "mid", "jungle")]})

    assert lanes(com_historico)["Jog4#BR1"] == "mid"


async def test_dez_partidas_seguidas_quem_perde_a_lane_gira() -> None:
    gente = nomes()
    historico: dict[int, list] = {}
    no_meio = {n: 0 for n in gente[:5]}
    autofills = {n: 0 for n in gente}
    for _ in range(10):
        partida = await formar(gente, [1500] * 10, DISPUTA, historico)
        for i, nome in enumerate(gente):
            pessoa = next(p for p in partida if p["summonerName"] == nome)
            historico.setdefault(i + 1, []).insert(0, (pessoa["assignedLane"], *DISPUTA[i]))
            autofills[nome] += pessoa["laneBadge"] == "autofill"
            if nome in no_meio:
                no_meio[nome] += pessoa["assignedLane"] == "mid"

    disputam = [autofills[n] for n in gente[:5]]
    assert [autofills[n] for n in gente[5:]] == [0] * 5  # quem não disputa nunca paga
    assert max(disputam) - min(disputam) <= 2, (disputam, no_meio)
    assert max(no_meio.values()) - min(no_meio.values()) <= 1, (disputam, no_meio)


async def test_com_o_mesmo_mmr_o_nome_nao_decide_quem_perde() -> None:
    primeiro = await formar(nomes(), [1200] * 10, DISPUTA)
    outros_nomes = [f"{letra}#BR1" for letra in "ZYXWVUTSRQ"]
    segundo = await formar(outros_nomes, [1200] * 10, DISPUTA)

    assert [lanes(primeiro)[n] for n in nomes()] == [lanes(segundo)[n] for n in outros_nomes]
    # perde quem entrou depois
    assert [lanes(primeiro)[n] for n in nomes()[:2]] == ["mid", "mid"]


async def test_a_ordem_de_leitura_nao_muda_o_resultado() -> None:
    dado = random.Random(7)
    gente = [f"João Ávila{i}#BR1" for i in range(10)]
    for _ in range(20):
        mmrs, pedidos, historico = _sortear(dado)
        direto = await formar(gente, mmrs, pedidos, historico)
        trocado = await formar(gente, mmrs, pedidos, historico, embaralhar=dado)

        assert lanes(direto) == lanes(trocado)
        assert {p["summonerName"]: p["team"] for p in direto} == {
            p["summonerName"]: p["team"] for p in trocado
        }


async def test_nome_decomposto_na_fila_continua_sendo_a_mesma_pessoa() -> None:
    decompostos = [f"Joa\u0303o{i}#BR1" for i in range(10)]
    compostos = [unicodedata.normalize("NFC", n) for n in decompostos]
    pedidos = [(ROTAS[i % 5], ROTAS[(i + 1) % 5]) for i in range(10)]
    servico = MatchmakingService(
        _Jogadores([Player(id=i + 1, summoner_name=n, custom_mmr=1200) for i, n in enumerate(compostos)]),
        _Partidas({}),
    )

    partida = await servico.create_match(compostos, queue_players=_fila(decompostos, pedidos))

    assert [p["laneBadge"] for p in partida.participants_data] == ["primary"] * 10


@pytest.mark.parametrize("pedido,lane,selo", [
    (("fill", "fill"), "top", "primary"),
    (("fill", "mid"), "top", "primary"),
    (("mid", "fill"), "top", "secondary"),
    (("mid", "fill"), "mid", "primary"),
    (("adc", "top"), "bot", "primary"),
    (("top", "bot"), "adc", "secondary"),
    (("top", "mid"), "support", "autofill"),
])
def test_selo(pedido: tuple[str, str], lane: str, selo: str) -> None:
    from app.domain.enums.lane import lane_badge

    assert lane_badge(lane, *pedido) == selo


def test_selo_sem_pedido_conhecido_nao_e_inventado() -> None:
    from app.domain.enums.lane import lane_badge

    assert lane_badge("top", None, None) is None


def test_bot_e_adc_e_posicao_desconhecida_e_recusada() -> None:
    assert Lane.parse("bot") is Lane.ADC
    assert Lane.parse(" MID ") is Lane.MID
    assert Lane.parse("") is Lane.FILL
    with pytest.raises(ValueError, match="Posição desconhecida"):
        Lane.parse("meio")


def test_e451_mmr_zero_nao_vira_o_elo_da_riot() -> None:
    jogador = Player(summoner_name="Zero#BR1", custom_mmr=0, current_mmr=1500)

    assert MatchmakingService._build_mmr_map(None, [jogador]) == {"zero#br1": 0}
