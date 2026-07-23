# Deployment Guide

## Deployment Flow

```mermaid
flowchart TD
    Start[Start Deployment] --> PreCheck{Pre-flight Checks}
    PreCheck -->|Pass| Build[Build & Test]
    PreCheck -->|Fail| Fix[Fix Issues]
    Fix --> PreCheck

    Build -->|Tests Pass| DockerBuild[Docker Build]
    Build -->|Tests Fail| Fix

    DockerBuild -->|Image Ready| PushRegistry[Push to Registry]
    PushRegistry --> DeployDev[Deploy to Dev]
    DeployDev --> SmokeTest[Smoke Tests]
    SmokeTest -->|Pass| DeployStaging[Deploy to Staging]
    SmokeTest -->|Fail| Rollback[Rollback Dev]
    Rollback --> Fix

    DeployStaging --> IntegrationTests[Integration Tests]
    IntegrationTests -->|Pass| Approval[Manual Approval]
    IntegrationTests -->|Fail| RollbackStaging[Rollback Staging]
    RollbackStaging --> Fix

    Approval --> DeployProd[Deploy to Production]
    DeployProd --> HealthCheck[Health Checks]
    HealthCheck -->|Pass| Monitor[Monitor Metrics]
    HealthCheck -->|Fail| RollbackProd[Rollback Production]
    RollbackProd --> PostMortem[Post-mortem]

    Monitor --> Complete[Deployment Complete]
```

## Configuration

```mermaid
flowchart LR
    subgraph "Environment Variables"
        ENV[.env]
    end

    subgraph "Config Files"
        YAML[config.yaml]
        SECRET[secrets.yaml]
    end

    subgraph "Runtime Config"
        APP[App Config]
    end

    ENV --> APP
    YAML --> APP
    SECRET --> APP
```

### Required Environment Variables

| Variable | Description | Example |
|----------|-------------|---------|
| `DATABASE_URL` | PostgreSQL connection string | `postgresql+asyncpg://user:pass@db:5432/app` |
| `REDIS_URL` | Redis connection string | `redis://redis:6379/0` |
| `JWT_SECRET` | JWT signing secret | Random 256-bit hex string |
| `JWT_EXPIRY` | Token expiry (seconds) | `3600` |
| `API_KEY_SALT` | API key hashing salt | Random string |
| `LOG_LEVEL` | Logging level | `INFO` |
| `ALLOWED_ORIGins` | CORS origins | `https://app.example.com` |
| `RATE_LIMIT_FREE` | Free tier limit/min | `30` |
| `RATE_LIMIT_PRO` | Pro tier limit/min | `120` |
| `RATE_LIMIT_ENTERPRISE` | Enterprise limit/min | `600` |

### config.yaml

```yaml
server:
  host: "0.0.0.0"
  port: 8000
  workers: 4
  timeout: 120

database:
  pool_size: 20
  max_overflow: 10
  pool_timeout: 30
  pool_recycle: 3600

redis:
  max_connections: 50
  socket_timeout: 5

logging:
  format: "json"
  level: "INFO"
  outputs:
    - type: "stdout"
    - type: "file"
      path: "/var/log/app/server.log"
      rotation: "daily"
      retention: 30

monitoring:
  enabled: true
  metrics_port: 9090
  health_check_interval: 30
  alerting:
    enabled: true
    webhook_url: "https://hooks.slack.com/services/xxx"
    thresholds:
      error_rate: 0.05
      latency_p99: 2000
      memory_usage: 0.85
```

## Docker Deployment

### Dockerfile

```mermaid
flowchart TD
    Base[python:3.11-slim] --> Deps[Install dependencies]
    Deps --> App[Copy application]
    App --> User[Create non-root user]
    User --> Expose[EXPOSE 8000]
    Expose --> CMD[CMD uvicorn app:main]
```

### Docker Compose

```yaml
version: "3.8"
services:
  api:
    build: .
    ports:
      - "8000:8000"
    environment:
      - DATABASE_URL=postgresql+asyncpg://user:pass@db:5432/app
      - REDIS_URL=redis://redis:6379/0
      - JWT_SECRET=${JWT_SECRET}
    depends_on:
      db:
        condition: service_healthy
      redis:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/v1/health"]
      interval: 30s
      timeout: 10s
      retries: 3

  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: app
      POSTGRES_USER: user
      POSTGRES_PASSWORD: pass
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U user -d app"]
      interval: 10s
      timeout: 5s
      retries: 5

  redis:
    image: redis:7-alpine
    volumes:
      - redisdata:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5

  nginx:
    image: nginx:alpine
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./nginx.conf:/etc/nginx/nginx.conf
    depends_on:
      - api

volumes:
  pgdata:
  redisdata:
```

## Health Checks

