# Fiche : infrastructure (docker compose)

Responsable : Souleymane.

## Services

| Service | Rôle | Accès depuis le poste | Accès depuis un conteneur |
|---|---|---|---|
| namenode, datanode | HDFS : pages brutes (HTML, Markdown) et réponses de l'IA | interface web http://localhost:9870 | WebHDFS `http://namenode:9870`, utilisateur `root` |
| hdfs-init | Crée le dossier racine `HDFS_RACINE` (`/sentinelle-radar/raw`) puis s'arrête | - | - |
| postgres | Sessions, pages explorées, tables d'indicateurs pour Superset | `localhost:5433` | variable `PG_DSN` |
| mongo | Lignes extraites (colonnes variables), schémas de l'IA, articles | `localhost:27017` | variable `MONGO_URI`, base `MONGO_DB` |
| radar | Application Streamlit et pipeline | http://localhost:8502 | - |

Variables transmises au service `radar` : `HDFS_URL`, `HDFS_USER`, `HDFS_RACINE`, `PG_DSN`, `MONGO_URI`, `MONGO_DB`,
en plus de celles du fichier `.env` (clé Gemini). Le code de stockage (Doua) lit ces variables ; aucune adresse
ni aucun mot de passe n'est écrit en dur dans le code.

## Commandes

```powershell
docker compose up -d --build        # démarrer (ou mettre à jour) toute la plateforme
docker compose ps                   # état des services
docker compose logs -f radar        # journaux de l'application
docker compose down                 # arrêter (les données sont conservées)
```

Ne jamais lancer `docker compose down -v` : cela efface HDFS, PostgreSQL et MongoDB.

## Vérifications

```powershell
docker exec sentinelle-radar-namenode hdfs dfs -ls /sentinelle-radar
docker exec sentinelle-radar-postgres psql -U sentinelle -d sentinelle_radar -c "select * from version_schema;"
docker exec sentinelle-radar-mongo mongosh -u sentinelle -p <MONGO_PASSWORD> --authenticationDatabase admin --quiet --eval "db.getSiblingDB('sentinelle_radar').controle.find()"
```

## Remarques

- `infra/postgres/init.sql` et `infra/mongo/init.js` ne s'exécutent qu'au **premier** démarrage (volumes vides).
  Le schéma définitif est créé par le code de stockage.
- Les ports 9870, 5433 et 27017 sont aussi utilisés par l'ancien projet `projet-sentinelle` :
  l'arrêter avant (`docker compose down` dans son dossier).
