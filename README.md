# Job Watch — veille d'offres + appli mobile, 100 % gratuit

> **Projet personnel**, public uniquement pour héberger sa web app avec GitHub Pages
> ([tiffado.github.io/job_watch](https://tiffado.github.io/job_watch/)). C'est un outil de veille
> pour mon propre usage, pas un projet vitrine.
>
> Mon projet vitrine en data engineering : **[vlille-data-pipeline](https://github.com/Tiffado/vlille-data-pipeline)**
> (GCS, BigQuery, dbt, Airflow, Kafka).

## Vue d'ensemble

- **GitHub Actions** exécute `job_watch.py` tous les jours (~8 h, heure de Paris).
- Le script lit les sources de `companies.json` (job boards de sociétés, job boards de
  télétravail, agrégateurs Adzuna / Jooble / Careerjet) via `sources.py`, puis garde :
  - les intitulés d'**ingénierie de la donnée** (data engineer, ingénieur data, data platform,
    architecte data…), hors stages, alternances, direction, analyse et data science ;
  - les postes dans la **métropole lilloise**, ou en **télétravail complet ouvert depuis la
    France** (France, Europe, EMEA, monde, Belgique) ;
  - une seule fois une offre remontée par plusieurs sources.
- Il met à jour **`jobs_feed.json`** : toutes les offres jamais vues, chacune avec un statut.
- Une **notification push (ntfy.sh)** est envoyée pour chaque offre nouvellement détectée.
- Une **web app** (dossier `docs/`), hébergée par **GitHub Pages**, affiche les offres à trier.
  Elle s'installe sur l'écran d'accueil d'un téléphone Android comme une appli.

### Statuts d'une offre

| Statut | Signification | Qui le pose |
|---|---|---|
| `new` | détectée, pas encore triée | le script |
| `expired` | n'est plus en ligne alors qu'elle n'était pas triée (redevient `new` si elle revient) | le script |
| `saved` | intéressante | l'appli |
| `applied` | candidature envoyée | l'appli |
| `deleted` | écartée | l'appli |

Le script ne touche jamais aux offres `saved`, `applied` ou `deleted`.

### Verdict offre / profil

Chaque jour, après le passage du script, un traitement local (hors de ce dépôt) compare les
nouvelles offres à mon profil et écrit son verdict dans `matches.json`, dans un **dépôt privé**.
L'appli lit ce fichier avec le même token et affiche le niveau de match sur chaque carte (bordure
gauche et pastille), avec l'analyse sous « Voir l'analyse » :

| Pastille | Signification |
|---|---|
| vert `●●● Match fort` | profil très proche |
| orange `●●○ Match moyen` | proche, avec des écarts |
| rouge `●○○ Match faible` | écarts importants |
| gris `✕ Hors cible` | stage, alternance, junior ou autre métier |
| `? À vérifier` | pas une vraie offre, ou fiche introuvable |
| `… Verdict au prochain passage` | offre pas encore analysée |
| `🔒 Verdicts inaccessibles` | le token n'a pas accès au dépôt privé |

Dans « À trier », seules les offres **fort**, **moyen** ou pas encore analysées sont affichées, les
meilleures en premier. Les offres jugées faibles, hors cible ou sans vraie offre sont masquées ; un
lien en bas de liste permet de les afficher.

Les verdicts ne sont jamais écrits dans `jobs_feed.json`, ce dépôt étant public.

Le bouton « Analyser avec Claude » reste disponible pour une analyse ponctuelle : il demande une
clé API Anthropic (facturée à l'usage) et un profil dans les réglages, et garde le résultat sur le
téléphone.

## Appli PC

Une appli locale (dossier `pc_app/`, en Streamlit) pour trier les offres et suivre les candidatures
sur grand écran. Elle travaille sur **les mêmes données que l'appli Android**, lues et écrites sur
GitHub : ce qui est trié sur l'une apparaît sur l'autre.

- **Lancer** : double-cliquer sur `lancer_job_watch.bat`. Le premier lancement installe un
  environnement Python dédié (`.venv`, ignoré par Git) ; l'appli s'ouvre ensuite dans le navigateur.
- **Accès GitHub** : le token de la CLI `gh` (`gh auth login`), ou la variable `GITHUB_TOKEN`.
- **Vues** : À trier, Sauvegardées, Candidatures, Écartées par le verdict, Supprimées, Toutes ;
  filtres par mode de travail, ESN, langue, ville et recherche texte ; export CSV.
- **Tri** : Sauvegarder, Supprimer, Remettre à trier, écrits dans `jobs_feed.json` comme depuis le
  téléphone.
- **Suivi de candidature** : étape (postulé, entretien, offre, refus), date d'envoi, date de relance
  (10 jours après l'envoi par défaut, signalée par ⏰), contact et notes. Ces informations sont
  personnelles : elles vont dans `suivi.json`, dans le **dépôt privé**, jamais dans ce dépôt public.
  Une candidature passe aussi l'offre en « Postulé » dans l'appli Android.
- **Synchronisation** : comme l'appli Android, chaque écriture part de la version lue ; si le fichier
  a changé entre-temps (script quotidien, téléphone), l'appli relit, réapplique le changement et
  réessaie.

## Installation

### 1. Activer GitHub Pages

Settings → Pages → Source « Deploy from a branch », branche `main`, dossier **`/docs`**.
L'appli est ensuite servie sur `https://<pseudo>.github.io/job_watch/`.

### 2. Créer un Personal Access Token

Il permet à l'appli de lire et d'écrire `jobs_feed.json`, et de lire les verdicts du dépôt privé.

1. https://github.com/settings/personal-access-tokens/new
2. **Repository access** : « Only select repositories » → `job_watch` et le dépôt privé des
   verdicts.
3. **Repository permissions** → **Contents** : « Read and write ».
4. Copier le token tout de suite (il ne sera plus affiché).

Le token reste dans le navigateur du téléphone (`localStorage`) et n'est envoyé qu'à GitHub.

### 3. Configurer l'appli

Ouvrir l'URL GitHub Pages sur le téléphone, renseigner le pseudo, le dépôt (`job_watch`), la branche
(`main`) et le token. Pour l'analyse, ajouter une clé API Anthropic et son profil en texte.

### 4. Installer l'appli (Android)

Dans Chrome : menu ⋮ → « Ajouter à l'écran d'accueil ».

### 5. Notifications (ntfy.sh)

1. Installer l'appli **ntfy** (Android) et s'abonner à un topic difficile à deviner.
2. Settings → Secrets and variables → Actions → secret `NTFY_TOPIC` = ce topic.

### 6. Premier run

Onglet **Actions** → workflow « Job Watch » → **Run workflow**.

## Ajouter une source

Dans `companies.json`, ajouter une entrée avec un `name`, un `type` et ses paramètres :

| `type` | Paramètres | Source |
|---|---|---|
| `greenhouse`, `lever`, `ashby`, `smartrecruiters`, `workable`, `recruitee` | `token` | job board d'une société (ex. `jobs.lever.co/<token>`) |
| `teamtailor` | `url` | site carrières Teamtailor (flux `<url>/jobs.rss`) |
| `successfactors_rss` | `url` + `cities` | site carrières SAP SuccessFactors : flux RSS « data » par ville, 20 offres max par ville |
| `arbeitnow`, `weworkremotely`, `remotive`, `jobicy` | `categories` ou `geos` selon le site | job boards de télétravail multi-sociétés |
| `adzuna` | `country` + `queries` | agrégateur ; secrets `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` |
| `jooble` | `country` + `queries` | agrégateur ; secret `JOOBLE_KEY_FR`, `JOOBLE_KEY_BE`… (une clé par pays) |
| `careerjet` | `locale` + `queries` | agrégateur ; secret `CAREERJET_KEY` |
| `generic` | `url` | n'importe quelle page carrières (détection du mot « data ») |

Options :
- `"lille_only": true` : métropole lilloise uniquement, sans le télétravail (utilisé pour les ESN,
  dont l'indication de télétravail est peu fiable) ;
- `"location": "any"` : aucun filtre de lieu ;
- `"roles": "all_data"` : tous les intitulés qui parlent de data (analyste, produit…), pas
  seulement l'ingénierie ; les stages et alternances restent exclus.

Une offre dont le verdict porte l'étiquette `priority` (employeur prioritaire) est toujours
affichée et passe en tête de liste, dans l'appli Android comme sur PC, quel que soit son niveau.

Une source dont la clé est absente, ou qui ne répond pas, est ignorée pour ce passage : ses offres
déjà connues ne sont ni ajoutées ni expirées. Les offres des agrégateurs n'expirent jamais
automatiquement, leurs résultats variant d'un jour à l'autre.

## Lancer en local

```bash
pip install requests beautifulsoup4
python job_watch.py            # met à jour jobs_feed.json, notifie si NTFY_TOPIC est défini
python -m unittest discover -s tests   # tests des filtres, sans réseau
python job_watch_list.py       # affiche seulement les offres ouvertes, sans rien écrire
```

## Synchronisation entre le script et l'appli

Les deux écrivent `jobs_feed.json` :

- **Le script** ne fait expirer aucune offre d'une société dont la récupération a échoué (API
  indisponible, délai dépassé) : une panne passagère ne vide plus la liste à trier.
- **Le workflow** relance la mise à jour à partir de la dernière version du dépôt si son push est
  refusé parce que l'appli a écrit entre-temps (3 essais). La notification ntfy n'est envoyée
  qu'une fois le feed poussé, pour ne pas annoncer deux fois les mêmes offres.
- **L'appli** envoie ses écritures une par une. Si GitHub refuse une écriture parce que le fichier
  a changé (passage du script, autre appareil), elle relit le fichier, réapplique le changement et
  réessaie une fois.

## Limites connues

- Le mode `generic` ne détecte que la présence d'un mot-clé sur la page, sans lien vers une offre.
- Le filtre porte sur l'intitulé seulement : il ne voit ni le lieu, ni le type de contrat, ni la
  description.
- Le token GitHub donne un accès en écriture à ce dépôt : il doit rester privé.
