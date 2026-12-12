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
| superset | Tableaux de bord (Apache Superset 6.1) sur les tables d'indicateurs PostgreSQL | http://localhost:8088 | - |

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

## Superset

- Identifiants : `SUPERSET_ADMIN_USER` et `SUPERSET_ADMIN_PASSWORD` du fichier `.env`.
- Au démarrage, la connexion **« Sentinelle Radar »** vers PostgreSQL est créée automatiquement
  (Paramètres > Connexions à une base de données). Les tables écrites par `radar/stockage/` y apparaissent :
  les déclarer comme jeux de données (Datasets), puis construire graphiques et tableaux de bord (Abdellah).
- Les métadonnées de Superset (comptes, graphiques, tableaux de bord) sont dans le volume `superset_home` :
  elles sont conservées après `docker compose down`.
- Le mot de passe PostgreSQL (`PG_PASSWORD`) est repris dans l'adresse de connexion : éviter les caractères
  `@ : / ? #` dedans.
- Premier démarrage : téléchargement de l'image (plus de 1 Go) et initialisation, compter plusieurs minutes.
  Suivre l'avancement avec `docker compose logs -f superset` jusqu'à « Superset prêt ».
- Vérification rapide : SQL Lab > base « Sentinelle Radar » > `select * from version_schema;`

## Remarques

- `infra/postgres/init.sql` et `infra/mongo/init.js` ne s'exécutent qu'au **premier** démarrage (volumes vides).
  Le schéma définitif est créé par le code de stockage.
- Les ports 9870, 5433 et 27017 sont aussi utilisés par l'ancien projet `projet-sentinelle` :
  l'arrêter avant (`docker compose down` dans son dossier).
