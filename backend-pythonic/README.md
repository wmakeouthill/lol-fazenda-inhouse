# 🐍 LoL Matchmaking Backend - Python/FastAPI

Backend para sistema de matchmaking de partidas customizadas de League of Legends, migrado de Spring Boot para Python seguindo Clean Architecture e DDD.

## 🏗️ Arquitetura

```
src/app/
├── domain/           # Núcleo - Regras de negócio (entidades, schemas, repos)
├── application/      # Casos de uso - Orquestração de serviços
├── infrastructure/   # Adaptadores - Implementações técnicas (DB, Cache, APIs)
└── interfaces/       # Interface - REST API, WebSocket handlers
```

## 🚀 Quick Start

### Pré-requisitos

- Python 3.12+
- Poetry 1.8+
- PostgreSQL 16+

> **Nota**: Este projeto usa cache em memória com asyncio, não requer Redis.

### Instalação

```bash
# Instalar dependências
poetry install

# Configurar variáveis de ambiente
cp .env.example .env
# Editar .env com suas configurações

# Executar migrations
poetry run alembic upgrade head

# Iniciar servidor de desenvolvimento
poetry run uvicorn app.main:app --reload --port 8080
```

### Docker

```bash
# Iniciar todos os serviços
docker-compose up -d

# Apenas backend
docker-compose up -d backend
```

### Rebuild das imagens (sem cache)

> Útil quando você altera código do backend Python/gRPC ou dos frontends e quer garantir que a imagem Docker não use cache antigo.

```bash
# Backend Python + gRPC (serviço backend-python do docker-compose.dev.yml)
docker-compose -f docker-compose.dev.yml build --no-cache backend-python
docker-compose -f docker-compose.dev.yml up -d backend-python

# Frontend Angular (dev server em http://localhost:4200)
docker-compose -f docker-compose.dev.yml build --no-cache frontend-angular
docker-compose -f docker-compose.dev.yml up -d frontend-angular

# Frontend React (dev server em http://localhost:3000)
docker-compose -f docker-compose.dev.yml build --no-cache frontend-react
docker-compose -f docker-compose.dev.yml up -d frontend-react

# Rebuild completo de todas as imagens de desenvolvimento
docker-compose -f docker-compose.dev.yml build --no-cache
docker-compose -f docker-compose.dev.yml up -d
```

## 📚 Documentação

- [Plano de Migração](./MIGRATION-PLAN.md)
- [Padrões de Concorrência Python](./docs/PYTHON-CONCURRENCY-PATTERNS.md)
- [API Documentation](http://localhost:8080/docs) (Swagger UI)
- [ReDoc](http://localhost:8080/redoc)

## 🧪 Testes

```bash
# Executar todos os testes
poetry run pytest

# Com cobertura
poetry run pytest --cov=app --cov-report=html

# Apenas testes unitários
poetry run pytest tests/unit

# Apenas testes de integração
poetry run pytest tests/integration
```

## 🔧 Desenvolvimento

### Linting

```bash
# Verificar código
poetry run ruff check .

# Corrigir automaticamente
poetry run ruff check --fix .

# Type checking
poetry run mypy src/
```

### Migrations

```bash
# Criar nova migration
poetry run alembic revision --autogenerate -m "descrição"

# Aplicar migrations
poetry run alembic upgrade head

# Reverter última migration
poetry run alembic downgrade -1
```

## 📋 Endpoints Principais

| Endpoint | Método | Descrição |
|----------|--------|-----------|
| `/api/queue/status` | GET | Status da fila de matchmaking |
| `/api/queue/join` | POST | Entrar na fila |
| `/api/queue/leave` | POST | Sair da fila |
| `/api/player/{name}` | GET | Dados do jogador |
| `/api/match/{id}` | GET | Dados da partida |
| gRPC :50052 | gRPC | Eventos em tempo real e ações (WebSocket desativado – Fase 7) |

## 🔐 Autenticação

Todas as requisições autenticadas requerem o header:

```
X-Summoner-Name: GameName#TagLine
```

## ✅ Idempotência (ações críticas)

Para ações críticas (fila, aceitar/recusar, draft), é obrigatório enviar:

```
Idempotency-Key: <uuid>
```

Requisições repetidas com a mesma chave retornam a **mesma resposta** e o **mesmo status**.

## 📦 Estrutura de Dependências

```
interfaces → application → domain ← infrastructure
```

- **domain**: Não importa de outras camadas (núcleo isolado)
- **application**: Importa apenas do domain
- **infrastructure**: Implementa interfaces do domain
- **interfaces**: Usa application para processar requests

## 🤝 Contribuindo

1. Siga as [regras de desenvolvimento Python](../regras-desenvolvimento-python-react/)
2. Mantenha cobertura de testes >= 80%
3. Use type hints em todas as funções
4. Execute `ruff` e `mypy` antes de commitar

## 📄 Licença

Projeto privado - Fazenda Inhouse
