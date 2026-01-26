"""Rename settings.key to settings_key

Revision ID: 003_rename_settings_key
Revises: 002_add_player_state_deleted_at
Create Date: 2026-01-26

Compatibilidade com schema do Spring Backend.
A coluna 'key' é palavra reservada em alguns bancos.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "003_rename_settings_key"
down_revision = "002_add_player_state_deleted_at"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Renomeia coluna key para settings_key na tabela settings."""
    # Verificar se a coluna 'key' existe (banco antigo)
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    
    if inspector.has_table("settings"):
        columns = [col["name"] for col in inspector.get_columns("settings")]
        
        if "key" in columns and "settings_key" not in columns:
            # Renomear coluna key -> settings_key
            op.alter_column(
                "settings",
                "key",
                new_column_name="settings_key",
                existing_type=sa.String(191),
                existing_nullable=False,
            )
            print("✅ Coluna 'key' renomeada para 'settings_key'")
        elif "settings_key" in columns:
            print("ℹ️ Coluna 'settings_key' já existe, nada a fazer")
        else:
            print("⚠️ Tabela settings existe mas sem coluna 'key' ou 'settings_key'")


def downgrade() -> None:
    """Reverte renomeação de settings_key para key."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    
    if inspector.has_table("settings"):
        columns = [col["name"] for col in inspector.get_columns("settings")]
        
        if "settings_key" in columns and "key" not in columns:
            op.alter_column(
                "settings",
                "settings_key",
                new_column_name="key",
                existing_type=sa.String(191),
                existing_nullable=False,
            )
