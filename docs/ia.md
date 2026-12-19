\# Fiche : IA et analyses (responsable : Abdellah)



\## radar/ia/tableaux.py

Appels à Gemini pour les demandes en langage naturel. Consignes et contrôles : `tableaux/` (Souleymane).

\- `classer\_demande` : tableau, question, synthèse ou étude ; repli par mots-clés si l'IA échoue.

\- `planifier\_tableau` : plan de graphiques, 2e essai avec la liste des erreurs si le plan est incorrect.

\- `repondre\_question` : petit plan calculé, puis réponse à partir des résultats et des passages (RAG).

\- `rediger\_synthese` : texte Markdown à partir du dossier de faits ; chiffres absents du dossier signalés.

Au plus 2 appels à l'IA par demande (quota gratuit de Gemini).



\## Tests

`python -m pytest tests/test\_ia\_tableaux.py` : IA simulée, aucun appel à Gemini.

