# Scraper BI : crawler furtif, scoring local et DuckDB

> **Tester sur son poste :** suivre le [guide de démarrage](GUIDE_DEMARRAGE.md) (installation, clé Gemini, Docker ou Python, premier essai, problèmes fréquents).

Application Python autonome (aucune API payante) qui :

1. crawle des sites (profondeur limitée), en suivant uniquement les liens internes pertinents ;
2. contourne les protections anti-bot **passives** (détection du mode headless, empreinte du navigateur, challenges JS Cloudflare/DataDome) grâce à **Patchright** (ou Playwright + playwright-stealth) ;
3. convertit chaque page en **Markdown propre** ;
4. calcule un **score de pertinence** par rapport à l'objectif (BM25 local + Ollama en option) ;
5. stocke tout dans **DuckDB** et génère des **graphiques** et des **CSV** pour la BI.

## 🖥️ Application graphique (présentation)

```powershell
streamlit run app/app.py
```

L'application s'ouvre dans le navigateur (http://localhost:8501). Un **assistant en 4 fenêtres** guide la saisie :

1. **📁 Projet** : sujet du projet ;
2. **🎯 Objectifs** : ce qu'on cherche, en langage naturel ;
3. **🌐 URLs** : les sites à collecter, une URL par ligne ;
4. **🔑 Mots-clés** : pour guider le crawl et la pertinence.

Ensuite, **🚀 Lancer** affiche la progression en direct, puis un **tableau de bord** en 5 onglets : données extraites (export CSV/JSON), graphiques automatiques, sites et pages (sites bloqués signalés), contenu Markdown, schéma IA.

**Tout est générique.** L'IA lit l'objectif et **décide elle-même des colonnes** du tableau, puis remplit une ligne par élément trouvé :

| Objectif saisi | Colonnes créées par l'IA |
|---|---|
| « prix des Mercedes C220 2016 » | titre_annonce, prix, devise, kilometrage, ville, boite_vitesse… |
| « livres de voyage avec prix, note, disponibilité » | titre, prix_montant, devise, note_etoiles, en_stock… |

**Configuration de l'IA**, dans le fichier `.env` (à ne jamais partager) :
```
GEMINI_API_KEY=votre_cle
GEMINI_MODEL=gemini-3.5-flash
```
Sans clé Gemini, l'application utilise Ollama s'il tourne localement. Sinon, elle fournit les pages et les scores de pertinence, sans tableau extrait. Si un modèle Gemini est surchargé (erreur 503) ou retiré, l'application bascule automatiquement sur un autre modèle.

Pipeline complet : **IA → colonnes** · **crawl furtif** · **Markdown** · **BM25 (sélection des pages)** · **IA → lignes** · **DuckDB** · **graphiques**.

## Arborescence et répartition

Chaque dossier correspond à une partie du projet et à son responsable.

```
sentinelle-radar/
├── app/
│   └── app.py              # interface Streamlit (assistant + résultats)       → Nada
├── radar/                  # le moteur (paquet Python)
│   ├── main.py             # orchestre le pipeline (ligne de commande)         → Youssef
│   ├── config.py           # paramètres communs, dataclasses                   → Youssef (partagé)
│   ├── crawler/
│   │   ├── scraper.py      # navigateur + crawler best-first                   → Youssef
│   │   └── extractor.py    # HTML -> titre, liens, Markdown                    → Youssef
│   ├── traitement/
│   │   └── relevance.py    # mots-clés, BM25, score des liens                  → Layla
│   ├── ia/
│   │   ├── llm.py          # colonnes et extraction par l'IA (Gemini / Ollama) → Abdellah
│   │   └── rapport.py      # graphiques et analyses                            → Abdellah
│   └── stockage/
│       └── database.py     # stockage (DuckDB aujourd'hui -> HDFS, PostgreSQL, MongoDB) → Doua
├── sources/                # IA, RSS, GDELT ; YouTube, Wikipédia, bourse ; bibliothèque de sources de l'utilisateur → Souleymane
├── infra/                  # configuration HDFS, PostgreSQL, MongoDB (docker compose)        → Souleymane
├── tests/                  # tests (python -m pytest)
├── docs/                   # documentation du projet (une fiche par partie)
├── Dockerfile, .dockerignore
├── requirements.txt, .env.example
└── README.md
# créés à l'exécution (ignorés par Git) :
├── data/scraping.duckdb
├── rapports/session_<id>/*.png
└── exports/session_<id>_*.csv
```

Intégration Docker, machine centrale, solution de secours sans URL, sources YouTube, Wikipédia et données boursières, bibliothèque de sources de l'utilisateur (`sources/`) → Souleymane.

Toutes les commandes se lancent **depuis la racine du dépôt**.

## Installation (Windows / PowerShell)

```powershell
python -m venv .venv
```
```powershell
.\.venv\Scripts\Activate.ps1
```
```powershell
pip install -r requirements.txt
```
```powershell
python -m patchright install chromium
```
```powershell
python -m playwright install chromium
```

La dernière commande ne sert que pour le moteur de repli `--moteur playwright`.
Si **Google Chrome** est installé, Patchright l'utilise automatiquement (c'est plus furtif que Chromium).

