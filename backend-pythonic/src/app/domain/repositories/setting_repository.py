"""
Setting Repository Interface

Interface para o repositório de configurações do sistema.
"""

from abc import abstractmethod
from typing import Optional, Sequence

from app.domain.entities.setting import Setting
from app.domain.repositories.base import BaseRepository


class SettingRepository(BaseRepository[Setting]):
    """
    Interface do repositório de configurações.
    
    Gerencia configurações key-value do sistema.
    """
    
    @abstractmethod
    async def get_by_key(self, key: str) -> Optional[Setting]:
        """Busca configuração pela chave."""
        ...
    
    @abstractmethod
    async def get_value(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """
        Retorna apenas o valor de uma configuração.
        
        Args:
            key: Chave da configuração
            default: Valor padrão se não existir
            
        Returns:
            Valor da configuração ou default.
        """
        ...
    
    @abstractmethod
    async def set_value(self, key: str, value: str) -> Setting:
        """
        Define valor de uma configuração (upsert).
        
        Se a chave já existir, atualiza. Caso contrário, cria nova.
        """
        ...
    
    @abstractmethod
    async def delete_by_key(self, key: str) -> bool:
        """
        Remove configuração pela chave.
        
        Returns:
            True se removeu, False se não encontrou.
        """
        ...
    
    @abstractmethod
    async def get_by_prefix(self, prefix: str) -> Sequence[Setting]:
        """
        Busca configurações que começam com um prefixo.
        
        Útil para agrupar configs como "discord.*", "riot.*", etc.
        """
        ...
