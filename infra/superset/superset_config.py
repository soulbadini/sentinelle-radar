"""Configuration de Superset pour Sentinelle Radar.

- Les métadonnées de Superset (utilisateurs, graphiques, tableaux de bord) sont dans une base SQLite
  du volume superset_home : elles survivent aux redémarrages et ne touchent pas à PostgreSQL.
- Les données analysées sont dans PostgreSQL (base « Sentinelle Radar », déclarée au démarrage).
"""
import os

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]
SQLALCHEMY_DATABASE_URI = "sqlite:////app/superset_home/superset.db"

BABEL_DEFAULT_LOCALE = "fr"
LANGUAGES = {
    "fr": {"flag": "fr", "name": "Français"},
    "en": {"flag": "us", "name": "English"},
}

# Interface accessible uniquement en local (port lié à 127.0.0.1) : pas d'exemples ni d'accès public
SUPERSET_LOAD_EXAMPLES = False
PUBLIC_ROLE_LIKE = None