> Si l'import de `greenlet` échoue avec « Nom de fichier ou extension trop long », le chemin du projet est trop long : placez le projet ou le venv dans un dossier court (ex. `C:\projets\scraper_bi`).

## Utilisation

Exemple minimal :

```powershell
python -m radar.main --urls "https://www.site1.com,https://www.site2.fr" --objectif "Trouver les informations de tarification" --mots-cles "prix,tarif,abonnement"
```

Exemple complet (graphiques + CSV + LLM local + navigateur visible) :

```powershell
python -m radar.main --urls "https://www.site1.com,https://www.site2.fr,https://www.site3.com" --objectif "Trouver les informations de tarification" --mots-cles "prix,tarif,abonnement,pricing,offre" --profondeur 2 --max-pages 30 --headful --ollama-modele llama3.1:8b --rapport --export-csv
```

Régénérer les graphiques d'une session existante :

```powershell
python -m radar.ia.rapport --db data/scraping.duckdb --session 1
```

### Options principales

| Option | Défaut | Rôle |
|---|---|---|
| `--urls` / `--fichier-urls` | – | URLs cibles (virgules, ou une par ligne dans un fichier) |
| `--objectif` | – | Objectif de recherche en langage naturel |
| `--mots-cles` | – | Mots-clés séparés par des virgules |
| `--profondeur` | 2 | 0 = uniquement les URLs fournies |
| `--max-pages` | 25 | Plafond de pages par site |
| `--concurrence` | 2 | Nombre de sites crawlés en parallèle |
| `--suivre-tous` | off | Suit aussi les liens non pertinents (exploration large) |
| `--score-lien-min` | 1.0 | Seuil de pertinence d'un lien pour être suivi |
| `--moteur` | auto | `patchright` (prioritaire) ou `playwright` + stealth |
| `--headful` | off | Navigateur visible : conseillé contre Cloudflare/DataDome |
| `--ua-natif` | off | Désactive la rotation des User-Agents (le plus furtif avec Patchright) |
| `--proxies` / `--fichier-proxies` | – | `http://user:pass@ip:port`, rotation à chaque nouvelle identité |
| `--delai-min` / `--delai-max` | 1.5 / 4.0 | Délai aléatoire entre deux pages (s) |
| `--ignorer-robots` | off | Ne plus respecter robots.txt (déconseillé) |
| `--ollama-modele` | – | Active la notation sémantique par un LLM local |
| `--rapport` / `--export-csv` | off | Graphiques PNG / CSV (séparateur `;`) |
| `-v` | off | Logs détaillés (UA, proxy et liens de chaque requête) |

## Fonctionnement

**Furtivité (`scraper.py`)**
- **Patchright** corrige les fuites CDP (`Runtime.enable`, `navigator.webdriver`, etc.) que les anti-bots repèrent. En repli, on utilise Playwright + `playwright-stealth`.
- Chaque site reçoit sa propre « identité » : User-Agent tiré du pool, viewport, proxy, `fr-FR` et fuseau `Europe/Paris`. Les cookies (dont `cf_clearance`) sont conservés d'une page à l'autre du même site.
- La version de Chrome annoncée dans l'UA est alignée sur la version réelle du navigateur, pour rester cohérente avec l'en-tête `Sec-CH-UA`.
- Le JavaScript est exécuté, puis le crawler attend `networkidle`, déplace la souris et fait défiler la page progressivement (lazy-loading). Les délais entre les pages sont aléatoires.
- En cas de challenge JS (« Just a moment… »), le crawler attend jusqu'à 25 s qu'il se résolve seul. S'il persiste, il fait une nouvelle tentative avec une nouvelle identité (UA et proxy différents).
- **Aucun CAPTCHA interactif n'est résolu** (Turnstile en mode interactif, hCaptcha, etc.). La page est alors enregistrée avec `bloque = TRUE`. Dans ce cas, essayez `--headful --ua-natif`, puis un proxy résidentiel.

