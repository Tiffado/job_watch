"""Lecture et écriture des fichiers JSON partagés avec l'appli Android.

Les données restent sur GitHub, aux mêmes endroits que pour l'appli mobile :
    jobs_feed.json  dépôt public job_watch        offres et statut de tri
    matches.json    dépôt privé job_watch_data   verdicts et étiquettes
    suivi.json      dépôt privé job_watch_data   suivi des candidatures

Chaque écriture part de la version lue (sha). Si GitHub la refuse parce que le
fichier a changé entre-temps (script quotidien, téléphone), on relit, on
réapplique le changement et on réessaie : rien n'est écrasé.

Pour les tests ou un usage hors ligne, LocalJsonFile lit et écrit des fichiers
locaux avec la même interface.
"""

import base64
import copy
import json
import os
import subprocess
from pathlib import Path

import requests

API = "https://api.github.com"
OWNER = "Tiffado"
PUBLIC_REPO = "job_watch"
PRIVATE_REPO = "job_watch_data"
BRANCH = "main"


class Conflict(Exception):
    """Le fichier a changé sur GitHub depuis sa lecture."""


def github_token() -> str:
    """Token GitHub : variable GITHUB_TOKEN, sinon celui de la CLI gh."""
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        return token
    try:
        result = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(
            "Aucun token GitHub : connecte-toi avec « gh auth login » ou définis GITHUB_TOKEN."
        ) from exc
    return result.stdout.strip()


def to_json(data) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


class GitHubJsonFile:
    """Un fichier JSON d'un dépôt GitHub, lu et écrit par l'API Contents."""

    def __init__(self, repo: str, path: str, token: str, session=None):
        self.url = f"{API}/repos/{OWNER}/{repo}/contents/{path}"
        self.path = path
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})

    def load(self, default=None):
        """Renvoie (données, sha) ; (default, None) si le fichier n'existe pas encore."""
        resp = self.session.get(self.url, params={"ref": BRANCH}, timeout=30)
        if resp.status_code == 404:
            return copy.deepcopy(default), None
        resp.raise_for_status()
        body = resp.json()
        return json.loads(base64.b64decode(body["content"]).decode("utf-8")), body["sha"]

    def save(self, data, sha, message: str) -> str:
        """Écrit les données à partir de la version sha ; renvoie le nouveau sha."""
        payload = {
            "message": message,
            "branch": BRANCH,
            "content": base64.b64encode(to_json(data).encode("utf-8")).decode("ascii"),
        }
        if sha:
            payload["sha"] = sha
        resp = self.session.put(self.url, json=payload, timeout=30)
        if resp.status_code in (409, 422):  # sha périmé, ou fichier créé entre-temps
            raise Conflict(self.path)
        resp.raise_for_status()
        return resp.json()["content"]["sha"]

    def update(self, change, message: str, default=None, attempts: int = 3):
        """Relit le fichier, applique change(données) et l'écrit ; réessaie en cas de conflit."""
        for _ in range(attempts):
            data, sha = self.load(default)
            change(data)
            try:
                self.save(data, sha, message)
                return data
            except Conflict:
                continue
        raise Conflict(f"{self.path} : modifié trop souvent pendant l'écriture, réessaie.")


class LocalJsonFile:
    """Même interface que GitHubJsonFile, sur un fichier local (tests, hors ligne)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self, default=None):
        if not self.path.exists():
            return copy.deepcopy(default), None
        return json.loads(self.path.read_text(encoding="utf-8")), "local"

    def save(self, data, sha, message: str) -> str:
        self.path.write_text(to_json(data), encoding="utf-8")
        return "local"

    def update(self, change, message: str, default=None, attempts: int = 3):
        data, sha = self.load(default)
        change(data)
        self.save(data, sha, message)
        return data


def open_stores():
    """Les trois fichiers partagés : sur GitHub, ou dans JOB_WATCH_LOCAL_DIR si défini."""
    local_dir = os.environ.get("JOB_WATCH_LOCAL_DIR")
    if local_dir:
        base = Path(local_dir)
        return {
            "feed": LocalJsonFile(base / "jobs_feed.json"),
            "matches": LocalJsonFile(base / "matches.json"),
            "suivi": LocalJsonFile(base / "suivi.json"),
        }
    token = github_token()
    return {
        "feed": GitHubJsonFile(PUBLIC_REPO, "jobs_feed.json", token),
        "matches": GitHubJsonFile(PRIVATE_REPO, "matches.json", token),
        "suivi": GitHubJsonFile(PRIVATE_REPO, "suivi.json", token),
    }
