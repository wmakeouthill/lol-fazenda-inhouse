"""
Concurrency Primitives

Primitivas de concorrência para coordenação de operações assíncronas.
Implementa padrões comuns para single-instance sem necessidade de Redis.
"""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncGenerator, Callable, Optional
from uuid import uuid4


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class LockInfo:
    """Informações sobre um lock ativo."""
    
    owner_id: str
    acquired_at: datetime = field(default_factory=_utcnow)
    expires_at: Optional[datetime] = None
    
    @property
    def is_expired(self) -> bool:
        """Verifica se o lock expirou."""
        if self.expires_at is None:
            return False
        return _utcnow() > self.expires_at


class DistributedLock:
    """
    Lock distribuído para recursos compartilhados.
    
    Para single-instance, usa asyncio.Lock internamente.
    Suporta timeout e auto-release.
    
    Uso:
        lock = DistributedLock("match:123")
        async with lock.acquire(timeout=30):
            # operação exclusiva
            pass
    """
    
    _locks: dict[str, asyncio.Lock] = {}
    _lock_info: dict[str, LockInfo] = {}
    _global_lock = asyncio.Lock()
    
    def __init__(self, resource: str, ttl_seconds: int = 30):
        """
        Args:
            resource: Nome do recurso a ser bloqueado
            ttl_seconds: Tempo máximo do lock em segundos
        """
        self.resource = resource
        self.ttl_seconds = ttl_seconds
        self._owner_id: Optional[str] = None
    
    @classmethod
    async def _get_lock(cls, resource: str) -> asyncio.Lock:
        """Obtém ou cria lock para o recurso."""
        async with cls._global_lock:
            if resource not in cls._locks:
                cls._locks[resource] = asyncio.Lock()
            return cls._locks[resource]
    
    @asynccontextmanager
    async def acquire(self) -> AsyncGenerator[bool, None]:
        """
        Adquire o lock.

        Yields:
            True se adquiriu o lock, False se timeout
        """
        lock = await self._get_lock(self.resource)
        self._owner_id = str(uuid4())
        
        try:
            await lock.acquire()
            acquired = True
            
            if acquired:
                # Registra info do lock
                async with self._global_lock:
                    self._lock_info[self.resource] = LockInfo(
                        owner_id=self._owner_id,
                        expires_at=_utcnow() + timedelta(seconds=self.ttl_seconds),
                    )
                
                yield True
            else:
                yield False
        finally:
            if lock.locked():
                lock.release()
                async with self._global_lock:
                    self._lock_info.pop(self.resource, None)
    
    @classmethod
    async def is_locked(cls, resource: str) -> bool:
        """Verifica se recurso está bloqueado."""
        lock = await cls._get_lock(resource)
        return lock.locked()
    
    @classmethod
    async def force_release(cls, resource: str) -> bool:
        """Força liberação do lock (admin)."""
        lock = await cls._get_lock(resource)
        if lock.locked():
            lock.release()
            async with cls._global_lock:
                cls._lock_info.pop(resource, None)
            return True
        return False


