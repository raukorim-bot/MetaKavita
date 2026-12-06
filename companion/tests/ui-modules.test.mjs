/**
 * Les coutures entre les modules de l'interface de page.
 *
 * `content/page-ui.js` portait 1 305 lignes : la géométrie, la composition des
 * boutons, la pastille, le panneau de réglages et les actions. Chacune de ces
 * responsabilités a maintenant son fichier, et donc ses contrôles — sur son
 * propre état, sans monter la page entière.
 *
 * L'état partagé est un objet nommé (`ui-shell.js`) et non des variables de
 * fermeture : des scripts CLASSIQUES ne partagent pas de fermeture. Ces tests
 * l'exploitent — ils le peuplent à la main, ce qui est précisément ce qu'un
 * fichier de 1 305 lignes ne permettait pas.
 */
import test from "node:test";
import assert from "node:assert/strict";

import { installChrome } from "./helpers/fakes.mjs";
import { loadContentScripts, FakeNode } from "./helpers/fake-dom.mjs";
import { WATCH_FILES } from "../lib/watch-files.js";

/** Chaque fichier extrait, et la globale par laquelle on l'atteint. */
const PUBLISHED = {
  "content/constellation.js": "__mkCompanionConstellation",
  "content/ui-shell.js": "__mkCompanionUiShell",
  "content/fab-menu.js": "__mkCompanionFabMenu",
  "content/fab-rings.js": "__mkCompanionFabRings",
  "content/fab-badge.js": "__mkCompanionFabBadge",
  "content/ui-config.js": "__mkCompanionUiConfig",
  "content/series-actions.js": "__mkCompanionSeriesActions",
  "content/page-ui.js": "__mkCompanionPageUI",
};

const STRINGS = {
  fabLogo: "Ouvrir le menu MetaKavita",
  badgeDone: "à jour",
  badgeIgnored: "ignorée",
};

function load() {
  installChrome();
  const env = loadContentScripts({ files: WATCH_FILES, chrome: globalThis.chrome });
  const w = env.window;
  return {
    env,
    geo: w.__mkCompanionConstellation,
    shell: w.__mkCompanionUiShell,
    menu: w.__mkCompanionFabMenu,
    rings: w.__mkCompanionFabRings,
    badge: w.__mkCompanionFabBadge,
    config: w.__mkCompanionUiConfig,
    actions: w.__mkCompanionSeriesActions,
  };
}

function node(tag, id, className) {
  const el = new FakeNode(tag);
  if (id) el.setAttribute("id", id);
  if (className) el.className = className;
  return el;
}

const fab = (id) => node("button", id, "fab");

function field(id, extra) {
  return Object.assign(node("input", id), { value: "", checked: false }, extra || {});
}

/**
 * Peuple l'état comme un montage l'aurait fait, sans gabarit ni shadow root :
 * c'est la composition des boutons qu'on veut éprouver, pas le HTML.
 */
function stage(mods, { uiMode = "expert", settings = {}, seriesState = null, drop = [] } = {}) {
  const state = mods.shell.state;
  state.uiMode = uiMode;
  state.settings = settings;
  state.seriesState = seriesState;
  state.strings = STRINGS;
  state.els = {
    fabStack: node("div", "fabStack"),
    fabActions: node("div", "fabActions"),
    btnLogo: node("button", "btnLogo", "fab-logo"),
    btnSuper: fab("btnSuper"),
    btnAuto: fab("btnAuto"),
    btnCover: fab("btnCover"),
    btnWorkshop: fab("btnWorkshop"),
    btnMeta: fab("btnMeta"),
    btnConfig: fab("btnConfig"),
    btnBmc: fab("btnBmc"),
    configPanel: node("div", "configPanel", "panel"),
    metaUrl: field("metaUrl"),
    token: field("token"),
    showFabs: field("showFabs"),
    cacheBust: field("cacheBust"),
    uiLang: field("uiLang"),
    uiMode: field("uiMode"),
    btnSave: node("button", "btnSave", "btn"),
    btnTest: node("button", "btnTest", "btn"),
    btnEnableSite: node("button", "btnEnableSite", "btn"),
    btnCloseConfig: node("button", "btnCloseConfig", "btn"),
  };
  for (const name of drop) delete state.els[name];
  return state;
}

const ids = (list) => [...list].map((el) => el.id);

// --- Les globales publiées -------------------------------------------------

test("chaque module publie sa globale, et une seule", () => {
  const { env } = load();
  for (const [file, global] of Object.entries(PUBLISHED)) {
    assert.equal(typeof env.window[global], "object", `${file} doit publier ${global}`);
  }
});

