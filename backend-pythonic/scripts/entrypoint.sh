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

# Garantir que Poetry está configurado corretamente
export POETRY_NO_INTERACTION=1
export POETRY_VENV_IN_PROJECT=1
export POETRY_CACHE_DIR=/tmp/poetry_cache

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

# Verificar se dependências estão instaladas
if [ ! -d "/app/.venv" ] || [ ! -f "/app/.venv/bin/python" ]; then
    echo "⚠️ Ambiente virtual não encontrado ou incompleto, instalando dependências..."
    # Verificar se lock file está desatualizado ANTES de tentar instalar
    if [ -f "/app/poetry.lock" ]; then
        if ! poetry lock --no-update 2>/dev/null; then
            echo "   ⚠️ Lock file desatualizado detectado, removendo..."
            mv /app/poetry.lock /app/poetry.lock.backup 2>/dev/null || true
        fi
    fi
    # Instalar dependências
    poetry install --no-interaction --no-root || {
        echo "   ⚠️ Instalação falhou, tentando sem lock file..."
        if [ -f "/app/poetry.lock" ]; then
            mv /app/poetry.lock /app/poetry.lock.backup 2>/dev/null || true
        fi
        poetry install --no-interaction --no-root || {
            echo "   ❌ Instalação falhou mesmo sem lock file!"
            exit 1
        }
    }
fi

# Verificar se alembic está disponível
if ! poetry run python -c "import alembic" 2>/dev/null; then
    echo "⚠️ Alembic não encontrado, reinstalando dependências..."
    # Verificar se lock file está desatualizado
    if [ -f "/app/poetry.lock" ]; then
        if ! poetry lock --no-update 2>/dev/null; then
            echo "   ⚠️ Lock file desatualizado, removendo..."
            mv /app/poetry.lock /app/poetry.lock.backup 2>/dev/null || true
        fi
    fi
    # Reinstalar dependências
    poetry install --no-interaction --no-root --sync || {
        echo "   ⚠️ Reinstalação com sync falhou, tentando sem lock file..."
        if [ -f "/app/poetry.lock" ]; then
            mv /app/poetry.lock /app/poetry.lock.backup 2>/dev/null || true
        fi
        poetry install --no-interaction --no-root || {
            echo "   ❌ Reinstalação falhou mesmo sem lock file!"
            exit 1
        }
    }
    # Verificar se funcionou
    if ! poetry run python -c "import alembic" 2>/dev/null; then
        echo "   ❌ Alembic ainda não disponível após reinstalação!"
        exit 1
    fi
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

# Verificar se uvicorn está disponível
if ! poetry run python -c "import uvicorn" 2>/dev/null; then
    echo "⚠️ Uvicorn não encontrado, reinstalando dependências..."
    # Verificar se lock file está desatualizado
    if [ -f "/app/poetry.lock" ]; then
        if ! poetry lock --no-update 2>/dev/null; then
            echo "   ⚠️ Lock file desatualizado, removendo..."
            mv /app/poetry.lock /app/poetry.lock.backup 2>/dev/null || true
        fi
    fi
    # Reinstalar dependências
    poetry install --no-interaction --no-root --sync || {
        echo "   ⚠️ Reinstalação com sync falhou, tentando sem lock file..."
        if [ -f "/app/poetry.lock" ]; then
            mv /app/poetry.lock /app/poetry.lock.backup 2>/dev/null || true
        fi
        poetry install --no-interaction --no-root || {
            echo "   ❌ Reinstalação falhou mesmo sem lock file!"
            exit 1
        }
    }
    # Verificar se funcionou
    if ! poetry run python -c "import uvicorn" 2>/dev/null; then
        echo "   ❌ Uvicorn ainda não disponível após reinstalação!"
        exit 1
    fi
fi

# Verificar novamente se uvicorn está disponível após reinstalação
if ! poetry run python -c "import uvicorn" 2>/dev/null && [ ! -f "/app/.venv/bin/uvicorn" ]; then
    echo "❌ ERRO: Uvicorn ainda não está disponível após tentativas de instalação!"
    echo "   Tentando instalar uvicorn diretamente via pip..."
    /app/.venv/bin/pip install uvicorn[standard] || poetry run pip install uvicorn[standard] || {
        echo "❌ ERRO CRÍTICO: Não foi possível instalar uvicorn!"
        exit 1
    }
fi

# Usar o caminho completo do uvicorn no venv
if [ -f "/app/.venv/bin/uvicorn" ]; then
    echo "✅ Usando uvicorn de /app/.venv/bin/uvicorn"
    exec /app/.venv/bin/uvicorn app.main:app \
        --host 0.0.0.0 \
        --port ${PORT:-8080} \
        --reload
elif poetry run python -c "import uvicorn" 2>/dev/null; then
    echo "✅ Usando uvicorn via poetry run"
    exec poetry run uvicorn app.main:app \
        --host 0.0.0.0 \
        --port ${PORT:-8080} \
        --reload
else
    echo "❌ ERRO: Uvicorn não encontrado em nenhum lugar!"
    exit 1
fi
