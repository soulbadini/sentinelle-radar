# Guide de démarrage : tester Sentinelle Radar sur son poste

Ce guide permet à chaque membre du groupe de lancer l'application sur sa propre machine, sans dépendre de la machine centrale.
Les commandes sont données pour Windows (PowerShell). Sous macOS ou Linux, elles sont identiques sauf indication contraire.

---

## 1. Prérequis

| Outil | Pourquoi | Où le trouver |
|---|---|---|
| Git | Récupérer le code | https://git-scm.com |
| Docker Desktop (recommandé) | Lancer l'application sans rien installer d'autre | https://www.docker.com/products/docker-desktop |
| ou Python 3.11 ou plus récent | Lancer l'application sans Docker | https://www.python.org |
| Un compte GitHub (membres du groupe) | Proposer des modifications ; inutile pour installer, le dépôt est public | https://github.com |
| Une clé Gemini personnelle | L'IA qui choisit les colonnes et remplit le tableau | https://aistudio.google.com/apikey |

Docker Desktop doit être **démarré** (icône de la baleine active) avant de lancer les commandes Docker.

---

## 2. Récupérer le code

```powershell
New-Item -ItemType Directory -Force C:\Projets
cd C:\Projets
git clone https://github.com/soulbadini/sentinelle-radar.git
cd sentinelle-radar
```

Toutes les commandes suivantes se lancent **depuis ce dossier** (la racine du dépôt).

---

## 3. Mettre sa clé Gemini

1. Créer sa clé sur https://aistudio.google.com/apikey (gratuite, connexion avec un compte Google).
2. Créer son fichier `.env` à partir du modèle, puis l'ouvrir :

```powershell
Copy-Item .env.example .env
notepad .env
```

3. Remplacer `colle_ta_cle_ici` par sa clé, enregistrer et fermer.

> **Important :** le fichier `.env` reste sur votre poste. Ne le publiez jamais sur GitHub, ne l'envoyez pas dans le groupe et ne le montrez pas sur une capture d'écran. Chaque membre utilise **sa propre clé**.

Sans clé, l'application fonctionne quand même : elle explore les sites et calcule la pertinence des pages, mais ne produit pas de tableau extrait.

---

## 4. Lancer l'application

### Option A : avec Docker (recommandé)

```powershell
docker build -t sentinelle-radar .
docker run --rm -it -p 127.0.0.1:8502:8502 --env-file .env --shm-size=1g -v "${PWD}\data:/app/data" sentinelle-radar
```

- La première construction prend plusieurs minutes (téléchargement du navigateur Chromium) ; les suivantes sont rapides.
- Ouvrir ensuite **http://localhost:8502** dans le navigateur.
- Pour arrêter : **Ctrl + C** dans la fenêtre PowerShell.
- Les résultats sont gardés dans le dossier `data\` du dépôt.

Sous macOS ou Linux, remplacer `"${PWD}\data:/app/data"` par `"$(pwd)/data:/app/data"`.

### Option B : sans Docker

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m patchright install chromium
streamlit run app/app.py
```

- Ouvrir ensuite **http://localhost:8501**.
- Si PowerShell refuse d'activer l'environnement, lancer une fois :
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
- Sous macOS ou Linux, l'activation se fait avec `source .venv/bin/activate`.
- Aux lancements suivants : seulement `.\.venv\Scripts\Activate.ps1` puis `streamlit run app/app.py`.

### Option C : plateforme complète (application + HDFS + PostgreSQL + MongoDB)

C'est l'installation de la machine centrale, avec Superset pour les tableaux de bord. Elle est utile surtout pour ceux qui travaillent sur le stockage (Doua) ou les tableaux de bord (Abdellah).

1. Dans `.env`, remplacer chaque `changer_moi` (`PG_PASSWORD`, `MONGO_PASSWORD`, `SUPERSET_SECRET_KEY`, `SUPERSET_ADMIN_PASSWORD`) par une valeur de votre choix (voir `.env.example` pour générer la clé secrète de Superset).
2. Lancer :

```powershell
docker compose up -d --build
docker compose ps
```

