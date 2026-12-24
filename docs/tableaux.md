# Demandes en langage naturel : tableaux de bord, questions, synthèses (`tableaux/`)

Responsable : Souleymane. Objectif : l'utilisateur écrit ce qu'il veut, l'application le produit à partir des
données de son étude, sans rien inventer. Une demande est de l'un de ces types :

| Type | Exemple | Traitement |
|---|---|---|
| `etude` | « les prix des PC au Maroc, avec la bourse, sans vidéos » | nouvelle collecte ; options lues par `sources/consigne.py` |
| `tableau` | « prix moyen par marque et sentiment des avis » | plan de graphiques vérifié puis calculé (ci-dessous) |
| `question` | « quel concurrent est le moins cher ? » | petit plan calculé, puis réponse rédigée à partir des résultats |
| `synthese` | « résume la position de Jumia », « analyse SWOT » | texte rédigé à partir du dossier de faits de l'étude |

`tableaux.reponses.classer_sans_ia(texte)` donne le type par mots-clés (secours si l'IA est indisponible) ;
l'IA d'Abdellah le fait mieux avec `consigne_classement(texte)`.

```
« prix moyen par marque et sentiment des avis »
        │
        ▼  IA (radar/ia/tableaux.py, Abdellah)          consigne : catalogue + format (tableaux.consigne_ia)
plan JSON  ──►  vérification (tableaux/plan.py)          jeux de données, colonnes, types, calculs, filtres
        │
        ▼  exécution (tableaux/execution.py)             une requête SQL par graphique, en lecture seule
résultats  ──►  affichage (tableaux/figures.py)          Streamlit (Nada) ou page HTML autonome
```

**L'IA n'écrit jamais de SQL.** Elle décrit les graphiques dans un plan JSON. Le code vérifie chaque graphique
contre le catalogue de l'étude, écarte ceux qui sont incorrects en expliquant pourquoi, puis construit lui-même
les requêtes (noms de colonnes pris dans le catalogue, valeurs passées en paramètres, base ouverte en lecture).

## Catalogue : ce qu'un tableau de bord peut utiliser

| Jeu de données | Contenu | Colonnes |
|---|---|---|
| `lignes` | Le tableau extrait par l'IA pour l'étude | celles du schéma de l'étude (ex. `marque`, `prix`) + `domaine`, `url_source` |
| `pages` | Pages collectées | `source` (site, youtube, wikipedia, finance), `domaine`, `titre`, `url_source`, `score`, `nb_mots`, `profondeur`, `statut_http`, `en_echec`, `date` |
| `sentiment` | Langue et sentiment des textes | `sentiment`, `note_sentiment`, `langue`, `source`, `domaine`, `titre`, `methode` |
| `concurrents` | Concurrents cités | `concurrent`, `occurrences`, `domaine` |
| `mots_cles` | Occurrences des mots-clés | `mot_cle`, `occurrences`, `domaine` |
| `series` | Séries datées (table `series_indicateurs`) | `source`, `nom`, `indicateur` (pages_vues, vues, likes, cours_cloture…), `date`, `valeur`, `langue` |
| `fichier_…` | Un jeu par tableau CSV ou feuille Excel importé par l'utilisateur (`sources/fichiers.py`) | celles du fichier, avec leur type reconnu ; dans le dossier de faits : statistiques, répartitions, total par mois et premières lignes |

Pour une étude donnée, `catalogue.decrire()` liste les jeux non vides, leurs colonnes, leur type et, pour les
colonnes texte peu variées, les valeurs présentes (l'IA s'en sert pour écrire des filtres qui existent).

## Format du plan

```json
{"titre": "Prix et réputation des concurrents",
 "remarque": "facultatif : ce que l'IA n'a pas pu faire",
 "graphiques": [
   {"titre": "Prix moyen par marque", "type": "barres", "donnees": "lignes",
    "x": "marque", "y": "prix", "calcul": "moyenne", "tri": "decroissant", "limite": 10,
    "filtres": [{"colonne": "devise", "operateur": "=", "valeur": "MAD"}]},
   {"titre": "Sentiment des textes", "type": "camembert", "donnees": "sentiment", "x": "sentiment"},
   {"titre": "Pages vues Wikipédia", "type": "courbe", "donnees": "series", "x": "date", "y": "valeur",
    "calcul": "somme", "couleur": "nom", "periode": "semaine",
    "filtres": [{"colonne": "indicateur", "operateur": "=", "valeur": "pages_vues"}]},
   {"titre": "Produits suivis", "type": "chiffre", "donnees": "lignes"}
 ]}
```

| Champ | Valeurs |
|---|---|
| `type` | `barres`, `barres_horizontales`, `courbe`, `camembert`, `nuage`, `tableau`, `chiffre` |
| `calcul` | `compte` (défaut sans `y`), `compte_distinct`, `somme`, `moyenne`, `mediane`, `min`, `max` |
| `couleur` | une colonne qui sépare les séries (pas pour `camembert`) |
| `filtres` | `=`, `!=`, `>`, `>=`, `<`, `<=`, `contient`, `dans` (liste) ; dates au format AAAA-MM-JJ |
| `tri`, `limite` | `decroissant` (défaut), `croissant`, `aucun` ; nombre de barres ou de lignes |
| `periode` | `jour`, `semaine`, `mois`, `annee` pour regrouper une courbe par date |
| `colonnes` | pour un `tableau` sans `x` : les colonnes à montrer |

Le vérificateur est tolérant sur la forme (majuscules, accents, synonymes : `bar`, `pie`, `line`, `kpi`, `avg`,
`sum`…) mais strict sur le fond : colonne inconnue, calcul impossible (moyenne d'un texte), jeu de données vide,
filtre absurde → graphique écarté avec une phrase d'explication, les autres sont gardés. 8 graphiques au plus.

## Questions

1. L'IA écrit un plan d'1 à 3 graphiques qui contiennent la réponse (`consigne_question(question, catalogue)`).
2. Le code le vérifie et le calcule (`generer`), comme pour un tableau de bord.
3. L'IA formule la réponse à partir des résultats seuls (`consigne_reponse(question, resultats_en_texte(tdb)[0])`).
4. `chiffres_non_verifies(reponse, nombres)` liste les nombres de la réponse absents des résultats (tolérance
   1 %, années et petits nombres ignorés) : ils sont affichés « à vérifier ».

## Synthèses écrites

1. `tableaux.faits.rassembler(source, session_id, demande=demande)` calcule le dossier de faits : vue d'ensemble,
   statistiques du tableau extrait (moyennes par groupe, répartitions, 30 premières lignes), sentiment, part de
   voix des concurrents, mots-clés, séries datées (début, fin, variation) et les **8 passages retrouvés pour la
   demande** (RAG, ci-dessous). Sans demande, les extraits sont les 8 pages les plus pertinentes.
2. L'IA rédige à partir du dossier seul, en Markdown, en citant les extraits [n] (`consigne_synthese`).
3. Les chiffres du texte sont comparés à ceux du dossier (`chiffres_non_verifies(texte, faits.nombres, demande)`).

## RAG : recherche des passages (`tableaux/rag.py`)

Le texte des pages de l'étude est découpé en passages de 150 mots (30 mots de chevauchement). Pour une question
ou une synthèse, les passages les plus proches de la demande sont retrouvés, numérotés et donnés à l'IA, qui les
cite [n]. Trois modes (`RAG_RECHERCHE` dans `.env`) :

| Mode | Recherche | Coût |
|---|---|---|
| `bm25` | Par les mots : BM25 sur les racines françaises et anglaises (module de Layla) | Aucun appel externe |
| `faiss` | Par le sens : embeddings Gemini (`gemini-embedding-001`, 768 dimensions) dans un index FAISS | Quota Gemini |
| `hybride` (défaut) | Les deux, classements fusionnés (Reciprocal Rank Fusion) | Quota Gemini |

- **Index FAISS** : calculé une fois par étude, à la fin de la collecte (`radar/main.py`, désactivable avec
  `--sans-rag`) ou à la première demande, et gardé dans `data/rag/session_N/` (`index.faiss`, `passages.json`).
- **Quota gratuit** : limité en jetons par minute. Seuls les passages des pages les plus pertinentes sont
  vectorisés (`RAG_MAX_PASSAGES=200`), nettoyés des liens et adresses, par lots de `RAG_PAR_LOT=20` au rythme de
  `RAG_TPM=20000` jetons par minute : quelques minutes par étude, une seule fois. Sur un refus de Google (429),
  le message est affiché, l'envoi attend le délai indiqué et réduit ses lots ; si le quota du jour est épuisé,
  il s'arrête tout de suite. BM25 couvre toutes les pages.
- **Repli** : sans FAISS, sans clé Gemini ou quota épuisé, la recherche se fait par BM25 et le signale
  (`faits.remarques`). Une demande n'échoue jamais à cause de la recherche par le sens.
- **Pourquoi FAISS et pas une base vectorielle en service** : FAISS est une bibliothèque, sans serveur à faire
  tourner ; les textes et liens restent dans DuckDB, FAISS ne garde que les vecteurs. Une recherche exhaustive
  (`IndexFlatIP`, cosinus sur vecteurs normalisés) suffit à quelques milliers de passages par étude.
- **Comparer les modes** sur une même étude : `python -m tableaux --passages "délais de livraison" --mode bm25`,
  puis `--mode faiss`, puis `--mode hybride` (passages, scores et temps de réponse).

## Utilisation

```powershell
docker compose exec radar python -m tableaux --catalogue                    # données de la dernière étude
docker compose exec radar python -m tableaux --catalogue --session 3
docker compose exec radar python -m tableaux --exemple                      # vue d'ensemble sans IA
docker compose exec radar python -m tableaux --consigne "prix moyen par marque"   # consigne pour l'IA
docker compose exec radar python -m tableaux --plan data/plan.json          # calcule un plan, écrit la page HTML
docker compose exec radar python -m tableaux --demande "prix moyen par marque et sentiment"   # avec l'IA
docker compose exec radar python -m tableaux --question "quel concurrent est le moins cher ?"  # avec l'IA
docker compose exec radar python -m tableaux --synthese "fais une analyse SWOT de Jumia"       # avec l'IA
docker compose exec radar python -m tableaux --faits                       # dossier de faits de l'étude
docker compose exec radar python -m tableaux --classer "résume la position de Jumia"          # type, sans IA
docker compose exec radar python -m tableaux --indexer                     # index FAISS de l'étude (RAG)
docker compose exec radar python -m tableaux --passages "délais de livraison" --mode hybride   # passages (RAG)
```

La page est écrite dans `data/rapports/session_N/tableau_de_bord.html` (dossier partagé avec Windows : l'ouvrir
avec `start data\rapports\session_N\tableau_de_bord.html`). Les graphiques Vega-Lite sont chargés depuis
cdn.jsdelivr.net à l'ouverture.

En Python :

```python
from tableaux import SourceDuckDB, catalogue_etude, consigne_ia, generer
from tableaux.figures import afficher, en_html

with SourceDuckDB("data/scraping.duckdb") as source:
    cat = catalogue_etude(source, session_id)
    plan = planifier_tableau(client, demande, cat)     # IA (Abdellah)
    tdb = generer(plan, source, session_id)            # vérifie et calcule
afficher(tdb, st)                                      # Streamlit (Nada)
```

## À faire dans les autres parties (version stable de dimanche)

**Abdellah (`radar/ia/tableaux.py`)** : les appels à l'IA. Les consignes de référence et les contrôles sont
fournis ; à toi d'écrire ces fonctions, de régler les consignes sur Gemini et de vérifier la qualité.

```python
from tableaux import consigne_ia, generer, verifier
from tableaux.reponses import (TYPES_DEMANDE, chiffres_non_verifies, classer_sans_ia, consigne_classement,
                               consigne_question, consigne_reponse, consigne_synthese, resultats_en_texte)

def classer_demande(client, texte, etude_existante=True) -> str:
    """'etude' | 'tableau' | 'question' | 'synthese' ; classer_sans_ia(texte) si l'IA échoue."""

def planifier_tableau(client, demande, catalogue) -> dict:
    """client.generer_json(consigne_ia(demande, catalogue)) ; si verifier(plan, catalogue).erreurs,
    un 2e essai en renvoyant les erreurs à l'IA. Retourne le plan."""

def repondre_question(client, question, catalogue, source) -> dict:
    """plan = client.generer_json(consigne_question(...)) ; tdb = generer(plan, source, catalogue.session_id) ;
    texte, nombres = resultats_en_texte(tdb) ;
    rech = tableaux.rag.retrouver(source, catalogue.session_id, question, k=6)            # RAG
    rep = client.generer_json(consigne_reponse(question, texte, passages_en_texte(rech.passages))).
    Retourne {"reponse", "complete", "sources", "passages": rech.passages, "tableau": tdb,
              "a_verifier": chiffres_non_verifies(rep["reponse"], nombres, question)}."""

def rediger_synthese(client, demande, faits) -> dict:
    """faits = tableaux.faits.rassembler(source, session_id, demande=demande)  (fait par l'appelant : RAG)
    syn = client.generer_json(consigne_synthese(demande, faits)).
    Retourne {"titre", "texte", "sources", "a_verifier": chiffres_non_verifies(syn["texte"], faits.nombres, demande)}."""
```

- 2 appels Gemini au plus par demande (quota : 4,5 s entre deux appels dans `ClientGemini`).
- Pour tester sans l'interface : `python -m tableaux --demande / --question / --synthese "..."`.

**Nada (`app/app.py`)** : une zone de saisie unique dans les résultats d'une étude (« Que voulez-vous
savoir ou voir ? »). Créer le client avec `tableaux.client_pour_demandes()` : délai d'attente court
(`GEMINI_TIMEOUT_DEMANDES`, 30 s) et modèle rapide en tête (`GEMINI_MODEL_DEMANDES`) ; afficher un
`st.spinner("L'IA prépare la réponse…")` pendant l'appel. Puis selon `classer_demande(...)` :
- `tableau` → `afficher(tdb, st)` ; bouton « Télécharger » avec `en_html(tdb)` ;
- `question` → `afficher_reponse(rep, st)` (phrase, chiffres à vérifier, données utilisées) ;
- `synthese` → `afficher_synthese(syn, faits, st)` (texte, chiffres à vérifier, sources) ; bouton
  « Télécharger » du texte Markdown ;
- `etude` → pré-remplir « Nouvelle étude » avec le texte (les options sont lues dans la consigne).
Garder l'historique des demandes de la session dans `st.session_state`, comme une conversation.

**Doua (`radar/stockage/`)** — après dimanche
- La table `series_indicateurs` est créée par `sources/complements.py` (DuckDB). Pour Superset : la même table
  dans PostgreSQL, et les tables `donnees_extraites`, `analyse_textes`, `concurrents_cites`,
  `occurrences_mots_cles`. Une classe `SourcePostgres` (mêmes méthodes que `tableaux/base.py`) suffira alors
  pour que les mêmes plans fonctionnent sur PostgreSQL.

## Tests

`tests/test_rag.py` : découpage en passages, BM25, requêtes d'embeddings Gemini (HTTP simulé, quota dépassé),
index FAISS construit puis réutilisé, recherche hybride et repli sur BM25.

`tests/test_tableaux.py` couvre aussi le classement des demandes, le contrôle des chiffres, la mise en texte des
résultats et le dossier de faits sur la base de test.

`tests/test_tableaux.py` : vérification des plans (corrections et rejets expliqués), requêtes paramétrées (une
valeur de filtre ne peut pas injecter de SQL), tableau de bord complet sur une base DuckDB de test (barres,
camembert, courbe, chiffre, séries, nuage, tableau, résultat vide), page HTML et enregistrement des séries.

## Tables pour Superset (`tableaux/superset.py`)

Superset lit PostgreSQL, les études sont dans DuckDB : à la fin de chaque collecte (et à la demande avec
`docker compose exec radar python -m tableaux.superset`), les jeux de données de **toutes** les études sont recopiés
dans des tables `sr_…`, recréées dans une seule transaction :

| Table | Contenu |
|---|---|
| `sr_etudes` | une ligne par étude : nom (`etude`), objectif, dates, nombre de pages, de lignes et de tableaux importés |
| `sr_pages`, `sr_sentiment`, `sr_concurrents`, `sr_mots_cles`, `sr_series` | les jeux fixes du catalogue, avec `session_id` et `etude` |
| `sr_valeurs` | tableau extrait par l'IA et tableaux importés, en format long : `jeu`, `ligne`, `domaine`, `colonne`, `type`, `valeur_texte`, `valeur_nombre`, `valeur_date` |

Dans Superset, la colonne `etude` sert de filtre de tableau de bord commun à toutes les tables ; pour un graphique
sur le tableau extrait : filtre `colonne = prix`, moyenne de `valeur_nombre` par `domaine`. Les tables de Doua
(`sessions`, `crawl_pages`) ne sont pas modifiées.
