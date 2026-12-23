# Fiche : IA et analyses (responsable : Abdellah)

## radar/ia/llm.py

L'IA (Gemini ou Ollama) choisit les colonnes du tableau puis le remplit.

### Validations des réponses de l'IA

- Aucune colonne de donnée personnelle (téléphone, e-mail, adresse, CIN, IBAN...) : elle est écartée.
- Nombres : `185 000 DH` devient `185000` ; un prix négatif devient vide.
- Devises : une seule écriture (`DH` devient `MAD`, `€` devient `EUR`).
- Chaque ligne reçoit `concurrent`, le site d'où elle vient ; l'URL est enregistrée avec la ligne.

## radar/ia/tableaux.py

Appels à Gemini pour les demandes en langage naturel. Consignes et contrôles : `tableaux/` (Souleymane).

- `classer_demande` : tableau, question, synthèse ou étude ; repli par mots-clés si l'IA échoue.
- `planifier_tableau` : plan de graphiques, 2e essai avec la liste des erreurs si le plan est incorrect.
- `repondre_question` : petit plan calculé, puis réponse à partir des résultats et des passages (RAG).
- `rediger_synthese` : texte Markdown à partir du dossier de faits ; chiffres absents du dossier signalés.

Au plus 2 appels à l'IA par demande (quota gratuit de Gemini).

## Tests

- `python -m pytest tests/test_ia.py` : validation des réponses, IA simulée.
- `python -m pytest tests/test_ia_tableaux.py` : fonctions de `radar/ia/tableaux.py`, IA simulée.

Aucun test n'appelle Gemini.

## Cache et plafond d'appels (radar/ia/cache.py)

- Cache : une consigne déjà envoyée n'est pas renvoyée à l'IA ; la réponse est relue dans `data/ia/cache/`.
- Plafond : `IA_MAX_APPELS` (défaut 100) appels réels par exécution ; au-delà, une erreur claire est levée.
- Réglages : `IA_CACHE=0` désactive le cache. Pour le vider : supprimer le dossier `data/ia/cache`.
- Un échec de l'IA n'est jamais mémorisé.