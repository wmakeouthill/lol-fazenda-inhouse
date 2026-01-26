"""
LP Calculation Service

Serviço de cálculo de LP/MMR usando sistema ELO.
Equivalente ao LpCalculationService do Java.
"""

from dataclasses import dataclass
from typing import Optional

from app.domain.entities.player import Player
from app.domain.enums.team_side import TeamSide


@dataclass(frozen=True)
class LpChangeResult:
    """Resultado do cálculo de LP para um jogador."""
    
    summoner_name: str
    old_lp: int
    new_lp: int
    lp_change: int
    old_mmr: int
    new_mmr: int
    mmr_change: int
    won: bool
    
    @property
    def is_positive(self) -> bool:
        return self.lp_change > 0


@dataclass
class TeamLpResult:
    """Resultado de LP para um time inteiro."""
    
    team: TeamSide
    won: bool
    players: list[LpChangeResult]
    avg_lp_change: float
    
    @property
    def total_lp_change(self) -> int:
        return sum(p.lp_change for p in self.players)


@dataclass
class MatchLpResult:
    """Resultado de LP para uma partida completa."""
    
    match_id: int
    winner: TeamSide
    blue_team: TeamLpResult
    red_team: TeamLpResult


class LpCalculationService:
    """
    Serviço de cálculo de LP/MMR.
    
    Usa sistema ELO com K-Factor configurável.
    
    Fórmulas:
    - Expected Score: E = 1 / (1 + 10^((opponent_mmr - player_mmr) / 400))
    - LP Change: Δ = K * (actual - expected)
    """
    
    # Constantes
    DEFAULT_K_FACTOR = 32
    DEFAULT_LP = 1000
    DEFAULT_MMR = 1200
    
    # Fatores de ajuste
    WIN_SCORE = 1.0
    LOSS_SCORE = 0.0
    
    # Limites
    MIN_LP_CHANGE = 5
    MAX_LP_CHANGE = 50
    MIN_LP = 0
    
    def __init__(
        self,
        k_factor: int = DEFAULT_K_FACTOR,
        min_lp_change: int = MIN_LP_CHANGE,
        max_lp_change: int = MAX_LP_CHANGE,
    ):
        self._k_factor = k_factor
        self._min_lp_change = min_lp_change
        self._max_lp_change = max_lp_change
    
    def calculate_expected_score(
        self,
        player_mmr: float,
        opponent_mmr: float,
    ) -> float:
        """
        Calcula score esperado usando fórmula ELO.
        
        Args:
            player_mmr: MMR do jogador
            opponent_mmr: MMR médio do time adversário
        
        Returns:
            Score esperado entre 0 e 1
        """
        exponent = (opponent_mmr - player_mmr) / 400.0
        return 1.0 / (1.0 + pow(10, exponent))
    
    def calculate_lp_change(
        self,
        player_mmr: float,
        opponent_avg_mmr: float,
        won: bool,
        k_factor: Optional[int] = None,
    ) -> int:
        """
        Calcula mudança de LP baseado no resultado.
        
        Args:
            player_mmr: MMR do jogador
            opponent_avg_mmr: MMR médio do time adversário
            won: Se o jogador venceu
            k_factor: K-Factor customizado (opcional)
        
        Returns:
            Mudança de LP (positivo ou negativo)
        """
        k = k_factor or self._k_factor
        
        expected = self.calculate_expected_score(player_mmr, opponent_avg_mmr)
        actual = self.WIN_SCORE if won else self.LOSS_SCORE
        
        # Cálculo base
        raw_change = k * (actual - expected)
        
        # Aplica limites
        if raw_change > 0:
            change = max(self._min_lp_change, min(self._max_lp_change, int(raw_change)))
        else:
            change = min(-self._min_lp_change, max(-self._max_lp_change, int(raw_change)))
        
        return change
    
    def calculate_mmr_change(
        self,
        player_mmr: float,
        opponent_avg_mmr: float,
        won: bool,
    ) -> int:
        """
        Calcula mudança de MMR.
        
        MMR muda de forma similar ao LP, mas geralmente mais suave.
        """
        # MMR usa K-Factor menor para ser mais estável
        mmr_k_factor = int(self._k_factor * 0.75)
        return self.calculate_lp_change(
            player_mmr, opponent_avg_mmr, won, k_factor=mmr_k_factor
        )
    
    def calculate_player_result(
        self,
        player: Player,
        opponent_avg_mmr: int,
        won: bool,
    ) -> LpChangeResult:
        """
        Calcula resultado completo para um jogador.
        
        Args:
            player: Entidade do jogador
            opponent_avg_mmr: MMR médio do time adversário
            won: Se venceu
        
        Returns:
            Resultado com LP e MMR antigos e novos
        """
        old_lp = player.custom_lp or self.DEFAULT_LP
        old_mmr = player.custom_mmr or self.DEFAULT_MMR
        
        lp_change = self.calculate_lp_change(old_mmr, opponent_avg_mmr, won)
        mmr_change = self.calculate_mmr_change(old_mmr, opponent_avg_mmr, won)
        
        new_lp = max(self.MIN_LP, old_lp + lp_change)
        new_mmr = old_mmr + mmr_change
        
        return LpChangeResult(
            summoner_name=player.summoner_name,
            old_lp=old_lp,
            new_lp=new_lp,
            lp_change=lp_change,
            old_mmr=old_mmr,
            new_mmr=new_mmr,
            mmr_change=mmr_change,
            won=won,
        )
    
    def calculate_match_results(
        self,
        match_id: int,
        blue_team: list[Player],
        red_team: list[Player],
        winner: TeamSide,
    ) -> MatchLpResult:
        """
        Calcula resultados de LP para todos os jogadores de uma partida.
        
        Args:
            match_id: ID da partida
            blue_team: Jogadores do time azul
            red_team: Jogadores do time vermelho
            winner: Time vencedor
        
        Returns:
            Resultado completo da partida
        """
        # Calcula MMR médio de cada time
        blue_avg_mmr = self._calculate_team_avg_mmr(blue_team)
        red_avg_mmr = self._calculate_team_avg_mmr(red_team)
        
        # Calcula resultados individuais
        blue_won = winner == TeamSide.BLUE
        
        blue_results = [
            self.calculate_player_result(p, red_avg_mmr, blue_won)
            for p in blue_team
        ]
        
        red_results = [
            self.calculate_player_result(p, blue_avg_mmr, not blue_won)
            for p in red_team
        ]
        
        # Monta resultado dos times
        blue_team_result = TeamLpResult(
            team=TeamSide.BLUE,
            won=blue_won,
            players=blue_results,
            avg_lp_change=sum(r.lp_change for r in blue_results) / len(blue_results),
        )
        
        red_team_result = TeamLpResult(
            team=TeamSide.RED,
            won=not blue_won,
            players=red_results,
            avg_lp_change=sum(r.lp_change for r in red_results) / len(red_results),
        )
        
        return MatchLpResult(
            match_id=match_id,
            winner=winner,
            blue_team=blue_team_result,
            red_team=red_team_result,
        )
    
    def recalculate_all_lp(
        self,
        players: list[Player],
        matches: list[dict],  # [{winner: TeamSide, blue_team: [names], red_team: [names]}]
    ) -> dict[str, int]:
        """
        Recalcula LP de todos os jogadores baseado no histórico.
        
        Útil para recalibração do sistema.
        
        Args:
            players: Lista de jogadores
            matches: Histórico de partidas ordenado
        
        Returns:
            Dicionário {summoner_name: new_lp}
        """
        # Inicializa todos com LP padrão
        lp_map = {p.summoner_name: self.DEFAULT_LP for p in players}
        mmr_map = {p.summoner_name: self.DEFAULT_MMR for p in players}
        
        # Mapeia jogadores por nome
        # Processa cada partida em ordem
        for match in matches:
            winner = match["winner"]
            blue_names = match["blue_team"]
            red_names = match["red_team"]
            
            # Calcula MMR médio
            blue_avg_mmr = sum(mmr_map.get(n, self.DEFAULT_MMR) for n in blue_names) / len(blue_names)
            red_avg_mmr = sum(mmr_map.get(n, self.DEFAULT_MMR) for n in red_names) / len(red_names)
            
            blue_won = winner == TeamSide.BLUE
            
            # Atualiza LP/MMR de cada jogador
            for name in blue_names:
                lp_change = self.calculate_lp_change(mmr_map[name], red_avg_mmr, blue_won)
                mmr_change = self.calculate_mmr_change(mmr_map[name], red_avg_mmr, blue_won)
                lp_map[name] = max(self.MIN_LP, lp_map[name] + lp_change)
                mmr_map[name] += mmr_change
            
            for name in red_names:
                lp_change = self.calculate_lp_change(mmr_map[name], blue_avg_mmr, not blue_won)
                mmr_change = self.calculate_mmr_change(mmr_map[name], blue_avg_mmr, not blue_won)
                lp_map[name] = max(self.MIN_LP, lp_map[name] + lp_change)
                mmr_map[name] += mmr_change
        
        return lp_map
    
    def _calculate_team_avg_mmr(self, players: list[Player]) -> int:
        """Calcula MMR médio de um time."""
        if not players:
            return self.DEFAULT_MMR
        
        total = sum(p.custom_mmr or self.DEFAULT_MMR for p in players)
        return int(total / len(players))


# Factory function para dependency injection
_lp_service: Optional[LpCalculationService] = None


def get_lp_calculation_service() -> LpCalculationService:
    """Retorna instância singleton do LpCalculationService."""
    global _lp_service
    if _lp_service is None:
        _lp_service = LpCalculationService()
    return _lp_service
