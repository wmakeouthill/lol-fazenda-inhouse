from app.application.services.lp_calculation_service import LpCalculationService
from app.domain.entities.player import Player


def test_e451_mmr_zero_nao_vira_o_padrao_na_conta_do_lp() -> None:
    conta = LpCalculationService()
    jogador = Player(summoner_name="Zero#BR1", custom_mmr=0, custom_lp=0)

    resultado = conta.calculate_player_result(jogador, 1200, won=True)

    assert resultado.lp_change == conta.calculate_lp_change(0, 1200, True)
    assert conta._calculate_team_avg_mmr([jogador]) == 0
