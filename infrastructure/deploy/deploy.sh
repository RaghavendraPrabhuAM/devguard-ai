#!/usr/bin/env sh
# Pull the given image tag and restart the stack. Run on the server (the GitHub Actions
# deploy workflow calls this through AWS Systems Manager; you can also run it by hand).
#   sh infrastructure/deploy/deploy.sh <image tag> [registry]
set -eu
TAG="${1:?usage: deploy.sh <image tag> [registry]}"
REGISTRY="${2:-}"
cd "$(dirname "$0")/../.."

if [ -n "$REGISTRY" ]; then
  REGION="$(echo "$REGISTRY" | cut -d. -f4)"
  aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY"
  export BACKEND_IMAGE="$REGISTRY/devguard-backend:$TAG"
  export FRONTEND_IMAGE="$REGISTRY/devguard-frontend:$TAG"
fi

git fetch --quiet origin && git checkout --quiet "$TAG" 2>/dev/null || true   # compose + nginx files
COMPOSE="docker compose -f docker-compose.prod.yml --env-file .env.production"
$COMPOSE pull --quiet api worker frontend migrate
# migrate runs first (depends_on), then api/worker/frontend are recreated one by one.
$COMPOSE up -d --no-build --remove-orphans
$COMPOSE ps
for i in $(seq 1 30); do
  if curl -fsS "https://$(grep ^DOMAIN= .env.production | cut -d= -f2)/health/ready" >/dev/null; then
    echo "Deployed $TAG: healthy"; docker image prune -f >/dev/null; exit 0
  fi
  sleep 5
done
echo "Deployed $TAG but /health/ready is not healthy after 150 s" >&2
exit 1
