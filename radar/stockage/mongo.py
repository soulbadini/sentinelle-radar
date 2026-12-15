"""MongoDB : schémas choisis par l'IA, lignes extraites (colonnes variables), rapports qualité."""
from __future__ import annotations

from datetime import datetime

from pymongo import MongoClient


class StockageMongo:
    def __init__(self, uri: str, base: str, client=None):
        self.client = client or MongoClient(uri, serverSelectionTimeoutMS=5000)
        self.client.admin.command("ping")
        self.db = self.client[base]
        self.db.lignes.create_index([("uid", 1), ("page_id", 1)])
        self.db.schemas.create_index("uid", unique=True)

    def enregistrer_schema(self, uid, schema, fournisseur):
        self.db.schemas.replace_one(
            {"uid": uid}, {"uid": uid, "schema": schema, "fournisseur": fournisseur}, upsert=True)

    def inserer_lignes(self, uid, page, lignes):
        if lignes:
            maintenant = datetime.now()
            self.db.lignes.insert_many([
                {"uid": uid, "page_id": page.id, "url_source": page.url_source,
                 "domaine": page.domaine, "date_extraction": maintenant, "donnees": dict(l)}
                for l in lignes])

    def rapport_qualite(self, uid, rapport):
        self.db.rapports_qualite.replace_one({"uid": uid}, {"uid": uid, **rapport}, upsert=True)

    def fermer(self):
        self.client.close()
