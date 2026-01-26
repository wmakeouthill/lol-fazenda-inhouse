"""
Special User Service

Serviço para gerenciar usuários especiais com privilégios.
"""

import asyncio
from typing import Optional, Set

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.cache.memory_store import memory_store
from app.infrastructure.cache.concurrency import lock_manager


# Cache key para special users
SPECIAL_USERS_KEY = "special_users"
# Setting key (mesmo nome usado pelo Spring)
SPECIAL_USERS_SETTING_KEY = "special_users"
SPECIAL_USERS_TTL = 300  # 5 minutos de cache


class SpecialUserService:
    """
    Serviço para gerenciar usuários especiais.
    
    Usuários especiais têm privilégios como:
    - Votos com peso dobrado em votações
    - Acesso a comandos admin
    - Prioridade em matchmaking (opcional)
    """
    
    # Peso dos votos de usuários especiais
    SPECIAL_VOTE_WEIGHT = 2
    NORMAL_VOTE_WEIGHT = 1
    
    def __init__(self, session: Optional[AsyncSession] = None):
        self._session = session
        self._lock = asyncio.Lock()
    
    async def is_special_user(self, summoner_name: str) -> bool:
        """
        Verifica se um jogador é usuário especial.
        
        Args:
            summoner_name: Nome do invocador
            
        Returns:
            True se for usuário especial
        """
        special_users = await self._get_special_users()
        return summoner_name.lower() in {u.lower() for u in special_users}
    
    async def get_vote_weight(self, summoner_name: str) -> int:
        """
        Retorna o peso do voto de um jogador.
        
        Args:
            summoner_name: Nome do invocador
            
        Returns:
            Peso do voto (2 para especiais, 1 para normais)
        """
        if await self.is_special_user(summoner_name):
            return self.SPECIAL_VOTE_WEIGHT
        return self.NORMAL_VOTE_WEIGHT
    
    async def add_special_user(self, summoner_name: str) -> bool:
        """
        Adiciona um usuário à lista de especiais.
        
        Args:
            summoner_name: Nome do invocador
            
        Returns:
            True se adicionou, False se já existia
        """
        async with self._lock:
            special_users = await self._get_special_users()
            
            if summoner_name.lower() in {u.lower() for u in special_users}:
                return False
            
            special_users.add(summoner_name)
            await self._save_special_users(special_users)
            
            # Invalida cache
            await memory_store.delete(SPECIAL_USERS_KEY)
            
            return True
    
    async def remove_special_user(self, summoner_name: str) -> bool:
        """
        Remove um usuário da lista de especiais.
        
        Args:
            summoner_name: Nome do invocador
            
        Returns:
            True se removeu, False se não existia
        """
        async with self._lock:
            special_users = await self._get_special_users()
            
            # Busca case-insensitive
            to_remove = None
            for user in special_users:
                if user.lower() == summoner_name.lower():
                    to_remove = user
                    break
            
            if not to_remove:
                return False
            
            special_users.discard(to_remove)
            await self._save_special_users(special_users)
            
            # Invalida cache
            await memory_store.delete(SPECIAL_USERS_KEY)
            
            return True
    
    async def list_special_users(self) -> list[str]:
        """
        Lista todos os usuários especiais.
        
        Returns:
            Lista de nomes de invocadores especiais
        """
        special_users = await self._get_special_users()
        return sorted(special_users)
    
    async def _get_special_users(self) -> Set[str]:
        """Busca usuários especiais do cache ou banco."""
        import json
        
        # Tenta cache primeiro
        cached = await memory_store.get(SPECIAL_USERS_KEY)
        if cached:
            return set(cached)
        
        # Busca do banco via Setting
        if self._session:
            from app.infrastructure.repositories.setting_repository_impl import (
                SQLAlchemySettingRepository,
            )
            
            repo = SQLAlchemySettingRepository(self._session)
            value = await repo.get_value(SPECIAL_USERS_SETTING_KEY, "")

            if value:
                try:
                    # Tenta parsear como JSON array (formato Spring)
                    parsed = json.loads(value)
                    if isinstance(parsed, list):
                        users = {str(u).strip() for u in parsed if u}
                    else:
                        # Fallback: trata como CSV
                        users = {u.strip() for u in value.split(",") if u.strip()}
                except json.JSONDecodeError:
                    # Fallback: trata como CSV
                    users = {u.strip() for u in value.split(",") if u.strip()}
                
                # Atualiza cache
                await memory_store.set(
                    SPECIAL_USERS_KEY,
                    list(users),
                    ttl=SPECIAL_USERS_TTL,
                )
                return users
        
        return set()
    
    async def _save_special_users(self, users: Set[str]) -> None:
        """Salva usuários especiais no banco em formato JSON array."""
        import json
        
        if self._session:
            from app.infrastructure.repositories.setting_repository_impl import (
                SQLAlchemySettingRepository,
            )
            
            repo = SQLAlchemySettingRepository(self._session)
            # Salva como JSON array para compatibilidade com Spring
            value = json.dumps(sorted(u.strip() for u in users if u.strip()))
            await repo.set_value(SPECIAL_USERS_SETTING_KEY, value)


# Factory function
def get_special_user_service(
    session: Optional[AsyncSession] = None,
) -> SpecialUserService:
    """Factory para criar SpecialUserService."""
    return SpecialUserService(session)
