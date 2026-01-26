"""
Matchmaking Service

Serviço de criação de partidas balanceadas.
Faz o balanceamento de times baseado em MMR/skill dos jogadores.
"""

import random
from dataclasses import dataclass
from typing import Optional

from app.domain.entities.match import Match
from app.domain.entities.player import Player
from app.domain.enums.lane import Lane
from app.domain.enums.match_status import MatchStatus
from app.domain.enums.player_state import PlayerState
from app.domain.exceptions import ValidationError
from app.domain.repositories.match_repository import MatchRepository
from app.domain.repositories.player_repository import PlayerRepository


@dataclass
class TeamAssignment:
    """Representa a distribuição de jogadores em um time."""
    
    top: str
    jungle: str
    mid: str
    adc: str
    support: str
    
    @property
    def members(self) -> list[str]:
        """Lista de membros do time."""
        return [self.top, self.jungle, self.mid, self.adc, self.support]


@dataclass
class MatchmakingResult:
    """Resultado do matchmaking."""
    
    blue_team: TeamAssignment
    red_team: TeamAssignment
    match_id: Optional[int] = None


class MatchmakingService:
    """
    Serviço de matchmaking.
    
    Responsável por:
    - Criar times balanceados
    - Distribuir jogadores por lanes
    - Criar a partida no banco
    """
    
    TEAM_SIZE = 5
    TOTAL_PLAYERS = 10
    
    def __init__(
        self,
        player_repo: PlayerRepository,
        match_repo: MatchRepository,
    ):
        self._player_repo = player_repo
        self._match_repo = match_repo
    
    async def create_match(
        self,
        summoner_names: list[str],
    ) -> Match:
        """
        Cria uma partida com os jogadores fornecidos.
        
        Args:
            summoner_names: Lista de 10 nomes de invocadores
            
        Returns:
            Match criada
            
        Raises:
            ValidationError: Se não houver 10 jogadores
        """
        if len(summoner_names) != self.TOTAL_PLAYERS:
            raise ValidationError(
                f"São necessários {self.TOTAL_PLAYERS} jogadores, "
                f"foram fornecidos {len(summoner_names)}"
            )
        
        # Busca dados dos jogadores
        players = []
        for name in summoner_names:
            player = await self._player_repo.get_by_summoner_name(name)
            if player:
                players.append(player)
        
        if len(players) != self.TOTAL_PLAYERS:
            raise ValidationError(
                f"Nem todos os jogadores foram encontrados. "
                f"Encontrados: {len(players)}"
            )
        
        # Faz o balanceamento
        result = self._balance_teams(players)
        
        # Cria a partida
        match = Match(
            status=MatchStatus.PENDING,
            # Time azul
            team1_top=result.blue_team.top,
            team1_jungle=result.blue_team.jungle,
            team1_mid=result.blue_team.mid,
            team1_adc=result.blue_team.adc,
            team1_support=result.blue_team.support,
            # Time vermelho
            team2_top=result.red_team.top,
            team2_jungle=result.red_team.jungle,
            team2_mid=result.red_team.mid,
            team2_adc=result.red_team.adc,
            team2_support=result.red_team.support,
        )
        
        # Salva no banco
        saved_match = await self._match_repo.add(match)
        
        # Atualiza estado dos jogadores
        await self._player_repo.bulk_update_state(
            summoner_names,
            PlayerState.ACCEPTING_MATCH,
        )
        
        return saved_match
    
    def _balance_teams(self, players: list[Player]) -> MatchmakingResult:
        """
        Balanceia os jogadores em dois times.
        
        Algoritmo simples:
        1. Ordena jogadores por MMR (wins / total)
        2. Distribui alternadamente (snake draft)
        3. Atribui lanes baseado em preferências
        
        Para uma versão mais sofisticada, usar algoritmo de otimização.
        """
        # Ordena por win rate (descendente)
        sorted_players = sorted(
            players,
            key=lambda p: p.win_rate if p.win_rate else 0.5,
            reverse=True,
        )
        
        # Snake draft: 1,2,2,1,1,2,2,1,1,2
        blue_team: list[Player] = []
        red_team: list[Player] = []
        
        for i, player in enumerate(sorted_players):
            # Snake pattern
            if i % 4 < 2:
                if i % 2 == 0:
                    blue_team.append(player)
                else:
                    red_team.append(player)
            else:
                if i % 2 == 0:
                    red_team.append(player)
                else:
                    blue_team.append(player)
        
        # Distribui lanes
        blue_assignment = self._assign_lanes(blue_team)
        red_assignment = self._assign_lanes(red_team)
        
        return MatchmakingResult(
            blue_team=blue_assignment,
            red_team=red_assignment,
        )
    
    def _assign_lanes(self, players: list[Player]) -> TeamAssignment:
        """
        Atribui lanes para os jogadores de um time.
        
        Prioriza preferências de lane quando disponíveis e
        completa de forma aleatória se necessário.
        """
        lanes = [Lane.TOP, Lane.JUNGLE, Lane.MID, Lane.ADC, Lane.SUPPORT]

        preferences = {
            player.summoner_name: self._extract_lane_preferences(player)
            for player in players
        }

        available = list(players)
        assignments: dict[Lane, str] = {}

        for lane in lanes:
            preferred_primary = [
                p for p in available
                if preferences.get(p.summoner_name)
                and preferences[p.summoner_name][0] == lane
            ]
            preferred_secondary = [
                p for p in available
                if preferences.get(p.summoner_name)
                and lane in preferences[p.summoner_name]
            ]
            candidates = preferred_primary or preferred_secondary or available
            chosen = random.choice(candidates)
            assignments[lane] = chosen.summoner_name
            available.remove(chosen)
        
        return TeamAssignment(
            top=assignments[Lane.TOP],
            jungle=assignments[Lane.JUNGLE],
            mid=assignments[Lane.MID],
            adc=assignments[Lane.ADC],
            support=assignments[Lane.SUPPORT],
        )

    def _extract_lane_preferences(self, player: Player) -> list[Lane]:
        """Extrai preferências de lane do jogador quando disponíveis."""
        preferences: list[Lane] = []

        stats = player.player_stats_draft or []
        for entry in stats:
            lane_value = entry.get("lane") or entry.get("role")
            if not lane_value:
                continue
            try:
                lane = Lane(str(lane_value).lower())
            except ValueError:
                continue
            if lane not in preferences and lane != Lane.FILL:
                preferences.append(lane)
            if len(preferences) >= 2:
                break

        return preferences
    
    async def force_create_match(
        self,
        blue_team: TeamAssignment,
        red_team: TeamAssignment,
    ) -> Match:
        """
        Cria partida com times pré-definidos (admin).
        
        Args:
            blue_team: Distribuição do time azul
            red_team: Distribuição do time vermelho
            
        Returns:
            Match criada
        """
        # Valida que todos os jogadores existem
        all_names = blue_team.members + red_team.members
        
        for name in all_names:
            exists = await self._player_repo.exists_by_summoner_name(name)
            if not exists:
                raise ValidationError(f"Jogador não encontrado: {name}")
        
        # Cria a partida
        match = Match(
            status=MatchStatus.PENDING,
            team1_top=blue_team.top,
            team1_jungle=blue_team.jungle,
            team1_mid=blue_team.mid,
            team1_adc=blue_team.adc,
            team1_support=blue_team.support,
            team2_top=red_team.top,
            team2_jungle=red_team.jungle,
            team2_mid=red_team.mid,
            team2_adc=red_team.adc,
            team2_support=red_team.support,
        )
        
        return await self._match_repo.add(match)
