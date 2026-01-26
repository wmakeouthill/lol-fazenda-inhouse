"""
In-Memory State Store

Gerenciamento de estado em memória com suporte a concorrência usando asyncio.
Substitui Redis para aplicações single-instance.

Patterns utilizados:
- asyncio.Lock para exclusão mútua
- asyncio.Event para sinalização entre coroutines
- TTL (Time-To-Live) para expiração automática
- Observer pattern para notificações
"""

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Generic, Optional, TypeVar, overload
from weakref import WeakSet

from collections.abc import Set

T = TypeVar("T")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class CacheEntry(Generic[T]):
    """Entrada de cache com suporte a TTL."""
    
    value: T
    created_at: datetime = field(default_factory=_utcnow)
    expires_at: Optional[datetime] = None
    
    @property
    def is_expired(self) -> bool:
        """Verifica se a entrada expirou."""
        if self.expires_at is None:
            return False
        return _utcnow() > self.expires_at
    
    @classmethod
    def create(cls, value: T, ttl_seconds: Optional[int] = None) -> "CacheEntry[T]":
        """Cria entrada com TTL opcional."""
        expires_at = None
        if ttl_seconds is not None:
            expires_at = _utcnow() + timedelta(seconds=ttl_seconds)
        return cls(value=value, expires_at=expires_at)