- Application : **http://localhost:8502** ; interface HDFS : **http://localhost:9870** ; Superset : **http://localhost:8088**.
- Arrêt : `docker compose down`. **Jamais** `docker compose down -v`, qui efface toutes les données.
- Détails et vérifications : `docs/infra.md`.

---

## 5. Premier essai

Un essai sur un site d'entraînement, fait pour être exploré, permet de vérifier que tout fonctionne :

| Champ | Valeur |
|---|---|
| Objectif | Comparer les prix et les notes des livres par catégorie |
| Mots-clés | book, price, rating, stock, category |
| URL | https://books.toscrape.com |

**Attention à la langue des mots-clés :** le site est en anglais. Avec une clé Gemini, l'IA traduit les mots-clés ; sans IA, il faut les saisir en anglais. Sinon, aucune page n'est jugée pertinente : l'outil ne suit aucun lien, n'envoie rien à l'IA et affiche 0 ligne.

**Résultat attendu :** un tableau avec le titre, la catégorie, le prix, la note et la disponibilité des livres, puis des graphiques.

Autres essais déjà réalisés par le groupe : PC portables (https://www.ultrapc.ma) et électroménager (https://www.duga.ma).

---

## 6. Lancer le pipeline en ligne de commande

Utile pour tester sa partie sans passer par l'interface :

```powershell
python -m radar.main --urls "https://books.toscrape.com" --objectif "Comparer les prix des livres" --mots-cles "book,price,rating" --max-pages 10
```

Avec Docker, ajouter la commande à la fin de `docker run … sentinelle-radar`, par exemple :

```powershell
docker run --rm -it --env-file .env --shm-size=1g -v "${PWD}\data:/app/data" sentinelle-radar python -m radar.main --urls "https://books.toscrape.com" --objectif "Comparer les prix des livres" --mots-cles "book,price,rating" --max-pages 10
```

Toutes les options : `python -m radar.main --help`.

---

## 7. Récupérer les dernières modifications

```powershell
git checkout main
git pull
docker build -t sentinelle-radar .
```

Sans Docker : `pip install -r requirements.txt` après le `git pull`, au cas où de nouvelles bibliothèques ont été ajoutées.

---

## 8. Problèmes fréquents

| Message ou symptôme | Solution |
|---|---|
| `error during connect` ou `Cannot connect to the Docker daemon` | Démarrer Docker Desktop et attendre qu'il soit prêt |
| `port is already allocated` | Une autre application utilise le port : arrêter l'ancien conteneur (`docker ps`, puis `docker stop <id>`) |
| `Could not set lock on file … scraping.duckdb` | La base est ouverte par une autre collecte : arrêter l'application (Ctrl + C) et la relancer |
| Aucune ligne extraite, mais des pages explorées | Sans IA, mettre les mots-clés **dans la langue du site** (sinon le score de pertinence reste à 0 et aucune page n'est envoyée à l'IA) ; vérifier la clé dans `.env` ; essayer une URL plus précise (page de catégorie ou d'article) |
| Erreur 503 ou 429 de Gemini | Modèle surchargé ou quota gratuit atteint : l'application essaie un autre modèle ; sinon attendre quelques minutes |
| Import de `greenlet` : « Nom de fichier ou extension trop long » | Le chemin du projet est trop long : le placer dans un dossier court, par exemple `C:\Projets` |
| `ModuleNotFoundError: No module named 'radar'` | Lancer la commande depuis la racine du dépôt, pas depuis un sous-dossier |

---

## 9. Travailler sur sa partie

Le tableau de répartition est dans le `README.md` (section « Organisation du dépôt et équipe »).

```powershell
git checkout main
git pull
git checkout -b 3-crawler-vitesse      # une branche par tâche
# ... modifications et tests ...
git add .
git commit -m "Crawler : requête simple avant le navigateur"
git push -u origin 3-crawler-vitesse
```

Puis, sur GitHub, ouvrir une **pull request** vers `main` et choisir **Souleymane** comme relecteur (Reviewers).
Ne jamais pousser directement sur `main`, et vérifier avec `git status` que `.env` n'apparaît jamais dans les fichiers à envoyer.
