/**
 * Socle du menu flottant : l'état partagé, les traductions, les calques.
 *
 * Les quatre fichiers qui suivent (`fab-menu`, `fab-rings`, `fab-badge`,
 * `ui-config`, `series-actions`) décrivaient autrefois un seul fichier de
 * 1 300 lignes, où l'état vivait en variables de fermeture. Des scripts
 * CLASSIQUES ne partagent pas de fermeture : l'état est donc un objet nommé,
 * publié ici, et chaque module le lit DANS un callback — jamais au chargement
 * (voir la règle de couplage de `lib/watch-files.js`).
 *
 * Ce fichier ne connaît aucun bouton. Il sait seulement ce qu'il y a de commun
 * à tous : où vit l'interface, dans quelle langue elle parle, et comment on
 * ouvre un calque dans son shadow root fermé.
 */
(function () {
  "use strict";

  if (window.__mkCompanionUiShell) return;

  const HOST_ID = "mk-companion-page-host";

  /**
   * L'état de l'interface de page, en un seul endroit.
   *
   * `strings` est servie par le service worker au montage (message
   * `uiBootstrap`). Ces fichiers sont injectés comme scripts CLASSIQUES : ils ne
   * peuvent pas importer `lib/i18n.js`. Une copie des 58 clés vivait ici, que
   * seul un self-check empêchait de dériver — et qui avait déjà dérivé, faisant
   * afficher trois clés brutes.
   *
   * `seriesState` est ce que le serveur dit de la série courante. Vide tant
   * qu'il n'a pas répondu — et sur une instance antérieure à la route, il ne
   * répondra jamais : la pastille se tait alors, et rien d'autre ne change.
   */
  const state = {
    seriesId: null,
    settings: null,
    menuOpen: false,
    root: null,
    shadow: null,
    els: {},
    mountGen: 0,
    strings: {},
    uiMode: "simple",
    seriesState: null,
  };

  /**
   * Reste SYNCHRONE : appelée depuis des gestionnaires d'événements. La table
   * est mise en cache une fois pour toutes au montage.
   *
   * Repli sur `_locales` quand elle n'est pas encore là — c'est exactement le
   * cas où l'aller-retour vient d'échouer (extension rechargée), donc le cas où
   * elle n'arrivera jamais. `chrome.i18n` est synchrone et embarqué.
   */
  function t(key) {
    if (state.strings[key]) return state.strings[key];
    try {
      const msg = chrome.i18n.getMessage(key);
      if (msg) return msg;
    } catch {
      /* extension rechargée : il ne reste que la clé */
    }
    return key;
  }

  function uiAlive() {
    const els = state.els;
    return !!(els && els.fabStack && els.btnLogo && els.configPanel);
  }

  /** Le toast appartient à `content/base.js` — chargé avant ce fichier. */
  function showToast(msg, isError) {
    if (typeof window.__mkCompanionShowToast === "function") {
      window.__mkCompanionShowToast(msg, !!isError);
    }
  }

  /** Étiquettes STATIQUES du gabarit (`data-i18n`) : titres, libellés, boutons. */
  function applyMarkupLabels() {
    if (!state.shadow) return;
    state.shadow.querySelectorAll("[data-i18n]").forEach((node) => {
      const key = node.getAttribute("data-i18n");
      if (key) node.textContent = t(key);
    });
  }

  const layers = new Set();

  /**
   * Point de montage pour un overlay, DANS le shadow root fermé.
   *
   * La poignée du shadow n'est jamais exposée : l'exposer rendrait le panneau
   * de config — champ jeton compris — atteignable depuis la page Kavita, ce
   * que `mode: "closed"` existe précisément pour empêcher.
   *
   * Le calque est frère de `.wrap`, jamais dedans : `.fab-stack` porte un
   * `transform`, et un ancêtre transformé change le référentiel d'un
   * `position: fixed`.
   */
  function createOverlayLayer(name, onDestroy) {
    if (!state.shadow) return null;
    const node = document.createElement("div");
    node.className = "mk-layer mk-layer--" + name;
    state.shadow.appendChild(node);
    const handle = {
      node,
      destroy() {
        if (!layers.has(handle)) return;
        layers.delete(handle);
        node.remove();
        if (typeof onDestroy === "function") onDestroy();
      },
    };
    layers.add(handle);
    return handle;
  }

  /** Au démontage : chacun annule ses propres timers en se détruisant. */
  function destroyLayers() {
    for (const layer of [...layers]) layer.destroy();
  }

  /**
   * Styles communs : l'hôte, l'enveloppe, et les calques d'overlay.
   *
   * Chaque module rend ses propres règles, concaténées par `page-ui.js` au
   * montage. Les règles d'un calque sont ici parce que c'est ce fichier qui
   * ouvre les calques — `.mk-confirm` fait exception et vit avec la
   * confirmation qui la dessine.
   */
  function css() {
    return `
    :host { all: initial; }
    * { box-sizing: border-box; font-family: "Segoe UI", system-ui, sans-serif; }
    .wrap { position: fixed; inset: 0; pointer-events: none; z-index: 2147483646; }

    /* --- CALQUES D'OVERLAY (Super Review, cover picker) ------------------
       Frères de .wrap, jamais dedans : .fab-stack porte un transform, et un
       ancêtre transformé change le référentiel d'un position:fixed. Chacun
       redéclare pointer-events, que .wrap met à none. */
    .mk-layer {
      position: fixed; inset: 0; z-index: 2147483647; pointer-events: auto;
      background: rgba(2, 6, 23, .72);
      -webkit-backdrop-filter: blur(2px); backdrop-filter: blur(2px);
      color: #e2e8f0;
    }
    .mk-layer--cover { display: flex; align-items: center; justify-content: center; padding: 24px; }

    .mk-mr-frame {
      position: absolute; top: 3%; left: 3%; width: 94%; height: 94%;
      border: 0; border-radius: 12px; background: #0f1419;
      box-shadow: 0 24px 64px rgba(0, 0, 0, .55);
    }
    .mk-mr-close {
      position: absolute; top: calc(3% - 6px); right: 3.2%; transform: translateY(-100%);
      z-index: 1; padding: 6px 14px; border-radius: 8px;
      border: 1px solid rgba(148,163,184,.5); background: rgba(15,23,42,.9);
      color: #e2e8f0; font: 600 12px/1 "Segoe UI", system-ui, sans-serif; cursor: pointer;
    }
    .mk-mr-fallback {
      position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
      max-width: 26rem; padding: 24px; text-align: center; border-radius: 12px;
      background: #1e293b; box-shadow: 0 24px 64px rgba(0,0,0,.55);
      font: 500 13px/1.5 "Segoe UI", system-ui, sans-serif;
    }
    .mk-mr-fallback p { margin: 0 0 14px; color: #94a3b8; }
    .mk-mr-open-tab {
      padding: 8px 14px; border: 0; border-radius: 8px;
      background: #38bdf8; color: #0b1220; font-weight: 650; cursor: pointer;
    }

    .mk-btn {
      padding: 8px 12px; border: 0; border-radius: 8px; background: #38bdf8;
      color: #0b1220; font: 650 12px "Segoe UI", system-ui, sans-serif; cursor: pointer;
    }
    .mk-btn:disabled { cursor: wait; opacity: .6; }
    .mk-btn--ghost {
      background: transparent; color: #e2e8f0; border: 1px solid rgba(148,163,184,.4);
    }

    .mk-cover-panel {
      width: min(920px, 100%); max-height: min(86vh, 820px); overflow: hidden;
      display: flex; flex-direction: column; border-radius: 14px;
      background: #1e293b; box-shadow: 0 24px 64px rgba(0,0,0,.55);
      border: 1px solid rgba(148,163,184,.28);
    }
    .mk-cover-head {
      display: flex; align-items: center; gap: 10px; padding: 14px 16px;
      border-bottom: 1px solid rgba(148,163,184,.2);
    }
    .mk-cover-title { flex: 1; font: 650 15px/1.2 "Segoe UI", system-ui, sans-serif; }
    .mk-cover-search {
      flex: 1.4; padding: 8px 10px; border-radius: 8px;
      border: 1px solid rgba(148,163,184,.35); background: #0f172a; color: #e2e8f0;
      font: 500 13px "Segoe UI", system-ui, sans-serif;
    }
    .mk-cover-status {
      padding: 8px 16px; font: 500 12px "Segoe UI", system-ui, sans-serif; color: #94a3b8;
      min-height: 30px;
    }
    .mk-cover-grid {
      padding: 12px 16px 18px; overflow: auto; display: grid;
      grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 12px; min-height: 200px;
    }
    .mk-cover-card {
      border: 1px solid rgba(148,163,184,.25); border-radius: 10px; padding: 6px;
      background: #0f172a; color: #e2e8f0; text-align: left; cursor: pointer;
      transition: border-color .15s ease, transform .15s ease;
    }
    .mk-cover-card:hover { border-color: rgba(56,189,248,.55); transform: translateY(-2px); }
    .mk-cover-card:disabled { cursor: wait; opacity: .6; }
    .mk-cover-card img {
      width: 100%; aspect-ratio: 2 / 3; object-fit: cover; border-radius: 6px;
      display: block; background: #020617;
    }
    .mk-cover-cap {
      margin-top: 6px; font: 600 11px/1.3 "Segoe UI", system-ui, sans-serif;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
  `;
  }

  window.__mkCompanionUiShell = {
    HOST_ID,
    state,
    t,
    uiAlive,
    showToast,
    applyMarkupLabels,
    createOverlayLayer,
    destroyLayers,
    css,
  };
})();
