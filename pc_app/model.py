"""Offres affichées par l'appli PC : assemblage des trois fichiers, vues, filtres, relances.

Aucun accès réseau ici : tout se teste avec des données en mémoire.
"""

from datetime import date, timedelta

# Statuts de tri, partagés avec l'appli Android (jobs_feed.json).
STATUS_LABELS = {
    "new": "À trier",
    "expired": "Expirée",
    "saved": "Sauvegardée",
    "applied": "Postulé",
    "deleted": "Supprimée",
}

# Étapes de candidature, propres au suivi (suivi.json).
STAGES = ["", "postulé", "entretien", "offre", "refus"]
ACTIVE_STAGES = {"postulé", "entretien"}
FOLLOW_UP_DELAY = timedelta(days=10)

LEVEL_RANK = {"fort": 0, "moyen": 1, None: 2, "faible": 3, "hors cible": 4}
LEVEL_LABELS = {"fort": "●●● Fort", "moyen": "●●○ Moyen", "faible": "●○○ Faible",
                "hors cible": "✕ Hors cible", None: "… À analyser"}
WORK_MODE_LABELS = {"remote": "100 % télétravail", "hybrid": "Hybride", "onsite": "Sur site", None: ""}

VIEWS = ["À trier", "Sauvegardées", "Candidatures", "Écartées par le verdict", "Supprimées", "Toutes"]

# Rémunération minimale visée (réglable dans l'appli).
MIN_SALARY_K = 47   # CDI : brut annuel, en k€
MIN_TJM = 400       # freelance et portage : taux journalier, en €
CONTRACT_LABELS = {"cdi": "CDI", "freelance": "Freelance", "portage": "Portage"}


def build_offers(feed: list, matches: dict, suivi: dict) -> list:
    """Une ligne par offre du feed, enrichie du verdict et du suivi."""
    verdicts = matches.get("matches", {})
    rows = []
    for entry in feed:
        verdict = verdicts.get(entry["id"])
        tags = (verdict or {}).get("tags") or {}
        follow = suivi.get(entry["id"], {})
        rows.append({
            "id": entry["id"],
            "company": entry.get("company", ""),
            "title": entry.get("title", "").strip(),
            "url": entry.get("url", ""),
            "first_seen": entry.get("first_seen", ""),
            "status": entry.get("status", "new"),
            "source": entry.get("source", entry.get("company", "")),
            "analysed": verdict is not None,
            "level": (verdict or {}).get("level"),
            "analysis": (verdict or {}).get("analysis", ""),
            "city": tags.get("city"),
            "work_mode": tags.get("work_mode"),
            "esn": bool(tags.get("esn")),
            "english": bool(tags.get("english")),
            "contracts": tags.get("contracts") or [],
            "salary_k": tags.get("salary_k"),  # [min, max] en k€ brut annuel, bornes éventuellement nulles
            "tjm": tags.get("tjm"),            # [min, max] en € par jour
            "priority": bool(tags.get("priority")),  # employeur prioritaire : toujours affichée, en tête
            "stage": follow.get("stage", ""),
            "applied_on": follow.get("applied_on", ""),
            "follow_up_on": follow.get("follow_up_on", ""),
            "contact": follow.get("contact", ""),
            "notes": follow.get("notes", ""),
        })
    return rows


def is_dismissed(row: dict) -> bool:
    """Analysée et jugée sans intérêt (faible, hors cible, pas une vraie offre), hors employeur prioritaire."""
    return row["analysed"] and not row["priority"] and row["level"] not in ("fort", "moyen")


def follow_up_date(row: dict) -> str:
    """Date de relance : celle saisie, sinon 10 jours après la candidature."""
    if row["follow_up_on"]:
        return row["follow_up_on"]
    if row["applied_on"]:
        return (date.fromisoformat(row["applied_on"]) + FOLLOW_UP_DELAY).isoformat()
    return ""


def needs_follow_up(row: dict, today: date) -> bool:
    due = follow_up_date(row)
    return row["stage"] == "postulé" and bool(due) and date.fromisoformat(due) <= today


def reaches(pay_range, minimum) -> bool:
    """La fourchette peut atteindre le minimum : son plafond (ou, à défaut, son plancher) l'atteint.

    Un plafond absent ("à partir de 44 k€") est ouvert : la fourchette peut monter.
    """
    low, high = pay_range
    if high is None:
        return low is not None  # plafond ouvert : la fourchette peut atteindre le minimum
    return high >= minimum


def has_pay(row: dict) -> bool:
    return bool(row["salary_k"]) or bool(row["tjm"])


def meets_pay(row: dict, min_salary_k: int, min_tjm: int) -> bool:
    """Rémunération connue et suffisante en CDI ou en freelance / portage.

    Une offre sans rémunération indiquée passe (c'est le cas le plus fréquent).
    """
    if not has_pay(row):
        return True
    return (bool(row["salary_k"]) and reaches(row["salary_k"], min_salary_k)) or (
        bool(row["tjm"]) and reaches(row["tjm"], min_tjm))


