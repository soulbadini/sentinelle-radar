# Fiche : moteur de collecte (ligne de commande, crawl, score, DuckDB)

Toutes les commandes se lancent depuis la racine du dépôt.

## Ligne de commande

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
- BM25 est calculé sur des blocs d'environ 180 mots et sur des « notions » : un mot-clé, ses pluriels (racinisation Snowball en français et en anglais), ses synonymes et ses traductions proposés par l'IA. Une page vaut son meilleur bloc, et le score est normalisé par le meilleur de la session. Une page sans aucun mot-clé, sous aucune forme, n'est pas envoyée à l'IA (détails : [traitement.md](traitement.md)).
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
