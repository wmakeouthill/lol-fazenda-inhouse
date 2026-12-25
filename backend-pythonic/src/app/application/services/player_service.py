"""
Player Service

Serviço de gerenciamento de jogadores.
"""

from typing import Optional, Sequence

from app.domain.entities.player import Player
from app.domain.enums.player_state import PlayerState
from app.domain.exceptions import (
    PlayerAlreadyExistsError,
    PlayerNotFoundError,
)
from app.domain.repositories.player_repository import PlayerRepository
from app.domain.schemas.custom_rank import resolve_custom_rank_fields
from app.domain.schemas.player_schema import (
    PlayerCreate,
    PlayerLeaderboardEntry,
    PlayerResponse,
    PlayerStatsResponse,
    PlayerUpdate,
)


class PlayerService:
    """
    Serviço de gerenciamento de jogadores.
    
    Responsável por:
    - CRUD de jogadores
    - Estatísticas
    - Rankings
    """
    
    def __init__(self, player_repo: PlayerRepository):
        self._player_repo = player_repo
    
    async def create(self, data: PlayerCreate) -> PlayerResponse:
        """
        Cria um novo jogador.
        
        Raises:
            PlayerAlreadyExistsError: Jogador já existe
        """
        # Verifica se já existe
        if await self._player_repo.exists_by_summoner_name(data.summoner_name):
            raise PlayerAlreadyExistsError(data.summoner_name)
        
        # Cria entidade
        player = Player(
            summoner_name=data.summoner_name,
            summoner_id=data.summoner_id,
            puuid=data.puuid,
            region=data.region,
            profile_icon_url=data.profile_icon_url,
            state=PlayerState.IDLE.value,
        )
        
        # Salva
        saved = await self._player_repo.add(player)
        
        return self._to_response(saved)
    
    async def get_by_summoner_name(
        self,
        summoner_name: str,
    ) -> PlayerResponse:
        """
        Busca jogador pelo nome.
        
        Raises:
            PlayerNotFoundError: Jogador não encontrado
        """
        player = await self._player_repo.get_by_summoner_name(summoner_name)
        
        if not player:
            raise PlayerNotFoundError(summoner_name)
        
        return self._to_response(player)
    
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 50,
        active_only: bool = True,
    ) -> list[PlayerResponse]:
        """Lista jogadores com paginação."""
        if active_only:
            players = await self._player_repo.get_active()
            # Aplica paginação manualmente
            players = list(players)[skip:skip + limit]
        else:
            players = await self._player_repo.get_all(skip=skip, limit=limit)
        
        return [self._to_response(p) for p in players]
    
    async def update(
        self,
        summoner_name: str,
        data: PlayerUpdate,
    ) -> PlayerResponse:
        """
        Atualiza dados do jogador.
        
        Raises:
            PlayerNotFoundError: Jogador não encontrado
        """
        player = await self._player_repo.get_by_summoner_name(summoner_name)
        
        if not player:
            raise PlayerNotFoundError(summoner_name)
        
        # Atualiza campos
        if data.profile_icon_url is not None:
            player.profile_icon_url = data.profile_icon_url

        if data.current_mmr is not None:
            player.current_mmr = data.current_mmr
            player.recalculate_custom_mmr()

        if data.favorite_champion is not None:
            player.favorite_champion = data.favorite_champion

        if data.lcu_port is not None:
            player.lcu_port = data.lcu_port

        if data.lcu_protocol is not None:
            player.lcu_protocol = data.lcu_protocol

        if data.lcu_password is not None:
            player.lcu_password = data.lcu_password
        
        # Salva
        updated = await self._player_repo.update(player)
        
        return self._to_response(updated)
    
    async def create_or_update_on_login(
        self,
        summoner_name: str,
        current_mmr: Optional[int],
        summoner_id: Optional[str] = None,
        puuid: Optional[str] = None,
        profile_icon_id: Optional[int] = None,
        region: str = "br1",
    ) -> PlayerResponse:
        """
        Cria ou atualiza jogador ao fazer login via LCU.

        Equivalente ao Spring PlayerService.createOrUpdatePlayerOnLogin().
        Atualiza current_mmr, puuid, profile_icon e recalcula custom_mmr.
        `current_mmr` None é elo não lido: o salvo fica; jogador novo começa em 1200.
        """
        player = await self._player_repo.get_by_summoner_name(summoner_name)

        profile_icon_url = (
            f"https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global/default/v1/profile-icons/{profile_icon_id}.jpg"
            if profile_icon_id is not None
            else None
        )

        if player:
            if current_mmr is not None:
                player.current_mmr = current_mmr
            # Atualiza PUUID se o novo for válido (>= 50 chars = real da Riot)
            # OU se o atual for inválido/ausente e qualquer um for fornecido.
            # Nunca substitui um PUUID real (>= 50 chars) por um fake/curto.
            if puuid:
                current_puuid = player.puuid or ""
                if len(puuid) >= 50 or len(current_puuid) < 50:
                    player.puuid = puuid
            if profile_icon_url:
                player.profile_icon_url = profile_icon_url
            # Recalcula custom_mmr mantendo LP acumulado
            player.recalculate_custom_mmr()
            updated = await self._player_repo.update(player)
            return self._to_response(updated)

        # Cria novo jogador
        new_player = Player(
            summoner_name=summoner_name,
            summoner_id=summoner_id,
            puuid=puuid,
            region=region,
            profile_icon_url=profile_icon_url,
            state=PlayerState.IDLE.value,
        )
        new_player.current_mmr = current_mmr or 1200  # provisório até o primeiro elo lido
        new_player.recalculate_custom_mmr()  # o recorde nasce igual ao MMR (E295, E308)
        saved = await self._player_repo.add(new_player)
        return self._to_response(saved)

    async def get_stats(self, summoner_name: str) -> PlayerStatsResponse:
        """
        Retorna estatísticas detalhadas do jogador.
        
        Raises:
            PlayerNotFoundError: Jogador não encontrado
        """
        player = await self._player_repo.get_by_summoner_name(summoner_name)
        
        if not player:
            raise PlayerNotFoundError(summoner_name)
        
        return PlayerStatsResponse(
            player=self._to_response(player),
            recent_matches=[],
            champion_stats=[],
        )
    
    async def get_rankings(
        self,
        sort_by: str = "wins",
        limit: int = 10,
    ) -> list[PlayerLeaderboardEntry]:
        """
        Retorna ranking de jogadores.
        
        Args:
            sort_by: Campo de ordenação (wins, win_rate, kda)
            limit: Número máximo de resultados
        """
        if sort_by == "win_rate":
            players = await self._player_repo.get_top_by_win_rate(
                limit=limit,
                min_matches=10,
            )
        elif sort_by == "kda":
            players = await self._player_repo.get_top_by_wins(limit=max(limit * 2, 10))
            players = sorted(players, key=lambda p: p.kda_ratio, reverse=True)[:limit]
        elif sort_by == "matches":
            players = await self._player_repo.get_active()
            players = sorted(
                players,
                key=lambda p: p.custom_games_played,
                reverse=True,
            )[:limit]
        else:
            players = await self._player_repo.get_top_by_wins(limit=limit)
        
        return [
            PlayerLeaderboardEntry(
                position=index + 1,
                summoner_name=p.summoner_name,
                custom_lp=p.custom_lp,
                custom_mmr=p.custom_mmr,
                custom_wins=p.custom_wins,
                custom_losses=p.custom_losses,
                win_rate=p.win_rate,
                kda_ratio=p.kda_ratio,
                favorite_champion=p.favorite_champion,
                **resolve_custom_rank_fields(p.custom_mmr),
            )
            for index, p in enumerate(players)
        ]
    
    async def search(
        self,
        term: str,
        limit: int = 10,
    ) -> list[PlayerResponse]:
        """Busca jogadores por termo."""
        players = await self._player_repo.search_by_name(term, limit=limit)
        return [self._to_response(p) for p in players]
    
    async def reset_stats(self, summoner_name: str) -> PlayerResponse:
        """
        Reseta estatísticas do jogador.
        
        Raises:
            PlayerNotFoundError: Jogador não encontrado
        """
        player = await self._player_repo.get_by_summoner_name(summoner_name)
        
        if not player:
            raise PlayerNotFoundError(summoner_name)
        
        player.custom_wins = 0
        player.custom_losses = 0
        player.custom_games_played = 0
        player.custom_lp = 0
        player.custom_peak_mmr = 0
        player.recalculate_custom_mmr()
        player.avg_kills = 0.0
        player.avg_deaths = 0.0
        player.avg_assists = 0.0
        player.kda_ratio = 0.0
        
        updated = await self._player_repo.update(player)
        
        return self._to_response(updated)
    
    async def soft_delete(self, summoner_name: str) -> bool:
        """
        Remove jogador (soft delete).
        
        Raises:
            PlayerNotFoundError: Jogador não encontrado
        """
        player = await self._player_repo.get_by_summoner_name(summoner_name)
        
        if not player:
            raise PlayerNotFoundError(summoner_name)
        
        player.deleted_at = player.updated_at  # Marca como deletado
        await self._player_repo.update(player)
        
        return True
    
    def _to_response(self, player: Player) -> PlayerResponse:
        """Converte entidade para DTO de resposta."""
        return PlayerResponse(
            id=player.id or 0,
            summoner_name=player.summoner_name,
            summoner_id=player.summoner_id,
            puuid=player.puuid,
            region=player.region,
            profile_icon_url=player.profile_icon_url,
            current_mmr=player.current_mmr,
            peak_mmr=player.peak_mmr,
            games_played=player.games_played,
            wins=player.wins,
            losses=player.losses,
            custom_mmr=player.custom_mmr,
            custom_peak_mmr=player.custom_peak_mmr,
            custom_games_played=player.custom_games_played,
            custom_wins=player.custom_wins,
            custom_losses=player.custom_losses,
            custom_lp=player.custom_lp,
            avg_kills=player.avg_kills,
            avg_deaths=player.avg_deaths,
            avg_assists=player.avg_assists,
            kda_ratio=player.kda_ratio,
            favorite_champion=player.favorite_champion,
            player_stats_draft=player.player_stats_draft,
            mastery_champions=player.mastery_champions,
            win_rate=player.win_rate,
            created_at=player.created_at,
            updated_at=player.updated_at,
            **resolve_custom_rank_fields(player.custom_mmr),
        )
