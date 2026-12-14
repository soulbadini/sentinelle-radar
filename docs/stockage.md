# Stockage (responsable : Doua)

Chaque collecte reçoit un identifiant unique `uid`, commun aux trois bases.

| Base | Contenu |
|---|---|
| HDFS | `/sentinelle-radar/raw/<uid>/<site>/page_<n>.md` et `page_<n>_lignes.json` |
| PostgreSQL | `sessions`, `crawl_pages`, vue `v_indicateurs_domaines` |
| MongoDB | `schemas`, `lignes` (avec `url_source` comme provenance), `rapports_qualite` |

Contrôles qualité : lignes vides, doublons, valeurs manquantes ou mal formées, lignes sans provenance.

Vérifier : `docker compose run --rm radar python -m radar.stockage.verifier`
Tester : `docker compose run --rm radar python -m pytest tests/test_stockage.py -v`

Étapes restantes : HTML brut et réponses brutes de l'IA (à transmettre par le crawler et l'IA),
puis retrait de DuckDB une fois `app.py` et `rapport.py` adaptés.
