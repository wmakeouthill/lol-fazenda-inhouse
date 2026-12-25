"""
Matchmaking Service

Serviço de criação de partidas balanceadas.
Faz o balanceamento de times baseado em MMR/skill dos jogadores.
"""

from dataclasses import dataclass
from typing import Optional

from app.domain.entities.match import Match
from app.domain.entities.player import Player
from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.lane import Lane
from app.domain.enums.match_status import MatchStatus
from app.domain.enums.player_state import PlayerState
from app.domain.exceptions import ValidationError
from app.domain.repositories.match_repository import MatchRepository
from app.domain.repositories.player_repository import PlayerRepository
from app.domain.schemas.unified_match_data_mapper import UnifiedMatchDataMapper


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
        queue_players: Optional[list[QueuePlayer]] = None,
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
        queue_players_by_name = {
            qp.summoner_name.lower(): qp for qp in (queue_players or [])
        }
        mmr_by_name = self._build_mmr_map(players, queue_players_by_name)
        lane_preferences = self._build_lane_preferences(queue_players_by_name)

        result = self._balance_teams(
            players,
            mmr_by_name=mmr_by_name,
            lane_preferences=lane_preferences,
        )

        team1_players = [
            result.blue_team.top,
            result.blue_team.jungle,
            result.blue_team.mid,
            result.blue_team.adc,
            result.blue_team.support,
        ]
        team2_players = [
            result.red_team.top,
            result.red_team.jungle,
            result.red_team.mid,
            result.red_team.adc,
            result.red_team.support,
        ]

        participants_data = self._build_participants_data(
            team1_players,
            team2_players,
            players,
            queue_players_by_name,
            mmr_by_name,
        )

        average_mmr_team1 = self._calculate_average_mmr(team1_players, mmr_by_name)
        average_mmr_team2 = self._calculate_average_mmr(team2_players, mmr_by_name)
        
        # Cria a partida
        match = Match(
            status=MatchStatus.ACCEPTING.value,
            team1_players_json=team1_players,
            team2_players_json=team2_players,
            average_mmr_team1=average_mmr_team1,
            average_mmr_team2=average_mmr_team2,
            participants_data=participants_data,
        )
        
        # Salva no banco
        saved_match = await self._match_repo.add(match)

        team1_entities = self._select_players(players, team1_players)
        team2_entities = self._select_players(players, team2_players)

        unified_match = UnifiedMatchDataMapper.to_unified_dto(
            saved_match,
            team1_entities,
            team2_entities,
            phase="match_found",
        )
        pick_ban_data = unified_match.to_json_dict()
        UnifiedMatchDataMapper._add_legacy_team_arrays(pick_ban_data)
        saved_match.pick_ban_data = pick_ban_data
        saved_match = await self._match_repo.update(saved_match)
        
        # Atualiza estado dos jogadores
        await self._player_repo.bulk_update_state(
            summoner_names,
            PlayerState.ACCEPTING_MATCH,
        )
        
        return saved_match
    
    def _balance_teams(
        self,
        players: list[Player],
        mmr_by_name: Optional[dict[str, int]] = None,
        lane_preferences: Optional[dict[str, list[Lane]]] = None,
    ) -> MatchmakingResult:
        """
        Balanceia os jogadores em dois times.
        
        Algoritmo simples:
        1. Ordena jogadores por MMR (wins / total)
        2. Distribui alternadamente (snake draft)
        3. Atribui lanes baseado em preferências
        
        Para uma versão mais sofisticada, usar algoritmo de otimização.
        """
        # Ordena por MMR (descendente)
        sorted_players = sorted(
            players,
            key=lambda p: self._resolve_mmr_value(p, mmr_by_name),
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
        blue_assignment = self._assign_lanes(
            blue_team,
            lane_preferences=lane_preferences,
            mmr_by_name=mmr_by_name,
        )
        red_assignment = self._assign_lanes(
            red_team,
            lane_preferences=lane_preferences,
            mmr_by_name=mmr_by_name,
        )
        
        return MatchmakingResult(
            blue_team=blue_assignment,
            red_team=red_assignment,
        )
    
    def _assign_lanes(
        self,
        players: list[Player],
        lane_preferences: Optional[dict[str, list[Lane]]] = None,
        mmr_by_name: Optional[dict[str, int]] = None,
    ) -> TeamAssignment:
        """
        Atribui lanes para os jogadores de um time.
        
        Resolve disputa por lane usando prioridade de maior MMR:
        1. Tenta lane primária
        2. Se indisponível, tenta lane secundária
        3. Se ambas indisponíveis, cai em autofill
        """
        lanes = [Lane.TOP, Lane.JUNGLE, Lane.MID, Lane.ADC, Lane.SUPPORT]

        preferences: dict[str, list[Lane]] = {}
        for player in players:
            lower_name = player.summoner_name.lower()
            if lane_preferences and lower_name in lane_preferences:
                preferences[player.summoner_name] = lane_preferences[lower_name]
            else:
                preferences[player.summoner_name] = self._extract_lane_preferences(player)

        assignments: dict[Lane, str] = {}
        autofill_players: list[Player] = []

        players_by_priority = sorted(
            players,
            key=lambda player: (
                self._resolve_mmr_value(player, mmr_by_name),
                player.summoner_name.lower(),
            ),
            reverse=True,
        )

        for player in players_by_priority:
            player_preferences = preferences.get(player.summoner_name, [])
            primary_lane = player_preferences[0] if player_preferences else None
            secondary_lane = (
                player_preferences[1] if len(player_preferences) > 1 else None
            )

            chosen_lane = None
            for preferred_lane in (primary_lane, secondary_lane):
                if preferred_lane and preferred_lane not in assignments:
                    chosen_lane = preferred_lane
                    break

            if chosen_lane is None:
                autofill_players.append(player)
                continue

            assignments[chosen_lane] = player.summoner_name

        remaining_lanes = [lane for lane in lanes if lane not in assignments]
        for player, lane in zip(autofill_players, remaining_lanes):
            assignments[lane] = player.summoner_name
        
        return TeamAssignment(
            top=assignments[Lane.TOP],
            jungle=assignments[Lane.JUNGLE],
            mid=assignments[Lane.MID],
            adc=assignments[Lane.ADC],
            support=assignments[Lane.SUPPORT],
        )

    def _build_lane_preferences(
        self,
        queue_players_by_name: dict[str, QueuePlayer],
    ) -> dict[str, list[Lane]]:
        preferences: dict[str, list[Lane]] = {}
        for name, queue_player in queue_players_by_name.items():
            lanes: list[Lane] = []
            for lane_value in [queue_player.primary_lane, queue_player.secondary_lane]:
                try:
                    lane = Lane(str(lane_value).lower())
                except ValueError:
                    continue
                if lane != Lane.FILL and lane not in lanes:
                    lanes.append(lane)
            preferences[name] = lanes
        return preferences

    def _build_mmr_map(
        self,
        players: list[Player],
        queue_players_by_name: dict[str, QueuePlayer],
    ) -> dict[str, int]:
        mmr_map: dict[str, int] = {}
        for player in players:
            lower_name = player.summoner_name.lower()
            queue_player = queue_players_by_name.get(lower_name)
            if queue_player is not None:
                mmr_map[lower_name] = int(queue_player.custom_mmr)
            else:
                mmr_map[lower_name] = int(player.custom_mmr or player.current_mmr or 0)
        return mmr_map

    def _resolve_mmr_value(
        self,
        player: Player,
        mmr_by_name: Optional[dict[str, int]] = None,
    ) -> int:
        if not mmr_by_name:
            return int(player.custom_mmr or player.current_mmr or 0)
        return int(mmr_by_name.get(player.summoner_name.lower(), player.custom_mmr or player.current_mmr or 0))

    def _calculate_average_mmr(
        self,
        team_players: list[str],
        mmr_by_name: dict[str, int],
    ) -> int:
        if not team_players:
            return 0
        total = sum(mmr_by_name.get(name.lower(), 0) for name in team_players)
        return int(total / len(team_players))

    def _build_participants_data(
        self,
        team1_players: list[str],
        team2_players: list[str],
        players: list[Player],
        queue_players_by_name: dict[str, QueuePlayer],
        mmr_by_name: dict[str, int],
    ) -> list[dict[str, object]]:
        players_by_name = {p.summoner_name.lower(): p for p in players}
        all_players = team1_players + team2_players

        sorted_by_mmr = sorted(
            all_players,
            key=lambda name: mmr_by_name.get(name.lower(), 0),
            reverse=True,
        )
        mmr_priority = {name.lower(): index + 1 for index, name in enumerate(sorted_by_mmr)}

        assigned_lanes_team1 = {
            team1_players[0]: "top",
            team1_players[1]: "jungle",
            team1_players[2]: "mid",
            team1_players[3]: "adc",
            team1_players[4]: "support",
        }
        assigned_lanes_team2 = {
            team2_players[0]: "top",
            team2_players[1]: "jungle",
            team2_players[2]: "mid",
            team2_players[3]: "adc",
            team2_players[4]: "support",
        }
        assigned_lanes = {**assigned_lanes_team1, **assigned_lanes_team2}

        participants: list[dict[str, object]] = []
        for index, name in enumerate(all_players):
            player = players_by_name.get(name.lower())
            queue_player = queue_players_by_name.get(name.lower())

            primary_lane = (queue_player.primary_lane if queue_player else "fill")
            secondary_lane = (queue_player.secondary_lane if queue_player else "fill")
            assigned_lane = assigned_lanes.get(name, "fill")

            lane_badge = self._determine_lane_badge(
                assigned_lane,
                primary_lane=primary_lane,
                secondary_lane=secondary_lane,
            )
            is_autofill = lane_badge == "autofill"

            if queue_player is not None:
                custom_lp_value = int(queue_player.custom_lp)
            elif player is not None and player.custom_lp is not None:
                custom_lp_value = int(player.custom_lp)
            else:
                custom_lp_value = 0

            participants.append({
                "summonerName": name,
                "playerId": player.id if player else None,
                "customSessionId": queue_player.custom_session_id if queue_player else None,
                "mmr": mmr_by_name.get(name.lower(), 0),
                "customLp": custom_lp_value,
                "joinTime": (
                    queue_player.join_time.isoformat()
                    if queue_player and queue_player.join_time
                    else None
                ),
                "teamIndex": index,
                "team": 1 if index < 5 else 2,
                "primaryLane": primary_lane,
                "secondaryLane": secondary_lane,
                "assignedLane": assigned_lane,
                "isAutofill": is_autofill,
                "laneBadge": lane_badge,
                "acceptanceStatus": 0,
                "hasAccepted": False,
                "metadata": {
                    "mmrPriority": mmr_priority.get(name.lower(), 0),
                    "customSessionId": queue_player.custom_session_id if queue_player else None,
                },
            })

        return participants

    def _select_players(
        self,
        players: list[Player],
        ordered_names: list[str],
    ) -> list[Player]:
        players_by_name = {player.summoner_name.lower(): player for player in players}
        return [
            players_by_name[name.lower()]
            for name in ordered_names
            if name.lower() in players_by_name
        ]

    def _determine_lane_badge(
        self,
        assigned_lane: str,
        primary_lane: str | None = None,
        secondary_lane: str | None = None,
    ) -> str:
        if not assigned_lane or not primary_lane:
            return "autofill"

        assigned = assigned_lane.lower().strip()
        if assigned == "bot":
            assigned = "adc"

        primary = primary_lane.lower().strip()
        secondary = (secondary_lane or "").lower().strip()

        if assigned == primary:
            return "primary"
        if assigned == secondary:
            return "secondary"
        return "autofill"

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
