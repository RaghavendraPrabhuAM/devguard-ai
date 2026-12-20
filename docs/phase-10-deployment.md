# Phase 10: Production Deployment (Docker and AWS)

## Purpose

Package DevGuard so it runs on any server with Docker, put it behind HTTPS, and deploy new versions from GitHub with one tag push. This phase **writes** the AWS setup; it does not create any AWS resources or spend money. Follow the steps below when you are ready.

## What was added

```
backend/Dockerfile            # one image for api, worker and migrate (non-root, venv only)
backend/.dockerignore
frontend/Dockerfile           # Next.js standalone server (non-root, no node_modules)
frontend/.dockerignore
frontend/next.config.ts       # output: "standalone"
docker-compose.prod.yml       # postgres, redis, migrate, api, worker, frontend, nginx
.env.production.example       # every setting production needs (copy to .env.production)
infrastructure/nginx/templates/default.conf.template   # HTTPS, HSTS, routing, limits
infrastructure/deploy/certs.sh    # Let's Encrypt certificate: first issue and renewal
infrastructure/deploy/deploy.sh   # pull a tag, migrate, restart, wait for health
.github/workflows/deploy.yml      # build, push to ECR, deploy over SSM (OIDC, no keys)
```

## Architecture

```
            Internet
               │ 80/443 (only open ports)
          ┌────▼─────┐
          │  Nginx   │  TLS (Let's Encrypt), HSTS, 20 req/s per IP, 6 MB webhook limit
          └─┬──────┬─┘
   /api,/health │      │ everything else
     ┌──────▼─┐  ┌─▼────────┐
     │  api   │  │ frontend │   Next.js standalone
     │uvicorn │  └──────────┘
     └─┬────┬─┘
       │    │ Celery tasks
       │  ┌─▼──────┐   Semgrep + Bandit run inside this container
       │  │ worker │── HTTPS ──► GitHub API, Gemini API
       │  └─┬──────┘
  ┌────▼────▼─┐ ┌───────┐
  │ Postgres  │ │ Redis │   internal network only (or RDS / ElastiCache)
  │ +pgvector │ └───────┘
  └───────────┘
```

`migrate` is a one-shot container that runs `alembic upgrade head` and loads the guideline knowledge base. The API and worker start only after it succeeds, so a release never runs against an old schema.

## Hardening built into the containers

| Control | api / worker / migrate | frontend |
|---|---|---|
| Runs as non-root user | uid 10001 | `node` |
| Read-only root filesystem, size-limited `/tmp` tmpfs | yes | yes |
| All Linux capabilities dropped, `no-new-privileges` | yes | yes |
| Health check | `/health/live`, and the worker answers `celery inspect ping` | `GET /` |
| Secrets | env file plus the GitHub key as a Docker secret file, never in the image | none |
| Logs | rotated at 10 MB × 5 files | same |

**Scanner sandbox in production.** In development the worker starts a throwaway `devguard-scanner` container per review (`--network none`, read-only). Inside Docker that would mean mounting `/var/run/docker.sock` into the worker, which gives it root on the host. That trade-off is worse, so production runs Semgrep and Bandit in-process (`SCANNER_MODE=local`) inside the already-hardened worker container: non-root, read-only, no capabilities, with the scan timeout still enforced. The scanners only parse code and never execute it. For stronger isolation, run the worker on its own instance, or use gVisor (`runtime: runsc`) for the worker service.

## Local verification (done 2026-12-20, Windows 11 + Docker Desktop)

The images were built and the full production stack was started on this PC with a self-signed certificate for `localhost` (`HTTP_PORT=8080`, `HTTPS_PORT=8443`, no Gemini or GitHub keys):

| Check | Result |
|---|---|
| Image sizes | backend 921 MB (Semgrep is most of it), frontend 323 MB |
| `migrate` | applied both migrations, loaded 14 guideline docs, exited 0 |
| Health | api, worker (`celery inspect ping`), frontend, postgres, redis all healthy |
| `https://…/health/ready` through Nginx | `ok`, pgvector 0.8.1, Redis ok |
| `http://…` | 301 redirect to https |
| Headers on the dashboard | HSTS, `X-Frame-Options: DENY`, `Referrer-Policy`, `Server: nginx` with no version |
| Register, then log in through Nginx | 201 and 200 |
| Demo review run **inside the worker container** | completed: 15 findings (11 high, 4 medium), 12 backed by Semgrep or Bandit running in-container |
| Container hardening | runs as uid 10001; writing to `/etc` fails with "Read-only file system" |
| Webhook without a configured secret | 503 "Webhook secret not configured" (fails closed) |
| Frontend bundle | calls `/api/v1` on the same origin, with no `localhost:8000` left in it |

The stack was then removed (`down -v`), and the throwaway `.env.production`, key and certificate were deleted.

## Option A: one EC2 instance (recommended to start)

Everything runs in `docker-compose.prod.yml` on one machine.

