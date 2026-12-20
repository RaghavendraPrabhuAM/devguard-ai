#!/usr/bin/env sh
# Get or renew the Let's Encrypt certificate for $DOMAIN and hand it to Nginx.
# Run on the server from the repository root:  sh infrastructure/deploy/certs.sh you@example.com
# Cron (renewal):  0 3 * * 1  cd /opt/devguard && sh infrastructure/deploy/certs.sh you@example.com
set -eu
EMAIL="${1:?usage: certs.sh <email for Let's Encrypt notices>}"
. ./.env.production
CERTS=./infrastructure/nginx/certs
COMPOSE="docker compose -f docker-compose.prod.yml --env-file .env.production"
mkdir -p "$CERTS"

if [ ! -s "$CERTS/fullchain.pem" ]; then
  # Nginx needs some certificate to start; use a throwaway self-signed one until Let's Encrypt answers.
  openssl req -x509 -nodes -newkey rsa:2048 -days 2 -subj "/CN=$DOMAIN" \
    -keyout "$CERTS/privkey.pem" -out "$CERTS/fullchain.pem"
  $COMPOSE up -d nginx
fi

docker run --rm \
  -v /etc/letsencrypt:/etc/letsencrypt \
  -v devguard-prod_certbot_webroot:/var/www/certbot \
  certbot/certbot certonly --webroot -w /var/www/certbot -d "$DOMAIN" \
  --email "$EMAIL" --agree-tos --no-eff-email --keep-until-expiring --non-interactive

# Copy (following symlinks) so the container sees plain files, then reload without downtime.
cp -L "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" "$CERTS/fullchain.pem"
cp -L "/etc/letsencrypt/live/$DOMAIN/privkey.pem" "$CERTS/privkey.pem"
chmod 600 "$CERTS/privkey.pem"
$COMPOSE exec nginx nginx -s reload
echo "Certificate for $DOMAIN installed."
