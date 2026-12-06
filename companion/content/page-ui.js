/**
 * Assemblage de l'interface de page : un shadow root fermé, et le cycle de vie.
 *
 * Ce fichier portait 1 305 lignes — la géométrie, la composition des boutons,
 * la pastille, le panneau de réglages, les actions et le CSS de tout cela. Il
 * ne porte plus que le montage : il demande à chaque module son CSS et son
 * gabarit, collecte les nœuds une fois, laisse chacun câbler ses propres
 * boutons, et rend les cinq points d'entrée que `watch.js` appelle.
 *
 * Les six modules, chargés avant celui-ci (`lib/watch-files.js`) :
 *
 *   constellation.js   géométrie pure — ni DOM ni chrome
 *   ui-shell.js        état partagé, traductions, calques d'overlay
 *   fab-menu.js        icônes, gabarit de la pile, étiquettes, ouverture
 *   fab-rings.js       qui existe et dans quelle couronne, placement
 *   fab-badge.js       pastille d'état sur le logo
 *   ui-config.js       panneau de réglages
 *   series-actions.js  webhook, Super Review, jaquette, navigations
 *
 * Shadow root FERMÉ : un shadow root ouvert se traverse depuis la page via
 * `host.shadowRoot`, ce qui livrerait le panneau de réglages — champ jeton
 * compris — à n'importe quel script de Kavita. Le monde isolé protège nos
 * variables, pas les nœuds que nous insérons.
 */
(function () {
  "use strict";

  if (window.__mkCompanionPageUI) return;

  // Lus DANS les callbacks, jamais au chargement : voir la règle de couplage.
  const shell = () => window.__mkCompanionUiShell;
  const menu = () => window.__mkCompanionFabMenu;
  const badge = () => window.__mkCompanionFabBadge;
  const config = () => window.__mkCompanionUiConfig;
  const actions = () => window.__mkCompanionSeriesActions;

  function buildDom() {
    const state = shell().state;
    const root = document.createElement("div");
    root.id = shell().HOST_ID;
    const shadow = root.attachShadow({ mode: "closed" });

    const style = document.createElement("style");
    style.textContent = [
      shell().css(),
      menu().css(),
      badge().css(),
      config().css(),
      actions().css(),
    ].join("");
    shadow.appendChild(style);

    const wrap = document.createElement("div");
    wrap.className = "wrap";
    wrap.innerHTML = menu().html() + config().html();
    shadow.appendChild(wrap);

    state.root = root;
    state.shadow = shadow;
    state.els = { ...menu().collect(shadow), ...config().collect(shadow) };

    // Chaque module câble ses propres boutons : le logo et le café au menu, les
    // trois gestes du panneau à la config, les actions de série aux actions.
    menu().wire(state.els);
    config().wire(state.els);
    actions().wire(state.els);
  }

  async function mount(sid) {
    const { state, uiAlive, showToast, t } = shell();
    state.seriesId = sid;
    const gen = ++state.mountGen;
    if (!state.root) {
      buildDom();
      document.documentElement.appendChild(state.root);
    }
    try {
      await config().reload();
    } catch {
      if (gen === state.mountGen) showToast(t("toastExtensionReloaded"), true);
      return;
    }
    if (gen !== state.mountGen || !uiAlive()) return;
    requestAnimationFrame(() => {
      if (gen !== state.mountGen || !state.els.fabStack) return;
      state.els.fabStack.classList.add("is-visible");
    });
    if (!state.settings || !state.settings.metaBaseUrl || !state.settings.webhookToken) {
      config().open();
    }
    badge().refresh(sid);
  }

  /** Ferme la couche la plus haute qui nous appartienne. Rend `true` si elle a agi. */
  function closeTop() {
    const { state, uiAlive } = shell();
    if (!uiAlive()) return false;
    if (config().isOpen()) {
      config().close();
      return true;
    }
    if (state.menuOpen) {
      menu().setMenuOpen(false);
      return true;
    }
    return false;
  }

  function unmount() {
    const state = shell().state;
    state.mountGen += 1;
    // Les overlays d'abord : chacun annule ses propres timers en se détruisant.
    shell().destroyLayers();
    if (typeof window.__mkCompanionRemoveToast === "function") {
      window.__mkCompanionRemoveToast();
    }
    if (state.root) state.root.remove();
    state.root = null;
    state.shadow = null;
    state.els = {};
    state.seriesId = null;
    state.menuOpen = false;
  }

  function setSeriesId(sid) {
    const state = shell().state;
    if (String(state.seriesId) === String(sid)) return;
    state.seriesId = sid;
    badge().refresh(sid);
  }

  window.__mkCompanionPageUI = {
    mount,
    unmount,
    setSeriesId,
    // Enveloppé, et non repris tel quel : le prendre au chargement lirait la
    // globale d'un autre fichier avant qu'il ait pu la définir.
    createOverlayLayer: (name, onDestroy) => shell().createOverlayLayer(name, onDestroy),
    closeTop,
  };
})();