class RateLimiter:
    """
    Rate limiter para controle de requisições.
    
    Implementa algoritmo Token Bucket.
    
    Uso:
        limiter = RateLimiter(max_requests=100, window_seconds=60)
        if await limiter.acquire("user:123"):
            # processo requisição
        else:
            # rate limit exceeded
    """
    
    def __init__(
        self,
        max_requests: int,
        window_seconds: int,
    ):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._requests: dict[str, list[datetime]] = {}
        self._lock = asyncio.Lock()
    
    async def acquire(self, key: str) -> bool:
        """
        Tenta adquirir permissão para uma requisição.
        
        Args:
            key: Identificador único (ex: user_id, ip)
            
        Returns:
            True se permitido, False se rate limit excedido
        """
        async with self._lock:
            now = _utcnow()
            cutoff = now - timedelta(seconds=self.window_seconds)
            
            # Inicializa ou limpa requests antigos
            if key not in self._requests:
                self._requests[key] = []
            else:
                self._requests[key] = [
                    ts for ts in self._requests[key]
                    if ts > cutoff
                ]
            
            # Verifica limite
            if len(self._requests[key]) >= self.max_requests:
                return False
            
            # Registra nova requisição
            self._requests[key].append(now)
            return True
    
    async def get_remaining(self, key: str) -> int:
        """Retorna número de requisições restantes."""
        async with self._lock:
            now = _utcnow()
            cutoff = now - timedelta(seconds=self.window_seconds)
            
            if key not in self._requests:
                return self.max_requests
            
            current = sum(1 for ts in self._requests[key] if ts > cutoff)
            return max(0, self.max_requests - current)
    
    async def reset(self, key: str) -> None:
        """Reseta contagem para uma chave."""
        async with self._lock:
            self._requests.pop(key, None)


class Semaphore:
    """
    Semaphore para limitar concorrência.
    
    Uso:
        sem = Semaphore("matchmaking", max_concurrent=1)
        async with sem.acquire():
            # apenas 1 matchmaking por vez
    """
    
    _semaphores: dict[str, asyncio.Semaphore] = {}
    _lock = asyncio.Lock()
    
    def __init__(self, name: str, max_concurrent: int = 1):
        self.name = name
        self.max_concurrent = max_concurrent
    
    async def _get_semaphore(self) -> asyncio.Semaphore:
        """Obtém ou cria semaphore."""
        async with self._lock:
            if self.name not in self._semaphores:
                self._semaphores[self.name] = asyncio.Semaphore(self.max_concurrent)
            return self._semaphores[self.name]
    
    @asynccontextmanager
    async def acquire(self) -> AsyncGenerator[bool, None]:
        """
        Adquire o semaphore.

        Yields:
            True se adquiriu, False se timeout
        """
        sem = await self._get_semaphore()
        
        try:
            await sem.acquire()
            acquired = True
            yield acquired
        finally:
            sem.release()


def match_stage_lock(match_id: int) -> DistributedLock:
    """Quem muda a etapa de uma partida (avançar ou cancelar) entra um de cada vez."""
    return DistributedLock(f"match-stage:{match_id}")


class EventBus:
    """
    Event bus simples para comunicação entre componentes.
    
    Implementa padrão Pub/Sub em memória.
    
    Uso:
        bus = EventBus()
        
        # Subscriber
        async def on_match_created(data):
            print(f"Match created: {data}")
        
        bus.subscribe("match.created", on_match_created)
        
        # Publisher
        await bus.publish("match.created", {"match_id": 123})
    """
    
    def __init__(self):
        self._subscribers: dict[str, list[Callable]] = {}
        self._lock = asyncio.Lock()
        self._background_tasks: set[asyncio.Task] = set()

    def _iter_handlers(self, event: str) -> list[Callable]:
        import fnmatch

        matched: list[Callable] = []
        for pattern, handlers in self._subscribers.items():
            if fnmatch.fnmatch(event, pattern) or fnmatch.fnmatch(pattern, event):
                matched.extend(handlers)
        return matched

    async def _call_handler(self, handler: Callable, event: str, data: Any) -> bool:
        try:
            if asyncio.iscoroutinefunction(handler):
                await handler(data)
            else:
                handler(data)
            return True
        except Exception as e:
            # Log error but don't stop other handlers
            print(f"Error in event handler for {event}: {e}")
            return False
    
    def subscribe(
        self,
        event: str,
        handler: Callable,
    ) -> Callable[[], None]:
        """
        Inscreve handler para um evento.
        
        Args:
            event: Nome do evento (suporta wildcards com *)
            handler: Função async que recebe os dados
            
        Returns:
            Função para cancelar inscrição
        """
        if event not in self._subscribers:
            self._subscribers[event] = []
        
        self._subscribers[event].append(handler)
        
        # Retorna função de unsubscribe
        def unsubscribe():
            if event in self._subscribers:
                self._subscribers[event].remove(handler)
        
        return unsubscribe
    
    async def publish(
        self,
        event: str,
        data: Any = None,
    ) -> int:
        """
        Publica evento para todos os subscribers.
        
        Args:
            event: Nome do evento
            data: Dados do evento
            
        Returns:
            Número de handlers notificados
        """
        handlers_called = 0

        for handler in self._iter_handlers(event):
            if await self._call_handler(handler, event, data):
                handlers_called += 1
        
        return handlers_called
    
    async def publish_nowait(
        self,
        event: str,
        data: Any = None,
    ) -> None:
        """Publica evento sem esperar handlers (fire-and-forget)."""
        task = asyncio.create_task(self.publish(event, data))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        await asyncio.sleep(0)
    
    def clear(self, event: Optional[str] = None) -> None:
        """Remove subscribers de um evento ou todos."""
        if event:
            self._subscribers.pop(event, None)
        else:
            self._subscribers.clear()


