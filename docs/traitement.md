# Fiche : traitement (dossier `radar/traitement/`)

Responsable : Layla.

## Rôle

Le crawler rapporte des pages de toutes sortes. Le traitement les nettoie, puis décide lesquelles méritent d'être lues par l'IA.

| Fichier | Rôle |
|---|---|
| `notions.py` | Transforme l'objectif et les mots-clés en « notions » : toutes les façons d'écrire une même idée |
| `nettoyage.py` | Retire du Markdown les menus, pieds de page et blocs répétés ; masque e-mails et téléphones |
| `relevance.py` | Score BM25 des pages, score des liens, choix des pages envoyées à l'IA |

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
- Les langues sans espaces entre les mots (chinois, japonais) sont mal découpées.
