# WatcherService

**Monitoring-as-a-Service** — A scalable, decoupled cloud service that ingests user-defined monitoring rules via a REST API and continuously tracks real-world data sources (cryptocurrency prices, weather conditions), alerting users in real time when thresholds are crossed.

CSCI 5253 — Datacenter Scale Computing

---

## Architecture

```
User/Client ──► FastAPI (REST) ──► PostgreSQL (rules & alerts)
                                        │
                Poller Workers ──► Redis (latest values)
                (CoinGecko,            │
                 Open-Meteo)     Evaluator Workers
                                   │ breach? │
                                   ▼         │
                              RabbitMQ       │
                                   │         │
                              Notifier Workers
                              (SendGrid email)
```

**Six cloud-native components:** FastAPI · PostgreSQL · Redis · RabbitMQ · Docker/Kubernetes · SendGrid

---

## Quick Start (Docker Compose)

```bash
# Clone and start all services
cd watcherservice
docker compose up --build

# API is now at http://localhost:8000
# RabbitMQ management UI at http://localhost:15672 (guest/guest)
```

### Create a watcher

```bash
# Alert me if Bitcoin drops below $90,000
curl -X POST http://localhost:8000/watchers \
  -H "Content-Type: application/json" \
  -d '{
    "data_source": "crypto:bitcoin",
    "operator": "lt",
    "threshold": 90000,
    "notification_email": "you@example.com"
  }'

# Alert me if wind in Boulder exceeds 40 mph
curl -X POST http://localhost:8000/watchers \
  -H "Content-Type: application/json" \
  -d '{
    "data_source": "weather:40.01,-105.27:wind_speed_10m",
    "operator": "gt",
    "threshold": 40,
    "notification_email": "you@example.com"
  }'
```

### API Endpoints

| Method   | Path                              | Description                |
|----------|-----------------------------------|----------------------------|
| `POST`   | `/watchers`                       | Create a monitoring rule   |
| `GET`    | `/watchers`                       | List all rules             |
| `GET`    | `/watchers/{id}`                  | Get a single rule          |
| `PATCH`  | `/watchers/{id}`                  | Update a rule              |
| `DELETE` | `/watchers/{id}`                  | Delete a rule              |
| `GET`    | `/watchers/{id}/alerts`           | Alert history for a rule   |
| `GET`    | `/health`                         | Health check (all infra)   |

Interactive docs: http://localhost:8000/docs

---

## Data Sources

### Crypto (CoinGecko)

Format: `crypto:<coin_id>`

Examples: `crypto:bitcoin`, `crypto:ethereum`, `crypto:solana`

The value tracked is the current USD price.

### Weather (Open-Meteo)

Format: `weather:<lat>,<lon>:<metric>`

Supported metrics: `temperature_2m`, `wind_speed_10m`, `relative_humidity_2m`, `precipitation`, `apparent_temperature`, `wind_gusts_10m`

Example: `weather:40.01,-105.27:wind_speed_10m` (Boulder, CO wind speed)

### Operators

| Operator | Meaning                  |
|----------|--------------------------|
| `lt`     | Less than                |
| `gt`     | Greater than             |
| `lte`    | Less than or equal to    |
| `gte`    | Greater than or equal to |
| `eq`     | Equal to                 |

---

## Deploying to GKE

```bash
# Set your GCP project
export GCP_PROJECT=your-project-id
export GKE_CLUSTER=your-cluster
export GKE_ZONE=us-central1-a

# If you have a SendGrid key, set it in k8s/config.yaml

# Run the deploy script
chmod +x deploy_gke.sh
./deploy_gke.sh
```

The script builds all four Docker images, pushes them to GCR, and applies the Kubernetes manifests. The API service is exposed via a LoadBalancer.

---

## Testing

```bash
# Install dependencies
pip install -r requirements.txt

# Run unit tests
pytest tests/ -v
```

Tests cover operator logic, data-source parsing, Redis format validation, and full API CRUD via FastAPI's TestClient with an in-memory SQLite backend.

---

## Configuration

All settings are read from environment variables prefixed with `WATCHER_`:

| Variable                     | Default                     | Description                  |
|------------------------------|-----------------------------|------------------------------|
| `WATCHER_POSTGRES_HOST`      | `postgres`                  | PostgreSQL hostname          |
| `WATCHER_POSTGRES_PORT`      | `5432`                      | PostgreSQL port              |
| `WATCHER_POSTGRES_USER`      | `watcher`                   | DB username                  |
| `WATCHER_POSTGRES_PASSWORD`  | `watcherpass`               | DB password                  |
| `WATCHER_POSTGRES_DB`        | `watcherdb`                 | DB name                      |
| `WATCHER_REDIS_HOST`         | `redis`                     | Redis hostname               |
| `WATCHER_REDIS_PORT`         | `6379`                      | Redis port                   |
| `WATCHER_RABBITMQ_HOST`      | `rabbitmq`                  | RabbitMQ hostname            |
| `WATCHER_RABBITMQ_PORT`      | `5672`                      | RabbitMQ port                |
| `WATCHER_SENDGRID_API_KEY`   | (empty)                     | SendGrid API key             |
| `WATCHER_SENDGRID_FROM_EMAIL`| `alerts@watcherservice.dev` | Sender email                 |
| `WATCHER_POLL_INTERVAL`      | `30`                        | Seconds between poll cycles  |
| `WATCHER_EVAL_INTERVAL`      | `10`                        | Seconds between eval cycles  |

When `SENDGRID_API_KEY` is empty, the notifier logs emails to stdout instead of sending them — useful for local development.

---

## Project Structure

```
watcherservice/
├── api/
│   ├── main.py              # FastAPI application
│   ├── models.py            # SQLAlchemy ORM models
│   └── schemas.py           # Pydantic request/response schemas
├── poller/
│   └── worker.py            # Data polling worker (CoinGecko + Open-Meteo → Redis)
├── evaluator/
│   └── worker.py            # Rule evaluation worker (Redis + Postgres → RabbitMQ)
├── notifier/
│   └── worker.py            # Notification worker (RabbitMQ → SendGrid)
├── k8s/
│   ├── namespace.yaml
│   ├── config.yaml          # ConfigMap + Secret
│   ├── postgres.yaml
│   ├── redis.yaml
│   ├── rabbitmq.yaml
│   ├── api.yaml             # Deployment + Service + HPA
│   ├── poller.yaml
│   ├── evaluator.yaml
│   └── notifier.yaml
├── tests/
│   └── test_watcherservice.py
├── shared_config.py         # Pydantic settings (shared across services)
├── docker-compose.yml       # Local development stack
├── Dockerfile.api
├── Dockerfile.poller
├── Dockerfile.evaluator
├── Dockerfile.notifier
├── deploy_gke.sh            # GKE deployment script
└── requirements.txt
```
