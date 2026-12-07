// Tests de l'appli (docs/index.html) sans navigateur : le script de la page
// tourne avec un faux DOM, un faux localStorage et un faux GitHub.
// Lancer : node tests/test_app.js

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const html = fs.readFileSync(path.join(__dirname, "..", "docs", "index.html"), "utf8");
const code = html.match(/<script>([\s\S]*)<\/script>/)[1];

// --- Faux environnement navigateur -----------------------------------------
const el = () => ({ textContent: "", innerHTML: "", classList: { add() {}, remove() {}, toggle() {} }, querySelectorAll: () => [] });
const els = {};
const store = { jobwatch_config: JSON.stringify({ owner: "o", repo: "r", branch: "main", token: "t" }) };
const realSetTimeout = setTimeout;
const sandbox = {
  document: { getElementById: id => (els[id] ||= el()) },
  localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
  navigator: {},
  setTimeout: () => 0,
  atob: s => Buffer.from(s, "base64").toString("binary"),
  btoa: s => Buffer.from(s, "binary").toString("base64"),
  escape, unescape, encodeURIComponent, decodeURIComponent, console,
};

// --- Faux GitHub : le feed versionné par sha (409 si sha périmé) et matches.json
let remote = { version: 1, feed: [
  { id: "j1", title: "J1", url: "https://x/j1", status: "new", first_seen: "2026-12-01" },
  { id: "j2", title: "J2", url: "https://x/j2", status: "new", first_seen: "2026-12-01" },
  { id: "j3", title: "J3", url: "https://x/j3", status: "new", first_seen: "2026-12-01" },
  { id: "j5", title: "J5", url: "https://x/j5", status: "new", first_seen: "2026-11-01" },
] };
let matchesAvailable = true;
let puts = 0;
const matches = { updated: "2026-12-01", matches: {
  j1: { level: "fort", analysis: "PySpark en production.", tags: { esn: true, work_mode: "remote", city: "Lille", english: true } },
  j2: { level: "moyen", analysis: "Écarts cloud." },
  j3: { level: null, analysis: "À vérifier à la main." },
  j5: { level: "faible", analysis: "Employeur prioritaire.", tags: { priority: true } },
} };
const tick = () => new Promise(r => setImmediate(r));
sandbox.fetch = async (url, opts = {}) => {
  await tick();
  const content = obj => Buffer.from(JSON.stringify(obj)).toString("base64");
  if (url.includes("matches.json")) {
    if (!matchesAvailable) return { ok: false, status: 404, json: async () => ({}) };
    return { ok: true, json: async () => ({ content: content(matches), sha: "m1" }) };
  }
  if (!opts.method) return { ok: true, json: async () => ({ content: content(remote.feed), sha: "v" + remote.version }) };
  const body = JSON.parse(opts.body);
  puts++;
  if (body.sha !== "v" + remote.version) return { ok: false, status: 409, json: async () => ({}) };
  remote = { version: remote.version + 1, feed: JSON.parse(Buffer.from(body.content, "base64").toString()) };
  return { ok: true, json: async () => ({ content: { sha: "v" + remote.version } }) };
};

const ctx = vm.createContext(sandbox);
vm.runInContext(code + `
;globalThis.app = {
  setStatus, loadFeed, getFeed: () => feed,
  resetMatches: () => { batchMatches = {}; for (const k of Object.keys(analysisCache)) delete analysisCache[k]; },
};`, ctx);

// --- Vérifications -----------------------------------------------------------
let failures = 0;
const check = (name, cond) => { console.log((cond ? "OK   " : "FAIL ") + name); if (!cond) failures++; };
const settle = async () => { for (let i = 0; i < 30; i++) await tick(); };
const page = () => sandbox.document.getElementById("main").innerHTML;
const status = () => Object.fromEntries(remote.feed.map(j => [j.id, j.status]));

(async () => {
  await new Promise(r => realSetTimeout(r, 0));
  await settle();  // chargement initial (loadFeed appelé par la page)
  const { app } = ctx;

  check("chargement : aucune écriture GitHub", puts === 0);
  check("verdicts : fort et moyen affichés", page().includes("match-pill match-fort") && page().includes("match-pill match-moyen"));
  check("verdict sans niveau : masqué", !page().includes("<h2>J3</h2>"));
  check("fort avant moyen", page().indexOf("<h2>J1</h2>") < page().indexOf("<h2>J2</h2>"));
  check("en-tête : compteur sans les offres écartées", sandbox.document.getElementById("sub-status").textContent.startsWith("3 à trier"));
  check("étiquettes : ville, mode, ESN, anglais", ["📍 Lille", "100 % télétravail", ">ESN<", ">Anglais<"].every(t => page().includes(t)));
  check("pas d'étiquettes sans verdict étiqueté", (page().match(/class="tags"/g) || []).length === 2);
  check("prioritaire : affichée malgré un verdict faible, en tête, étiquetée",
    page().includes("⭐ Prioritaire") && page().indexOf("<h2>J5</h2>") < page().indexOf("<h2>J1</h2>"));

  matchesAvailable = false;
  app.resetMatches();
  await app.loadFeed();
  check("dépôt privé inaccessible : feed affiché quand même", page().includes("<h2>J1</h2>"));
  check("dépôt privé inaccessible : pastille explicite", page().includes("Verdicts inaccessibles"));
  matchesAvailable = true;
  await app.loadFeed();

  // L'Action écrit pendant que l'appli est ouverte : sha périmé, conflit rattrapé.
  remote = { version: remote.version + 1, feed: [...remote.feed, { id: "j4", title: "J4", url: "https://x/j4", status: "new" }] };
  await app.setStatus("j1", "saved");
  check("conflit : statut enregistré et offre du script conservée", status().j1 === "saved" && status().j4 === "new");

  await Promise.all([app.setStatus("j2", "deleted"), app.setStatus("j4", "deleted")]);
  check("deux clics rapides : les deux enregistrés", status().j2 === "deleted" && status().j4 === "deleted");

  console.log(failures ? `${failures} échec(s)` : "Tous les tests de l'appli passent.");
  process.exitCode = failures ? 1 : 0;
})();