**Crawl ciblé**
Le crawl est en « best-first » : chaque lien interne reçoit un score calculé à partir de son texte d'ancre et de son URL (mot-clé = +2, terme de l'objectif = +1, après racinisation). Seuls les liens dont le score atteint `--score-lien-min` sont suivis, les plus pertinents d'abord. Ainsi, « Nos tarifs », `/pricing` ou `/fr/domaines/tarifs` passent devant le blog. Les liens sont extraits avant le nettoyage, car ils se trouvent souvent dans les menus.

**Markdown (`extractor.py`)**
On supprime les scripts, menus, footers, bannières cookies (Didomi, OneTrust…), popups et éléments cachés. On isole ensuite la zone principale (`<main>`, `<article>`…) et on la convertit en Markdown ATX avec `markdownify`. Les tableaux de prix sont conservés. Enfin, les espaces, les doublons et les lignes vides sont normalisés.

**Score de pertinence (`relevance.py`)**
```
local = 100 × (0.7 × BM25_normalisé + 0.3 × couverture_mots_clés)
score = local                       (sans Ollama)
score = 0.5 × local + 0.5 × LLM     (avec --ollama-modele)
```
- BM25 est calculé sur des blocs d'environ 180 mots et sur des « notions » : un mot-clé, ses pluriels (racinisation Snowball en français et en anglais), ses synonymes et ses traductions proposés par l'IA. Une page vaut son meilleur bloc, et le score est normalisé par le meilleur de la session. Une page sans aucun mot-clé, sous aucune forme, n'est pas envoyée à l'IA (détails : [docs/traitement.md](docs/traitement.md)).
- La couverture est la part des mots-clés présents dans la page (insensible à la casse et aux accents, pluriels tolérés).
- Ollama (`ollama pull llama3.1:8b`) renvoie une note de 0 à 100 au format JSON. Si le serveur est indisponible, on retombe sur le score local.

## Modèle de données DuckDB

| Table / vue | Contenu |
|---|---|
| `pages` | **id, url_source, date_scraping, titre, contenu_markdown, mots_cles_trouves (VARCHAR[]), score_pertinence_objectif**, plus session_id, url_racine, domaine, profondeur, score_bm25, score_llm, nb_mots, statut_http, moteur, bloque, erreur, hash_contenu |
| `occurrences_mots_cles` | (page_id, session_id, domaine, mot_cle, occurrences) : format long, prêt pour les graphiques |
| `sessions_scraping` | objectif, mots-clés, URLs, dates, nb de pages |
| `v_synthese_domaines` | pages, échecs, score moyen/max et volume de mots par domaine |
| `v_mots_cles_par_domaine` | occurrences et nb de pages par mot-clé et par domaine |

Exemples de requêtes :

```sql
-- Pages les plus pertinentes
SELECT titre, url_source, score_pertinence_objectif FROM pages
WHERE session_id = 1 ORDER BY score_pertinence_objectif DESC LIMIT 10;

-- Mots-clés les plus fréquents par site
SELECT * FROM v_mots_cles_par_domaine WHERE session_id = 1 ORDER BY total_occurrences DESC;

-- Pages contenant le mot-clé 'abonnement'
SELECT url_source FROM pages WHERE list_contains(mots_cles_trouves, 'abonnement');
```

Pour Power BI ou Tableau : utilisez `--export-csv`, ou bien le pilote ODBC DuckDB.

Graphiques générés par `--rapport` :
1. top des pages ;
2. score et volume par domaine ;
3. mots-clés par domaine ;
4. distribution des scores ;
5. score selon la profondeur.

## Éthique et légalité (à mentionner dans le rapport académique)
- robots.txt est respecté par défaut. Les délais aléatoires et la limite de pages par site évitent de surcharger les serveurs.
- Ne scrapez que des données publiques et respectez les CGU des sites. Pas de données personnelles sans base légale (RGPD).
- L'outil ne résout pas de CAPTCHA et ne contourne aucune authentification.