class Debouncer:
    """
    Debouncer para agrupar chamadas frequentes.
    
    Útil para evitar processamento excessivo de eventos rápidos.
    
    Uso:
        debouncer = Debouncer(delay=0.5)
        
        # Só executa após 0.5s sem novas chamadas
        await debouncer.call("queue_update", update_queue)
    """
    
    def __init__(self, delay: float = 0.5):
        self.delay = delay
        self._pending: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()
    
    async def call(
        self,
        key: str,
        func: Callable,
        *args,
        **kwargs,
    ) -> None:
        """
        Agenda execução com debounce.
        
        Se chamado novamente antes do delay, cancela a execução anterior.
        """
        async with self._lock:
            # Cancela chamada pendente
            if key in self._pending:
                self._pending[key].cancel()
            
            # Agenda nova chamada
            async def delayed_call():
                await asyncio.sleep(self.delay)
                async with self._lock:
                    self._pending.pop(key, None)
                
                if asyncio.iscoroutinefunction(func):
                    await func(*args, **kwargs)
                else:
                    func(*args, **kwargs)
            
            self._pending[key] = asyncio.create_task(delayed_call())
    
    async def cancel(self, key: str) -> bool:
        """Cancela chamada pendente."""
        async with self._lock:
            task = self._pending.pop(key, None)
            if task:
                task.cancel()
                return True
            return False


# === Singletons globais ===

_event_bus: Optional[EventBus] = None


def get_event_bus() -> EventBus:
    """Retorna instância singleton do event bus."""
    global _event_bus
    if _event_bus is None:
        _event_bus = EventBus()
    return _event_bus


event_bus = get_event_bus()


class LockManager:
    """
    Gerenciador de locks para recursos compartilhados.
    Wrapper conveniente para DistributedLock.
    """
    
    def __init__(self, default_ttl: int = 30):
        self._default_ttl = default_ttl
        self._locks: dict[str, DistributedLock] = {}
    
    def get_lock(self, resource: str, ttl_seconds: Optional[int] = None) -> DistributedLock:
        """Obtém lock para um recurso."""
        ttl = ttl_seconds or self._default_ttl
        
        if resource not in self._locks:
            self._locks[resource] = DistributedLock(resource, ttl)
        
        return self._locks[resource]
    
    @asynccontextmanager
    async def acquire(
        self,
        resource: str,
    ) -> AsyncGenerator[bool, None]:
        """Atalho para adquirir lock."""
        lock = self.get_lock(resource)
        async with lock.acquire() as acquired:
            yield acquired


_lock_manager: Optional[LockManager] = None


def get_lock_manager() -> LockManager:
    """Retorna instância singleton do lock manager."""
    global _lock_manager
    if _lock_manager is None:
        _lock_manager = LockManager()
    return _lock_manager


lock_manager = get_lock_manager()
