#!/usr/bin/env python3
"""
Veille quotidienne des offres de data engineer, à partir des sources
définies dans companies.json (à côté de ce script) et lues par sources.py :
job boards de sociétés, job boards de télétravail, agrégateurs.

- Garde les intitulés d'ingénierie de la donnée (hors stages, alternances,
  direction, analyse, data science…).
- Garde les postes situés dans la métropole lilloise, ou en télétravail
  complet ouvert depuis la France ("lille_only" : métropole seulement).
- Dédoublonne une même offre remontée par plusieurs sources.
- Maintient jobs_feed.json : la liste de toutes les offres jamais vues,
  chacune avec un statut :
    - "new"     : détectée, pas encore triée
    - "saved"   : marquée comme intéressante depuis l'app mobile
    - "applied" : candidature envoyée (app mobile)
    - "deleted" : écartée depuis l'app mobile
    - "expired" : n'apparaît plus sur le site, jamais triée entre-temps
  Seules les offres "new" et "expired" sont modifiées automatiquement
  ("new" -> "expired" quand l'offre disparaît, "expired" -> "new" quand elle
  revient), et jamais pour une société dont la récupération a échoué.
- Envoie une notification push via ntfy.sh pour toute offre nouvellement
  détectée (statut "new").

jobs_feed.json est aussi le fichier lu par l'app mobile (web app) pour
afficher les offres à trier.

Usage :
    python job_watch.py               met à jour le feed et notifie
    python job_watch.py --no-notify   met à jour le feed, écrit new_entries.json
    python job_watch.py --notify-only notifie les offres de new_entries.json

GitHub Actions (voir .github/workflows/daily.yml) utilise les deux dernières
formes : la notification n'est envoyée qu'une fois le feed poussé.
"""

import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

import requests

from sources import SEARCH_TYPES, fetch_source

HERE = Path(__file__).parent
COMPANIES_FILE = HERE / "companies.json"
FEED_FILE = HERE / "jobs_feed.json"
# Offres détectées au dernier run, pour notifier après l'enregistrement du feed.
NEW_ENTRIES_FILE = HERE / "new_entries.json"

KEYWORDS = ["data", "données"]

# Intitulé "data" : mot qui commence par data (data, dataops, database…) ou
# "données", mais pas les postes de datacenter / datacentre.
DATA_PATTERN = re.compile(r"\bdata(?!\s*-?\s*cent(er|re))|données", re.IGNORECASE)

# Métier visé : ingénierie de la donnée. Un intitulé data doit aussi contenir
# un de ces mots…
ENGINEERING_ROLE = re.compile(
    r"engineer|ing[ée]nieur|engineering|architect|d[ée]velopp|developer|\bdev\b|dataops|devops"
    r"|platform|plateforme|pipeline|\betl\b|big data|consultant|expert",
    re.IGNORECASE,
)
# … et aucun de ceux-ci (direction, commerce, autres métiers de la donnée).
OTHER_ROLE = re.compile(
    r"\b(director|directeur|directrice|vp|vice president|head of|chief|account executive|sales"
    r"|commercial|recruiter|scientist|analyst|analyste|product owner|product manager"
    r"|project manager|chef de projet|gouvernance|governance|steward|qa|marketing|manager|junior)\b",
    re.IGNORECASE,
)

# Contrats étudiants : exclus même si l'intitulé contient un mot-clé data.
# Mots entiers uniquement, pour ne pas écarter "International" ou "Internal".
EXCLUDED_PATTERN = re.compile(
    r"\b(intern|internship|stage|stagiaire|apprenti|apprentie|apprentissage"
    r"|apprentice|apprenticeship|alternance|alternant|alternante)\b",
    re.IGNORECASE,
)

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")

def matches_keywords(title: str, all_data_roles: bool = False) -> bool:
    """Intitulé d'un poste d'ingénierie de la donnée, hors contrats étudiants.

    all_data_roles : tout intitulé qui parle de data (analyste compris), hors contrats étudiants.
    """
    if EXCLUDED_PATTERN.search(title):
        return False
    if all_data_roles:
        return bool(DATA_PATTERN.search(title))
    if OTHER_ROLE.search(title):
        return False
    return bool(DATA_PATTERN.search(title) and ENGINEERING_ROLE.search(title))


# Communes de la métropole lilloise.
LILLE_AREA = [
    "lille", "villeneuve-d'ascq", "villeneuve d'ascq", "lesquin", "hem", "marcq", "croix",
    "roubaix", "tourcoing", "lezennes", "ronchin", "wasquehal", "lambersart", "seclin",
]

