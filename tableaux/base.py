"""Accès à la base pour les tableaux de bord, en lecture seule.

Le reste du module ne parle qu'à cette classe : passer de DuckDB à PostgreSQL (quand les tables d'analyse y
seront, pour Superset) revient à écrire une classe SourcePostgres avec les mêmes méthodes.
"""
from __future__ import annotations

import json
from pathlib import Path


class SourceDuckDB:
    """Base DuckDB de l'application (data/scraping.duckdb), ouverte en lecture seule."""

    def __init__(self, chemin: str | Path = "data/scraping.duckdb", connexion=None):
        if connexion is None:
            import duckdb
            if not Path(chemin).exists():
                raise FileNotFoundError(f"Base introuvable : {chemin}")
            connexion = duckdb.connect(str(chemin), read_only=True)
        self.con = connexion

    def fermer(self):
        self.con.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fermer()

    # ------------------------------------------------------------------ requêtes
    def executer(self, sql: str, params: list | None = None):
        return self.con.execute(sql, params or []).df()

    def tables(self) -> set[str]:
        return set(self.executer("SELECT table_name FROM information_schema.tables")["table_name"])

    def derniere_session(self) -> int | None:
        v = self.executer("SELECT MAX(session_id) AS s FROM sessions_scraping").iloc[0, 0]
        return None if v is None or v != v else int(v)

    def session(self, session_id: int) -> dict | None:
        df = self.executer("SELECT objectif, schema_json FROM sessions_scraping WHERE session_id = ?", [session_id])
        if df.empty:
            return None
        brut = df.iloc[0]["schema_json"]
        try:
            schema = json.loads(brut) if isinstance(brut, str) and brut else (brut or {})
        except ValueError:
            schema = {}
        return {"objectif": df.iloc[0]["objectif"], "schema": schema if isinstance(schema, dict) else {}}

    # ------------------------------------------------------------------ dialecte SQL
    @staticmethod
    def json_texte(colonne: str, cle: str) -> str:
        cle = str(cle).replace("'", "''").replace('"', '\\"')
        return f"json_extract_string({colonne}, '$.\"{cle}\"')"

    @staticmethod
    def convertir(expression: str, type_sql: str) -> str:
        return f"TRY_CAST({expression} AS {type_sql})"

    @staticmethod
    def mediane(expression: str) -> str:
        return f"median({expression})"

    @staticmethod
    def tronquer_date(expression: str, unite: str) -> str:
        return f"CAST(date_trunc('{unite}', {expression}) AS DATE)"
