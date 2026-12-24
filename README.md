# Sentinelle Radar

**Plateforme de veille concurrentielle générique, assistée par IA.** Vous décrivez un marché, des mots-clés ou des sites ; Sentinelle Radar trouve les sources, collecte les pages, en extrait un tableau de données et produit tableaux de bord, synthèses et rapport PDF.

Projet du module Web Analytics (Pr. Hamid El Ghazi), INPT, 2026-2027.

![Écran d'accueil de Sentinelle Radar](docs/images/accueil.png)

## Fonctionnalités

- **N'importe quel sujet** : l'IA choisit elle-même les colonnes du tableau d'après l'objectif.
- **Avec ou sans URL** : sans adresse, l'application propose des sites et des articles (IA, RSS, GDELT), que vous validez avant la collecte.
- **Sources variées** : sites web, presse, YouTube, Wikipédia, données boursières, PDF, CSV et Excel.
- **Demandes en langage naturel** : tableau de bord, question, synthèse ou nouvelle étude, à partir des données collectées (RAG avec FAISS et BM25).
- **Résultats au choix** : tableau exportable en CSV, graphiques, synthèse, rapport PDF, alertes.
- **Traçabilité** : chaque ligne garde l'adresse de la page d'où elle vient.

## Installation rapide (Docker)

Prérequis : Git, Docker Desktop démarré et une [clé Gemini](https://aistudio.google.com/apikey). Commandes pour Windows (PowerShell) :

```powershell
git clone https://github.com/soulbadini/sentinelle-radar.git
cd sentinelle-radar
Copy-Item .env.example .env
notepad .env
```

Dans `.env`, remplacer `colle_ta_cle_ici` par sa clé, enregistrer, puis :

```powershell
docker build -t sentinelle-radar .
docker run --rm -it -p 127.0.0.1:8502:8502 --env-file .env --shm-size=1g -v "${PWD}\data:/app/data" sentinelle-radar
```

Ouvrir **http://localhost:8502**. Arrêt : Ctrl + C.

| Installation | Pour qui | Adresse |
|---|---|---|
| Docker (ci-dessus) | Essayer l'application | http://localhost:8502 |
| Python 3.11 ou plus récent, sans Docker | Développer | http://localhost:8501 |
| Docker Compose | Plateforme complète avec HDFS, PostgreSQL, MongoDB et Superset | http://localhost:8502 et http://localhost:8088 |

Les trois méthodes, le premier essai et les problèmes fréquents sont détaillés dans le **[guide de démarrage](GUIDE_DEMARRAGE.md)**.

> Ne publiez jamais votre fichier `.env` : il contient vos clés et vos mots de passe.

## Utilisation

1. Cliquer sur **Nouvelle étude** et remplir au moins un champ : objectif, mots-clés ou sites.
2. Choisir les résultats voulus, puis vérifier les sites proposés.
3. Lancer la collecte et suivre sa progression.
4. Consulter les onglets Synthèse, Données, Graphiques, Sources et Qualité, ou poser une question.

![Formulaire d'une nouvelle étude](docs/images/nouvelle-etude.png)

## Architecture

```mermaid
flowchart LR
    A[Objectif, mots-clés, URL] --> B[Découverte des sources]
    B --> C[Collecte des pages]
    C --> D[Nettoyage et score de pertinence]
    D --> E[Extraction par l'IA]
    E --> F[(DuckDB)]
    F --> G[Interface Streamlit]
    F --> H[(HDFS, PostgreSQL, MongoDB)]
    H --> I[Tableaux de bord Superset]
```

| Rôle | Technologies |
|---|---|
| Interface | Streamlit, Altair |
| Collecte | Patchright, Playwright, BeautifulSoup |
| IA | Gemini, ou Ollama en local |
| Recherche dans les pages | BM25, FAISS |
| Stockage | DuckDB, HDFS, PostgreSQL, MongoDB |
| BI | Apache Superset |
| Déploiement | Docker, Docker Compose |

## Organisation du dépôt et équipe

| Dossier | Contenu | Responsable |
|---|---|---|
| `app/` | Interface Streamlit | Nada |
| `radar/crawler/`, `radar/main.py` | Collecte et enchaînement des étapes | Youssef |
| `radar/traitement/` | Nettoyage, pertinence, sentiment | Layla |
| `radar/ia/` | Colonnes, extraction, demandes à l'IA | Abdellah |
| `radar/stockage/` | DuckDB, HDFS, PostgreSQL, MongoDB | Doua |
| `sources/`, `tableaux/`, `infra/` | Sources, demandes en langage naturel, plateforme Docker | Souleymane |
| `tests/` | Tests automatiques : `python -m pytest` | Tous |
| `docs/` | [Une fiche par partie](docs/README.md) | Tous |

## Limites connues

- Certains sites refusent les accès automatisés ; l'application les signale.
- L'offre gratuite de Gemini impose des quotas. Sans IA, l'application fournit les pages et leur score, sans tableau extrait.
- Les données extraites par l'IA sont à vérifier avec l'adresse source avant toute décision.

## Éthique et légalité

- `robots.txt` est respecté par défaut, avec des délais entre les pages et un nombre de pages limité par site.
- L'outil ne résout pas de CAPTCHA et ne contourne aucune authentification.
- À réserver aux données publiques, dans le respect des conditions d'utilisation des sites et de la protection des données personnelles.
