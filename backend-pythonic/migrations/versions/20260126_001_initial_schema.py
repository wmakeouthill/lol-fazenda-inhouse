"""Initial schema - all tables

Revision ID: 001_initial
Revises: 
Create Date: 2026-01-26

Migration inicial com todas as tabelas do sistema.
Equivalente ao changelog inicial do Liquibase.

PRECONDITIONS IMPLEMENTADAS:
- table_exists() - verifica se tabela já existe antes de criar
- index_exists() - verifica se índice já existe antes de criar
- safe_create_table() - wrapper que só cria se não existir
- safe_create_index() - wrapper que só cria se não existir
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import inspect

# revision identifiers, used by Alembic.
revision: str = "001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Constantes para comments duplicados
COMMENT_REGION = "Região"


# ===================================================
# PRECONDITIONS (equivalente ao Liquibase preconditions)
# ===================================================

def table_exists(table_name: str) -> bool:
    """
    Verifica se tabela existe no banco.
    Equivalente ao precondition tableExists do Liquibase.
    """
    bind = op.get_bind()
    inspector = inspect(bind)
    return table_name in inspector.get_table_names()


def index_exists(table_name: str, index_name: str) -> bool:
    """
    Verifica se índice existe na tabela.
    Equivalente ao precondition indexExists do Liquibase.
    """
    if not table_exists(table_name):
        return False
    bind = op.get_bind()
    inspector = inspect(bind)
    indexes = inspector.get_indexes(table_name)
    return any(idx["name"] == index_name for idx in indexes)


def safe_create_index(index_name: str, table_name: str, columns: list, unique: bool = False) -> None:
    """
    Cria índice apenas se não existir.
    Evita erro 'index already exists'.
    """
    if not index_exists(table_name, index_name):
        op.create_index(index_name, table_name, columns, unique=unique)


# ===================================================
# UPGRADE
# ===================================================

def upgrade() -> None:
    """Cria todas as tabelas do sistema com preconditions."""
    
    # === Players ===
    if not table_exists("players"):
        op.create_table(
            "players",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("summoner_name", sa.String(100), nullable=False, comment="Nome do invocador (GameName#TagLine)"),
            sa.Column("summoner_id", sa.String(100), nullable=True, comment="ID do Riot"),
            sa.Column("puuid", sa.String(100), nullable=True, comment="PUUID do Riot"),
            sa.Column("region", sa.String(10), server_default="br1", comment=COMMENT_REGION),
            sa.Column("profile_icon_url", sa.String(255), nullable=True, comment="URL do ícone"),
            
            # Stats Ranqueadas
            sa.Column("current_mmr", sa.Integer(), server_default="0", comment="MMR atual ranqueada"),
            sa.Column("peak_mmr", sa.Integer(), server_default="0", comment="MMR máximo histórico"),
            sa.Column("games_played", sa.Integer(), server_default="0", comment="Partidas ranqueadas"),
            sa.Column("wins", sa.Integer(), server_default="0", comment="Vitórias ranqueadas"),
            sa.Column("losses", sa.Integer(), server_default="0", comment="Derrotas ranqueadas"),
            sa.Column("win_streak", sa.Integer(), server_default="0", comment="Sequência de vitórias"),
            
            # Stats Customizadas
            sa.Column("custom_mmr", sa.Integer(), server_default="1000", comment="MMR customizado"),
            sa.Column("custom_peak_mmr", sa.Integer(), server_default="1000", comment="MMR máximo customizado"),
            sa.Column("custom_games_played", sa.Integer(), server_default="0", comment="Partidas customizadas"),
            sa.Column("custom_wins", sa.Integer(), server_default="0", comment="Vitórias customizadas"),
            sa.Column("custom_losses", sa.Integer(), server_default="0", comment="Derrotas customizadas"),
            sa.Column("custom_win_streak", sa.Integer(), server_default="0", comment="Sequência de vitórias"),
            sa.Column("custom_lp", sa.Integer(), server_default="0", comment="LP no sistema customizado"),
            
            # KDA Stats
            sa.Column("avg_kills", sa.Float(), server_default="0.0", comment="Média de kills"),
            sa.Column("avg_deaths", sa.Float(), server_default="0.0", comment="Média de mortes"),
            sa.Column("avg_assists", sa.Float(), server_default="0.0", comment="Média de assistências"),
            sa.Column("kda_ratio", sa.Float(), server_default="0.0", comment="Razão KDA calculada"),
            
            # Campeões e Títulos (JSON)
            sa.Column("favorite_champion", sa.String(50), nullable=True, comment="Campeão favorito"),
            sa.Column("player_stats_draft", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Top 5 campeões em customs"),
            sa.Column("mastery_champions", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Top 3 maestria"),
            sa.Column("ranked_champions", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Top 5 ranqueada"),
            sa.Column("championship_titles", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Títulos conquistados"),
            
            # LCU Config
            sa.Column("lcu_port", sa.Integer(), nullable=True, comment="Porta do LCU"),
            sa.Column("lcu_protocol", sa.String(10), nullable=True, comment="Protocolo (https)"),
            sa.Column("lcu_password", sa.String(100), nullable=True, comment="Senha do LCU"),
            
            # Timestamps
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), onupdate=sa.func.now()),
            
            sa.PrimaryKeyConstraint("id"),
        )
    safe_create_index("ix_players_summoner_name", "players", ["summoner_name"], unique=True)
    
    # === Custom Matches (alinhado com Match entity) ===
    if not table_exists("custom_matches"):
        op.create_table(
            "custom_matches",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("title", sa.String(100), nullable=True, comment="Título da partida"),
            sa.Column("description", sa.String(255), nullable=True, comment="Descrição"),
            
            # Times (JSON arrays de summoner names)
            sa.Column("team1_players_json", postgresql.JSON(astext_type=sa.Text()), nullable=False, comment="Lista de jogadores time 1 (JSON)"),
            sa.Column("team2_players_json", postgresql.JSON(astext_type=sa.Text()), nullable=False, comment="Lista de jogadores time 2 (JSON)"),
            
            # Resultado
            sa.Column("winner_team", sa.Integer(), nullable=True, comment="Time vencedor (1 ou 2)"),
            sa.Column("actual_winner", sa.Integer(), nullable=True, comment="Vencedor real detectado pelo LCU"),
            
            # Metadados
            sa.Column("created_by", sa.String(100), nullable=True, comment="Criador da partida"),
            sa.Column("match_leader", sa.String(100), nullable=True, comment="Líder da partida"),
            sa.Column("game_mode", sa.String(50), server_default="CLASSIC", comment="Modo de jogo"),
            sa.Column("duration", sa.Integer(), nullable=True, comment="Duração em segundos"),
            sa.Column("status", sa.String(20), server_default="PENDING", comment="Status da partida"),
            
            # MMR dos Times
            sa.Column("average_mmr_team1", sa.Integer(), server_default="0", comment="MMR médio time 1"),
            sa.Column("average_mmr_team2", sa.Integer(), server_default="0", comment="MMR médio time 2"),
            
            # Dados de LP e MMR (JSON)
            sa.Column("lp_changes", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Mudanças de LP por jogador"),
            sa.Column("mmr_changes", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Mudanças de MMR por jogador"),
            sa.Column("participants_data", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Dados completos dos participantes"),
            
            # Dados do Draft (JSON) - ALINHADO COM SPRING BACKEND
            sa.Column("pick_ban_data", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Dados de pick/ban (UnifiedMatchData)"),
            
            # Integração LCU
            sa.Column("riot_game_id", sa.String(50), nullable=True, comment="ID do jogo na Riot"),
            sa.Column("detected_by_lcu", sa.Boolean(), server_default="false", comment="Detectado via LCU"),
            sa.Column("lcu_match_data", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Dados completos do LCU"),
            sa.Column("linked_results", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Resultados vinculados"),
            
            # Multi-instância
            sa.Column("owner_backend_id", sa.String(50), nullable=True, comment="ID do backend dono"),
            
            # Timestamps
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True, comment="Data de finalização"),
            
            sa.PrimaryKeyConstraint("id"),
        )
    safe_create_index("ix_custom_matches_status", "custom_matches", ["status"])
    safe_create_index("ix_custom_matches_riot_game_id", "custom_matches", ["riot_game_id"])
    
    # === Queue Players ===
    if not table_exists("queue_players"):
        op.create_table(
            "queue_players",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("player_id", sa.Integer(), nullable=True, comment="FK para Player"),
            sa.Column("summoner_name", sa.String(100), nullable=False, comment="Nome do invocador"),
            sa.Column("region", sa.String(10), server_default="br1", comment=COMMENT_REGION),
            
            # Dados para Matchmaking
            sa.Column("custom_lp", sa.Integer(), server_default="0", comment="LP para ordenação"),
            sa.Column("custom_mmr", sa.Integer(), server_default="1000", comment="MMR para balanceamento"),
            
            # Preferências de Lane
            sa.Column("primary_lane", sa.String(20), server_default="FILL", comment="Lane preferencial"),
            sa.Column("secondary_lane", sa.String(20), server_default="FILL", comment="Lane secundária"),
            
            # Estado na Fila
            sa.Column("join_time", sa.DateTime(timezone=True), server_default=sa.func.now(), comment="Hora de entrada"),
            sa.Column("queue_position", sa.Integer(), server_default="0", comment="Posição na fila"),
            sa.Column("is_ready", sa.Boolean(), server_default="true", comment="Se está pronto"),
            
            sa.PrimaryKeyConstraint("id"),
        )
    safe_create_index("ix_queue_players_summoner_name", "queue_players", ["summoner_name"])
    
    # === Match Votes ===
    if not table_exists("match_votes"):
        op.create_table(
            "match_votes",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("match_id", sa.Integer(), nullable=False, comment="ID da partida custom"),
            sa.Column("player_id", sa.Integer(), nullable=False, comment="ID do jogador votante"),
            sa.Column("lcu_game_id", sa.Integer(), nullable=False, comment="ID do jogo no LCU votado"),
            sa.Column("voted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), comment="Data/hora do voto"),
            
            sa.PrimaryKeyConstraint("id"),
        )
    safe_create_index("ix_match_votes_match_id", "match_votes", ["match_id"])
    
    # === Discord Config ===
    if not table_exists("discord_config"):
        op.create_table(
            "discord_config",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("guild_id", sa.String(50), nullable=False, comment="ID do servidor Discord"),
            sa.Column("guild_name", sa.String(100), nullable=True, comment="Nome do servidor"),
            sa.Column("queue_channel_id", sa.String(50), nullable=True, comment="Canal de voz da fila"),
            sa.Column("matches_channel_id", sa.String(50), nullable=True, comment="Canal de notificações"),
            sa.Column("bot_token", sa.String(100), nullable=True, comment="Token do bot"),
            sa.Column("is_active", sa.Boolean(), server_default="true", comment="Se bot está ativo"),
            
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("guild_id"),
        )
    
    # === Discord LoL Links ===
    if not table_exists("discord_lol_links"):
        op.create_table(
            "discord_lol_links",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("discord_id", sa.String(50), nullable=False, comment="ID do usuário Discord"),
            sa.Column("discord_username", sa.String(100), nullable=True, comment="Username Discord"),
            sa.Column("game_name", sa.String(50), nullable=False, comment="Nome no LoL"),
            sa.Column("tag_line", sa.String(10), nullable=False, comment="Tag (ex: BR1)"),
            sa.Column("summoner_name", sa.String(100), nullable=False, comment="Nome completo"),
            sa.Column("region", sa.String(10), server_default="br1", comment=COMMENT_REGION),
            sa.Column("verified", sa.Boolean(), server_default="false", comment="Se verificado"),
            sa.Column("active", sa.Boolean(), server_default="true", comment="Se ativo"),
            
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("discord_id"),
        )
    
    # === Settings ===
    if not table_exists("settings"):
        op.create_table(
            "settings",
            # Usa settings_key como nome da coluna para compatibilidade com schema do Spring
            sa.Column("settings_key", sa.String(191), nullable=False, comment="Chave da configuração"),
            sa.Column("value", sa.String(2000), nullable=True, comment="Valor (pode ser JSON)"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), onupdate=sa.func.now()),
            
            sa.PrimaryKeyConstraint("settings_key"),
        )
    
    # === Event Inbox ===
    if not table_exists("event_inbox"):
        op.create_table(
            "event_inbox",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("event_id", sa.String(100), nullable=False, comment="ID único do evento"),
            sa.Column("event_type", sa.String(50), nullable=False, comment="Tipo do evento"),
            sa.Column("match_id", sa.Integer(), nullable=True, comment="ID da partida relacionada"),
            sa.Column("backend_id", sa.String(50), nullable=True, comment="ID da instância backend"),
            sa.Column("payload", postgresql.JSON(astext_type=sa.Text()), nullable=True, comment="Dados do evento"),
            sa.Column("processed", sa.Boolean(), server_default="false", comment="Se já foi processado"),
            sa.Column("timestamp", sa.Integer(), nullable=False, comment="Timestamp Unix"),
            
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("event_id"),
        )
    safe_create_index("ix_event_inbox_event_type", "event_inbox", ["event_type"])
    safe_create_index("ix_event_inbox_processed", "event_inbox", ["processed"])


# ===================================================
# DOWNGRADE
# ===================================================

def downgrade() -> None:
    """Remove todas as tabelas (ordem reversa por dependências)."""
    # Drop em ordem reversa de criação
    if table_exists("event_inbox"):
        op.drop_table("event_inbox")
    if table_exists("settings"):
        op.drop_table("settings")
    if table_exists("discord_lol_links"):
        op.drop_table("discord_lol_links")
    if table_exists("discord_config"):
        op.drop_table("discord_config")
    if table_exists("match_votes"):
        op.drop_table("match_votes")
    if table_exists("queue_players"):
        op.drop_table("queue_players")
    if table_exists("custom_matches"):
        op.drop_table("custom_matches")
    if table_exists("players"):
        op.drop_table("players")
