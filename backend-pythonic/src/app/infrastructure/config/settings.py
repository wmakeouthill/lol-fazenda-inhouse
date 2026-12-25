"""
Application Settings

Configurações centralizadas usando Pydantic Settings.
Carrega variáveis de ambiente do arquivo .env.
"""

import json
from functools import lru_cache
from typing import Any
from urllib.parse import quote

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def build_postgres_database_url(
    *,
    user: str,
    password: str,
    host: str,
    port: int,
    database: str,
) -> str:
    safe_user = quote(str(user or "").strip(), safe="")
    safe_password = quote(str(password or "").strip(), safe="")
    safe_database = quote(str(database or "").strip(), safe="")
    normalized_host = str(host or "").strip() or "localhost"
    normalized_port = int(port or 5432)
    return (
        f"postgresql+asyncpg://{safe_user}:{safe_password}"
        f"@{normalized_host}:{normalized_port}/{safe_database}"
    )


def build_sync_database_url(database_url: str) -> str:
    normalized_database_url = str(database_url or "").strip()
    return normalized_database_url.replace(
        "postgresql+asyncpg",
        "postgresql+psycopg2",
    )


def build_alembic_database_url(database_url: str) -> str:
    sync_database_url = build_sync_database_url(database_url)
    return sync_database_url.replace("%", "%%")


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
    POSTGRES_HOST: str = Field(
        default="localhost",
        description="Host do PostgreSQL",
    )
    POSTGRES_PORT: int = Field(
        default=5432,
        description="Porta do PostgreSQL",
    )
    POSTGRES_USER: str = Field(
        default="postgres",
        description="Usuário do PostgreSQL",
    )
    POSTGRES_PASSWORD: str = Field(
        default="postgres",
        description="Senha do PostgreSQL",
    )
    POSTGRES_DB: str = Field(
        default="lol_matchmaking",
        description="Banco do PostgreSQL",
    )
    DATABASE_URL: str = Field(
        default="",
        description="URL de conexão com PostgreSQL (async). Se vazia, é montada a partir de POSTGRES_*",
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
    DRAFT_CONFIRMATION_TIMEOUT_SECONDS: int = 300  # quem não confirma não prende os outros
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

    @model_validator(mode="after")
    def populate_database_url(self) -> "Settings":
        """Monta DATABASE_URL a partir de POSTGRES_* quando não vier definida."""
        database_url = str(self.DATABASE_URL or "").strip()
        if database_url:
            return self

        self.DATABASE_URL = build_postgres_database_url(
            user=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        )
        return self


@lru_cache
def get_settings() -> Settings:
    """
    Retorna instância singleton das configurações.
    
    Usa cache para evitar recarregar .env múltiplas vezes.
    """
    return Settings()


# Instância global para importação direta
settings = get_settings()
