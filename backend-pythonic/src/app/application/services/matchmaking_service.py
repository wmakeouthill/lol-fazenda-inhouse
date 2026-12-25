"""
Matchmaking Service

Serviço de criação de partidas balanceadas.
Faz o balanceamento de times baseado em MMR/skill dos jogadores.
"""

from dataclasses import dataclass
from typing import Optional

from app.domain.names import normalize_identity
from app.domain.entities.match import Match
from app.domain.entities.player import Player
from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.lane import Lane, lane_badge
from app.domain.enums.match_status import MatchStatus
from app.domain.enums.player_state import PlayerState
from app.domain.exceptions import ValidationError
from app.domain.repositories.match_repository import MatchRepository
from app.domain.repositories.player_repository import PlayerRepository
from app.domain.schemas.unified_match_data_mapper import UnifiedMatchDataMapper

# divisão de lanes (spec matchmaking-draft-confiavel, "Divisão de lanes"): pesos e limite só aqui
BALANCE_SLACK_MMR = 100  # quanto a diferença de MMR médio pode passar da menor possível
ROTATION_MATCHES = 5
BADGE_CREDIT = {"autofill": 2, "secondary": 1}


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
        teams: Optional[MatchmakingResult] = None,
    ) -> Match:
        """
        Cria uma partida com os jogadores fornecidos.
        
        Args:
            summoner_names: Lista de 10 nomes de invocadores
            queue_players: Vagas na fila, com as lanes pedidas e a ordem de entrada
            teams: Times e lanes já decididos (criação forçada pelo administrador)
            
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
        
        queue_players_by_name = {
            normalize_identity(qp.summoner_name): qp for qp in (queue_players or [])
        }
        mmr_by_name = self._build_mmr_map(players)

        result = teams
        if result is None:
            # a ordem da fila decide empates, não a ordem em que os dados foram lidos
            queue_order = sorted(queue_players or [], key=lambda qp: (qp.join_time, qp.id))
            position = {
                normalize_identity(qp.summoner_name): i for i, qp in enumerate(queue_order)
            }
            players.sort(
                key=lambda p: position.get(normalize_identity(p.summoner_name), len(position))
            )
            preferences = {
                name: (qp.primary_lane or "fill", qp.secondary_lane or "fill")
                for name, qp in queue_players_by_name.items()
            }
            result = self._balance_teams(
                players,
                mmr_by_name,
                preferences,
                await self._rotation_credit(players),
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
    
    async def _rotation_credit(self, players: list[Player]) -> dict[int, int]:
        """Quanto cada um já cedeu nas últimas partidas que começaram: a mais recente pesa mais."""
        history = await self._match_repo.get_recent_lanes(
            [player.id for player in players], ROTATION_MATCHES
        )
        return {
            player_id: sum(
                (ROTATION_MATCHES - age) * BADGE_CREDIT.get(lane_badge(*entry), 0)
                for age, entry in enumerate(entries)
            )
            for player_id, entries in history.items()
        }

    def _balance_teams(
        self,
        players: list[Player],
        mmr_by_name: dict[str, int],
        preferences: dict[str, tuple[str, str]],
        credit: dict[int, int],
    ) -> MatchmakingResult:
        """
        Times e lanes escolhidos juntos (E327). `players` vem na ordem da fila.

        Vale a divisão com diferença de MMR médio até BALANCE_SLACK_MMR acima da menor possível;
        entre elas: menos autofill, mais gente na 1ª lane, rodízio, times mais equilibrados.
        """
        names = [normalize_identity(player.summoner_name) for player in players]
        mmr = [mmr_by_name[name] for name in names]
        count = len(players)
        # do mais protegido ao menos: quem tem mais crédito; empate, quem entrou antes (E329)
        protection = sorted(range(count), key=lambda i: (-credit.get(players[i].id, 0), i))
        bit = {index: 1 << (count - 1 - rank) for rank, index in enumerate(protection)}

        def cost(index: int, lane: str) -> int:
            # um inteiro que se compara na ordem da regra: autofills, fora da 1ª, quem caiu no
            # autofill, quem ficou na 2ª (quatro campos que somam sem transbordar)
            badge = lane_badge(lane, *preferences.get(names[index], ("fill", "fill")))
            if badge == "primary":
                return 0
            if badge == "secondary":
                return (1 << 20) + bit[index]
            return (1 << 24) + (1 << 20) + (bit[index] << count)

        # melhor arrumação de todos os times possíveis de uma vez, lane por lane:
        # quem já tem lane (máscara) -> (custo, jogador de cada lane)
        best: dict[int, tuple[int, tuple[int, ...]]] = {0: (0, ())}
        for lane in Lane.get_main_lanes():
            price = [cost(index, lane.value) for index in range(count)]
            step: dict[int, tuple[int, tuple[int, ...]]] = {}
            for taken, (total, chosen) in best.items():
                for index in range(count):
                    if taken & (1 << index):
                        continue
                    team = taken | (1 << index)
                    value = total + price[index]
                    if team not in step or value < step[team][0]:
                        step[team] = (value, (*chosen, index))
            best = step

        splits = []
        for blue, (blue_cost, blue_team) in best.items():
            if not blue & 1:  # o primeiro da fila fica no azul: cada divisão conta uma vez
                continue
            red_cost, red_team = best[(1 << count) - 1 - blue]
            gap = abs(2 * sum(mmr[i] for i in blue_team) - sum(mmr))  # diferença das somas
            splits.append((blue_cost + red_cost, gap, blue, blue_team, red_team))
        limit = min(split[1] for split in splits) + BALANCE_SLACK_MMR * self.TEAM_SIZE
        *_, blue_team, red_team = min(split for split in splits if split[1] <= limit)

        return MatchmakingResult(
            blue_team=TeamAssignment(*(players[i].summoner_name for i in blue_team)),
            red_team=TeamAssignment(*(players[i].summoner_name for i in red_team)),
        )

    def _build_mmr_map(self, players: list[Player]) -> dict[str, int]:
        # MMR de agora, não o copiado ao entrar na fila: o elo pode ter chegado depois (E230)
        return {
            normalize_identity(player.summoner_name): int(
                player.custom_mmr if player.custom_mmr is not None else player.current_mmr or 0
            )
            for player in players
        }

    def _calculate_average_mmr(
        self,
        team_players: list[str],
        mmr_by_name: dict[str, int],
    ) -> int:
        if not team_players:
            return 0
        total = sum(mmr_by_name.get(normalize_identity(name), 0) for name in team_players)
        return int(total / len(team_players))

    def _build_participants_data(
        self,
        team1_players: list[str],
        team2_players: list[str],
        players: list[Player],
        queue_players_by_name: dict[str, QueuePlayer],
        mmr_by_name: dict[str, int],
    ) -> list[dict[str, object]]:
        players_by_name = {normalize_identity(p.summoner_name): p for p in players}
        all_players = team1_players + team2_players

        sorted_by_mmr = sorted(
            all_players,
            key=lambda name: mmr_by_name.get(normalize_identity(name), 0),
            reverse=True,
        )
        mmr_priority = {normalize_identity(name): index + 1 for index, name in enumerate(sorted_by_mmr)}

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
            player = players_by_name.get(normalize_identity(name))
            queue_player = queue_players_by_name.get(normalize_identity(name))

            primary_lane = (queue_player.primary_lane if queue_player else "fill")
            secondary_lane = (queue_player.secondary_lane if queue_player else "fill")
            assigned_lane = assigned_lanes.get(name, "fill")

            badge = lane_badge(assigned_lane, primary_lane, secondary_lane)
            is_autofill = badge == "autofill"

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
                "mmr": mmr_by_name.get(normalize_identity(name), 0),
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
                "laneBadge": badge,
                "acceptanceStatus": 0,
                "hasAccepted": False,
                "metadata": {
                    "mmrPriority": mmr_priority.get(normalize_identity(name), 0),
                    "customSessionId": queue_player.custom_session_id if queue_player else None,
                },
            })

        return participants

    def _select_players(
        self,
        players: list[Player],
        ordered_names: list[str],
    ) -> list[Player]:
        players_by_name = {normalize_identity(player.summoner_name): player for player in players}
        return [
            players_by_name[normalize_identity(name)]
            for name in ordered_names
            if normalize_identity(name) in players_by_name
        ]