Cost estimate (us-east-1, on-demand, December 2026 list prices; check the [AWS pricing calculator](https://calculator.aws/) before creating anything):

| Item | Size | Approx. per month |
|---|---|---|
| EC2 | t3.medium (2 vCPU, 4 GB): Semgrep needs about 1 GB per concurrent scan | ~$30 |
| EBS gp3 | 30 GB | ~$2.40 |
| Elastic IP | attached to a running instance | ~$3.60 |
| ECR | ~2 GB of images | ~$0.20 |
| Data transfer | low | ~$1 |
| **Total** | | **≈ $37/month** (the free tier covers a t3.micro, but that is too small for Semgrep) |

### One-time setup

1. **Domain:** point an A record (for example `devguard.yourdomain.com`) at the instance's Elastic IP.
2. **EC2:** launch Ubuntu 24.04, t3.medium, 30 GB gp3. Security group inbound: **80 and 443 only**, with no SSH (use Session Manager). Attach an IAM instance profile with `AmazonSSMManagedInstanceCore` and `AmazonEC2ContainerRegistryReadOnly`.
3. On the instance (through Session Manager):
   ```bash
   sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 git awscli
   sudo usermod -aG docker ssm-user
   sudo git clone https://github.com/<you>/devguard-ai /opt/devguard && cd /opt/devguard
   sudo cp .env.production.example .env.production && sudo nano .env.production   # fill in CHANGE_ME
   sudo mkdir -p secrets && sudo nano secrets/github-app.pem                       # paste the App key
   sudo sh infrastructure/deploy/certs.sh you@yourdomain.com                       # HTTPS certificate
   sudo docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
   ```
4. **GitHub App settings:** set the webhook URL to `https://DOMAIN/api/v1/webhooks/github` and the callback URL to `https://DOMAIN/api/v1/auth/github/callback`.
5. **Certificate renewal:** add the cron line from the top of `certs.sh`.
6. **Backups:** turn on daily EBS snapshots (Data Lifecycle Manager), or run `pg_dump` from cron to S3.

### Automatic deploys (GitHub Actions)

1. Create two ECR repositories: `devguard-backend` and `devguard-frontend`.
2. Create an IAM OIDC identity provider for `token.actions.githubusercontent.com`, and a role that only your repository can assume (`repo:<you>/devguard-ai:environment:production`). Give the role these permissions: ECR push on the two repositories, and `ssm:SendCommand` and `ssm:GetCommandInvocation` on the one instance.
3. In the GitHub repository settings, add the variables `AWS_REGION`, `ECR_REGISTRY`, `EC2_INSTANCE_ID` and `APP_DIR=/opt/devguard`, and the secret `AWS_DEPLOY_ROLE_ARN`. Optionally add required reviewers to the `production` environment.
4. Release with `git tag v1.0.0 && git push origin v1.0.0`. The workflow builds both images, pushes them, and runs `deploy.sh` on the instance. `deploy.sh` migrates, restarts the services and fails if `/health/ready` is not healthy within 150 s.

Until those variables exist, the workflow is skipped, so pushing this repository changes nothing on AWS.

## Option B: managed database and cache (more availability, more cost)

Use **RDS for PostgreSQL 17** (pgvector is a supported extension: run `CREATE EXTENSION vector;` once) and **ElastiCache for Redis**. Set `DATABASE_URL` and `REDIS_URL` in `.env.production`, and start only the app services:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --no-deps migrate api worker frontend nginx
```

This adds roughly $15/month for db.t4g.micro and $12/month for cache.t4g.micro, and gives automated backups, point-in-time recovery and encryption at rest. Turn on storage encryption and keep both services in private subnets that only the instance's security group can reach.

Later steps: the API and worker can move to ECS Fargate behind an ALB with an ACM certificate (the same images work unchanged), with secrets in AWS Secrets Manager.

## Operations

| Task | Command (from /opt/devguard) |
|---|---|
| Status | `docker compose -f docker-compose.prod.yml ps` |
| Logs | `docker compose -f docker-compose.prod.yml logs -f api worker` |
| Roll back | `sh infrastructure/deploy/deploy.sh v0.9.0 <registry>` (migrations are additive; check before downgrading) |
| Scale workers | set `WORKER_CONCURRENCY`, or `up -d --scale worker=2` |
| Re-index guidelines | `docker compose -f docker-compose.prod.yml run --rm migrate` |
| MCP server | `docker compose -f docker-compose.prod.yml run --rm -i -e MCP_USER_EMAIL=you@x api python -m app.mcp_server` |

## Production checklist

- [ ] `SECRET_KEY` is 32+ random characters. The API refuses to start otherwise.
- [ ] `ALLOW_PASSWORD_SIGNUP=false` once GitHub sign-in works.
- [ ] Only ports 80 and 443 are open. Postgres and Redis are not published.
- [ ] The GitHub webhook secret is set and the webhook URL uses https.
- [ ] Backups are scheduled and a restore has been tested.
- [ ] A Gemini model with enough quota is set (`GEMINI_MODEL`), with a billing alert on the Google project.
- [ ] An AWS budget alarm is set (for example $50/month).
