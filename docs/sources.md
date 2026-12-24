# Fiche : solution de secours sans URL (dossier `sources/`)

Responsable : Souleymane.

## Rôle

Le professeur peut fournir des URL, mais aussi seulement un objectif ou des mots-clés.
Dans ce cas, le crawler ne sait pas quels sites explorer : `sources/` trouve les **URL de départ**.
Si des URL sont fournies, cette étape n'est pas appelée.

| Étape | Source | Ce qu'elle apporte |
|---|---|---|
| 1 | IA (Gemini, ou Ollama) | Jusqu'à 6 sites à explorer (concurrents, boutiques, comparateurs), des mots-clés de presse en français et en anglais, et jusqu'à 4 **flux RSS spécialisés du thème**. Chaque site et chaque flux proposé est vérifié : domaine inventé, page 404, flux illisible ou vide, robots.txt qui l'interdit : écarté. |
| 2 | Flux RSS : flux spécialisés + registre (`sources/registre/flux_rss.yaml`, 14 flux généralistes fr/en) | Articles récents (30 jours) qui citent un mot-clé, en mots entiers et sans tenir compte des accents. Les flux spécialisés couvrent les thèmes que les journaux généralistes ne traitent pas. |
| 3 | GDELT DOC 2.0 | Articles de presse récents en français et en anglais. Une seule requête ; si GDELT ne répond pas, la découverte continue sans lui. |
| 4 | IA : tri des articles | Les articles qui n'ont rien à voir avec l'objectif sont écartés (mot-clé pris dans un autre sens : « Apple » le fruit, « Orange » la couleur). Si l'IA ne répond pas, tous les articles sont gardés. |