test("chaque module se charge SEUL et publie quand même sa globale", () => {
  // La règle de couplage : on DÉFINIT au chargement, on ne LIT que dans un
  // callback. Un fichier qui lirait la globale d'un autre au chargement
  // lèverait ici — ou publierait un objet incomplet, sans un mot.
  for (const [file, global] of Object.entries(PUBLISHED)) {
    installChrome();
    const { window } = loadContentScripts({ files: [file], chrome: globalThis.chrome });
    assert.equal(typeof window[global], "object", `${file} seul doit publier ${global}`);
  }
});

// --- La composition des boutons (fab-rings.js) ----------------------------

test("le mode expert ouvre les deux couronnes en entier", () => {
  const mods = load();
  stage(mods, { uiMode: "expert" });
  const { inner, outer } = mods.rings.composeRings();

  assert.deepEqual(ids(inner), ["btnSuper", "btnAuto", "btnCover", "btnWorkshop"]);
  assert.deepEqual(ids(outer), ["btnMeta", "btnConfig", "btnBmc"]);
});

test("le mode simplifié fait descendre Auto et retire deux chantiers", () => {
  const mods = load();
  stage(mods, { uiMode: "simple" });
  const { inner, outer } = mods.rings.composeRings();

  assert.deepEqual(ids(inner), ["btnSuper", "btnCover"]);
  assert.deepEqual(ids(outer), ["btnAuto", "btnConfig", "btnBmc"]);
});

test("un `volumes_enabled` faux retire l'Atelier, un silence ne retire rien", () => {
  const mods = load();

  stage(mods, { seriesState: { status: { known: true, volumes_enabled: false } } });
  assert.ok(!ids(mods.rings.composeRings().inner).includes("btnWorkshop"));

  // Tant que le serveur n'a rien dit, on ne présume pas de ce qu'il sait faire.
  stage(mods, { seriesState: { status: { known: true } } });
  assert.ok(ids(mods.rings.composeRings().inner).includes("btnWorkshop"));

  stage(mods, { seriesState: null });
  assert.ok(ids(mods.rings.composeRings().inner).includes("btnWorkshop"));
});

test("masquer les actions vide la couronne intérieure et garde les raccourcis", () => {
  const mods = load();
  stage(mods, { uiMode: "simple", settings: { showActionFabs: false } });
  const { inner, outer } = mods.rings.composeRings();

  // En simplifié, Auto vit dehors : la case doit l'emporter lui aussi.
  assert.deepEqual(ids(inner), []);
  assert.deepEqual(ids(outer), ["btnConfig", "btnBmc"]);
});

test("un bouton absent du gabarit n'entre dans aucune couronne", () => {
  // Le garde `els[name]` : sans lui, `composeRings` rendrait des `undefined`
  // que le placement poserait quelque part.
  const mods = load();
  stage(mods, { uiMode: "expert", drop: ["btnWorkshop", "btnBmc"] });
  const { inner, outer } = mods.rings.composeRings();

  assert.deepEqual(ids(inner), ["btnSuper", "btnAuto", "btnCover"]);
  assert.deepEqual(ids(outer), ["btnMeta", "btnConfig"]);
  assert.ok([...inner, ...outer].every(Boolean));
});

test("appliquer la composition masque le reste et déplace la classe de couronne", () => {
  const mods = load();
  const state = stage(mods, { uiMode: "simple" });
  mods.rings.refresh();

  assert.equal(state.els.btnMeta.style.display, "none", "Meta n'existe pas en simplifié");
  assert.equal(state.els.btnSuper.style.display, "", "Super reste");
  // La classe suit la COURONNE, pas le bouton : Auto change de camp.
  assert.ok(state.els.btnAuto.classList.contains("fab--outer"));
  assert.ok(!state.els.btnSuper.classList.contains("fab--outer"));
  assert.deepEqual(ids(state.els.ringInner), ["btnSuper", "btnCover"]);
  assert.deepEqual(ids(state.els.ringOuter), ["btnAuto", "btnConfig", "btnBmc"]);
});

test("changer de mode remet la classe de couronne d'aplomb", () => {
  const mods = load();
  const state = stage(mods, { uiMode: "simple" });
  mods.rings.refresh();
  assert.ok(state.els.btnAuto.classList.contains("fab--outer"));

  state.uiMode = "expert";
  mods.rings.refresh();
  assert.ok(!state.els.btnAuto.classList.contains("fab--outer"), "Auto remonte au premier rang");
  assert.equal(state.els.btnMeta.style.display, "");
});

// --- Le placement, et sa couture avec la géométrie ------------------------

