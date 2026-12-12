# Apache Superset pour les tableaux de bord de Sentinelle Radar (responsable : Souleymane)
FROM apache/superset:6.1.0

USER root
# Pilote PostgreSQL (déjà présent dans les images récentes : l'installation ne change alors rien)
RUN . /app/.venv/bin/activate && uv pip install psycopg2-binary

COPY superset_config.py /app/superset_config.py
COPY demarrer.sh /app/demarrer.sh
# Fichiers récupérés sous Windows : retirer les fins de ligne CRLF qui empêcheraient le script de tourner
RUN sed -i 's/\r$//' /app/demarrer.sh /app/superset_config.py && chmod 755 /app/demarrer.sh

ENV SUPERSET_CONFIG_PATH=/app/superset_config.py
USER superset
CMD ["/app/demarrer.sh"]
