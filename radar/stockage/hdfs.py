"""HDFS via l'API WebHDFS : pages brutes et résultats de l'IA, rangés par session puis par site."""
from __future__ import annotations

import json
import re

import requests


class StockageHDFS:
    def __init__(self, url: str, utilisateur: str, racine: str, session=None):
        self.url, self.utilisateur, self.racine = url.rstrip("/"), utilisateur, racine.rstrip("/")
        self.http = session or requests.Session()

    def chemin(self, uid: str, domaine: str, nom: str) -> str:
        site = re.sub(r"[^A-Za-z0-9.-]", "_", domaine or "inconnu")
        return f"{self.racine}/{uid}/{site}/{nom}"

    def ecrire(self, chemin: str, contenu: str):
        # WebHDFS : le namenode indique d'abord le datanode, puis on lui envoie le contenu
        r = self.http.put(f"{self.url}/webhdfs/v1{chemin}", allow_redirects=False, timeout=15,
                          params={"op": "CREATE", "overwrite": "true", "user.name": self.utilisateur})
        if r.status_code != 307:
            raise RuntimeError(f"HDFS : réponse {r.status_code} du namenode pour {chemin}")
        r2 = self.http.put(r.headers["Location"], data=contenu.encode("utf-8"), timeout=60)
        if r2.status_code != 201:
            raise RuntimeError(f"HDFS : réponse {r2.status_code} du datanode pour {chemin}")

    def lire(self, chemin: str) -> str:
        r = self.http.get(f"{self.url}/webhdfs/v1{chemin}", timeout=30,
                          params={"op": "OPEN", "user.name": self.utilisateur})
        r.raise_for_status()
        return r.content.decode("utf-8")

    def ecrire_page(self, uid, page):
        if page.contenu_markdown:
            self.ecrire(self.chemin(uid, page.domaine, f"page_{page.id}.md"), page.contenu_markdown)

    def ecrire_lignes(self, uid, page, lignes):
        if lignes:
            self.ecrire(self.chemin(uid, page.domaine, f"page_{page.id}_lignes.json"),
                        json.dumps({"url_source": page.url_source, "lignes": lignes}, ensure_ascii=False))