```mermaid
flowchart TD
    Probe[Health Probe] --> Type{Probe Type}

    Type -->|Liveness| Liveness[Liveness Check]
    Type -->|Readiness| Readiness[Readiness Check]
    Type -->|Full| Full[Full Health Check]

    Liveness --> ProcessAlive{Process Alive?}
    ProcessAlive -->|Yes| 200[200 OK]
    ProcessAlive -->|No| Restart[Container Restart]

    Readiness --> DB{DB Connected?}
    DB -->|Yes| Redis{Redis Connected?}
    DB -->|No| 503[503 Not Ready]
    Redis -->|Yes| Queue{Queue Connected?}
    Redis -->|No| 503
    Queue -->|Yes| 200
    Queue -->|No| 503

    Full --> LivenessChecks[Check All Components]
    LivenessChecks --> ComponentStatus[Component Status]
    ComponentStatus --> 200
```

### Health Check Endpoints

| Endpoint | Purpose | Kubernetes Probe |
|----------|---------|-----------------|
| `GET /v1/health/live` | Process alive | livenessProbe |
| `GET /v1/health/ready` | Ready to serve traffic | readinessProbe |
| `GET /v1/health` | Full status with metrics | startupProbe |

## Kubernetes Deployment

```mermaid
flowchart TD
    Ingress[Ingress Controller] --> Service[Kubernetes Service]
    Service --> Pod1[Pod 1]
    Service --> Pod2[Pod 2]
    Service --> Pod3[Pod 3]

    Pod1 --> App1[API Container]
    Pod2 --> App2[API Container]
    Pod3 --> App3[API Container]

    App1 --> DB[(PostgreSQL)]
    App2 --> DB
    App3 --> DB

    App1 --> Redis[(Redis)]
    App2 --> Redis
    App3 --> Redis

    HPA[Horizontal Pod Autoscaler] -->|Scale| Pod1
    HPA -->|Scale| Pod2
    HPA -->|Scale| Pod3
```

### HPA Configuration

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: api-hpa
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: api
  minReplicas: 2
  maxReplicas: 10
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 70
    - type: Resource
      resource:
        name: memory
        target:
          type: Utilization
          averageUtilization: 80
```

## Monitoring & Alerting

```mermaid
flowchart LR
    subgraph "Metrics Collection"
        App[API Server] -->|/metrics| Prometheus[Prometheus]
        App -->|Traces| Jaeger[Jaeger]
        App -->|Logs| ELK[Elasticsearch]
    end

    subgraph "Visualization"
        Prometheus --> Grafana[Grafana Dashboards]
        Jaeger --> Grafana
        ELK --> Kibana[Kibana Dashboards]
    end

    subgraph "Alerting"
        Prometheus --> AlertManager[Alertmanager]
        AlertManager --> Slack[Slack]
        AlertManager --> PagerDuty[PagerDuty]
        AlertManager --> Email[Email]
    end
```

### Key Metrics

| Metric | Description | Alert Threshold |
|--------|-------------|-----------------|
| `http_requests_total` | Total HTTP requests | - |
| `http_request_duration_seconds` | Request latency histogram | p99 > 2s |
| `http_requests_errors_total` | Error count | rate > 5% |
| `websocket_connections_active` | Active WebSocket connections | > 1000 |
| `background_tasks_active` | Active background tasks | > 50 |
| `database_pool_active` | Active DB connections | > 80% pool |
| `redis_memory_used_bytes` | Redis memory usage | > 80% max |

### Prometheus Configuration

```yaml
scrape_configs:
  - job_name: "prompt-system-api"
    static_configs:
      - targets: ["api:9090"]
    scrape_interval: 15s
```

## Backup & Recovery

```mermaid
flowchart TD
    subgraph "Backup Schedule"
        Daily[Daily Backup]
        Weekly[Weekly Backup]
        Realtime[WAL Archiving]
    end

    Daily -->|pg_dump| S3[(S3 Bucket)]
    Weekly -->|Full dump| S3
    Realtime -->|Continuous| S3

    S3 --> Restore{Recovery Needed?}
    Restore -->|Yes| PointInTime[Point-in-time Recovery]
    Restore -->|No| Monitor[Continue Monitoring]
    PointInTime --> WAL[WAL Replay]
    WAL --> NewDB[(New DB)]
    NewDB --> Verify[Verify Data]
    Verify --> Resume[Resume Operations]
```

## Rollback Procedure

```mermaid
flowchart TD
    Alert[Alert Triggered] --> Assess{Severity}
    Assess -->|Low| Fix[Hotfix]
    Assess -->|High| Rollback[Rollback]

    Fix --> Test[Run Tests]
    Test -->|Pass| Deploy[Redeploy]
    Test -->|Fail| Rollback

    Rollback --> Previous[Previous Version]
    Previous --> HealthCheck[Health Check]
    HealthCheck -->|Pass| Notify[Notify Team]
    HealthCheck -->|Fail| Escalate[Escalate]

    Deploy --> HealthCheck
    Notify --> Document[Document]
```

## Post-Deployment Checklist

- [ ] All health endpoints returning 200
- [ ] No increase in error rate (5xx)
- [ ] Latency within acceptable bounds (p99 < 2s)
- [ ] WebSocket connections stable
- [ ] Background tasks executing correctly
- [ ] Monitoring dashboards showing expected patterns
- [ ] Alert thresholds reviewed for new traffic patterns
- [ ] Team notified of deployment completion
