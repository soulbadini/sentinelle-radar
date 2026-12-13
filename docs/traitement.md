# Fiche : traitement (dossier `radar/traitement/`)

Responsable : Layla.

## Rôle

Le crawler rapporte des pages de toutes sortes. Le traitement décide lesquelles méritent d'être lues par l'IA.

| Fichier | Rôle |
|---|---|
| `notions.py` | Transforme l'objectif et les mots-clés en « notions » : toutes les façons d'écrire une même idée |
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

## Tests

```powershell
python -m pytest tests/test_traitement_pertinence.py
```

Aucun test n'appelle le réseau ni l'IA (réponses simulées).

## Limites connues

- Sans IA, pas de traduction : un mot-clé français ne trouve pas une page anglaise.
- Le score est relatif à la collecte : 100 désigne la meilleure page trouvée, pas une page parfaite.
- Les langues sans espaces entre les mots (chinois, japonais) sont mal découpées.
