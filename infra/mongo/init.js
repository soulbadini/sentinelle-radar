// Initialisation MongoDB de Sentinelle Radar (exécutée au premier démarrage uniquement,
// dans la base MONGO_INITDB_DATABASE). Les collections et index définitifs sont livrés
// par Doua dans radar/stockage/. Règle : aucune donnée personnelle n'est stockée.

db.createCollection("controle");
db.controle.insertOne({ version: 0, description: "Initialisation de la plateforme", date: new Date() });
