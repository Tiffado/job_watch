"""Lecture des offres d'emploi, une fonction par plateforme.

Chaque fonction renvoie une liste d'offres : des dictionnaires avec
    title     intitulé du poste
    url       lien vers l'offre (sert aussi d'identifiant, sauf "id" fourni)
    location  lieu tel que publié ("" si inconnu)
    remote    True si le poste est en télétravail complet, False s'il ne l'est
              pas, None si la plateforme ne le dit pas
et, quand la plateforme les fournit :
    id        identifiant stable, si l'URL contient des paramètres variables
    company   employeur (agrégateurs et job boards multi-sociétés)
    snippet   court extrait de la description

fetch_source() renvoie None quand la source n'a pas pu être lue (erreur réseau,
clé API absente) : job_watch ne touche alors à aucune offre de cette source.
"""

import html
import os
import re
import sys
from xml.etree import ElementTree

import requests

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}
API_HEADERS = {"User-Agent": "job-watch (veille personnelle d'offres d'emploi)"}

# Agrégateurs interrogés par mots-clés : leurs résultats varient d'un jour à
# l'autre, donc une offre absente d'un passage n'est pas forcément expirée.
SEARCH_TYPES = {"adzuna", "jooble", "careerjet"}


class MissingKey(Exception):
    """Clé API absente : la source est ignorée sans faire échouer le passage."""


def env_key(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise MissingKey(name)
    return value


def plain_text(raw: str, limit: int = 400) -> str:
    """Texte brut d'un fragment HTML, tronqué."""
    text = re.sub(r"<[^>]+>", " ", html.unescape(raw or ""))
    return " ".join(text.split())[:limit]


def get_json(url: str, **kwargs):
    resp = requests.get(url, timeout=kwargs.pop("timeout", 30), headers=kwargs.pop("headers", API_HEADERS), **kwargs)
    resp.raise_for_status()
    return resp.json()


def get_xml(url: str):
    resp = requests.get(url, timeout=30, headers=BROWSER_HEADERS)
    resp.raise_for_status()
    return ElementTree.fromstring(resp.content)


# ---------------------------------------------------------------------------
# JOB BOARDS DE SOCIÉTÉS
# ---------------------------------------------------------------------------

def fetch_greenhouse(token: str):
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs")
    jobs = []
    for j in data.get("jobs", []):
        location = j.get("location", {}).get("name", "")
        # Greenhouse n'a pas de champ dédié : le télétravail figure dans le lieu.
        remote = bool(re.search(r"\bremote\b", location, re.I)) and not re.search(r"hybrid", location, re.I)
        jobs.append({"title": j["title"], "url": j["absolute_url"], "location": location, "remote": remote or None})
    return jobs


def fetch_lever(token: str):
    data = get_json(f"https://api.lever.co/v0/postings/{token}?mode=json", timeout=90)  # gros boards (Jobgether)
    return [
        {
            "title": j["text"],
            "url": j["hostedUrl"],
            "location": " ; ".join(j.get("categories", {}).get("allLocations") or [j.get("categories", {}).get("location") or ""]),
            "remote": j.get("workplaceType") == "remote",
        }
        for j in data
    ]


def fetch_ashby(token: str):
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}")
    return [
        {
            "title": j["title"],
            "url": j.get("jobUrl", j.get("applyUrl", "")),
            "location": j.get("location", ""),
            # isRemote vaut aussi True pour l'hybride : seul workplaceType est fiable.
            "remote": j.get("workplaceType") == "Remote" if j.get("workplaceType") else None,
        }
        for j in data.get("jobs", [])
    ]


