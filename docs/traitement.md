# Fiche : traitement (dossier `radar/traitement/`)

Responsable : Layla.

## Rôle

Le crawler rapporte des pages de toutes sortes. Le traitement les nettoie, décide lesquelles méritent d'être lues par l'IA,
puis donne à chaque texte sa langue, son sentiment et les concurrents cités.

| Fichier | Rôle |
|---|---|
| `notions.py` | Transforme l'objectif et les mots-clés en « notions » : toutes les façons d'écrire une même idée |
| `nettoyage.py` | Retire du Markdown les menus, pieds de page et blocs répétés ; masque e-mails et téléphones |
| `relevance.py` | Score BM25 des pages, score des liens, choix des pages envoyées à l'IA |
| `textes.py` | Langue, sentiment, concurrents cités |
| `comparer.py` | Compare l'ancien et le nouveau choix de pages sur une collecte déjà enregistrée |

## 1. Choisir les bonnes pages

Une **notion** réunit un mot-clé et ses autres écritures :

| Écriture | D'où elle vient | Poids |
|---|---|---|
| « voiture électrique » | saisie par l'utilisateur | 1 |
| « voitures électriques », « voitures 100 % électriques » | racinisation français + anglais, petit écart toléré entre les mots | 1 |
| « electric car » | traduction proposée par l'IA | 1 |
| « véhicule électrique » | synonyme proposé par l'IA | 0,8 |
| « voiture electrqiue » | faute de frappe : mot le plus proche dans les pages | 0,6 |

- **Un seul appel à l'IA par étude** (`elargir`). Si elle ne répond pas, la recherche continue avec les mots saisis.
- Un mot-clé compte double par rapport à un mot de l'objectif.
- Une page vaut son meilleur bloc de 180 mots ; son titre est ajouté à chaque bloc.
- **Une page sans aucun mot-clé, sous aucune forme, n'est pas envoyée à l'IA** (score × 0,05). Avant, un article de
  Hespress sans rapport passait parce qu'il contenait « Maroc ».
- Une page qui ne contient qu'**une partie** d'un mot-clé (« véhicules électriques » pour « voiture électrique »,
  sans synonyme de l'IA) est gardée avec un score divisé par 2, si ce mot est rare dans la collecte (la moitié des
  pages au plus) : « électrique » départage les pages, « voiture », présent partout, non.
- `choisir_pages` écarte les pages au contenu identique, pour économiser le quota.
- Sans URL fournie, les mots-clés de presse trouvés par `sources/` servent aussi au score.

`mots_cles_trouves` et `occurrences` restent rangés sous le **mot saisi** : « electric car » compte pour
« voiture électrique ».

## 2. Nettoyer le Markdown

`extractor.py` retire déjà les balises `<nav>` et `<footer>`. Beaucoup de sites font leurs menus avec de simples
`<div>` : `nettoyer_pages` compare donc les pages d'un même site.

| Cas | Règle |
|---|---|
| Menu, pied de page | Au moins 2 lignes de suite, au début ou à la fin, présentes sur la moitié des pages du site (3 pages minimum) |
| Bloc d'aide, mega-menu au milieu | Au moins 8 lignes ou 40 mots de suite, présents sur la moitié des pages |
| Page seule (article de presse) | Phrases de service (« Mentions légales », « Partager sur… ») et longue liste de liens courts avant le titre |
| Bloc écrit deux fois dans la page | Seul le premier est gardé |

Ce qui n'est **jamais** retiré comme menu : une ligne avec un prix ou un stock, ni les deux lignes qui la précèdent
(le nom du produit). Un tableau reste entier, et une page presque vidée est restaurée.
Les e-mails et téléphones sont remplacés par `[email]` et `[téléphone]`.

Le nettoyage modifie `contenu_markdown` : pour HDFS, la page brute doit être prise **avant** cette étape
(Youssef et Doua).

## 3. Analyser les textes

| Information | Pages concernées | Méthode |
|---|---|---|
| Langue | toutes | `langdetect`, hors ligne, 55 langues |
| Sentiment | articles et avis seulement : une fiche produit n'a pas d'opinion | IA (6 textes par appel, 12 textes au plus par collecte) ; sinon lexique français / anglais |
| Concurrents cités | toutes | Noms proposés par l'IA, **gardés seulement s'ils sont écrits dans la page**, puis comptés partout |

