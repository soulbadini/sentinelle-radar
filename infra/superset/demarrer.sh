#!/bin/bash
# Démarrage de Superset : base de métadonnées, compte administrateur, connexion à PostgreSQL, serveur.
set -e

superset db upgrade

superset fab create-admin \
  --username "${SUPERSET_ADMIN_USER:-admin}" --password "${SUPERSET_ADMIN_PASSWORD}" \
  --firstname Admin --lastname Sentinelle --email admin@sentinelle-radar.local \
  || echo "Compte administrateur déjà présent"

superset init

# Connexion à la base analysée (tables d'indicateurs écrites par radar/stockage/)
superset set-database-uri --database_name "Sentinelle Radar" --uri "${SENTINELLE_DB_URI}" \
  || echo "Connexion « Sentinelle Radar » non créée : la déclarer dans Superset (Paramètres > Connexions)"

echo "Superset prêt sur http://localhost:${SUPERSET_PORT:-8088}"
if [ -x /app/docker/entrypoints/run-server.sh ]; then
  exec /app/docker/entrypoints/run-server.sh
fi
exec superset run -h 0.0.0.0 -p 8088 --with-threads