def level_label(row: dict) -> str:
    label = LEVEL_LABELS.get(row["level"], "")
    return f"⭐ {label}" if row["priority"] else label


def pay_label(row: dict) -> str:
    def fmt(pay_range, unit):
        low, high = pay_range
        if low is not None and high is not None:
            return f"{low} {unit}" if low == high else f"{low}–{high} {unit}"
        return f"dès {low} {unit}" if low is not None else f"jusqu'à {high} {unit}"
    parts = []
    if row["salary_k"]:
        parts.append(fmt(row["salary_k"], "k€"))
    if row["tjm"]:
        parts.append("TJM " + fmt(row["tjm"], "€"))
    return " · ".join(parts)


def in_view(row: dict, view: str) -> bool:
    status = row["status"]
    if view == "À trier":
        return status in ("new", "expired") and not is_dismissed(row)
    if view == "Sauvegardées":
        return status == "saved"
    if view == "Candidatures":
        return status == "applied" or bool(row["stage"])
    if view == "Écartées par le verdict":
        return status in ("new", "expired") and is_dismissed(row)
    if view == "Supprimées":
        return status == "deleted"
    return True


def apply_filters(rows: list, *, view: str, modes=None, esn: str = "Toutes", english: str = "Toutes",
                  cities=None, text: str = "", pay_minimums=None, pay_known_only: bool = False) -> list:
    """Filtres de la barre latérale ; les listes vides ne filtrent pas.

    pay_minimums : (brut annuel minimum en k€, TJM minimum en €), ou None pour ne pas filtrer.
    """
    text = text.strip().lower()
    kept = []
    for row in rows:
        if not in_view(row, view):
            continue
        if pay_minimums and not meets_pay(row, *pay_minimums):
            continue
        if pay_known_only and not has_pay(row):
            continue
        if modes and row["work_mode"] not in modes:
            continue
        if esn == "Hors ESN" and row["esn"] or esn == "ESN seulement" and not row["esn"]:
            continue
        if english == "Sans anglais" and row["english"]:
            continue
        if cities and row["city"] not in cities:
            continue
        if text and text not in f"{row['company']} {row['title']} {row['analysis']} {row['notes']}".lower():
            continue
        kept.append(row)
    # Employeur prioritaire d'abord, puis les meilleurs verdicts, puis les plus récentes.
    kept.sort(key=lambda r: r["first_seen"], reverse=True)
    kept.sort(key=lambda r: (not r["priority"], LEVEL_RANK.get(r["level"], 2)))
    return kept


def counters(rows: list, today: date) -> dict:
    return {
        "À trier": sum(in_view(r, "À trier") for r in rows),
        "Sauvegardées": sum(in_view(r, "Sauvegardées") for r in rows),
        "Candidatures actives": sum(r["stage"] in ACTIVE_STAGES for r in rows),
        "À relancer": sum(needs_follow_up(r, today) for r in rows),
    }


# --- Changements à appliquer aux fichiers (fonctions passées à store.update) ---

def set_status(offer_id: str, status: str):
    def change(feed: list):
        for entry in feed:
            if entry["id"] == offer_id:
                entry["status"] = status
    return change


def set_follow_up(offer_id: str, fields: dict, today: date):
    """Met à jour le suivi d'une offre ; une étape vide et sans notes efface le suivi."""
    def change(suivi: dict):
        record = {**suivi.get(offer_id, {}), **fields}
        if fields.get("stage") == "postulé" and not record.get("applied_on"):
            record["applied_on"] = today.isoformat()
        record["updated"] = today.isoformat()
        if not any(record.get(k) for k in ("stage", "notes", "contact")):
            suivi.pop(offer_id, None)
        else:
            suivi[offer_id] = record
    return change


def status_for_stage(stage: str, current_status: str) -> str:
    """Une candidature apparaît aussi dans l'onglet « Postulé » de l'appli Android."""
    return "applied" if stage in ("postulé", "entretien", "offre", "refus") else current_status


def to_csv_rows(rows: list) -> list:
    return [{
        "Niveau": level_label(r), "Société": r["company"], "Poste": r["title"],
        "Ville": r["city"] or "", "Mode": WORK_MODE_LABELS.get(r["work_mode"], ""), "ESN": "oui" if r["esn"] else "",
        "Anglais": "oui" if r["english"] else "",
        "Contrat": ", ".join(CONTRACT_LABELS.get(c, c) for c in r["contracts"]), "Rémunération": pay_label(r),
        "Statut": STATUS_LABELS.get(r["status"], r["status"]),
        "Étape": r["stage"], "Candidature": r["applied_on"], "Relance": follow_up_date(r),
        "Contact": r["contact"], "Notes": r["notes"], "Vue le": r["first_seen"], "Source": r["source"], "Lien": r["url"],
    } for r in rows]
