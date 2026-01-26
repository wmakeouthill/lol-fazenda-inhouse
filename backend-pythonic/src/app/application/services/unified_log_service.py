"""
Unified Log Service

Serviço para log unificado do backend e frontend.
"""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from collections import deque

from app.infrastructure.cache.concurrency import event_bus


class LogLevel(str, Enum):
    """Níveis de log."""
    DEBUG = "debug"
    INFO = "info"
    WARN = "warn"
    ERROR = "error"
    FATAL = "fatal"


class LogSource(str, Enum):
    """Fonte do log."""
    BACKEND = "backend"
    FRONTEND = "frontend"
    ELECTRON = "electron"
    DISCORD = "discord"
    LCU = "lcu"


@dataclass
class LogEntry:
    """Entrada de log."""
    
    timestamp: datetime
    level: LogLevel
    source: LogSource
    message: str
    context: dict = field(default_factory=dict)
    session_id: Optional[str] = None
    user_id: Optional[str] = None
    match_id: Optional[int] = None
    error: Optional[str] = None
    stack_trace: Optional[str] = None
    
    def to_dict(self) -> dict:
        """Converte para dicionário."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "level": self.level.value,
            "source": self.source.value,
            "message": self.message,
            "context": self.context,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "match_id": self.match_id,
            "error": self.error,
            "stack_trace": self.stack_trace,
        }
    
    def to_json(self) -> str:
        """Converte para JSON."""
        return json.dumps(self.to_dict())


class UnifiedLogService:
    """
    Serviço de log unificado.
    
    Funcionalidades:
    - Coleta logs de backend, frontend, electron
    - Buffer em memória com limite
    - Filtros por level, source, período
    - Exportação para análise
    - Eventos em tempo real via WebSocket
    """
    
    DEFAULT_BUFFER_SIZE = 10000
    
    def __init__(self, buffer_size: int = DEFAULT_BUFFER_SIZE):
        self._buffer: deque[LogEntry] = deque(maxlen=buffer_size)
        self._lock = asyncio.Lock()
        self._stats = {
            "total_logs": 0,
            "by_level": {level.value: 0 for level in LogLevel},
            "by_source": {source.value: 0 for source in LogSource},
        }
    
    async def log(
        self,
        level: LogLevel,
        source: LogSource,
        message: str,
        context: Optional[dict] = None,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        match_id: Optional[int] = None,
        error: Optional[str] = None,
        stack_trace: Optional[str] = None,
    ) -> LogEntry:
        """
        Registra uma entrada de log.
        
        Args:
            level: Nível do log
            source: Fonte do log
            message: Mensagem
            context: Contexto adicional
            session_id: ID da sessão
            user_id: ID do usuário
            match_id: ID da partida
            error: Mensagem de erro
            stack_trace: Stack trace
            
        Returns:
            Entrada de log criada
        """
        entry = LogEntry(
            timestamp=datetime.now(timezone.utc),
            level=level,
            source=source,
            message=message,
            context=context or {},
            session_id=session_id,
            user_id=user_id,
            match_id=match_id,
            error=error,
            stack_trace=stack_trace,
        )
        
        async with self._lock:
            self._buffer.append(entry)
            self._stats["total_logs"] += 1
            self._stats["by_level"][level.value] += 1
            self._stats["by_source"][source.value] += 1
        
        # Publica evento para logs em tempo real
        await event_bus.publish("log.new", entry.to_dict())
        
        # Log para console também
        self._console_log(entry)
        
        return entry
    
    async def log_frontend(
        self,
        level: str,
        message: str,
        context: Optional[dict] = None,
        session_id: Optional[str] = None,
    ) -> LogEntry:
        """
        Recebe log do frontend.
        
        Args:
            level: Nível como string
            message: Mensagem
            context: Contexto adicional
            session_id: ID da sessão
            
        Returns:
            Entrada de log criada
        """
        log_level = LogLevel(level.lower()) if level.lower() in [l.value for l in LogLevel] else LogLevel.INFO
        
        return await self.log(
            level=log_level,
            source=LogSource.FRONTEND,
            message=message,
            context=context,
            session_id=session_id,
        )
    
    async def debug(self, source: LogSource, message: str, **kwargs) -> LogEntry:
        """Atalho para log debug."""
        return await self.log(LogLevel.DEBUG, source, message, **kwargs)
    
    async def info(self, source: LogSource, message: str, **kwargs) -> LogEntry:
        """Atalho para log info."""
        return await self.log(LogLevel.INFO, source, message, **kwargs)
    
    async def warn(self, source: LogSource, message: str, **kwargs) -> LogEntry:
        """Atalho para log warn."""
        return await self.log(LogLevel.WARN, source, message, **kwargs)
    
    async def error(self, source: LogSource, message: str, **kwargs) -> LogEntry:
        """Atalho para log error."""
        return await self.log(LogLevel.ERROR, source, message, **kwargs)
    
    async def get_logs(
        self,
        level: Optional[LogLevel] = None,
        source: Optional[LogSource] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        match_id: Optional[int] = None,
        session_id: Optional[str] = None,
        limit: int = 100,
    ) -> list[LogEntry]:
        """
        Busca logs com filtros.
        
        Args:
            level: Filtrar por nível
            source: Filtrar por fonte
            since: Data inicial
            until: Data final
            match_id: Filtrar por partida
            session_id: Filtrar por sessão
            limit: Limite de resultados
            
        Returns:
            Lista de logs filtrados
        """
        async with self._lock:
            logs = list(self._buffer)
        
        # Aplica filtros
        if level:
            logs = [l for l in logs if l.level == level]
        
        if source:
            logs = [l for l in logs if l.source == source]
        
        if since:
            logs = [l for l in logs if l.timestamp >= since]
        
        if until:
            logs = [l for l in logs if l.timestamp <= until]
        
        if match_id:
            logs = [l for l in logs if l.match_id == match_id]
        
        if session_id:
            logs = [l for l in logs if l.session_id == session_id]
        
        # Ordena por timestamp decrescente e limita
        logs = sorted(logs, key=lambda l: l.timestamp, reverse=True)
        return logs[:limit]
    
    async def get_errors(self, limit: int = 50) -> list[LogEntry]:
        """Retorna últimos erros."""
        return await self.get_logs(level=LogLevel.ERROR, limit=limit)
    
    async def get_stats(self) -> dict:
        """Retorna estatísticas de logs."""
        async with self._lock:
            return {
                **self._stats,
                "buffer_size": len(self._buffer),
                "buffer_capacity": self._buffer.maxlen,
            }
    
    async def clear(self) -> int:
        """
        Limpa buffer de logs.
        
        Returns:
            Número de logs removidos
        """
        async with self._lock:
            count = len(self._buffer)
            self._buffer.clear()
            return count
    
    async def export(
        self,
        format: str = "json",
        **filters,
    ) -> str:
        """
        Exporta logs para análise.
        
        Args:
            format: Formato de saída (json, csv)
            **filters: Filtros para get_logs
            
        Returns:
            String com logs exportados
        """
        logs = await self.get_logs(**filters, limit=10000)
        
        if format == "csv":
            lines = ["timestamp,level,source,message,error"]
            for log in logs:
                line = f'"{log.timestamp}","{log.level.value}","{log.source.value}","{log.message}","{log.error or ""}"'
                lines.append(line)
            return "\n".join(lines)
        
        # Default: JSON
        return json.dumps([l.to_dict() for l in logs], indent=2)
    
    def _console_log(self, entry: LogEntry) -> None:
        """Log para console com formatação."""
        level_colors = {
            LogLevel.DEBUG: "\033[90m",  # Gray
            LogLevel.INFO: "\033[32m",   # Green
            LogLevel.WARN: "\033[33m",   # Yellow
            LogLevel.ERROR: "\033[31m",  # Red
            LogLevel.FATAL: "\033[35m",  # Magenta
        }
        reset = "\033[0m"
        
        color = level_colors.get(entry.level, "")
        timestamp = entry.timestamp.strftime("%H:%M:%S")
        
        print(
            f"{color}[{timestamp}] [{entry.level.value.upper()}] "
            f"[{entry.source.value}] {entry.message}{reset}"
        )


# Singleton instance
_log_service: Optional[UnifiedLogService] = None


def get_unified_log_service() -> UnifiedLogService:
    """Retorna singleton do UnifiedLogService."""
    global _log_service
    if _log_service is None:
        _log_service = UnifiedLogService()
    return _log_service
