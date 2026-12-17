"""Supprime les données de test (domaine « site.ma ») écrites par erreur dans les vraies bases.

Par défaut : affiche seulement ce qui serait supprimé.   Ajouter --supprimer pour supprimer.
    python -m radar.stockage.nettoyer [--domaine site.ma] [--supprimer]
"""
import argparse

from radar.stockage.plateforme import _connecter_hdfs, _connecter_mongo, _connecter_postgres


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domaine", default="site.ma")
    ap.add_argument("--supprimer", action="store_true")
    args = ap.parse_args()
    pg, mongo, hdfs = _connecter_postgres(), _connecter_mongo(), _connecter_hdfs()
    # une collecte est « de test » si toutes ses pages sont du domaine indiqué
    uids = [r[0] for r in pg.con.execute(
        "SELECT uid FROM crawl_pages GROUP BY uid HAVING bool_and(domaine = %s)", [args.domaine]).fetchall()]
    uids += [u for u in mongo.db.lignes.distinct("uid", {"domaine": args.domaine}) if u not in uids]
    print(f"{len(uids)} collecte(s) de test (domaine {args.domaine}) :", *uids, sep="\n  ")
    if not args.supprimer:
        print("Rien n'est supprimé. Relancer avec --supprimer pour nettoyer.")
        return 0
    for uid in uids:
        pg.con.execute("DELETE FROM sessions WHERE uid = %s", [uid])
        for collection in ("lignes", "schemas", "rapports_qualite"):
            mongo.db[collection].delete_many({"uid": uid})
        hdfs.http.delete(f"{hdfs.url}/webhdfs/v1{hdfs.racine}/{uid}", timeout=30,
                         params={"op": "DELETE", "recursive": "true", "user.name": hdfs.utilisateur})
    print("Supprimé.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
