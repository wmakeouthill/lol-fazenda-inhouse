"""
Application Settings

Configurações centralizadas usando Pydantic Settings.
Carrega variáveis de ambiente do arquivo .env.
"""

import json
from functools import lru_cache
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Configurações da aplicação.
    
    Todas as configurações são carregadas de variáveis de ambiente
    ou do arquivo .env na raiz do projeto.
    """
    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )
    
    # === Application ===
    APP_NAME: str = "lol-matchmaking-backend"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"
    
    # === Server ===
    HOST: str = "0.0.0.0"
    PORT: int = 8080
    GRPC_PORT: int = 50052
    WORKERS: int = 1
    
    # === Database ===
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/lol_matchmaking",
        description="URL de conexão com PostgreSQL (async)"
    )
    DATABASE_ECHO: bool = False
    DATABASE_POOL_SIZE: int = 5
    DATABASE_MAX_OVERFLOW: int = 10
    
    # === Security ===
    SECRET_KEY: str = Field(
        default="dev-secret-key-change-in-production",
        description="Chave secreta para JWT"
    )
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    
    # === Riot API ===
    RIOT_API_KEY: str = Field(
        default="",
        description="API Key da Riot Games"
    )
    RIOT_API_BASE_URL: str = "https://americas.api.riotgames.com"
    
    # === Data Dragon ===
    DATA_DRAGON_VERSION: str = "14.1.1"
    DATA_DRAGON_BASE_URL: str = "https://ddragon.leagueoflegends.com"
    
    # === Discord ===
    DISCORD_BOT_TOKEN: str = Field(default="", description="Token do bot Discord")
    DISCORD_GUILD_ID: str = Field(default="", description="ID do servidor Discord")
    DISCORD_QUEUE_CHANNEL_ID: str = Field(default="", description="ID do canal de voz")
    
    # === LCU ===
    LCU_GATEWAY_ENABLED: bool = True
    LCU_DEFAULT_PORT: int = 2999
    LCU_DEFAULT_PROTOCOL: str = "https"
    
    # === Matchmaking ===
    MATCHMAKING_MIN_PLAYERS: int = 10
    MATCHMAKING_CHECK_INTERVAL_SECONDS: int = 5
    MATCH_ACCEPTANCE_TIMEOUT_SECONDS: int = 30
    MATCH_ACCEPTANCE_BOT_DELAY_SECONDS: int = 3
    DRAFT_ACTION_TIMEOUT_SECONDS: int = 45  # ✅ Aumentado de 30 para 45 segundos (consistência com DEFAULT_TIMER_SECONDS)
    DRAFT_BOT_ACTION_DELAY_SECONDS: int = 5  # ✅ Aumentado de 3 para 5 segundos para dar mais margem antes do bot auto-pick
    
    # === CORS ===
    CORS_ORIGINS: str = Field(
        default=(
            '["http://localhost:4200","http://localhost:3000","http://localhost:5173",'
            '"http://127.0.0.1:4200","http://127.0.0.1:3000","http://127.0.0.1:5173",'
            '"http://localhost:8080","http://127.0.0.1:8080",'
            '"http://host.docker.internal:4200","http://host.docker.internal:3000",'
            '"http://172.21.0.1:4200","http://172.21.0.1:3000",'
            '"file://","null","*"]'
        ),
        description="Lista de origens permitidas (JSON) - Angular/React/Vite/Electron"
    )
    
    # === Computed Properties ===
    
    @property
    def cors_origins_list(self) -> list[str]:
        """Retorna lista de origens CORS."""
        try:
            return json.loads(self.CORS_ORIGINS)
        except json.JSONDecodeError:
            return ["http://localhost:4200"]
    
    @property
    def is_production(self) -> bool:
        """Verifica se está em produção."""
        return self.ENVIRONMENT.lower() == "production"
    
    @property
    def is_development(self) -> bool:
        """Verifica se está em desenvolvimento."""
        return self.ENVIRONMENT.lower() == "development"
    
    # === Validators ===
    
    @field_validator("ENVIRONMENT")
    @classmethod
    def validate_environment(cls, v: str) -> str:
        """Valida ambiente."""
        allowed = {"development", "staging", "production", "test"}
        if v.lower() not in allowed:
            raise ValueError(f"ENVIRONMENT deve ser um de: {allowed}")
        return v.lower()
    
    @field_validator("LOG_LEVEL")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        """Valida nível de log."""
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if v.upper() not in allowed:
            raise ValueError(f"LOG_LEVEL deve ser um de: {allowed}")
        return v.upper()


@lru_cache
def get_settings() -> Settings:
    """
    Retorna instância singleton das configurações.
    
    Usa cache para evitar recarregar .env múltiplas vezes.
    """
    return Settings()


# Instância global para importação direta
settings = get_settings()