Résultat : les sites d'abord, puis les articles (en alternant RSS et GDELT), sans doublon. Chaque source peut échouer sans bloquer les autres.
Une trace JSON (d'où vient chaque URL) est écrite dans `data/decouverte/`.

## Utilisation

Dans le pipeline, c'est automatique : `python -m radar.main` sans `--urls` ni `--fichier-urls` appelle la découverte.

```powershell
python -m radar.main --objectif "Comparer les prix des PC portables au Maroc" --mots-cles "pc portable,laptop" --max-pages 10
```

Seule, pour voir les URL trouvées sans lancer de collecte :

```powershell
python -m sources --objectif "Comparer les voitures électriques au Maroc" --mots-cles "voiture électrique,BYD,Tesla"
python -m sources --mots-cles "voiture électrique,BYD" --sortie data/urls.txt     # puis --fichier-urls data/urls.txt
python -m sources --verifier-flux                                                  # état des 14 flux RSS
```

Options du pipeline : `--max-sites-decouverte` (6 par défaut) et `--max-articles-decouverte` (10 par défaut).

## Tests

```powershell
python -m pytest tests/test_sources.py
```

Les tests n'appellent ni le réseau ni l'IA (faux clients).

## Limites connues

- L'IA ne connaît que les sites présents dans ses données : un site très récent ou très local peut manquer.
- Un flux RSS ne contient que ses derniers articles : peu de résultats pour un sujet de niche ; les flux spécialisés et GDELT complètent.
- La découverte fait deux appels à l'IA (proposition, puis tri des articles), soit environ 10 secondes avec le quota gratuit de Gemini.
- GDELT est parfois lent ou injoignable : il est alors écarté pour cette recherche, sans bloquer la collecte.
- L'interface (app/app.py) exige encore au moins une URL à l'étape 3 : à rendre facultatif (tâche de Nada).

## YouTube et Wikipédia (`sources/youtube.py`, `sources/wikipedia.py`, `sources/complements.py`)

Ces deux sources sont interrogées **par API**, avec ou sans URL fournie, juste après le crawl.
Chaque vidéo et chaque article devient une page Markdown (`moteur` = `api-youtube` ou `api-wikipedia`) ajoutée
aux pages du crawler : le traitement et l'extraction par l'IA les prennent comme les autres pages.

| Source | Ce qui est récupéré | Limites |
|---|---|---|
| YouTube Data API v3 | Pour chaque langue (fr, en) : les vidéos les plus pertinentes des 12 derniers mois pour les mots-clés (« \| » = OU), leurs vues, « j'aime » et nombre de commentaires, et jusqu'à 20 commentaires par vidéo | Clé personnelle obligatoire (`YOUTUBE_API_KEY`). Quota gratuit : 10 000 unités par jour ; une recherche coûte 100 unités, le reste 1 unité. Budget par étude : `YOUTUBE_QUOTA_ETUDE` (1 000 par défaut, soit environ 4 études complètes par jour et par clé). |
| Wikipédia | Pour chaque concurrent probable proposé par l'IA (sinon chaque mot-clé), 8 au plus : l'article en français et en anglais (liens interlangues), son introduction et ses pages vues par jour sur 30 jours (visiteurs humains) | Aucune clé. Un nom sans article est ignoré. |

**Données personnelles** : aucun nom ni identifiant d'auteur de commentaire n'est gardé ; les e-mails et
numéros de téléphone écrits dans les commentaires et les descriptions sont masqués. La clé YouTube n'apparaît
ni dans les journaux ni dans la trace `data/complements/`.

**Extraction du tableau** : les pages YouTube et Wikipédia ne sont pas envoyées à l'extraction des lignes par l'IA
(elles prendraient les places des pages des sites, `--max-pages-ia`). Elles servent au sentiment, aux concurrents
cités et aux pages vues. Option `--ia-sur-api` pour les y inclure quand même.

**Pays** : sans `--region` (ou `YOUTUBE_REGION`), un mot-clé anglais comme « laptop » ramène surtout des vidéos
américaines. Avec `--region MA`, YouTube privilégie les vidéos visibles au Maroc.

**Wikipédia et le User-Agent** : Wikimedia limite les robots sans moyen de contact (erreur HTTP 429, puis attente).
Renseigner `USER_AGENT` dans `.env` avec l'adresse du dépôt ; les appels sont espacés d'1 s (`WIKIPEDIA_DELAI`).

**Obtenir sa clé YouTube** (gratuit, 5 minutes) : console Google Cloud → créer un projet → « API et services » →
activer **YouTube Data API v3** → « Identifiants » → « Créer des identifiants » → **Clé API** → la restreindre à
YouTube Data API v3 → la coller dans `.env` (`YOUTUBE_API_KEY=...`). Chacun utilise sa propre clé, ne la partage
jamais. Sans clé, YouTube est simplement ignoré.

```powershell
# Seules, pour voir ce qui est trouvé (sans IA ni collecte)
python -m sources --complements --mots-cles "pc portable,laptop" --noms "Jumia,Electroplanet" --region MA
# Dans le pipeline : automatique ; options --sans-youtube, --sans-wikipedia, --max-videos, --jours-wikipedia, --region
```

## Bibliothèque de sources de l'utilisateur (`sources/bibliotheque.py`)

L'utilisateur définit lui-même ses sources (écran « Ajouter vos sources » de la maquette). Elles sont gardées
dans `data/sources_utilisateur.json` et réutilisables d'une étude à l'autre.

| Réglage | Détail |
|---|---|
| Type | Reconnu d'après l'adresse : site, flux RSS (`/feed`, `.rss`, `.xml`…), chaîne YouTube (`/@nom`, `/channel/UC…`), vidéo YouTube, PDF, article Wikipédia. Modifiable (`--type`). |
| Test d'accès | Chaque lien est ouvert une fois à l'ajout : site et PDF (réponse), flux (robots.txt, flux lisible et non vide). YouTube est vérifié à la collecte (clé). Une source « inaccessible » est gardée mais pas collectée ; `tester` la reteste. |
| Pages à suivre | `site` (tout le site), `page` (cette page seulement) ou `motif` (pages dont l'adresse contient le motif). |
| Étiquettes | « presse », « informatique »… pour ajouter d'un coup un groupe de sources à une étude. |

```powershell
python -m sources.bibliotheque ajouter https://www.ultrapc.ma/ordinateurs-portables --etiquettes informatique --perimetre motif --motif /ordinateurs-portables
python -m sources.bibliotheque ajouter https://www.hespress.com/economie/feed https://www.youtube.com/@ChaineTechMaroc --etiquettes presse
python -m sources.bibliotheque ajouter --depuis mes_liens.csv --etiquettes concurrents     # un lien par ligne
python -m sources.bibliotheque lister --etiquettes presse
python -m sources.bibliotheque tester
python -m sources.bibliotheque retirer https://www.hespress.com/economie/feed
```

Dans le pipeline :

| Option de `radar.main` | Effet |
|---|---|
| `--mes-sources` | Ajoute toutes les sources de la bibliothèque. |
| `--mes-sources presse,informatique` | Ajoute les sources de ces étiquettes. |
| `--uniquement-mes-sources` | Seulement les URL fournies et la bibliothèque : ni sites proposés par l'IA, ni presse automatique, ni recherche YouTube ou Wikipédia par mot-clé. |

Les sites deviennent des URL de départ du crawler ; les PDF sont lus par `sources/documents.py` ; les flux RSS fournissent leurs articles récents qui citent
un mot-clé ; les chaînes et vidéos YouTube sont lues sans recherche (2 unités de quota par chaîne au lieu de 100) ;
les articles Wikipédia donnent leur introduction et leurs pages vues.

## Documents PDF (`sources/documents.py`)

Rapports annuels, études de marché, catalogues : un navigateur ne lit pas le texte d'un PDF (il le télécharge),
et le crawler n'ouvre pas les liens `.pdf`. Ils sont donc lus ici, sans navigateur, avec **pypdf**.

| Origine | Comment |
|---|---|
| PDF de la bibliothèque (type « Document PDF ») | Téléchargé avec `--mes-sources`, par le client poli des sources. |
| Fichiers de l'utilisateur | `--documents rapport.pdf etudes/` ; `--documents` seul lit `data/documents/` (non versionné). |
| PDF trouvés sur les sites visités | Sur demande : `--pdf-site` ou `PDF_SITE` dans `.env` (voir plus bas). |

Chaque PDF devient **une page de l'étude** (moteur `document-pdf`), son texte rangé par page du document
(`## Page 12`). Il suit le chemin des autres pages : nettoyage, pertinence, stockage, extraction en tableau,
dossier de faits et RAG. Le RAG le découpe page par page et cite « Rapport annuel 2025, p. 12 »
(adresse `…pdf#page=12`, qui ouvre le PDF à cette page) ; deux passages au plus par page du document.

Garde-fous : 20 Mo et 30 pages lues au plus par document (`PDF_MAX_MO`, `PDF_MAX_PAGES`), e-mails et téléphones
masqués, seul le nom du fichier apparaît dans les journaux. Un PDF protégé par un mot de passe ou **scanné**
(images sans texte, pas de reconnaissance de caractères) est signalé et ignoré.

```powershell
docker compose exec radar python -m sources.documents data/documents --texte     # tester la lecture
docker compose exec radar python -m radar.main --objectif "…" --mots-cles "…" --documents
```

### PDF trouvés sur les sites (`radar/crawler/pdf.py`)

Sur un site institutionnel, les chiffres sont souvent dans des rapports PDF. Le crawler peut repérer ceux des pages
qu'il visite et les transmettre à `sources.documents.collecter(urls=…)`. **Désactivé par défaut.**

| Activer | Comment |
|---|---|
| Depuis l'interface | `PDF_SITE=5` dans `.env`, puis relancer l'application |
| En ligne de commande | `--pdf-site 5` (prioritaire sur `PDF_SITE`) ; `--pdf-site` seul vaut 5 ; `--pdf-site 0` désactive |

| Option | Effet |
|---|---|
| `--pdf-site N` ou `tous` | N PDF par site, les plus proches du sujet d'après le texte du lien et celui qui l'entoure ; `tous` : 200 au plus |
| `--pdf-pages N` ou `toutes` | Pages gardées par PDF (30 par défaut) : celles qui parlent le plus du sujet, où qu'elles soient dans les 500 premières |
| `--pdf-rag-seul` | PDF pour les questions (RAG) seulement, sans extraction en tableau |

Un long PDF est envoyé à l'IA en plusieurs parties, sans dépasser `--max-pages-ia` appels d'extraction. `robots.txt` et
`PDF_MAX_MO` sont respectés ; `PDF_MAX_PAGES` ne concerne pas ces PDF. Seuls les PDF du site visité (sous-domaines
compris) sont lus. Un fichier sans « .pdf » dans son adresse (`/file/249410/`) est lu aussi, mais le RAG le cite alors
sans numéro de page.

```powershell
docker compose exec radar python -m radar.main --urls "https://www.oc.gov.ma/fr/publications" --objectif "Comparer les exportations du Maroc par secteur" --mots-cles "exportations,secteur" --max-pages 3 --pdf-site 2
```

## Fichiers CSV et Excel de l'utilisateur (`sources/fichiers.py`)

Ventes, prix relevés, résultats d'enquête, export d'un outil… Chaque tableau (un CSV, ou une feuille d'un classeur
`.xlsx`) devient un **jeu de données de l'étude** nommé `fichier_<nom>` (`fichier_ventes`,
`fichier_suivi_2026_stocks`…). Les demandes l'utilisent comme les données collectées : tableau de bord
(« les ventes par mois »), question (« quel produit a la plus forte marge ? »), synthèse.

| Point | Fonctionnement |
|---|---|
| Où les mettre | Même option que les PDF : `--documents ventes.xlsx releves.csv`, ou `--documents` seul pour `data/documents/`. |
| Étude existante | `python -m sources.fichiers ventes.xlsx --session 9` ajoute le tableau sans recollecter. |
| En-têtes | Première ligne non vide ; lignes et colonnes vides retirées ; noms en double numérotés. |
| Types | `nombre` (« 1 234,50 DH », « 1,234.50 », « 12 % »), `date` (jj/mm/aaaa, aaaa-mm-jj, mm/aaaa), `booleen` (oui/non, vrai/faux), sinon `texte`. Une colonne est un nombre si 90 % de ses valeurs en sont un ; « n/a », « - », « #N/A » comptent comme vides. |
| CSV | Séparateur deviné (`;`, `,`, tabulation, `|`), UTF-8 ou Windows (cp1252). |
| Excel | `.xlsx` et `.xlsm`, 5 feuilles visibles au plus ; valeurs calculées des formules ; `.xls` refusé (l'enregistrer en `.xlsx`). |
| Garde-fous | 20 Mo et 20 000 lignes (`FICHIER_MAX_MO`, `FICHIER_MAX_LIGNES`), 50 colonnes ; e-mails et téléphones masqués ; un numéro de téléphone n'est jamais lu comme un nombre. |
| Rangement | `fichiers_importes` (un tableau par ligne, colonnes et types) et `fichiers_importes_lignes` (valeurs en JSON). Un fichier réimporté remplace l'ancien. |

```powershell
docker compose exec radar python -m sources.fichiers data/documents              # aperçu des types reconnus
docker compose exec radar python -m sources.fichiers data/documents/ventes.xlsx --session 9
docker compose exec radar python -m tableaux --demande "un graphique de mes ventes par mois"
```

## Données boursières à la demande (`sources/finance.py`)

Seulement si l'utilisateur le demande, et pour les entreprises qu'il choisit (sinon les concurrents proposés
par l'IA). Aucune place n'est privilégiée : la source est choisie pour chaque entreprise.

| Source | Quand | Ce qui est récupéré | Limites |
|---|---|---|---|
| Bourse de Casablanca (expérimental, `FINANCE_CASABLANCA=1`) | L'entreprise y est cotée (comparaison du nom avec la liste des sociétés) ou symbole `IAM.CS` / `CASA:IAM` | Cours, variation de la dernière séance, capitalisation, secteur | Pas d'API officielle : point d'accès public du site (le même que la bibliothèque libre « casabourse »), un seul appel pour toutes les sociétés. Pas d'historique. |
| Alpha Vantage | Toutes les autres places (NYSE, Nasdaq, Paris…) | Symbole trouvé par recherche, puis clôtures des 100 dernières séances, variation | Clé gratuite `ALPHAVANTAGE_API_KEY` : 25 requêtes par jour et 5 par minute (13 s entre deux appels). 2 requêtes par entreprise ; budget par étude `ALPHAVANTAGE_MAX_APPELS` (20). Sans clé : Casablanca seulement. |

**Certificat de la Bourse de Casablanca** : le site n'envoie pas son certificat intermédiaire (« unable to get local
issuer certificate » en Python). Au lieu de désactiver la vérification, `sources/http.py` (`completer_chaine`)
télécharge l'intermédiaire à l'adresse indiquée dans le certificat du site, comme un navigateur, et l'ajoute aux
autorités habituelles (`data/certificats/www.casablanca-bourse.com.pem`). La chaîne doit toujours remonter à une
autorité racine reconnue. `CASABLANCA_CA_BUNDLE` permet de donner son propre fichier d'autorités.
Le site raccroche ensuite sans répondre aux accès directs automatisés, même depuis un navigateur. Dans ce cas
(connexion coupée, 401, 403, 429), le navigateur du crawler (Patchright, sans affichage) ouvre la page des cours
comme un visiteur, et les cotations sont lues dans les données incluses dans la page (`__NEXT_DATA__`, site en
Next.js), comme le permet la règle du professeur sur les fonctions furtives.

**Limite connue (essais du 16/12/2026)** : même avec la chaîne de certificats complétée et le navigateur du
crawler, le site refuse les accès automatisés (connexion coupée sur le point d'accès, page sans cotations pour le
navigateur sans affichage). Casablanca est donc **désactivée par défaut** (`FINANCE_CASABLANCA=0`) ; les données
boursières passent par Alpha Vantage, qui couvre les sociétés cotées hors Maroc (dont Jumia, à New York). Le code
reste en place pour un nouvel essai si le site change.

Une entreprise non cotée ou introuvable est ignorée (listée comme « non trouvée »), sans bloquer l'étude.
Chaque entreprise devient une page `api-finance` (non envoyée à l'extraction du tableau) et des séries
`cours_cloture`, `cours`, `variation_pct`, `capitalisation` dans `series(res)` pour les tableaux de bord.

```powershell
python -m sources --complements --finance "Jumia,Tesla" --sans-youtube --sans-wikipedia
python -m radar.main --objectif "..." --mots-cles "..." --finance                       # concurrents proposés par l'IA
python -m radar.main --objectif "..." --mots-cles "..." --finance-noms "Jumia,Label'Vie" --finance-symboles TSLA
```

## Options demandées dans la consigne (`sources/consigne.py`)

L'utilisateur peut tout demander dans son objectif, sans cocher de case. `radar.main` lit la consigne au
démarrage et complète les options :

| Dans la consigne | Option déduite |
|---|---|
| « cours de bourse », « capitalisation », « cotation », « stock price »… | `--finance` (concurrents proposés par l'IA) |
| « sans vidéos », « pas de YouTube », « ni Wikipédia »… | `--sans-youtube`, `--sans-wikipedia` |
| « avec les vidéos YouTube », « les pages vues Wikipédia » | YouTube ou Wikipédia gardés |
| « avec mes sources », « uniquement mes sources » | `--mes-sources`, `--uniquement-mes-sources` |
| « au Maroc », « en Côte d'Ivoire », « in France »… | `--region MA` (premier pays cité) |
| « les 30 derniers jours », « depuis 6 mois », « cette année », « last 2 weeks »… | `--jours-youtube` et `--jours-wikipedia` |

Règles :
- un refus l'emporte sur une simple mention (« sans vidéos » désactive YouTube même si « YouTube » revient plus loin) ;
  « sans oublier la bourse » ou « pas seulement » ne sont pas des refus ;
- les options passées explicitement (cases de l'interface, ligne de commande) **restent prioritaires** : la consigne
  complète ce qui n'a pas été précisé, et un désaccord est signalé dans le journal (« l'option l'emporte ») ;
- `--ignorer-consigne` désactive la lecture de la consigne ;
- détection par mots (français et anglais), sans appel à l'IA : gratuite, instantanée et testée
  (`tests/test_sources_consigne.py`). « actions » seul n'active pas la bourse (« plan d'actions ») ;
- les choix retenus sont écrits dans le journal et sur une ligne `CONSIGNE|…` de la sortie, lue par l'interface.

Pour voir ce qui serait déduit, sans lancer de collecte :

```powershell
python -m sources.consigne "Les avis sur Jumia au Maroc, sans YouTube, sur les 3 derniers mois"
# YouTube non, région MA, période 90 jours
```

## À faire dans les autres parties

**Nada (interface, `app/app.py`)**
1. Rendre l'URL facultative à l'étape 3 : aujourd'hui `navigation(bool(urls), "Ajoutez au moins une URL.")` bloque.
   Il faut au moins un des trois : objectif, mots-clés ou URL. Sans URL, ne pas passer `--urls` à `radar.main` :
   la découverte se lance toute seule.
2. Montrer les URL trouvées **avant** la collecte, pour que l'utilisateur décoche celles qui ne conviennent pas :
   - appeler `sources.decouvrir(objectif, mots_cles, client_ia=creer_client("auto"))` (environ 10 à 40 secondes) ;
   - afficher `res.sites` et `res.articles` dans un tableau avec une case à cocher par ligne
     (colonnes utiles : `origine`, `titre`, `url`, `raison` pour les sites), et `res.erreurs` en avertissement ;
   - lancer la collecte avec les URL cochées seulement (`--urls`), puis garder la trace avec `sources.enregistrer(res)`.

**Youssef (`radar/main.py`)**
- La fonction `urls_par_decouverte()` et les options `--max-sites-decouverte` et `--max-articles-decouverte`
  ont été ajoutées : les garder en modifiant `main.py`.
- Quand objectif et mots-clés deviendront facultatifs, la découverte accepte déjà l'un ou l'autre.

**Layla (`radar/traitement/`)**
- Les articles trouvés peuvent être en français ou en anglais, alors que les mots-clés sont souvent dans une seule
  langue : le score de pertinence (BM25) doit en tenir compte, sinon les pages d'une autre langue ont un score de 0
  et ne sont pas envoyées à l'IA. La découverte fournit déjà des mots-clés dans les deux langues
  (`res.mots_cles_presse`), réutilisables pour le score.

**Suite YouTube et Wikipédia**
- **Nada** : les cases « Chercher aussi dans : YouTube, Wikipédia » de la maquette correspondent aux options
  `--sans-youtube` et `--sans-wikipedia` de `radar.main`.
- **Doua** : les pages vues Wikipédia et les statistiques YouTube sont dans `sources.complements.series(res)`
  (lignes source, nom, langue, indicateur, date, valeur) et dans la trace `data/complements/` ; les ranger dans
  une table PostgreSQL d'indicateurs pour Superset.
- **Abdellah** : les pages `api-youtube` et `api-wikipedia` servent surtout à la part de voix, au sentiment
  (commentaires) et à l'intérêt du public (pages vues).

**Suite bibliothèque de sources**
- **Nada** : l'écran « Ajouter vos sources » appelle `Bibliotheque(...).ajouter(liens, etiquettes, perimetre, motif)`,
  puis `enregistrer()` ; la liste vient de `lister()` et les étiquettes de `etiquettes()`. Dans « Nouvelle étude »,
  « Choisir dans mes sources » correspond à `--mes-sources <étiquettes>` et la case « Utiliser uniquement mes
  sources » à `--uniquement-mes-sources`.
- **Youssef** : le périmètre de chaque site (`page`, `site` ou `motif`) est dans `selection(...).perimetres`
  (url → périmètre et motif). Le crawler applique aujourd'hui une profondeur unique : il faudrait limiter, par
  URL de départ, la profondeur à 0 pour `page` et ne suivre que les liens qui contiennent le motif pour `motif`.
- **Doua** : la bibliothèque est un fichier JSON ; elle peut passer dans une table PostgreSQL `sources_utilisateur`
  (mêmes champs) si l'interface doit la partager entre plusieurs postes.

**Suite données boursières**
- **Nada** : une case « Données boursières des concurrents » dans « Nouvelle étude » (`--finance`), avec un champ
  facultatif pour les entreprises (`--finance-noms`). La case n'est pas obligatoire : la consigne seule suffit
  (« avec les cours de bourse ») ; la case sert à le faire sans l'écrire.

**Suite options dans la consigne**
- **Nada** :
  - ne passer une option que si l'utilisateur a **changé** la case (par exemple `--sans-youtube` seulement s'il a
    décoché YouTube) ; sinon la consigne décide. Les options passées l'emportent toujours sur la consigne ;
  - à l'étape « Lancement », afficher ce que la consigne demande avant la collecte :
    `from sources.consigne import analyser` puis `analyser(objectif).resume()` ;
  - pendant la collecte, la ligne `CONSIGNE|…` donne les options retenues (à afficher comme `ETAPE|`).
- **Doua / Abdellah** : les séries `cours_cloture`, `variation_pct` et `capitalisation` de `series(res)` vont dans
  la table d'indicateurs PostgreSQL, pour un graphique Superset « cours des concurrents ».
