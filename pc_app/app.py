"""Job Watch sur PC : tri des offres et suivi des candidatures.

Lancer : lancer_job_watch.bat (ou .venv\\Scripts\\streamlit run pc_app/app.py).
Les données sont celles de l'appli Android, lues et écrites sur GitHub (voir store.py).
"""

import sys
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

import model  # noqa: E402
from store import Conflict, open_stores  # noqa: E402

st.set_page_config(page_title="Job Watch", page_icon="💼", layout="wide")


@st.cache_resource
def stores():
    return open_stores()


@st.cache_data(ttl=120, show_spinner="Lecture des offres sur GitHub…")
def load_data():
    feed, _ = stores()["feed"].load(default=[])
    matches, _ = stores()["matches"].load(default={"matches": {}})
    suivi, _ = stores()["suivi"].load(default={})
    return feed, matches, suivi


def write(store_name: str, change, message: str, default=None) -> bool:
    """Écrit sur GitHub puis recharge ; affiche l'erreur au lieu de planter."""
    try:
        stores()[store_name].update(change, message, default=default)
    except Conflict as exc:
        st.error(f"Écriture refusée, le fichier change trop vite : {exc}")
        return False
    except Exception as exc:  # réseau, droits du token…
        st.error(f"Échec de l'écriture sur GitHub : {exc}")
        return False
    load_data.clear()
    return True


# --- Données --------------------------------------------------------------------

today = date.today()
try:
    feed, matches, suivi = load_data()
except Exception as exc:
    st.error(f"Impossible de lire les offres sur GitHub : {exc}")
    st.stop()
rows = model.build_offers(feed, matches, suivi)
counts = model.counters(rows, today)

# --- Barre latérale : vues et filtres ----------------------------------------------

with st.sidebar:
    st.title("💼 Job Watch")
    st.caption(f"Verdicts du {matches.get('updated', '?')} · {len(rows)} offres suivies")
    view = st.radio(
        "Vue",
        model.VIEWS,
        format_func=lambda v: f"{v} ({sum(model.in_view(r, v) for r in rows)})" if v != "Toutes" else v,
    )
    st.divider()
    modes = st.multiselect("Mode de travail", ["remote", "hybrid", "onsite"],
                           format_func=lambda m: model.WORK_MODE_LABELS[m])
    esn = st.radio("ESN", ["Toutes", "Hors ESN", "ESN seulement"], horizontal=True)
    english = st.radio("Langue", ["Toutes", "Sans anglais"], horizontal=True)
    cities = st.multiselect("Ville", sorted({r["city"] for r in rows if r["city"]}))
    text = st.text_input("Recherche", placeholder="société, techno, note…")
    st.divider()
    st.markdown("**Rémunération**")
    pay_filter = st.toggle("Appliquer les minimums", value=True)
    min_salary_k = st.number_input("CDI : brut annuel minimum (k€)", min_value=0, max_value=200,
                                   value=model.MIN_SALARY_K, step=1, disabled=not pay_filter)
    min_tjm = st.number_input("Freelance / portage : TJM minimum (€)", min_value=0, max_value=2000,
                              value=model.MIN_TJM, step=10, disabled=not pay_filter)
    pay_known_only = st.checkbox("Seulement les offres avec rémunération indiquée")
    st.caption("Une offre sans rémunération indiquée reste affichée, sauf avec la case ci-dessus.")
    st.divider()
    if st.button("🔄 Rafraîchir depuis GitHub", width="stretch"):
        load_data.clear()
        st.rerun()

# --- Compteurs ---------------------------------------------------------------------

metric_cols = st.columns(4)
for col, (label, value) in zip(metric_cols, counts.items()):
    col.metric(label, value)

shown = model.apply_filters(
    rows, view=view, modes=modes, esn=esn, english=english, cities=cities, text=text,
    pay_minimums=(min_salary_k, min_tjm) if pay_filter else None, pay_known_only=pay_known_only,
)

# --- Tableau et détail ---------------------------------------------------------------

left, right = st.columns([3, 2], gap="large")