class InMemoryStore:
    """
    Store de dados em memória thread-safe para asyncio.
    
    Implementa padrão similar ao Redis com:
    - GET/SET com TTL
    - Operações atômicas com locks
    - Expiração automática
    - Pub/Sub simples
    
    Uso:
        store = InMemoryStore()
        await store.set("key", "value", ttl=60)
        value = await store.get("key")
    """
    
    def __init__(self):
        self._data: dict[str, CacheEntry[Any]] = {}
        self._lock = asyncio.Lock()
        self._key_locks: dict[str, asyncio.Lock] = {}
        self._subscribers: dict[str, WeakSet[Callable]] = {}
        self._cleanup_task: Optional[asyncio.Task] = None
    
    async def start(self) -> None:
        """Inicia task de limpeza periódica."""
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.create_task(self._cleanup_expired())
        await self._remove_expired()
    
    async def stop(self) -> None:
        """Para task de limpeza."""
        if self._cleanup_task:
            self._cleanup_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._cleanup_task
            self._cleanup_task = None
    
    async def _cleanup_expired(self) -> None:
        """Task que remove entradas expiradas periodicamente."""
        while True:
            await asyncio.sleep(60)  # Verifica a cada minuto
            await self._remove_expired()
    
    async def _remove_expired(self) -> int:
        """Remove todas as entradas expiradas."""
        async with self._lock:
            expired_keys = [
                key for key, entry in self._data.items()
                if entry.is_expired
            ]
            for key in expired_keys:
                del self._data[key]
            return len(expired_keys)

    async def cleanup_expired(self) -> int:
        """Remove entradas expiradas (API pública)."""
        return await self._remove_expired()
    
    async def _get_key_lock(self, key: str) -> asyncio.Lock:
        """Obtém lock específico para uma chave (fine-grained locking)."""
        async with self._lock:
            if key not in self._key_locks:
                self._key_locks[key] = asyncio.Lock()
            return self._key_locks[key]
    
    # === Operações Básicas ===
    
    @overload
    async def get(self, key: str) -> Optional[Any]:
        ...

    @overload
    async def get(self, key: str, default: T) -> T:
        ...

    async def get(self, key: str, default: Optional[T] = None) -> Optional[T]:
        """
        Obtém valor do cache.
        
        Retorna None se não existir ou estiver expirado.
        """
        entry = self._data.get(key)
        
        if entry is None:
            return default
        
        if entry.is_expired:
            async with self._lock:
                self._data.pop(key, None)
            return default
        
        return entry.value
    
    async def set(
        self,
        key: str,
        value: Any,
        ttl: Optional[int] = None,
    ) -> None:
        """
        Define valor no cache.
        
        Args:
            key: Chave única
            value: Valor a armazenar
            ttl: Tempo de vida em segundos (None = sem expiração)
        """
        entry = CacheEntry.create(value, ttl)
        async with self._lock:
            self._data[key] = entry
    
    async def delete(self, key: str) -> bool:
        """Remove chave do cache."""
        async with self._lock:
            if key in self._data:
                del self._data[key]
                return True
            return False
    
    async def exists(self, key: str) -> bool:
        """Verifica se chave existe e não expirou."""
        entry = self._data.get(key)
        if entry is None:
            return False
        if entry.is_expired:
            await self.delete(key)
            return False
        return True
    
    async def keys(self, pattern: str = "*") -> list[str]:
        """
        Lista chaves que correspondem ao padrão.
        
        Suporta padrão simples com * como wildcard.
        """
        import fnmatch
        
        # Remove entradas expiradas primeiro
        await self._remove_expired()
        
        if pattern == "*":
            return list(self._data.keys())
        
        return [
            key for key in self._data.keys()
            if fnmatch.fnmatch(key, pattern)
        ]
    
    async def clear(self, pattern: str = "*") -> int:
        """Limpa chaves que correspondem ao padrão."""
        keys_to_delete = await self.keys(pattern)
        async with self._lock:
            for key in keys_to_delete:
                self._data.pop(key, None)
        return len(keys_to_delete)
    
    # === Operações Atômicas ===
    
    async def incr(self, key: str, amount: int = 1) -> int:
        """Incrementa valor inteiro atomicamente."""
        key_lock = await self._get_key_lock(key)
        async with key_lock:
            current = await self.get(key, 0)
            new_value = int(current) + amount
            await self.set(key, new_value)
            return new_value
    
    async def decr(self, key: str, amount: int = 1) -> int:
        """Decrementa valor inteiro atomicamente."""
        return await self.incr(key, -amount)
    
    async def setnx(self, key: str, value: Any, ttl: Optional[int] = None) -> bool:
        """
        Set if Not eXists - Define apenas se a chave não existir.
        
        Útil para locks distribuídos.
        """
        key_lock = await self._get_key_lock(key)
        async with key_lock:
            if await self.exists(key):
                return False
            await self.set(key, value, ttl)
            return True
    
    async def getset(self, key: str, value: Any) -> Optional[Any]:
        """Obtém valor atual e define novo valor atomicamente."""
        key_lock = await self._get_key_lock(key)
        async with key_lock:
            old_value = await self.get(key)
            await self.set(key, value)
            return old_value
    
    # === Hash Operations (dict-like) ===
    
    async def hget(self, name: str, key: str) -> Optional[Any]:
        """Obtém campo de um hash."""
        hash_data = await self.get(name, {})
        if hash_data is None:
            hash_data = {}
        return hash_data.get(key)
    
    async def hset(self, name: str, key: str, value: Any) -> None:
        """Define campo em um hash."""
        key_lock = await self._get_key_lock(name)
        async with key_lock:
            hash_data = await self.get(name, {})
            if hash_data is None:
                hash_data = {}
            hash_data[key] = value
            await self.set(name, hash_data)
    
    async def hdel(self, name: str, key: str) -> bool:
        """Remove campo de um hash."""
        key_lock = await self._get_key_lock(name)
        async with key_lock:
            hash_data = await self.get(name, {})
            if hash_data is None:
                hash_data = {}
            if key in hash_data:
                del hash_data[key]
                await self.set(name, hash_data)
                return True
            return False
    
    async def hgetall(self, name: str) -> dict:
        """Obtém todos os campos de um hash."""
        result = await self.get(name, {})
        return {} if result is None else result
    
    # === Set Operations ===
    
    async def sadd(self, name: str, *values: Any) -> int:
        """Adiciona valores a um set."""
        key_lock = await self._get_key_lock(name)
        async with key_lock:
            current_set = await self.get(name, set())
            if not isinstance(current_set, set):
                current_set = set(current_set)
            
            initial_size = len(current_set)
            current_set.update(values)
            await self.set(name, current_set)
            
            return len(current_set) - initial_size
    
    async def srem(self, name: str, *values: Any) -> int:
        """Remove valores de um set."""
        key_lock = await self._get_key_lock(name)
        async with key_lock:
            current_set = await self.get(name, set())
            if not isinstance(current_set, set):
                current_set = set(current_set)
            
            initial_size = len(current_set)
            current_set.difference_update(values)
            await self.set(name, current_set)
            
            return initial_size - len(current_set)
    
    async def smembers(self, name: str) -> Set[Any]:
        """Obtém todos os membros de um set."""
        result = await self.get(name, set())
        if result is None:
            return set()
        return set(result) if not isinstance(result, set) else result
    
    async def sismember(self, name: str, value: Any) -> bool:
        """Verifica se valor está no set."""
        members = await self.smembers(name)
        return value in members
    
    # === List Operations ===
    
    async def lpush(self, name: str, *values: Any) -> int:
        """Adiciona valores no início da lista."""
        key_lock = await self._get_key_lock(name)
        async with key_lock:
            current_list = await self.get(name, [])
            if current_list is None:
                current_list = []
            for value in reversed(values):
                current_list.insert(0, value)
            await self.set(name, current_list)
            return len(current_list)
    
    async def rpush(self, name: str, *values: Any) -> int:
        """Adiciona valores no final da lista."""
        key_lock = await self._get_key_lock(name)
        async with key_lock:
            current_list = await self.get(name, [])
            if current_list is None:
                current_list = []
            current_list.extend(values)
            await self.set(name, current_list)
            return len(current_list)
    
    async def lpop(self, name: str) -> Optional[Any]:
        """Remove e retorna primeiro elemento."""
        key_lock = await self._get_key_lock(name)
        async with key_lock:
            current_list = await self.get(name, [])
            if current_list is None:
                current_list = []
            if current_list:
                value = current_list.pop(0)
                await self.set(name, current_list)
                return value
            return None
    
    async def rpop(self, name: str) -> Optional[Any]:
        """Remove e retorna último elemento."""
        key_lock = await self._get_key_lock(name)
        async with key_lock:
            current_list = await self.get(name, [])
            if current_list is None:
                current_list = []
            if current_list:
                value = current_list.pop()
                await self.set(name, current_list)
                return value
            return None
    
    async def lrange(self, name: str, start: int, end: int) -> list:
        """Retorna range de elementos da lista."""
        current_list = await self.get(name, [])
        if current_list is None:
            current_list = []
        # Redis usa -1 para último elemento
        if end == -1:
            return current_list[start:]
        return current_list[start:end + 1]
    
    async def llen(self, name: str) -> int:
        """Retorna tamanho da lista."""
        current_list = await self.get(name, [])
        return len(current_list or [])
    
    # === Stats ===
    
    @property
    def size(self) -> int:
        """Número de chaves no store."""
        return len(self._data)
    
    def get_stats(self) -> dict:
        """Retorna estatísticas do store."""
        return {
            "total_keys": len(self._data),
            "total_locks": len(self._key_locks),
            "subscribers": len(self._subscribers),
        }


# Singleton global
_store: Optional[InMemoryStore] = None


def get_store() -> InMemoryStore:
    """Retorna instância singleton do store."""
    global _store
    if _store is None:
        _store = InMemoryStore()
    return _store


# Alias para compatibilidade
memory_store = get_store()