La note va de -1 à 1 : négatif sous -0,25, positif au-dessus de 0,25, neutre entre les deux.
`methode_sentiment` vaut `ia` ou `lexique` : le lexique est nettement moins fiable, ne pas mélanger les deux dans un
graphique sans le dire. Si l'IA tombe en panne, les pages et les lignes sont déjà enregistrées.

**Appels à l'IA du traitement : 3 au plus par collecte** (1 pour les synonymes, 2 pour les textes).
`--max-textes-ia 0` supprime les deux derniers.

### Tables écrites (`enregistrer_analyses`)

| Table | Colonnes |
|---|---|
| `analyse_textes` | page_id, session_id, domaine, langue, sentiment, note_sentiment, methode_sentiment |
| `concurrents_cites` | page_id, session_id, domaine, concurrent, occurrences |

```sql
-- Présence et image de chaque concurrent dans une session
SELECT c.concurrent, SUM(c.occurrences) AS citations, COUNT(DISTINCT c.page_id) AS pages,
       ROUND(AVG(a.note_sentiment), 2) AS note_moyenne
FROM concurrents_cites c LEFT JOIN analyse_textes a USING (page_id, session_id)
WHERE session_id = 1 GROUP BY c.concurrent ORDER BY citations DESC;
```

## Vérifier le gain sur UltraPC et Hespress

Avec la base `data/scraping.duckdb` qui contient les essais du 12 décembre (aucune nouvelle collecte) :

```powershell
python -m radar.traitement.comparer --session 1
```

La commande liste les pages gardées, ajoutées et retirées par le nouveau calcul. `--ia auto` ajoute les synonymes.

### Mesure du 15 décembre (10 pages par site, sans IA)

Mêmes pages notées par l'ancien calcul (sans nettoyage) et par le nouveau. Trois collectes réelles ; la dernière,
avec le code final :

| Site | Objectif | Pages envoyées à l'IA avant | après | Texte retiré par le nettoyage |
|---|---|---|---|---|
| fr.hespress.com | voitures électriques (« voiture électrique », BYD, Tesla) | 9, dont 1 sur le sujet | 2, dont 1 sur le sujet | 28 % |
| ultrapc.ma | prix des PC portables (« pc portable », prix) | 10 | 9 (un doublon trié autrement écarté) | 4 % |

- **Hespress** : la seule page sur le sujet (« le virage de l'électrique ») est gardée, et passe en tête ; 7 pages
  hors sujet ne partent plus à l'IA. La 2e page envoyée parle d'armement : elle ne cite « l'électrique » que dans un
  lien vers l'autre article (score 14, contre 31). Le crawler trouve peu d'articles depuis l'accueil : il faut
  partir d'URL d'articles (`sources/`).
- **UltraPC** : toutes les pages parlent de PC portables ; seule la même liste triée par prix décroissant est écartée.
- **Défauts révélés par les collectes, corrigés** : « pc portable », présent sur toutes les pages, ne comptait plus ;
  une même liste triée autrement partait deux fois ; sans IA, l'article qui écrit « véhicules électriques », jamais
  « voiture électrique », était écarté (il est maintenant gardé, score divisé par 2).

## À faire dans les autres parties

- **Doua** : reprendre `enregistrer_analyses` et les deux tables dans la version PostgreSQL de `BaseDeDonnees`.
- **Abdellah** : `concurrents_cites` et `occurrences_mots_cles` se joignent par `page_id`, pour l'analyse
  « présence de chaque concurrent par mot-clé ».
- **Nada** : afficher la langue, le sentiment et les concurrents cités (requête ci-dessus).
- **Youssef** : l'option `--langue` de `main.py` est supprimée, le score gère le français et l'anglais ensemble.

## Tests

```powershell
python -m pytest -k traitement
```

Aucun test n'appelle le réseau ni l'IA (réponses simulées).

## Limites connues

- Sans IA, pas de traduction : un mot-clé français ne trouve pas une page anglaise.
- Le score est relatif à la collecte : 100 désigne la meilleure page trouvée, pas une page parfaite.
- Un menu propre à une seule page d'un site, sans liste de liens ni phrase de service, n'est pas reconnu.
- Les noms de personnes ne sont pas masqués, seulement leurs coordonnées.
- Sentiment : une note par page ; une page de 20 avis reçoit une seule note. L'IA lit les 3 000 premiers caractères.
- Sans IA, seuls les mots-clés écrits comme des noms propres (« Tesla ») sont comptés comme concurrents ; un pays
  ou une ville saisi en mot-clé peut y figurer.
- Les langues sans espaces entre les mots (chinois, japonais) sont mal découpées.
