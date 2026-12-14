"""Vérifie que la dernière collecte est bien dans les trois bases.  python -m radar.stockage.verifier"""
import os
import sys

from radar.stockage.plateforme import _connecter_hdfs, _connecter_mongo, _connecter_postgres


def main() -> int:
    pg, mongo, hdfs = _connecter_postgres(), _connecter_mongo(), _connecter_hdfs()
    ligne = pg.con.execute("SELECT uid, sujet, nb_pages, statut, qualite FROM sessions "
                           "ORDER BY date_debut DESC LIMIT 1").fetchone()
    if not ligne:
        print("ECHEC : aucune session dans PostgreSQL. Lance d'abord une collecte.")
        return 1
    uid, sujet, nb, statut, qualite = ligne
    pages = pg.con.execute("SELECT COUNT(*) FROM crawl_pages WHERE uid = %s", [uid]).fetchone()[0]
    lignes = mongo.db.lignes.count_documents({"uid": uid})
    r = hdfs.http.get(f"{hdfs.url}/webhdfs/v1{hdfs.racine}/{uid}", timeout=15,
                      params={"op": "GETCONTENTSUMMARY", "user.name": hdfs.utilisateur})
    fichiers = r.json()["ContentSummary"]["fileCount"] if r.ok else 0
    print(f"Session : {uid} | {sujet} | {statut}")
    for nom, n in (("PostgreSQL (pages)", pages), ("MongoDB (lignes)", lignes), ("HDFS (fichiers)", fichiers)):
        print(f"{'OK   ' if n else 'VIDE '} {nom} : {n}")
    print("Qualité :", qualite)
    return 0 if pages and lignes and fichiers else 1


if __name__ == "__main__":
    sys.exit(main())