# Télétravail complet, quand la plateforme ne le dit pas dans un champ dédié.
FULL_REMOTE_TEXT = re.compile(
    r"full[ -]?remote|fully remote|100 ?% ?(remote|t[ée]l[ée]travail)|remote[ -]first"
    r"|t[ée]l[ée]travail (complet|total|int[ée]gral)|\bremote\b",
    re.IGNORECASE,
)
HYBRID_TEXT = re.compile(r"hybrid|hybride", re.IGNORECASE)
# Télétravail réservé à des régions hors Europe : fuseaux horaires incompatibles.
NON_EUROPE = re.compile(
    r"\b(us|usa|u\.s\.|united states|canada|north america|americas?|latam|latin america"
    r"|apac|asia|india|australia|new zealand|brazil|mexico|philippines)\b",
    re.IGNORECASE,
)
# Zone d'un télétravail ouvert depuis la France. Un autre pays seul ("Germany",
# "UK") signifie en général "résider dans ce pays" : il n'est pas retenu.
# La Belgique, voisine, est acceptée.
EUROPE_OK = re.compile(
    r"france|europe|\beu\b|emea|\bcet\b|worldwide|anywhere|global|international"
    r"|belgi|brussels|bruxelles|paris|lille|lyon|bordeaux|nantes|toulouse|marseille|montpellier|rennes",
    re.IGNORECASE,
)
FRANCE = re.compile(r"france|paris|lille|lyon|bordeaux|nantes|toulouse|marseille|montpellier|rennes", re.IGNORECASE)


def in_lille_area(text: str) -> bool:
    words = " ".join(re.findall(r"[\w'-]+", text.lower()))
    return any(re.search(rf"\b{re.escape(place)}\b", words) for place in LILLE_AREA)


def is_full_remote_from_france(job: dict) -> bool:
    """Télétravail complet, ouvert depuis la France ou l'Europe."""
    location = job.get("location", "") or ""
    if job.get("remote") is False:
        return False
    if job.get("remote") is None:
        text = f"{job['title']} {location} {job.get('snippet', '')}"
        if not FULL_REMOTE_TEXT.search(text) or HYBRID_TEXT.search(text):
            return False
    # La zone ouverte doit être explicitement compatible (France, Europe, monde…) ;
    # "Remote (Atlanta)" ou "USA Only" sont écartés.
    zone = f"{location} {job['title']}"
    return bool(EUROPE_OK.search(zone)) and not (NON_EUROPE.search(zone) and not EUROPE_OK.search(location))


def is_relevant(job: dict, source: dict) -> bool:
    """Intitulé data, et poste dans la métropole lilloise ou en télétravail complet.

    Dans companies.json : "lille_only": true garde seulement la métropole lilloise
    (ESN, dont le drapeau "remote" est peu fiable) ; "location": "any" désactive
    le filtre de lieu ; "roles": "all_data" garde tous les intitulés data, pas seulement
    l'ingénierie.
    """
    if not matches_keywords(job["title"], all_data_roles=source.get("roles") == "all_data"):
        return False
    if source.get("location") == "any":
        return True
    # Certains job boards mettent le lieu dans l'intitulé ("Lead Data Engineer Lille").
    in_lille = in_lille_area(f"{job.get('location', '')} {job['title']}")
    if source.get("lille_only"):
        return in_lille
    return in_lille or is_full_remote_from_france(job)


# Mots qui ne distinguent pas une société d'une autre ("Groupe SII", "Scalian SAS").
COMPANY_NOISE = {"groupe", "group", "sas", "sa", "sarl", "the", "le", "la", "les"}
# Marqueurs de genre en fin d'intitulé : (H/F), F/H/N, (x/f/m)…
GENDER_MARK = re.compile(r"\(?\b[hfmwxnd](\s*/\s*[hfmwxnd]){1,2}\b\)?")


def normalize(text: str) -> list:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", GENDER_MARK.sub(" ", text))


def dedup_key(company: str, title: str) -> str:
    """Clé d'une offre vue par plusieurs sources : nom principal de la société + intitulé.

    Seul le premier mot distinctif de la société est gardé, car les agrégateurs
    l'écrivent souvent autrement ("Scalian SAS", "Decathlon Digital FR").
    """
    company_words = [w for w in normalize(company) if w not in COMPANY_NOISE]
    return " ".join(company_words[:1] + normalize(title))


# ---------------------------------------------------------------------------
# FEED / NOTIFICATION
# ---------------------------------------------------------------------------

def load_feed():
    if FEED_FILE.exists():
        return json.loads(FEED_FILE.read_text(encoding="utf-8"))
    return []


