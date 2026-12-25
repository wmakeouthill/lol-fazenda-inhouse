"""
Special User Service

Serviço para gerenciar usuários especiais com privilégios.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Optional, Set

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.cache.concurrency import lock_manager
from app.domain.names import clean_name, normalize_identity, stored_name

logger = logging.getLogger(__name__)


# Setting key (mesmo nome usado pelo Spring)
SPECIAL_USERS_SETTING_KEY = "special_users"
SPECIAL_USER_CONFIG_PREFIX = "special_user_config:"


@dataclass(frozen=True)
class SpecialUserConfig:
    """Configuração efetiva de um usuário especial."""

    vote_weight: int
    allow_multiple_votes: bool = False
    max_votes: int = 1

    def to_dict(self) -> dict[str, int | bool]:
        return {
            "voteWeight": self.vote_weight,
            "allowMultipleVotes": self.allow_multiple_votes,
            "maxVotes": self.max_votes,
        }


class SpecialUserService:
    """
    Serviço para gerenciar usuários especiais.
    
    Usuários especiais têm privilégios como:
    - Votos com peso ampliado em votações
    - Acesso a comandos admin
    - Prioridade em matchmaking (opcional)
    """
    
    # Peso dos votos de usuários especiais
    SPECIAL_VOTE_WEIGHT = 6
    NORMAL_VOTE_WEIGHT = 1
    
    def __init__(self, session: Optional[AsyncSession] = None):
        self._session = session
        self._lock = asyncio.Lock()
    
    async def is_listed(self, summoner_name: str) -> bool:
        """Está na lista? Lê do banco a cada pedido; a falha de leitura sobe (E471)."""
        if not normalize_identity(summoner_name):
            return False
        return stored_name(await self._read_special_users(), summoner_name) is not None

    async def is_admin(self, summoner_name: str) -> bool:
        """Para permissão: na dúvida, não é."""
        try:
            return await self.is_listed(summoner_name)
        except Exception:
            logger.exception("Não foi possível ler special_users; acesso negado")
            return False

    async def get_vote_weight(self, summoner_name: str) -> int:
        """Peso do voto: 6 para quem está na lista, 1 para os demais (E463)."""
        if await self.is_admin(summoner_name):
            return self.SPECIAL_VOTE_WEIGHT
        return self.NORMAL_VOTE_WEIGHT

    async def get_user_config(self, summoner_name: str) -> SpecialUserConfig:
        """
        Configuração efetiva. O peso vem só da lista (E463): 6 para quem está nela,
        1 para os demais, seja qual for o guardado.
        """
        if not await self.is_admin(summoner_name):
            return SpecialUserConfig(vote_weight=self.NORMAL_VOTE_WEIGHT)
        stored = await self._stored_config(summoner_name)
        return SpecialUserConfig(
            vote_weight=self.SPECIAL_VOTE_WEIGHT,
            allow_multiple_votes=bool(stored.get("allowMultipleVotes", False)),
            max_votes=max(1, int(stored.get("maxVotes") or 1)),
        )

    async def update_user_config(
        self,
        summoner_name: str,
        *,
        allow_multiple_votes: Optional[bool] = None,
        max_votes: Optional[int] = None,
    ) -> SpecialUserConfig:
        """
        Atualiza configuração persistida do usuário especial. O peso não muda (E463).
        """
        if not self._session:
            raise RuntimeError("Session is required to update special user config")

        current = await self.get_user_config(summoner_name)
        updated = SpecialUserConfig(
            vote_weight=current.vote_weight,
            allow_multiple_votes=(
                allow_multiple_votes
                if allow_multiple_votes is not None
                else current.allow_multiple_votes
            ),
            max_votes=max(1, max_votes if max_votes is not None else current.max_votes),
        )

        from app.infrastructure.repositories.setting_repository_impl import (
            SQLAlchemySettingRepository,
        )

        stored = await self._stored_config(summoner_name)  # o voteWeight antigo fica como está
        stored.update(allowMultipleVotes=updated.allow_multiple_votes, maxVotes=updated.max_votes)
        repo = SQLAlchemySettingRepository(self._session)
        await repo.set_value(self._config_key(summoner_name), json.dumps(stored))
        return updated

    async def _stored_config(self, summoner_name: str) -> dict:
        if not self._session:
            return {}
        from app.infrastructure.repositories.setting_repository_impl import (
            SQLAlchemySettingRepository,
        )

        repo = SQLAlchemySettingRepository(self._session)
        try:
            payload = json.loads(await repo.get_value(self._config_key(summoner_name)) or "{}")
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}
    
    async def add_special_user(self, summoner_name: str) -> bool:
        """
        Adiciona um usuário à lista de especiais.
        
        Args:
            summoner_name: Nome do invocador
            
        Returns:
            True se adicionou, False se já existia
        """
        async with self._lock:
            special_users = await self._read_special_users()
            
            if stored_name(special_users, summoner_name) is not None:
                return False
            
            special_users.add(clean_name(summoner_name))
            await self._save_special_users(special_users)
            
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
            special_users = await self._read_special_users()
            target = normalize_identity(summoner_name)
            kept = {u for u in special_users if normalize_identity(u) != target}
            
            if kept == special_users:
                return False
            
            await self._save_special_users(kept)
            
            return True
    
    async def list_special_users(self) -> list[str]:
        """
        Lista todos os usuários especiais.
        
        Returns:
            Lista de nomes de invocadores especiais
        """
        special_users = await self._read_special_users()
        return sorted(special_users)
    
    async def _read_special_users(self) -> Set[str]:
        """A lista como está no banco agora."""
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
                
                return users
        
        return set()
    
    async def _save_special_users(self, users: Set[str]) -> None:
        """Salva usuários especiais no banco em formato JSON array."""
        if self._session:
            from app.infrastructure.repositories.setting_repository_impl import (
                SQLAlchemySettingRepository,
            )
            
            repo = SQLAlchemySettingRepository(self._session)
            # Salva como JSON array para compatibilidade com Spring
            value = json.dumps(sorted(u.strip() for u in users if u.strip()))
            await repo.set_value(SPECIAL_USERS_SETTING_KEY, value)

    def _config_key(self, summoner_name: str) -> str:
        return f"{SPECIAL_USER_CONFIG_PREFIX}{self._normalize_summoner_name(summoner_name)}"

    @staticmethod
    def _normalize_summoner_name(summoner_name: str) -> str:
        return normalize_identity(summoner_name)


# Factory function
def get_special_user_service(
    session: Optional[AsyncSession] = None,
) -> SpecialUserService:
    """Factory para criar SpecialUserService."""
    return SpecialUserService(session)
