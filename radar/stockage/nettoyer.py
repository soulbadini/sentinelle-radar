"""Supprime les données de test (domaine « site.ma ») écrites par erreur dans les vraies bases.

Règle unique pour PostgreSQL et MongoDB : une collecte n'est « de test » que si TOUTES ses pages
et TOUTES ses lignes, dans les deux bases, sont du domaine indiqué. Une collecte qui contient
ne serait-ce qu'un autre domaine n'est jamais supprimée.

Par défaut : affiche seulement ce qui serait supprimé.   Ajouter --supprimer pour supprimer.
    python -m radar.stockage.nettoyer [--domaine site.ma] [--supprimer]
"""
import argparse
from collections import defaultdict
from typing import Dict, List, Set

from radar.stockage.plateforme import _connecter_hdfs, _connecter_mongo, _connecter_postgres


def choisir_collectes_de_test(domaines_par_uid: Dict[str, Set], domaine: str) -> List[str]:
    """Les collectes dont l'ensemble des domaines est exactement {domaine}."""
    return sorted(uid for uid, domaines in domaines_par_uid.items() if domaines == {domaine})


def supprimer_hdfs(hdfs, uid: str) -> str:
    """Supprime le dossier de la collecte dans HDFS et retourne ce que HDFS a répondu."""
    try:
        r = hdfs.http.delete(f"{hdfs.url}/webhdfs/v1{hdfs.racine}/{uid}", timeout=30,
                             params={"op": "DELETE", "recursive": "true", "user.name": hdfs.utilisateur})
    except Exception as exc:
        return f"ECHEC ({exc})"
    if r.status_code != 200:
        return f"ECHEC (HTTP {r.status_code})"
    try:
        reponse = r.json().get("boolean")
    except ValueError:
        return "réponse illisible : à vérifier"
    return "supprimé" if reponse else "rien supprimé (dossier absent)"


def lire_domaines(pg, mongo) -> Dict[str, Set]:
    """Domaines de chaque collecte, vus par PostgreSQL ET par MongoDB (même règle des deux côtés)."""
    par_uid: Dict[str, Set] = defaultdict(set)
    for uid, domaine in pg.con.execute("SELECT DISTINCT uid, domaine FROM crawl_pages").fetchall():
        par_uid[uid].add(domaine)
    for ligne in mongo.db.lignes.aggregate([{"$group": {"_id": "$uid", "domaines": {"$addToSet": "$domaine"}}}]):
        par_uid[ligne["_id"]].update(ligne["domaines"])
    return par_uid


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domaine", default="site.ma")
    ap.add_argument("--supprimer", action="store_true")
    args = ap.parse_args()
    pg, mongo, hdfs = _connecter_postgres(), _connecter_mongo(), _connecter_hdfs()
    domaines = lire_domaines(pg, mongo)
    uids = choisir_collectes_de_test(domaines, args.domaine)
    autres = len(domaines) - len(uids)
    print(f"{len(uids)} collecte(s) de test (uniquement le domaine {args.domaine}) :", *uids, sep="\n  ")
    print(f"{autres} autre(s) collecte(s) conservée(s).")
    if not args.supprimer:
        print("Rien n'est supprimé. Relancer avec --supprimer pour nettoyer.")
        return 0
    echecs = 0
    for uid in uids:
        nb_pg = pg.con.execute("DELETE FROM sessions WHERE uid = %s", [uid]).rowcount
        nb_mongo = sum(mongo.db[c].delete_many({"uid": uid}).deleted_count
                       for c in ("lignes", "schemas", "rapports_qualite"))
        etat_hdfs = supprimer_hdfs(hdfs, uid)
        echecs += etat_hdfs.startswith(("ECHEC", "réponse illisible"))
        print(f"  {uid} : PostgreSQL {nb_pg} session(s), MongoDB {nb_mongo} document(s), HDFS {etat_hdfs}")
    print("Terminé." if not echecs else f"Terminé avec {echecs} échec(s) HDFS : à vérifier.")
    return 1 if echecs else 0


if __name__ == "__main__":
    raise SystemExit(main())
