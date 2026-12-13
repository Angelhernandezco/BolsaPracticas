#!/bin/bash
set -Eeuo pipefail
umask 077

# ==========================================
# CONFIGURACION GENERAL
# ==========================================

AWS_REGION="us-east-1"
APP_DIR="/opt/bolsapracticas"
IMAGE_TAG_PARAMETER="/bolsapracticas/production/image-tag"

IMAGE_TAG="__TAG__"

if [[ -z "$IMAGE_TAG" || "$IMAGE_TAG" == "None" ]]; then
  echo "ERROR: No se pudo recuperar la versión de la aplicación"
  exit 1
fi

echo "Versión de aplicación: $IMAGE_TAG"

SSM_PARAMETER="/bolsapracticas/prod/env"
SECRET_ID="bolsapracticas/keys/rds"
SECRET_EMAIL_ID="bolsapracticas/keys/email"
SECRET_JWT_ID="bolsapracticas/keys/jwt"

echo "=== Iniciando BolsaPracticas ==="

# ==========================================
# 1. INSTALAR DOCKER
# ==========================================
systemctl enable --now docker

docker --version
docker compose version


# ==========================================
# 3. CREAR DIRECTORIO DEL PROYECTO
# ==========================================

sudo mkdir -p "$APP_DIR"
cd "$APP_DIR"

# ==========================================
# 4. RECUPERAR VARIABLES DESDE SSM
# ==========================================

aws ssm get-parameter \
  --name "$SSM_PARAMETER" \
  --with-decryption \
  --region "$AWS_REGION" \
  --query "Parameter.Value" \
  --output text > .env.prod

chmod 600 .env.prod



# Backend y migraciones obtienen la URL desde Secrets Manager.
# El código de la aplicación agrega sslmode=require para PostgreSQL.
sed -i '/^SECRET_ID=/d' .env.prod

printf 'SECRET_ID=%s\n' "$SECRET_ID" >> .env.prod
sed -i '/^SECRET_EMAIL_ID=/d; /^SECRET_JWT_ID=/d' .env.prod
printf 'SECRET_EMAIL_ID=%s\n' "$SECRET_EMAIL_ID" >> .env.prod
printf 'SECRET_JWT_ID=%s\n' "$SECRET_JWT_ID" >> .env.prod

chmod 600 .env.prod

# ==========================================
# 5. CONFIGURAR ECR
# ==========================================

ACCOUNT_ID=$(aws sts get-caller-identity \
  --region "$AWS_REGION" \
  --query Account \
  --output text)

REGISTRY="${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

printf 'AWS_REGION=%s\n' "$AWS_REGION" >> .env.prod
printf '\nECR_REGISTRY=%s\n' "$REGISTRY" >> .env.prod
printf 'IMAGE_TAG=%s\n' "$IMAGE_TAG" >> .env.prod

# ==========================================
# 6. CREAR DOCKER COMPOSE
# ==========================================

cat << 'EOF' > compose.prod.yaml

name: bolsa-practicas

x-api-environment: &api-environment
  NODE_ENV: production
  HOST: 0.0.0.0
  PORT: '3000'
  TRUST_PROXY: '1'

  FRONTEND_URL: ${FRONTEND_URL:?Falta FRONTEND_URL}
  COOKIE_SECURE: ${COOKIE_SECURE:-true}

  STORAGE_DRIVER: s3
  AWS_REGION: ${AWS_REGION:?Falta AWS_REGION}
  SECRET_ID: ${SECRET_ID:?Falta SECRET_ID}
  SECRET_EMAIL_ID: ${SECRET_EMAIL_ID:?Falta SECRET_EMAIL_ID}
  SECRET_JWT_ID: ${SECRET_JWT_ID:?Falta SECRET_JWT_ID}
  S3_BUCKET: ${S3_BUCKET:?Falta S3_BUCKET}

  ALLOW_DEMO_SEED: 'false'
  SERVE_FRONTEND: 'false'

services:

  backend:
    image: ${ECR_REGISTRY}/bolsapracticas-backend:${IMAGE_TAG}
    environment: *api-environment
    expose:
      - '3000'
    restart: unless-stopped

  frontend:
    image: ${ECR_REGISTRY}/bolsapracticas-frontend:${IMAGE_TAG}
    ports:
      - '80:80'
    depends_on:
      - backend
    restart: unless-stopped

  migrate:
    profiles:
      - tools
    image: ${ECR_REGISTRY}/bolsapracticas-migrate:${IMAGE_TAG}
    environment: *api-environment
    command: [node, scripts/migrate.js]
    restart: 'no'


EOF

# ==========================================
# 7. VALIDAR CONFIGURACION
# ==========================================

docker compose \
  --env-file .env.prod \
  -f compose.prod.yaml \
  config --quiet

echo "Docker Compose validado"

# ==========================================
# 8. AUTENTICARSE EN ECR
# ==========================================

aws ecr get-login-password \
  --region "$AWS_REGION" \
  | docker login \
      --username AWS \
      --password-stdin "$REGISTRY"

echo "Autenticacion ECR correcta"

# ==========================================
# 9. DESCARGAR IMAGENES
# ==========================================


docker compose \
  --env-file .env.prod \
  -f compose.prod.yaml \
  pull backend frontend

echo "Imagenes descargadas"
# ==========================================
# 10. INICIAR CONTENEDORES
# ==========================================

docker compose \
  --env-file .env.prod \
  -f compose.prod.yaml \
  up -d backend frontend

# ==========================================
# 11. VERIFICAR CONTENEDORES
# ==========================================

docker compose \
  --env-file .env.prod \
  -f compose.prod.yaml \
  ps

# ==========================================
# 12. COMPROBAR APLICACION
# ==========================================

echo "Verificando BolsaPracticas..."

for i in $(seq 1 30); do

  if curl -fsS \
    http://127.0.0.1/healthz >/dev/null \
    && curl -fsS \
    http://127.0.0.1/api/health >/dev/null; then

    echo "BolsaPracticas funcionando correctamente"
    exit 0
  fi

  echo "Esperando servicios: intento $i"
  sleep 5

done

echo "ERROR: BolsaPracticas no responde"

docker compose \
  --env-file .env.prod \
  -f compose.prod.yaml \
  ps

exit 1