def save_feed(feed):
    FEED_FILE.write_text(json.dumps(feed, indent=2, ensure_ascii=False), encoding="utf-8")


def send_ntfy(new_entries):
    total = len(new_entries)
    lines = [f"{e['company']} : {e['title']}\n  {e['url']}" for e in new_entries]
    body = "\n".join(lines)

    if not NTFY_TOPIC:
        print("[INFO] NTFY_TOPIC non défini, affichage console uniquement :")
        print(body)
        return

    try:
        requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=body.encode("utf-8"),
            headers={
                "Title": f"{total} nouvelle(s) offre(s) data".encode("utf-8"),
                "Priority": "default",
                "Tags": "briefcase",
            },
            timeout=20,
        )
        print("[INFO] Notification ntfy envoyée.")
    except Exception as e:
        print(f"[WARN] Échec envoi ntfy: {e}", file=sys.stderr)
        print(body)


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def fetch_jobs(source: dict):
    return fetch_source(source, KEYWORDS)


def update_feed(feed, sources, fetch=fetch_jobs, today=None):
    """Met à jour le feed à partir des offres en ligne.

    Renvoie (feed mis à jour, offres nouvellement détectées).
    """
    feed_by_id = {entry["id"]: entry for entry in feed}
    known_keys = {dedup_key(e["company"], e["title"]) for e in feed}
    today = today or date.today().isoformat()
    new_entries = []

    for source in sources:
        name = source["name"]
        jobs = fetch(source)
        if jobs is None:
            # Récupération en échec ou clé absente : on ne sait pas ce qui est
            # en ligne, donc on n'ajoute ni n'expire rien pour cette source.
            continue
        matching = [j for j in jobs if is_relevant(j, source)]
        current_ids = {j.get("id", j["url"]) for j in matching}
        # Une offre publiée une fois par pays (Jobgether…) : la version France
        # passe en premier, c'est elle que le dédoublonnage gardera.
        matching.sort(key=lambda j: 0 if FRANCE.search(j.get("location", "") or "") else 1)

        # Ajoute les offres jamais vues ; remet à trier une offre expirée qui
        # est de nouveau en ligne (sans renotifier : elle l'a déjà été).
        for j in matching:
            job_id = j.get("id", j["url"])
            company = j.get("company") or name
            existing = feed_by_id.get(job_id)
            if existing:
                if existing["status"] == "expired":
                    existing["status"] = "new"
                continue
            key = dedup_key(company, j["title"])
            if key in known_keys:
                continue  # même offre déjà remontée par une autre source
            entry = {
                "id": job_id,
                "company": company,
                "title": j["title"],
                "url": j["url"],
                "first_seen": today,
                "status": "new",
            }
            if company != name:
                entry["source"] = name  # agrégateur ou job board multi-sociétés
            if j.get("snippet"):
                entry["snippet"] = j["snippet"]
            feed_by_id[job_id] = entry
            known_keys.add(key)
            new_entries.append(entry)

        # Marque comme "expired" les offres "new" qui ne sont plus en ligne.
        # Pas pour les agrégateurs : leurs résultats varient d'un jour à l'autre.
        if source["type"] in SEARCH_TYPES:
            continue
        for entry in feed_by_id.values():
            from_source = entry.get("source", entry["company"]) == name
            if from_source and entry["status"] == "new" and entry["id"] not in current_ids:
                entry["status"] = "expired"

    return list(feed_by_id.values()), new_entries


def main():
    parser = argparse.ArgumentParser(description="Veille quotidienne des offres data.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--no-notify",
        action="store_true",
        help="met à jour le feed sans notifier (les nouvelles offres sont écrites dans new_entries.json)",
    )
    group.add_argument(
        "--notify-only",
        action="store_true",
        help="notifie les offres de new_entries.json sans interroger les sociétés",
    )
    args = parser.parse_args()

    if args.notify_only:
        new_entries = json.loads(NEW_ENTRIES_FILE.read_text(encoding="utf-8"))
    else:
        companies = json.loads(COMPANIES_FILE.read_text(encoding="utf-8"))
        feed, new_entries = update_feed(load_feed(), companies)
        save_feed(feed)
        NEW_ENTRIES_FILE.write_text(json.dumps(new_entries, indent=2, ensure_ascii=False), encoding="utf-8")
        if args.no_notify:
            print(f"[INFO] {len(new_entries)} nouvelle(s) offre(s), notification différée.")
            return

    if new_entries:
        send_ntfy(new_entries)
    else:
        print("[INFO] Aucune nouvelle offre aujourd'hui.")


if __name__ == "__main__":
    main()
