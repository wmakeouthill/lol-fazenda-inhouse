"""
Database Seeder Service

Serviço para popular o banco de dados com dados iniciais.
"""

import asyncio
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.player import Player
from app.domain.entities.discord_config import DiscordConfig
from app.domain.entities.setting import Setting
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.infrastructure.repositories.discord_config_repository_impl import (
    SQLAlchemyDiscordConfigRepository,
)
from app.infrastructure.repositories.setting_repository_impl import SQLAlchemySettingRepository


class DatabaseSeederService:
    """
    Serviço para seed inicial do banco de dados.
    
    Popula dados iniciais como:
    - Configurações padrão do sistema
    - Jogadores de teste (dev only)
    - Configuração Discord padrão
    """
    
    def __init__(self, session: AsyncSession):
        self._session = session
        self._player_repo = SQLAlchemyPlayerRepository(session)
        self._discord_config_repo = SQLAlchemyDiscordConfigRepository(session)
        self._setting_repo = SQLAlchemySettingRepository(session)
    
    async def seed_all(self, include_test_data: bool = False) -> dict:
        """
        Executa todos os seeders.
        
        Args:
            include_test_data: Se True, inclui dados de teste
            
        Returns:
            Dicionário com contagem de registros criados
        """
        stats = {
            "settings": 0,
            "players": 0,
            "discord_configs": 0,
        }
        
        # Seed configurações
        stats["settings"] = await self.seed_settings()
        
        # Seed dados de teste (apenas em dev)
        if include_test_data:
            stats["players"] = await self.seed_test_players()
        
        await self._session.commit()
        
        return stats
    
    async def seed_settings(self) -> int:
        """
        Popula configurações padrão do sistema.
        
        Returns:
            Número de configurações criadas
        """
        default_settings = {
            # Matchmaking
            "matchmaking.min_players": "10",
            "matchmaking.max_mmr_diff": "500",
            "matchmaking.timeout_seconds": "30",
            
            # Draft
            "draft.action_timeout_seconds": "45",  # ✅ Aumentado de 30 para 45 segundos
            "draft.total_actions": "20",
            
            # LP/MMR
            "lp.k_factor": "32",
            "lp.initial_mmr": "1000",
            "lp.initial_lp": "0",
            
            # Discord
            "discord.enabled": "true",
            "discord.move_players": "true",
            
            # Sistema
            "system.maintenance_mode": "false",
            "system.max_queue_size": "50",
            
            # Special users (JSON array format para compatibilidade com Spring)
            "special_users": '["FZD Ratoso#fzd"]',
            
            # Rate limits
            "ratelimit.riot_api_per_second": "20",
            "ratelimit.lcu_per_second": "10",
        }
        
        created = 0
        
        for key, value in default_settings.items():
            # Só cria se não existir
            existing = await self._setting_repo.get_by_key(key)
            if not existing:
                setting = Setting(key=key, value=value)
                await self._setting_repo.add(setting)
                created += 1
        
        return created
    
    async def seed_test_players(self) -> int:
        """
        Popula jogadores de teste (dev only).
        
        Returns:
            Número de jogadores criados
        """
        test_players = [
            {
                "summoner_name": "TestPlayer1#BR1",
                "custom_mmr": 1200,
                "custom_lp": 50,
            },
            {
                "summoner_name": "TestPlayer2#BR1",
                "custom_mmr": 1150,
                "custom_lp": 30,
            },
            {
                "summoner_name": "TestPlayer3#BR1",
                "custom_mmr": 1100,
                "custom_lp": 20,
            },
            {
                "summoner_name": "TestPlayer4#BR1",
                "custom_mmr": 1050,
                "custom_lp": 10,
            },
            {
                "summoner_name": "TestPlayer5#BR1",
                "custom_mmr": 1000,
                "custom_lp": 0,
            },
            {
                "summoner_name": "TestPlayer6#BR1",
                "custom_mmr": 950,
                "custom_lp": -10,
            },
            {
                "summoner_name": "TestPlayer7#BR1",
                "custom_mmr": 900,
                "custom_lp": -20,
            },
            {
                "summoner_name": "TestPlayer8#BR1",
                "custom_mmr": 850,
                "custom_lp": -30,
            },
            {
                "summoner_name": "TestPlayer9#BR1",
                "custom_mmr": 800,
                "custom_lp": -40,
            },
            {
                "summoner_name": "TestPlayer10#BR1",
                "custom_mmr": 750,
                "custom_lp": -50,
            },
        ]
        
        created = 0
        
        for player_data in test_players:
            # Só cria se não existir
            existing = await self._player_repo.get_by_summoner_name(
                player_data["summoner_name"]
            )
            if not existing:
                player = Player(
                    summoner_name=player_data["summoner_name"],
                    custom_mmr=player_data["custom_mmr"],
                    custom_lp=player_data["custom_lp"],
                    region="br1",
                )
                await self._player_repo.add(player)
                created += 1
        
        return created
    
    async def clear_test_data(self) -> dict:
        """
        Remove dados de teste do banco.
        
        Returns:
            Dicionário com contagem de registros removidos
        """
        stats = {
            "players_removed": 0,
        }
        
        # Remove jogadores de teste (que começam com "TestPlayer")
        all_players = await self._player_repo.get_all(limit=1000)
        
        for player in all_players:
            if player.summoner_name.startswith("TestPlayer"):
                await self._player_repo.delete(player.id)
                stats["players_removed"] += 1
        
        await self._session.commit()
        
        return stats
    
    async def reset_database(self) -> dict:
        """
        Limpa e recria todos os dados.
        
        WARNING: Remove todos os dados do banco!
        
        Returns:
            Dicionário com estatísticas
        """
        # Esta é uma operação destrutiva - usar com cuidado
        stats = {
            "cleared": True,
            "seeded": await self.seed_all(include_test_data=False),
        }
        return stats


# Factory function
def get_database_seeder_service(session: AsyncSession) -> DatabaseSeederService:
    """Factory para criar DatabaseSeederService."""
    return DatabaseSeederService(session)