def fetch_smartrecruiters(token: str):
    """API publique SmartRecruiters, paginée par 100 offres."""
    jobs = []
    offset = 0
    while True:
        data = get_json(f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100&offset={offset}")
        for p in data.get("content", []):
            loc = p.get("location", {})
            jobs.append({
                "title": p["name"],
                "url": f"https://jobs.smartrecruiters.com/{token}/{p['id']}",
                "location": loc.get("fullLocation", ""),
                "remote": bool(loc.get("remote")) and not loc.get("hybrid"),
            })
        offset += 100
        if offset >= data.get("totalFound", 0):
            return jobs


def fetch_workable(token: str):
    data = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{token}")
    return [
        {
            "title": j["title"],
            "url": j["url"],
            "location": f"{j.get('city', '')}, {j.get('country', '')}",
            "remote": bool(j.get("telecommuting")),
        }
        for j in data.get("jobs", [])
    ]


def fetch_recruitee(token: str):
    data = get_json(f"https://{token}.recruitee.com/api/offers/")
    return [
        {
            "title": o["title"],
            "url": o["careers_url"],
            "location": o.get("location", ""),
            "remote": bool(o.get("remote")) and not o.get("hybrid"),
        }
        for o in data.get("offers", [])
    ]


def fetch_teamtailor(base_url: str):
    """Sites carrières Teamtailor : flux RSS public (statut de télétravail inclus)."""
    jobs = []
    for item in get_xml(f"{base_url}/jobs.rss").iter("item"):
        places = []
        for loc in item.iter():
            if loc.tag.endswith("}location"):
                city = next((c.text for c in loc if c.tag.endswith("}city")), "") or ""
                country = next((c.text for c in loc if c.tag.endswith("}country")), "") or ""
                places.append(", ".join(p for p in (city, country) if p))
        jobs.append({
            "title": item.findtext("title", ""),
            "url": item.findtext("link", ""),
            "location": " ; ".join(places),
            "remote": item.findtext("remoteStatus") == "fully",
        })
    return jobs


def fetch_successfactors_rss(base_url: str, cities: list):
    """Sites carrières SAP SuccessFactors : flux RSS de recherche, une requête par ville.

    Le flux renvoie au plus 20 offres par requête (les plus récentes) ; filtrer sur
    "data" et sur une ville garde chaque requête sous cette limite. L'intitulé
    du flux contient le lieu entre parenthèses : "Data Engineer (ROUBAIX, FR, 59100)".
    """
    jobs = {}
    for city in cities:
        root = get_xml(f"{base_url}/services/rss/job/?locale=fr_FR&keywords=(data) AND ({city})")
        for item in root.iter("item"):
            raw_title = item.findtext("title", "")
            title, _, location = raw_title.rpartition(" (")
            link = item.findtext("link", "").split("?")[0]  # sans les paramètres de suivi
            jobs[link] = {"title": title or raw_title, "url": link, "location": location.rstrip(")"), "remote": None}
    return list(jobs.values())


def fetch_generic(url: str, keywords: list):
    """Repli générique : signale juste la présence du mot-clé sur la page."""
    resp = requests.get(url, timeout=20, headers=BROWSER_HEADERS)
    resp.raise_for_status()
    if any(k in resp.text.lower() for k in keywords):
        return [{"title": "mot-clé data détecté sur la page (à vérifier manuellement)", "url": url,
                 "location": "", "remote": None}]
    return []


# ---------------------------------------------------------------------------
# JOB BOARDS DE TÉLÉTRAVAIL (multi-sociétés, sans clé)
# ---------------------------------------------------------------------------

def fetch_arbeitnow(pages: int = 5):
    """Arbeitnow : offres européennes (surtout Allemagne), 100 par page."""
    jobs = []
    for page in range(1, pages + 1):
        data = get_json("https://www.arbeitnow.com/api/job-board-api", params={"page": page})
        for j in data.get("data", []):
            jobs.append({
                "title": j["title"], "url": j["url"], "company": j.get("company_name", ""),
                "location": j.get("location", ""), "remote": bool(j.get("remote")),
                "snippet": plain_text(j.get("description", "")),
            })
        if not data.get("links", {}).get("next"):
            break
    return jobs


def fetch_weworkremotely(categories: list):
    """We Work Remotely : flux RSS par catégorie (lien de retour vers WWR demandé)."""
    jobs = []
    for category in categories:
        for item in get_xml(f"https://weworkremotely.com/categories/{category}.rss").iter("item"):
            company, _, title = item.findtext("title", "").partition(": ")
            jobs.append({
                "title": title or company, "url": item.findtext("link", ""), "company": company if title else "",
                "location": item.findtext("region", "") or "", "remote": True,
                "snippet": plain_text(item.findtext("description", "")),
            })
    return jobs


def fetch_remotive(categories: list):
    jobs = []
    for category in categories:
        data = get_json("https://remotive.com/api/remote-jobs", params={"category": category})
        for j in data.get("jobs", []):
            jobs.append({
                "title": j["title"], "url": j["url"], "company": j.get("company_name", ""),
                "location": j.get("candidate_required_location", ""), "remote": True,
                "snippet": plain_text(j.get("description", "")),
            })
    return jobs


def fetch_jobicy(geos: list):
    jobs = {}
    for geo in geos:
        data = get_json("https://jobicy.com/api/v2/remote-jobs", params={"count": 100, "geo": geo})
        for j in data.get("jobs", []):
            jobs[j["url"]] = {
                "title": j["jobTitle"], "url": j["url"], "company": j.get("companyName", ""),
                "location": j.get("jobGeo", ""), "remote": True,
                "snippet": plain_text(j.get("jobExcerpt", "")),
            }
    return list(jobs.values())


# ---------------------------------------------------------------------------
# AGRÉGATEURS (recherche par mots-clés, clé API requise)
# ---------------------------------------------------------------------------

def fetch_adzuna(country: str, queries: list, pages: int = 2):
    """Adzuna : clés ADZUNA_APP_ID et ADZUNA_APP_KEY (secrets GitHub)."""
    app_id, app_key = env_key("ADZUNA_APP_ID"), env_key("ADZUNA_APP_KEY")
    jobs = {}
    for query in queries:
        for page in range(1, pages + 1):
            params = {"app_id": app_id, "app_key": app_key, "results_per_page": 50, "max_days_old": 14,
                      "content-type": "application/json", **query}
            data = get_json(f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}", params=params)
            results = data.get("results", [])
            for j in results:
                job_id = f"https://www.adzuna.{'fr' if country == 'fr' else country}/details/{j['id']}"
                jobs[job_id] = {
                    "id": job_id, "url": j.get("redirect_url", job_id),
                    "title": plain_text(j.get("title", ""), 200),
                    "company": j.get("company", {}).get("display_name", ""),
                    "location": j.get("location", {}).get("display_name", ""),
                    "remote": None, "snippet": plain_text(j.get("description", "")),
                }
            if len(results) < 50:
                break
    return list(jobs.values())


def fetch_jooble(country: str, queries: list):
    """Jooble : une clé par pays, secret JOOBLE_KEY_FR, JOOBLE_KEY_BE…

    Offre gratuite : 100 requêtes par jour et par clé, d'où une seule page par recherche.
    """
    key = env_key(f"JOOBLE_KEY_{country.upper()}")
    host = f"{country}.jooble.org"
    jobs = {}
    for query in queries:
        resp = requests.post(f"https://{host}/api/{key}", json={**query, "page": 1, "ResultOnPage": 50},
                             headers=API_HEADERS, timeout=30)
        resp.raise_for_status()
        for j in resp.json().get("jobs", []):
            job_id = f"jooble-{country}-{j['id']}"
            jobs[job_id] = {
                "id": job_id, "url": j.get("link", ""), "title": plain_text(j.get("title", ""), 200),
                "company": j.get("company", ""), "location": j.get("location", ""),
                "remote": None, "snippet": plain_text(j.get("snippet", "")),
            }
    return list(jobs.values())


def fetch_careerjet(locale: str, queries: list):
    """Careerjet (API éditeur v4) : secret CAREERJET_KEY.

    L'API exige l'adresse IP et le navigateur de l'utilisateur à l'origine de la
    recherche : ici, la machine qui exécute job_watch.
    """
    key = env_key("CAREERJET_KEY")
    user_ip = requests.get("https://api.ipify.org", timeout=15).text.strip()
    jobs = {}
    for query in queries:
        params = {**query, "locale_code": locale, "page_size": 50, "sort": "date",
                  "user_ip": user_ip, "user_agent": BROWSER_HEADERS["User-Agent"]}
        resp = requests.get("https://search.api.careerjet.net/v4/query", params=params,
                            auth=(key, ""), headers=API_HEADERS, timeout=30)
        resp.raise_for_status()
        for j in resp.json().get("jobs", []):
            url = j.get("url", "").split("?")[0]
            jobs[url] = {
                "url": url, "title": plain_text(j.get("title", ""), 200), "company": j.get("company", ""),
                "location": j.get("locations", ""), "remote": None, "snippet": plain_text(j.get("description", "")),
            }
    return list(jobs.values())


# ---------------------------------------------------------------------------
# AIGUILLAGE
# ---------------------------------------------------------------------------

def fetch_source(source: dict, keywords: list):
    """Lit une source décrite dans companies.json ; None si elle n'a pas pu être lue."""
    kind = source["type"]
    try:
        if kind == "greenhouse":
            return fetch_greenhouse(source["token"])
        if kind == "lever":
            return fetch_lever(source["token"])
        if kind == "ashby":
            return fetch_ashby(source["token"])
        if kind == "smartrecruiters":
            return fetch_smartrecruiters(source["token"])
        if kind == "workable":
            return fetch_workable(source["token"])
        if kind == "recruitee":
            return fetch_recruitee(source["token"])
        if kind == "teamtailor":
            return fetch_teamtailor(source["url"])
        if kind == "successfactors_rss":
            return fetch_successfactors_rss(source["url"], source["cities"])
        if kind == "arbeitnow":
            return fetch_arbeitnow()
        if kind == "weworkremotely":
            return fetch_weworkremotely(source["categories"])
        if kind == "remotive":
            return fetch_remotive(source["categories"])
        if kind == "jobicy":
            return fetch_jobicy(source["geos"])
        if kind == "adzuna":
            return fetch_adzuna(source["country"], source["queries"])
        if kind == "jooble":
            return fetch_jooble(source["country"], source["queries"])
        if kind == "careerjet":
            return fetch_careerjet(source["locale"], source["queries"])
        return fetch_generic(source["url"], keywords)
    except MissingKey as missing:
        print(f"[INFO] {source['name']} ignorée : secret {missing} non défini.")
        return None
    except Exception as e:
        print(f"[WARN] Échec récupération pour {source['name']}: {e}", file=sys.stderr)
        return None
