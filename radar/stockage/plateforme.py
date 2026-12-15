"""Écrit chaque collecte dans HDFS, PostgreSQL et MongoDB, en plus de DuckDB.

DuckDB est conservé tant que app.py et rapport.py le lisent directement : rien n'est cassé.
Une panne d'une des trois bases est signalée dans les logs sans arrêter la collecte.
"""
from __future__ import annotations

import logging
import os
import uuid
from urllib.parse import quote

from radar.stockage.database import BaseDeDonnees
from radar.stockage.qualite import analyser

log = logging.getLogger(__name__)


def encoder_url(url: str) -> str:
    """Encode l'identifiant et le mot de passe (@ : / # % ...) d'une adresse de connexion.
    docker-compose les insère tels quels, ce qui rend l'adresse illisible."""
    schema, _, reste = url.partition("://")
    identifiants, arobase, serveur = reste.rpartition("@")
    if not arobase:
        return url
    nom, _, mot_de_passe = identifiants.partition(":")
    return f"{schema}://{quote(nom, safe='')}:{quote(mot_de_passe, safe='')}@{serveur}"


def _connecter_postgres():
    from radar.stockage.postgres import StockagePostgres
    return StockagePostgres(encoder_url(os.environ["PG_DSN"]))


def _connecter_mongo():
    from radar.stockage.mongo import StockageMongo
    return StockageMongo(encoder_url(os.environ["MONGO_URI"]), os.getenv("MONGO_DB", "sentinelle_radar"))


def _connecter_hdfs():
    from radar.stockage.hdfs import StockageHDFS
    return StockageHDFS(os.environ["HDFS_URL"], os.getenv("HDFS_USER", "root"),
                        os.getenv("HDFS_RACINE", "/sentinelle-radar/raw"))


class BasePlateforme(BaseDeDonnees):
    def __init__(self, chemin: str = "data/scraping.duckdb"):
        super().__init__(chemin)
        self.pg = self._ouvrir("PostgreSQL", "PG_DSN", _connecter_postgres)
        self.mongo = self._ouvrir("MongoDB", "MONGO_URI", _connecter_mongo)
        self.hdfs = self._ouvrir("HDFS", "HDFS_URL", _connecter_hdfs)
        self.uid = None
        self.schema = None
        self.lignes = []
        self.erreurs = []

    @staticmethod
    def _ouvrir(nom, variable, connecter):
        if not os.getenv(variable):
            log.warning("%s non configuré (%s absente) : ignoré", nom, variable)
            return None
        try:
            return connecter()
        except Exception as exc:
            log.error("%s indisponible : %s", nom, exc)
            return None

    def _tenter(self, nom, action):
        try:
            action()
        except Exception as exc:
            self.erreurs.append(nom)
            log.error("Écriture %s impossible : %s", nom, exc)

    def creer_session(self, objectif, mots_cles, urls, sujet=""):
        session_id = super().creer_session(objectif, mots_cles, urls, sujet=sujet)
        # identifiant unique : les numéros DuckDB repartent à 1 si le fichier est supprimé
        self.uid, self.schema, self.lignes, self.erreurs = uuid.uuid4().hex, None, [], []
        if self.pg:
            self._tenter("PostgreSQL", lambda: self.pg.creer_session(self.uid, sujet, objectif, mots_cles, urls))
        log.info("Identifiant de session sur la plateforme : %s", self.uid)
        return session_id

    def enregistrer_schema(self, session_id, schema, fournisseur):
        super().enregistrer_schema(session_id, schema, fournisseur)
        self.schema = schema
        if self.pg:
            self._tenter("PostgreSQL", lambda: self.pg.fournisseur(self.uid, fournisseur))
        if self.mongo:
            self._tenter("MongoDB", lambda: self.mongo.enregistrer_schema(self.uid, schema, fournisseur))

    def inserer_pages(self, session_id, pages):
        nb = super().inserer_pages(session_id, pages)   # attribue page.id
        if self.pg:
            self._tenter("PostgreSQL", lambda: self.pg.inserer_pages(self.uid, pages))
        if self.hdfs:
            for p in pages:
                self._tenter("HDFS", lambda: self.hdfs.ecrire_page(self.uid, p))
        return nb

    def inserer_lignes(self, session_id, page, lignes):
        nb = super().inserer_lignes(session_id, page, lignes)
        self.lignes += [(page.url_source, l) for l in lignes]
        if self.mongo:
            self._tenter("MongoDB", lambda: self.mongo.inserer_lignes(self.uid, page, lignes))
        if self.hdfs:
            self._tenter("HDFS", lambda: self.hdfs.ecrire_lignes(self.uid, page, lignes))
        return nb

    def cloturer_session(self, session_id, nb_pages, statut="terminé"):
        super().cloturer_session(session_id, nb_pages, statut)
        rapport = analyser(self.lignes, self.schema)
        log.info("Qualité des données : %s", rapport)
        if self.mongo:
            self._tenter("MongoDB", lambda: self.mongo.rapport_qualite(self.uid, rapport))
        if self.pg:
            self._tenter("PostgreSQL", lambda: self.pg.cloturer(self.uid, nb_pages, statut, rapport))
        if self.erreurs:
            log.error("Stockage incomplet, échecs : %s", sorted(set(self.erreurs)))

    def fermer(self):
        for stockage in (self.pg, self.mongo):
            if stockage:
                stockage.fermer()
        super().fermer()
