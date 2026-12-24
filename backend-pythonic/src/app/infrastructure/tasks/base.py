"""
Base Background Task

Classes base para tarefas de background.
"""

import asyncio
import logging
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional

from app.infrastructure.cache.concurrency import event_bus

logger = logging.getLogger(__name__)


class BackgroundTask(ABC):
    """
    Classe base para tarefas de background.
    
    Subclasses devem implementar o método `execute`.
    """
    
    def __init__(
        self,
        name: str,
        interval_seconds: float,
        enabled: bool = True,
    ):
        self.name = name
        self.interval_seconds = interval_seconds
        self.enabled = enabled
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._last_run: Optional[datetime] = None
        self._run_count = 0
        self._error_count = 0
    
    @abstractmethod
    async def execute(self) -> None:
        """
        Executa a tarefa.
        
        Subclasses devem implementar este método.
        """
        pass
    
    async def start(self) -> None:
        """Inicia a tarefa de background."""
        if self._running:
            return
        
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        
        await event_bus.publish(f"task.{self.name}.started", {
            "name": self.name,
            "interval": self.interval_seconds,
        })
    
    async def stop(self) -> None:
        """Para a tarefa de background."""
        self._running = False
        
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        
        await event_bus.publish(f"task.{self.name}.stopped", {
            "name": self.name,
            "run_count": self._run_count,
        })
    
    def get_stats(self) -> dict:
        """Retorna estatísticas da tarefa."""
        return {
            "name": self.name,
            "enabled": self.enabled,
            "running": self._running,
            "interval_seconds": self.interval_seconds,
            "last_run": self._last_run.isoformat() if self._last_run else None,
            "run_count": self._run_count,
            "error_count": self._error_count,
        }
    
    async def _run_loop(self) -> None:
        """Loop principal da tarefa."""
        while self._running:
            try:
                if self.enabled:
                    await self.execute()
                    self._last_run = datetime.utcnow()
                    self._run_count += 1
            except asyncio.CancelledError:
                break
            except Exception as e:
                self._error_count += 1
                logger.exception("Falha na task %s", self.name)
                await event_bus.publish(f"task.{self.name}.error", {
                    "name": self.name,
                    "error": str(e),
                })
            
            await asyncio.sleep(self.interval_seconds)


class TaskManager:
    """
    Gerenciador de tarefas de background.
    
    Centraliza o controle de todas as tarefas.
    """
    
    def __init__(self):
        self._tasks: dict[str, BackgroundTask] = {}
    
    def register(self, task: BackgroundTask) -> None:
        """Registra uma tarefa."""
        self._tasks[task.name] = task
    
    def unregister(self, name: str) -> bool:
        """Remove registro de uma tarefa."""
        if name in self._tasks:
            del self._tasks[name]
            return True
        return False
    
    async def start_all(self) -> None:
        """Inicia todas as tarefas registradas."""
        for task in self._tasks.values():
            await task.start()
    
    async def stop_all(self) -> None:
        """Para todas as tarefas."""
        for task in self._tasks.values():
            await task.stop()
    
    async def start_task(self, name: str) -> bool:
        """Inicia uma tarefa específica."""
        task = self._tasks.get(name)
        if task:
            await task.start()
            return True
        return False
    
    async def stop_task(self, name: str) -> bool:
        """Para uma tarefa específica."""
        task = self._tasks.get(name)
        if task:
            await task.stop()
            return True
        return False
    
    def get_task(self, name: str) -> Optional[BackgroundTask]:
        """Retorna uma tarefa pelo nome."""
        return self._tasks.get(name)
    
    def get_all_stats(self) -> list[dict]:
        """Retorna estatísticas de todas as tarefas."""
        return [task.get_stats() for task in self._tasks.values()]


# Singleton global
_task_manager: Optional[TaskManager] = None


def get_task_manager() -> TaskManager:
    """Retorna instância singleton do TaskManager."""
    global _task_manager
    if _task_manager is None:
        _task_manager = TaskManager()
    return _task_manager
