"""Graphiques d'un tableau de bord : Altair (déjà utilisé par l'application), page HTML et affichage Streamlit."""
from __future__ import annotations

import datetime as dt
import html
import json

import pandas as pd

POLICE = "Tahoma, Verdana, sans-serif"


def _champ(nom: str) -> str:
    """Nom de colonne pour Vega-Lite : le point et les crochets désignent sinon un champ imbriqué."""
    return str(nom).replace("\\", "\\\\").replace(".", "\\.").replace("[", "\\[").replace("]", "\\]")


def _dates(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in df.columns:
        serie = df[col].dropna()
        if df[col].dtype == object and len(serie) and isinstance(serie.iloc[0], (dt.date, dt.datetime)):
            df[col] = pd.to_datetime(df[col])
    return df


def _type_vega(df: pd.DataFrame, col: str) -> str:
    if pd.api.types.is_datetime64_any_dtype(df[col]):
        return "temporal"
    if pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_bool_dtype(df[col]):
        return "quantitative"
    return "nominal"


def figure(res):
    """Graphique Altair d'un résultat, ou None pour un tableau, un chiffre ou un résultat vide."""
    import altair as alt

    g, df = res.graphique, res.donnees
    if res.message or df is None or df.empty or g["type"] in ("tableau", "chiffre"):
        return None
    df = _dates(df)
    cols = list(df.columns)
    info = [alt.Tooltip(field=_champ(c), type=_type_vega(df, c)) for c in cols]

    if g["type"] == "nuage":
        x, y = cols[0], cols[1]
        enc = dict(x=alt.X(field=_champ(x), type=_type_vega(df, x), title=x),
                   y=alt.Y(field=_champ(y), type="quantitative", title=y), tooltip=info)
        if len(cols) > 2:
            enc["color"] = alt.Color(field=_champ(cols[2]), type="nominal", title=cols[2])
        chart = alt.Chart(df).mark_circle(size=70, opacity=0.75).encode(**enc)
    else:
        x, valeur = cols[0], cols[-1]
        serie = cols[1] if len(cols) == 3 else None
        tri = None
        if g["tri"] == "decroissant":
            tri = "-y" if g["type"] != "barres_horizontales" else "-x"
        elif g["tri"] == "croissant":
            tri = "y" if g["type"] != "barres_horizontales" else "x"
        couleur = alt.Color(field=_champ(serie), type="nominal", title=serie) if serie else alt.Undefined

        if g["type"] == "camembert":
            chart = alt.Chart(df).mark_arc(innerRadius=55).encode(
                theta=alt.Theta(field=_champ(valeur), type="quantitative"),
                color=alt.Color(field=_champ(x), type="nominal", title=x, sort=alt.EncodingSortField(
                    field=_champ(valeur), order="descending")),
                tooltip=info)
        elif g["type"] == "courbe":
            chart = alt.Chart(df).mark_line(point=True).encode(
                x=alt.X(field=_champ(x), type=_type_vega(df, x), title=x),
                y=alt.Y(field=_champ(valeur), type="quantitative", title=valeur),
                color=couleur, tooltip=info)
        elif g["type"] == "barres_horizontales":
            enc = dict(y=alt.Y(field=_champ(x), type="nominal", title=x, sort=tri),
                       x=alt.X(field=_champ(valeur), type="quantitative", title=valeur),
                       color=couleur, tooltip=info)
            if serie:
                enc["yOffset"] = alt.YOffset(field=_champ(serie), type="nominal")
            chart = alt.Chart(df).mark_bar().encode(**enc).properties(height=min(28 * df[x].nunique() + 40, 520))
        else:                                                           # barres
            enc = dict(x=alt.X(field=_champ(x), type=_type_vega(df, x) if g.get("periode") else "nominal",
                               title=x, sort=tri, axis=alt.Axis(labelLimit=160)),
                       y=alt.Y(field=_champ(valeur), type="quantitative", title=valeur),
                       color=couleur, tooltip=info)
            if serie:
                enc["xOffset"] = alt.XOffset(field=_champ(serie), type="nominal")
            chart = alt.Chart(df).mark_bar().encode(**enc)
    return chart.properties(title=g["titre"])


def _valeur_chiffre(res) -> str:
    v = res.donnees.iloc[0, 0]
    if isinstance(v, float):
        return f"{v:,.2f}".replace(",", " ").replace(".00", "")
    return f"{v:,}".replace(",", " ")


# --------------------------------------------------------------------------- Streamlit (application de Nada)
def afficher(tdb, st, par_ligne: int = 2) -> None:
    """Affiche un tableau de bord dans Streamlit : à appeler depuis app/app.py avec le module streamlit."""
    st.subheader(tdb.titre)
    if tdb.remarque:
        st.info(tdb.remarque)
    for e in tdb.erreurs:
        st.warning(e)
    zones = []
    for i, res in enumerate(tdb.resultats):
        if i % par_ligne == 0:
            zones = st.columns(par_ligne)
        zone = zones[i % par_ligne]
        if res.message:
            zone.markdown(f"**{res.titre}**")
            zone.info(res.message)
        elif res.graphique["type"] == "chiffre":
            zone.metric(res.titre, _valeur_chiffre(res))
        elif res.graphique["type"] == "tableau":
            zone.markdown(f"**{res.titre}**")
            zone.dataframe(res.donnees, use_container_width=True, hide_index=True)
        else:
            zone.altair_chart(figure(res), use_container_width=True)


# --------------------------------------------------------------------------- page HTML autonome
def en_html(tdb) -> str:
    """Page HTML autonome (graphiques Vega-Lite chargés depuis cdn.jsdelivr.net)."""
    import altair as alt

    vega = getattr(alt, "VEGA_VERSION", "5").split(".")[0]
    vl = getattr(alt, "VEGALITE_VERSION", "5").split(".")[0]
    embed = getattr(alt, "VEGAEMBED_VERSION", "6").split(".")[0]
    blocs, scripts = [], []
    for i, res in enumerate(tdb.resultats):
        titre = html.escape(res.titre)
        if res.message:
            blocs.append(f'<section><h2>{titre}</h2><p class="note">{html.escape(res.message)}</p></section>')
        elif res.graphique["type"] == "chiffre":
            blocs.append(f'<section class="chiffre"><h2>{titre}</h2><p class="valeur">'
                         f'{html.escape(_valeur_chiffre(res))}</p></section>')
        elif res.graphique["type"] == "tableau":
            blocs.append(f"<section><h2>{titre}</h2>"
                         f"{res.donnees.to_html(index=False, escape=True, border=0, na_rep='')}</section>")
        else:
            spec = figure(res).properties(width="container").to_dict()
            blocs.append(f'<section><div id="g{i}" class="graphique"></div></section>')
            scripts.append(f'vegaEmbed("#g{i}", {json.dumps(spec, ensure_ascii=False, default=str)}, '
                           '{"actions": {"export": true, "source": false, "compiled": false, "editor": false}});')
    alertes = "".join(f'<p class="alerte">{html.escape(e)}</p>' for e in tdb.erreurs)
    remarque = f'<p class="note">{html.escape(tdb.remarque)}</p>' if tdb.remarque else ""
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(tdb.titre)}</title>
<script src="https://cdn.jsdelivr.net/npm/vega@{vega}"></script>
<script src="https://cdn.jsdelivr.net/npm/vega-lite@{vl}"></script>
<script src="https://cdn.jsdelivr.net/npm/vega-embed@{embed}"></script>
<style>
 body {{ font-family: {POLICE}; margin: 24px; color: #1d2430; background: #f6f7f9; }}
 h1 {{ font-size: 22px; margin: 0 0 4px; }} h2 {{ font-size: 15px; margin: 0 0 10px; }}
 .sous-titre {{ color: #5b6475; margin: 0 0 18px; font-size: 13px; }}
 main {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 16px; }}
 section {{ background: #fff; border: 1px solid #dde1e7; border-radius: 8px; padding: 14px; overflow-x: auto; }}
 .graphique {{ width: 100%; }} .chiffre .valeur {{ font-size: 36px; font-weight: bold; margin: 8px 0; }}
 table {{ border-collapse: collapse; font-size: 13px; width: 100%; }}
 th, td {{ border-bottom: 1px solid #e5e8ec; padding: 4px 8px; text-align: left; }}
 .note {{ color: #5b6475; }} .alerte {{ color: #8a5a00; }}
</style></head>
<body><h1>{html.escape(tdb.titre)}</h1>
<p class="sous-titre">Sentinelle Radar · étude n°{tdb.session_id}</p>{remarque}{alertes}
<main>{''.join(blocs)}</main>
<script>{' '.join(scripts)}</script></body></html>
"""


def afficher_reponse(reponse: dict, st) -> None:
    """Réponse à une question : la phrase, l'alerte sur les chiffres non retrouvés, puis les données utilisées."""
    st.markdown(reponse.get("reponse") or "_Pas de réponse._")
    if reponse.get("a_verifier"):
        st.warning("Chiffres absents des données calculées, à vérifier : " + ", ".join(reponse["a_verifier"]))
    from .rag import regrouper_sources
    sources = [{"numero": i, "titre": p.titre, "url": p.url} for i, p in enumerate(reponse.get("passages") or [], 1)]
    groupes = regrouper_sources(sources, reponse.get("sources"))
    if groupes and reponse.get("sources"):
        st.markdown("**Sources**\n\n" + "\n".join(
            f"- [{', '.join(map(str, n))}] [{titre}]({url})" for n, titre, url in groupes))
    if reponse.get("tableau") is not None:
        with st.expander("Données utilisées pour répondre"):
            afficher(reponse["tableau"], st, par_ligne=1)


def afficher_synthese(synthese: dict, faits, st) -> None:
    """Synthèse rédigée : le texte, l'alerte sur les chiffres, les extraits cités avec leur lien."""
    st.subheader(synthese.get("titre") or "Synthèse")
    st.markdown(synthese.get("texte") or "_Pas de texte._")
    if synthese.get("a_verifier"):
        st.warning("Chiffres absents du dossier de faits, à vérifier : " + ", ".join(synthese["a_verifier"]))
    from .rag import regrouper_sources
    groupes = regrouper_sources(faits.sources, synthese.get("sources"))
    if groupes:
        st.markdown("**Sources**\n\n" + "\n".join(
            f"- [{', '.join(map(str, n))}] [{titre}]({url})" for n, titre, url in groupes))
