#!/bin/bash
# =============================================================================
# Entrypoint PRODUCAO - sem postgresql-client, usa Python para aguardar o DB
# =============================================================================

set -u

export PATH="/app/.venv/bin:$PATH"
export PYTHONPATH=/app/src

echo "=========================================="
echo "Iniciando Backend Python (producao)..."
echo "=========================================="

# Extrai host/porta/user do DATABASE_URL
if [ -n "${DATABASE_URL:-}" ]; then
    DB_HOST="${DB_HOST:-$(echo "$DATABASE_URL" | sed -E 's/.*@([^:/]+).*/\1/')}"
    DB_PORT="${DB_PORT:-$(echo "$DATABASE_URL" | sed -E 's/.*:([0-9]+)\/.*/\1/')}"
fi

DB_HOST="${DB_HOST:-postgres}"
DB_PORT="${DB_PORT:-5432}"

echo "Aguardando PostgreSQL em ${DB_HOST}:${DB_PORT}..."
python - <<EOF
import socket, time, sys
host, port = "${DB_HOST}", int("${DB_PORT}")
for attempt in range(30):
    try:
        s = socket.create_connection((host, port), timeout=2)
        s.close()
        print("PostgreSQL disponivel!")
        sys.exit(0)
    except OSError:
        print(f"  tentativa {attempt + 1}/30 - aguardando...")
        time.sleep(2)
print("ERRO: PostgreSQL nao respondeu em 60s")
sys.exit(1)
EOF

echo ""
echo "Aplicando migrations..."
if python -m alembic upgrade head; then
    echo "Migrations OK!"
else
    echo "ERRO: migration falhou, abortando startup."
    exit 1
fi

echo ""
echo "Iniciando uvicorn..."
echo "=========================================="

exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8080}" \
    --workers 1  # fila, aceite e draft exigem um processo só; WORKERS é ignorado