with left:
    st.subheader(f"{view} · {len(shown)} offre(s)")
    if not shown:
        st.info("Aucune offre pour ces filtres.")
        selected = None
    else:
        table = pd.DataFrame([{
            "⏰": "⏰" if model.needs_follow_up(r, today) else "",
            "Niveau": model.level_label(r),
            "Société": r["company"],
            "Poste": r["title"],
            "Ville": r["city"] or "",
            "Mode": model.WORK_MODE_LABELS.get(r["work_mode"], ""),
            "ESN": "ESN" if r["esn"] else "",
            "Anglais": "EN" if r["english"] else "",
            "Contrat": ", ".join(model.CONTRACT_LABELS.get(c, c) for c in r["contracts"]),
            "Rémunération": model.pay_label(r),
            "Étape": r["stage"],
            "Vue le": r["first_seen"],
            "Lien": r["url"],
        } for r in shown])
        event = st.dataframe(
            table,
            hide_index=True,
            width="stretch",
            height=min(42 + 35 * len(table), 640),
            on_select="rerun",
            selection_mode="single-row",
            key=f"table-{view}",
            column_config={
                "⏰": st.column_config.TextColumn(width="small", help="Candidature à relancer"),
                "Poste": st.column_config.TextColumn(width="large"),
                "Lien": st.column_config.LinkColumn(display_text="Ouvrir"),
            },
        )
        picked = event.selection.rows
        selected = shown[picked[0]] if picked else None
    st.download_button(
        "⬇️ Exporter cette vue (CSV)",
        pd.DataFrame(model.to_csv_rows(shown)).to_csv(index=False, sep=";").encode("utf-8-sig"),
        file_name=f"job_watch_{today.isoformat()}.csv",
        mime="text/csv",
        disabled=not shown,
    )

with right:
    if selected is None:
        st.info("Sélectionne une offre dans le tableau pour voir son analyse et suivre ta candidature.")
    else:
        offer = selected
        st.subheader(offer["title"])
        st.markdown(f"**{offer['company']}** · vue le {offer['first_seen']} · source : {offer['source']}")
        tags = ["⭐ Prioritaire" if offer["priority"] else "", model.LEVEL_LABELS.get(offer["level"], ""), offer["city"] or "",
                model.WORK_MODE_LABELS.get(offer["work_mode"], ""), "ESN" if offer["esn"] else "",
                "Anglais" if offer["english"] else "",
                ", ".join(model.CONTRACT_LABELS.get(c, c) for c in offer["contracts"]), model.pay_label(offer)]
        st.markdown(" · ".join(f"`{t}`" for t in tags if t))
        st.link_button("Ouvrir l'offre", offer["url"], width="stretch")

        if offer["analysis"]:
            st.markdown("**Analyse**")
            st.markdown("\n".join(f"- {line}" for line in offer["analysis"].split("\n") if line.strip()))
        else:
            st.caption("Pas encore analysée par le batch quotidien.")

        st.markdown("**Tri** (partagé avec l'appli Android)")
        b1, b2, b3 = st.columns(3)
        actions = [(b1, "✓ Sauvegarder", "saved"), (b2, "✕ Supprimer", "deleted"), (b3, "↺ À trier", "new")]
        for col, label, status in actions:
            if col.button(label, width="stretch", disabled=offer["status"] == status, key=f"{status}-{offer['id']}"):
                if write("feed", model.set_status(offer["id"], status), f"Update {offer['title']} -> {status}", default=[]):
                    st.toast(f"{label} : enregistré")
                    st.rerun()

        st.markdown("**Suivi de candidature** (privé)")
        with st.form(f"suivi-{offer['id']}"):
            stage = st.selectbox("Étape", model.STAGES, index=model.STAGES.index(offer["stage"]),
                                 format_func=lambda s: s.capitalize() or "—")
            c1, c2 = st.columns(2)
            applied_on = c1.date_input("Candidature envoyée le", value=date.fromisoformat(offer["applied_on"])
                                       if offer["applied_on"] else None, format="DD/MM/YYYY")
            due = model.follow_up_date(offer)
            follow_up_on = c2.date_input("Relancer le", value=date.fromisoformat(due) if due else None,
                                         format="DD/MM/YYYY")
            contact = st.text_input("Contact", value=offer["contact"], placeholder="recruteur, lien LinkedIn…")
            notes = st.text_area("Notes", value=offer["notes"], height=120)
            if st.form_submit_button("Enregistrer le suivi", width="stretch"):
                fields = {
                    "stage": stage,
                    "applied_on": applied_on.isoformat() if applied_on else "",
                    "follow_up_on": follow_up_on.isoformat() if follow_up_on else "",
                    "contact": contact.strip(),
                    "notes": notes.strip(),
                }
                ok = write("suivi", model.set_follow_up(offer["id"], fields, today),
                           f"Suivi : {offer['company']} - {offer['title']}", default={})
                new_status = model.status_for_stage(stage, offer["status"])
                if ok and new_status != offer["status"]:
                    ok = write("feed", model.set_status(offer["id"], new_status),
                               f"Update {offer['title']} -> {new_status}", default=[])
                if ok:
                    st.toast("Suivi enregistré")
                    st.rerun()
