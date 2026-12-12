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