test("le placement pose exactement ce que la géométrie a calculé", () => {
  const mods = load();
  const state = stage(mods, { uiMode: "expert" });
  mods.rings.refresh();
  mods.rings.layout();

  const attendu = [
    ...mods.geo.places(
      [
        { count: 4, diameter: mods.geo.FAB_DIAMETER },
        { count: 3, diameter: mods.geo.FAB_DIAMETER_OUTER },
      ],
      { width: 1440, height: 900 }
    ),
  ];
  const poses = [...state.els.ringInner, ...state.els.ringOuter].map((el) => ({
    x: el.style.getPropertyValue("--x"),
    y: el.style.getPropertyValue("--y"),
    delay: el.style.getPropertyValue("--delay"),
  }));

  assert.equal(poses.length, attendu.length);
  poses.forEach((pose, i) => {
    assert.equal(pose.x, `${attendu[i].x}px`);
    assert.equal(pose.y, `${attendu[i].y}px`);
    assert.equal(pose.delay, attendu[i].delay);
  });
});

test("sans menu monté, le placement ne touche rien", () => {
  const mods = load();
  const state = stage(mods, { uiMode: "expert" });
  mods.rings.refresh();
  delete state.els.fabActions;

  assert.doesNotThrow(() => mods.rings.layout());
  assert.equal(state.els.btnSuper.style.getPropertyValue("--x"), "");
});

test("un bouton masqué ne compte pas dans sa couronne", () => {
  // `refresh` enregistre les couronnes, `layout` les filtre une seconde fois
  // sur l'affichage : une couronne de trois dont un est masqué doit se placer
  // comme une couronne de deux.
  const mods = load();
  const state = stage(mods, { uiMode: "expert" });
  mods.rings.refresh();
  state.els.btnWorkshop.style.display = "none";
  mods.rings.layout();

  assert.equal(state.els.btnWorkshop.style.getPropertyValue("--x"), "");
  const places = [...state.els.ringInner]
    .filter((el) => el.style.display !== "none")
    .map((el) => el.style.getPropertyValue("--x"));
  assert.equal(places.length, 3);
  assert.ok(places.every(Boolean));
});

// --- La pastille (fab-badge.js) -------------------------------------------

test("la pastille nomme son état dans la langue de l'utilisateur", () => {
  const mods = load();
  stage(mods);

  assert.equal(mods.badge.label("done"), "à jour");
  assert.equal(mods.badge.label("ignored"), "ignorée");
  // Un état que le serveur inventerait n'a pas de libellé à rendre.
  assert.equal(mods.badge.label("n’importe quoi"), "");
  assert.equal(mods.badge.label(undefined), "");
});

test("la pastille peint l'état, et le dit aussi au nom accessible", () => {
  const mods = load();
  const state = stage(mods, { seriesState: { badge: "ignored" } });
  mods.badge.apply();

  const logo = state.els.btnLogo;
  assert.equal(logo.getAttribute("data-state"), "ignored");
  assert.ok(logo.title.includes("ignorée"), logo.title);
  assert.ok(logo.getAttribute("aria-label").includes("ignorée"));
});

test("sans état, la pastille se tait complètement", () => {
  const mods = load();
  const state = stage(mods, { seriesState: { badge: "done" } });
  mods.badge.apply();
  assert.equal(state.els.btnLogo.getAttribute("data-state"), "done");

  state.seriesState = null;
  mods.badge.apply();
  assert.equal(state.els.btnLogo.getAttribute("data-state"), null);
  assert.equal(state.els.btnLogo.title, "MetaKavita");
  assert.equal(state.els.btnLogo.getAttribute("aria-label"), STRINGS.fabLogo);
});

// --- Le socle (ui-shell.js) ----------------------------------------------

test("une clé sans traduction s'affiche telle quelle, sans lever", () => {
  // Le repli de dernier recours : `chrome.i18n` n'existe pas dans ce contexte,
  // exactement comme après un rechargement de l'extension.
  const mods = load();
  mods.shell.state.strings = {};
  assert.equal(mods.shell.t("badgeDone"), "badgeDone");

  mods.shell.state.strings = { badgeDone: "à jour" };
  assert.equal(mods.shell.t("badgeDone"), "à jour");
});

test("l'interface n'est vivante qu'avec ses trois nœuds", () => {
  const mods = load();
  assert.equal(mods.shell.uiAlive(), false, "rien de monté");

  const state = stage(mods);
  assert.equal(mods.shell.uiAlive(), true);

  delete state.els.configPanel;
  assert.equal(mods.shell.uiAlive(), false, "le panneau fait partie du contrat");
});

