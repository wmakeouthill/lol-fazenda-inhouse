"""
Cache Module

Gerenciamento de estado e cache em memória.
Substitui Redis para aplicações single-instance.

Módulos:
- memory_store: Store key-value com TTL e operações atômicas
- concurrency: Locks, semaphores, rate limiters, event bus
- state_manager: Estado de filas, aceitações e drafts
"""

from app.infrastructure.cache.concurrency import (
    Debouncer,
    DistributedLock,
    EventBus,
    RateLimiter,
    Semaphore,
    event_bus,
    get_event_bus,
)
from app.infrastructure.cache.memory_store import (
    CacheEntry,
    InMemoryStore,
    get_store,
    memory_store,
)
from app.infrastructure.cache.state_manager import (
    AcceptanceState,
    DraftPlayerState,
    DraftState,
    QueuePlayerState,
    QueueState,
    StateManager,
    get_state_manager,
    state_manager,
)

__all__ = [
    # Memory Store
    "CacheEntry",
    "InMemoryStore",
    "get_store",
    "memory_store",
    # Concurrency
    "Debouncer",
    "DistributedLock",
    "EventBus",
    "RateLimiter",
    "Semaphore",
    "event_bus",
    "get_event_bus",
    # State Manager
    "AcceptanceState",
    "DraftPlayerState",
    "DraftState",
    "QueuePlayerState",
    "QueueState",
    "StateManager",
    "get_state_manager",
    "state_manager",
]
