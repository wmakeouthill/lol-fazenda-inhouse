#!/bin/bash
# =============================================================================
# Entrypoint Script - Roda migrations automaticamente antes de iniciar
# =============================================================================

# Não usar set -e aqui para permitir tratamento de erros personalizado
set -u  # Apenas falhar em variáveis não definidas

# Adicionar bin do ambiente virtual ao PATH (se existir)
if [ -d "/app/.venv/bin" ]; then
    export PATH="/app/.venv/bin:$PATH"
fi

echo "=========================================="
echo "🚀 Iniciando Backend Python..."
echo "=========================================="

# Extrair host e porta do DATABASE_URL se não fornecidos explicitamente
# DATABASE_URL formato: postgresql+asyncpg://user:pass@host:port/db
if [ -n "$DATABASE_URL" ]; then
    DB_HOST="${DB_HOST:-$(echo $DATABASE_URL | sed -E 's/.*@([^:]+):.*/\1/')}"
    DB_PORT="${DB_PORT:-$(echo $DATABASE_URL | sed -E 's/.*:([0-9]+)\/.*/\1/')}"
    DB_USER="${DB_USER:-$(echo $DATABASE_URL | sed -E 's/.*\/\/([^:]+):.*/\1/')}"
fi

# Valores padrão
DB_HOST="${DB_HOST:-postgres}"
DB_PORT="${DB_PORT:-5432}"
DB_USER="${DB_USER:-postgres}"

# Aguarda PostgreSQL estar disponível
echo "⏳ Aguardando PostgreSQL em ${DB_HOST}:${DB_PORT}..."
while ! pg_isready -h ${DB_HOST} -p ${DB_PORT} -U ${DB_USER} -q 2>/dev/null; do
    echo "   PostgreSQL não disponível, aguardando..."
    sleep 2
done
echo "✅ PostgreSQL disponível!"

# Roda migrations
echo ""
echo "📦 Aplicando migrations..."
cd /app

# Verificar se alembic está disponível
if ! poetry run python -c "import alembic" 2>/dev/null; then
    echo "⚠️ Alembic não encontrado, tentando instalar dependências..."
    poetry install --no-interaction
fi

# Executar migrations
echo "   Executando: poetry run python -m alembic upgrade head"
if poetry run python -m alembic upgrade head 2>&1; then
    echo "✅ Migrations aplicadas com sucesso!"
else
    MIGRATION_EXIT_CODE=$?
    echo "⚠️ Migrations retornaram código $MIGRATION_EXIT_CODE"
    echo "   Continuando mesmo assim (pode ser OK se já aplicadas ou se não houver migrations)"
fi

# Inicia aplicação
echo ""
echo "🌐 Iniciando FastAPI..."
echo "=========================================="

exec poetry run uvicorn app.main:app \
    --host 0.0.0.0 \
    --port ${PORT:-8080} \
    --reload