test("un calque ne s'ouvre pas hors du shadow root, et ne se détruit qu'une fois", () => {
  const mods = load();
  stage(mods);
  assert.equal(mods.shell.createOverlayLayer("confirm"), null, "pas de shadow, pas de calque");

  mods.shell.state.shadow = node("div");
  let destroyed = 0;
  const layer = mods.shell.createOverlayLayer("confirm", () => {
    destroyed += 1;
  });
  assert.equal(mods.shell.state.shadow.childNodes.length, 1);

  layer.destroy();
  layer.destroy();
  assert.equal(destroyed, 1, "un second appel ne doit rien rejouer");
  assert.equal(mods.shell.state.shadow.childNodes.length, 0);
});

test("le démontage emporte tous les calques d'un coup", () => {
  const mods = load();
  stage(mods);
  mods.shell.state.shadow = node("div");
  mods.shell.createOverlayLayer("confirm");
  mods.shell.createOverlayLayer("cover");
  assert.equal(mods.shell.state.shadow.childNodes.length, 2);

  mods.shell.destroyLayers();
  assert.equal(mods.shell.state.shadow.childNodes.length, 0);
});

// --- Le panneau de réglages (ui-config.js) -------------------------------

test("le jeton n'est dans le DOM que pendant que le panneau est ouvert", () => {
  // Il délivre des jetons d'embed pour n'importe quelle série, et ce DOM vit
  // dans la page Kavita : le monde isolé protège nos variables, pas nos nœuds.
  const mods = load();
  const state = stage(mods, { settings: { metaBaseUrl: "https://m.example", webhookToken: "w-x" } });
  assert.equal(mods.config.isOpen(), false);

  mods.config.open();
  assert.equal(mods.config.isOpen(), true);
  assert.equal(state.els.token.value, "w-x");
  assert.equal(state.els.metaUrl.value, "https://m.example");

  mods.config.close();
  assert.equal(mods.config.isOpen(), false);
  assert.equal(state.els.token.value, "", "le champ doit être vidé à la fermeture");
});

test("remplir le formulaire sans le jeton laisse le champ intact", () => {
  const mods = load();
  const state = stage(mods, { settings: { metaBaseUrl: "https://m.example", webhookToken: "w-x" } });

  mods.config.fillForm({});
  assert.equal(state.els.token.value, "", "aucun jeton tant qu'on ne le demande pas");
  assert.equal(state.els.metaUrl.value, "https://m.example");
});

test("le sélecteur de mode montre le mode EFFECTIF, déduit compris", () => {
  // Laisser le sélecteur vide sur une valeur non choisie ne dirait rien.
  const mods = load();
  const state = stage(mods, { uiMode: "expert", settings: {} });
  mods.config.fillForm({});
  assert.equal(state.els.uiMode.value, "expert");
});

test("ouvrir le panneau referme le menu", () => {
  const mods = load();
  const state = stage(mods);
  state.menuOpen = true;
  mods.config.open();

  assert.equal(state.menuOpen, false);
  assert.equal(state.els.btnLogo.getAttribute("aria-expanded"), "false");
});

// --- Le CSS, découpé sans perte ------------------------------------------

test("chaque famille de règles n'a qu'un seul propriétaire", () => {
  // Le CSS a été réparti avec les responsabilités. Un bloc recopié au lieu
  // d'être déplacé passerait inaperçu : il s'appliquerait deux fois.
  const mods = load();
  const sheets = {
    shell: mods.shell.css(),
    menu: mods.menu.css(),
    badge: mods.badge.css(),
    config: mods.config.css(),
    actions: mods.actions.css(),
  };
  const OWNERS = {
    ":host {": "shell",
    ".mk-layer {": "shell",
    ".mk-cover-panel {": "shell",
    ".fab-stack {": "menu",
    ".fab-logo::after {": "badge",
    ".panel {": "config",
    ".mk-confirm {": "actions",
  };

  for (const [selector, owner] of Object.entries(OWNERS)) {
    for (const [name, sheet] of Object.entries(sheets)) {
      const count = sheet.split(selector).length - 1;
      assert.equal(
        count,
        name === owner ? 1 : 0,
        `${selector} : ${count} occurrence(s) dans ${name}, propriétaire ${owner}`
      );
    }
  }
});

test("les diamètres du CSS viennent du calcul, pas d'une copie", () => {
  // Ils vivaient en double — `DEVELOPER.md` demandait de penser à les changer
  // ensemble. Le CSS lit maintenant la seule source qui compte.
  const mods = load();
  const sheet = mods.menu.css();

  assert.ok(sheet.includes(`width: ${mods.geo.FAB_DIAMETER}px`), "couronne intérieure");
  assert.ok(sheet.includes(`width: ${mods.geo.FAB_DIAMETER_OUTER}px`), "couronne extérieure");
});
