\# Fiche : IA et analyses (responsable : Abdellah)



`radar/ia/llm.py` : l'IA (Gemini ou Ollama) choisit les colonnes du tableau puis le remplit.



\## Validations des réponses de l'IA

\- Aucune colonne de donnée personnelle (téléphone, e-mail, adresse, CIN, IBAN...) : elle est écartée.

\- Nombres : `185 000 DH` devient `185000` ; un prix négatif devient vide.

\- Devises : une seule écriture (`DH` devient `MAD`, `€` devient `EUR`).

\- Chaque ligne reçoit `concurrent`, le site d'où elle vient ; l'URL est enregistrée avec la ligne.



\## Tests

`python -m pytest tests/test\_ia.py` : réponses de l'IA simulées, aucun appel à Gemini.

