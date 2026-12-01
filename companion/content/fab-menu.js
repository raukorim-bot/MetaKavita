/**
 * Le menu flottant lui-même : ses disques, leurs étiquettes, son ouverture.
 *
 * Ce fichier possède le DOM de la pile (`.fab-stack`) et les icônes. Il ne
 * décide NI quels boutons existent (`fab-rings.js`), NI où ils se posent
 * (`constellation.js`), NI ce que chacun déclenche (`series-actions.js`,
 * `ui-config.js`).
 */
(function () {
  "use strict";

  if (window.__mkCompanionFabMenu) return;

  const BMC_URL = "https://buymeacoffee.com/raukorim";
  const LOGO_URL = chrome.runtime.getURL("icons/logo.png");

  // Lus DANS les callbacks, jamais au chargement : voir la règle de couplage.
  const shell = () => window.__mkCompanionUiShell;
  const rings = () => window.__mkCompanionFabRings;
  const config = () => window.__mkCompanionUiConfig;
  const geometry = () => window.__mkCompanionConstellation;

  // Uniform 18px stroke icons — every FAB is icon-only so the radial layout
  // deals with identical circular footprints (no more mixed pill sizes).
  const ICON = (d) =>
    `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  const SUPER_ICON = ICON(
    '<path d="M12 3l1.9 4.6L18.5 9l-4.6 1.9L12 15.5l-1.9-4.6L5.5 9l4.6-1.6L12 3z"/><path d="M19 14l.9 2.1L22 17l-2.1.9L19 20l-.9-2.1L16 17l2.1-.9L19 14z"/>'
  );
  const AUTO_ICON = ICON('<path d="M13 3 4 14h6l-1 7 9-11h-6l1-7z"/>');
  const COVER_ICON = ICON(
    '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="9" cy="9.5" r="1.6"/><path d="M21 15.5l-5.5-5-9.5 8.5"/>'
  );
  const CONFIG_ICON = ICON(
    '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.9 2.9l-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6V21a2 2 0 0 1-4 0v-.1a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.9-2.9l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.6-1H3a2 2 0 0 1 0-4h.1a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.9-2.9l.1.1a1.7 1.7 0 0 0 1.9.3H9a1.7 1.7 0 0 0 1-1.6V3a2 2 0 0 1 4 0v.1a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.9 2.9l-.1.1a1.7 1.7 0 0 0-.3 1.9V9a1.7 1.7 0 0 0 1.6 1H21a2 2 0 0 1 0 4h-.1a1.7 1.7 0 0 0-1.6 1z"/>'
  );
  // Décliné de `#mk-ico-workshop` (templates/partials/_icons_sprite.html),
  // simplifié pour tenir en trait de 19 px.
  const WORKSHOP_ICON = ICON(
    '<path d="M4 19.5v-11A2.5 2.5 0 0 1 6.5 6H10a2 2 0 0 1 2 2v11.5"/><path d="M20 19.5v-11A2.5 2.5 0 0 0 17.5 6H14a2 2 0 0 0-2 2"/><path d="M15.5 3.5l4 4-7 7H9.5v-3l6-8z"/>'
  );
  const META_ICON = ICON(
    '<path d="M14 4h6v6"/><path d="M20 4l-8.5 8.5"/><path d="M18 13.5V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5.5"/>'
  );
  const BMC_ICON = ICON(
    '<path d="M8 7h8a3 3 0 0 1 0 6h-1"/><path d="M7 7v8a3 3 0 0 0 3 3h2a3 3 0 0 0 3-3v-1"/><path d="M8 7V5.5A1.5 1.5 0 0 1 9.5 4h.5"/><path d="M7 21h8"/>'
  );

  /**
   * Les diamètres viennent de `constellation.js` : le CSS et le calcul ne
   * peuvent plus se contredire. Ils le pouvaient — la note de `DEVELOPER.md`
   * demandait de penser à les changer ensemble.
   */
  function css() {
    const geo = geometry();
    return `
    .fab-stack {
      position: fixed; right: 20px; bottom: 20px;
      width: 56px; height: 56px;
      pointer-events: none; opacity: 0; transform: translateY(10px) scale(0.96);
      transition: opacity .32s ease, transform .32s cubic-bezier(.22,1,.36,1);
    }
    .fab-stack.is-visible { opacity: 1; transform: none; }
    .fab-logo {
      position: relative; z-index: 2;
      pointer-events: auto; width: 56px; height: 56px; padding: 0; border-radius: 50%;
      border: 1px solid rgba(148,163,184,.28); cursor: pointer;
      background: radial-gradient(120% 120% at 50% 20%, rgba(30,41,59,.55), rgba(15,23,42,.45));
      -webkit-backdrop-filter: blur(12px) saturate(1.15);
      backdrop-filter: blur(12px) saturate(1.15);
      box-shadow: 0 10px 30px rgba(2,6,23,.35);
      display: grid; place-items: center;
      transition: transform .25s ease, box-shadow .25s ease, border-color .25s ease;
    }
    .fab-logo img { width: 34px; height: 34px; object-fit: contain; pointer-events: none; }
    .fab-logo:hover { transform: translateY(-1px) scale(1.05); border-color: rgba(56,189,248,.55); }
    .fab-logo[aria-expanded="true"] { border-color: rgba(56,189,248,.6); }
    .fab-actions {
      position: absolute; inset: 0; margin: 0; padding: 0;
      pointer-events: none;
    }
    /* Les disques d'une même couronne ont un diamètre identique : c'est ce qui
       permet la formule fermée de constellation.js (corde entre deux points
       d'un cercle) au lieu d'une boucle de collision. */
    .fab {
      -webkit-appearance: none; appearance: none; margin: 0;
      position: absolute; left: 50%; top: 50%; z-index: 1;
      --x: 0px; --y: 0px; --delay: 0s;
      width: ${geo.FAB_DIAMETER}px; height: ${geo.FAB_DIAMETER}px; padding: 0;
      display: flex; align-items: center; justify-content: center;
      border-radius: 50%;
      opacity: 0;
      transform: translate(-50%, -50%) scale(.4);
      transition: opacity .2s ease, transform .3s cubic-bezier(.22,1,.36,1),
        box-shadow .2s ease, border-color .2s ease;
      transition-delay: 0s;
      border: 1px solid rgba(148,163,184,.3);
      cursor: pointer; color: #e2e8f0;
      background: radial-gradient(120% 120% at 50% 18%, rgba(30,41,59,.8), rgba(15,23,42,.72));
      -webkit-backdrop-filter: blur(10px) saturate(1.15); backdrop-filter: blur(10px) saturate(1.15);
      box-shadow: 0 8px 20px rgba(2,6,23,.35), inset 0 0 0 1px rgba(255,255,255,.04);
      pointer-events: none;
    }
    .fab svg { width: 19px; height: 19px; display: block; pointer-events: none; }
    .fab-actions:not([hidden]) .fab { pointer-events: auto; }
    .fab-stack.is-open .fab {
      opacity: 1;
      transition-delay: var(--delay);
      transform: translate(-50%, -50%) translate(var(--x), var(--y));
    }
    .fab-stack.is-open .fab:hover {
      transform: translate(-50%, -50%) translate(var(--x), var(--y)) scale(1.1);
      box-shadow: 0 10px 26px rgba(2,6,23,.5), 0 0 0 5px color-mix(in srgb, currentColor 16%, transparent);
      border-color: color-mix(in srgb, currentColor 65%, transparent);
    }
    .fab-stack.is-open .fab:active {
      transform: translate(-50%, -50%) translate(var(--x), var(--y)) scale(.96);
    }
    .fab-super { color: #38bdf8; border-color: rgba(56,189,248,.4); }
    .fab-auto { color: #34d399; border-color: rgba(52,211,153,.4); }
    .fab-cover { color: #fbbf24; border-color: rgba(251,191,36,.4); }
    .fab-config { color: #e2e8f0; border-color: rgba(148,163,184,.4); }
    .fab-workshop { color: #2dd4bf; border-color: rgba(45,212,191,.4); }
    .fab-meta { color: #a5b4fc; border-color: rgba(165,180,252,.4); }
    .fab-bmc { color: #e2c08d; border-color: rgba(226,192,141,.4); }
    /* Couronne extérieure : plus petite et plus sourde. La hiérarchie se lit
       avant même d'avoir survolé quoi que ce soit. */
    .fab--outer {
      width: ${geo.FAB_DIAMETER_OUTER}px; height: ${geo.FAB_DIAMETER_OUTER}px; opacity: 0;
    }
    .fab--outer svg { width: 16px; height: 16px; }
    .fab-stack.is-open .fab--outer { opacity: .86; }
    .fab-stack.is-open .fab--outer:hover { opacity: 1; }
    .fab:disabled { cursor: wait; }
    .fab-stack.is-open .fab:disabled { opacity: .55; }
  `;
  }

  /**
   * Les SEPT disques sont toujours dans le gabarit ; `composeRings()` décide
   * lesquels s'affichent. Les construire à la demande supposerait de recâbler
   * leurs gestionnaires à chaque changement de mode.
   */
  function html() {
    return `
      <div class="fab-stack" id="fabStack">
        <div class="fab-actions" id="fabActions" hidden>
          <button type="button" class="fab fab-super" id="btnSuper">${SUPER_ICON}</button>
          <button type="button" class="fab fab-auto" id="btnAuto">${AUTO_ICON}</button>
          <button type="button" class="fab fab-cover" id="btnCover">${COVER_ICON}</button>
          <button type="button" class="fab fab-workshop" id="btnWorkshop">${WORKSHOP_ICON}</button>
          <button type="button" class="fab fab--outer fab-meta" id="btnMeta">${META_ICON}</button>
          <button type="button" class="fab fab--outer fab-config" id="btnConfig">${CONFIG_ICON}</button>
          <button type="button" class="fab fab--outer fab-bmc" id="btnBmc">${BMC_ICON}</button>
        </div>
        <button type="button" class="fab-logo" id="btnLogo" aria-expanded="false" aria-controls="fabActions">
          <img src="${LOGO_URL}" width="34" height="34" alt="MetaKavita" draggable="false">
        </button>
      </div>
    `;
  }

  function collect(shadow) {
    return {
      fabStack: shadow.getElementById("fabStack"),
      fabActions: shadow.getElementById("fabActions"),
      btnLogo: shadow.getElementById("btnLogo"),
      btnSuper: shadow.getElementById("btnSuper"),
      btnAuto: shadow.getElementById("btnAuto"),
      btnCover: shadow.getElementById("btnCover"),
      btnWorkshop: shadow.getElementById("btnWorkshop"),
      btnMeta: shadow.getElementById("btnMeta"),
      btnConfig: shadow.getElementById("btnConfig"),
      btnBmc: shadow.getElementById("btnBmc"),
    };
  }

  function setLabel(el, key) {
    if (!el) return;
    const t = shell().t;
    el.title = t(key);
    el.setAttribute("aria-label", t(key));
  }

  function applyLabels() {
    const { state, t, uiAlive } = shell();
    const els = state.els;
    if (!uiAlive() || !els.btnSuper) return;
    // Le mode simplifié dit ce que le bouton FAIT ; le mode expert emploie les
    // noms produit, ceux de l'interface MetaKavita et de la documentation.
    const expert = state.uiMode === "expert";
    setLabel(els.btnSuper, expert ? "fabSuper" : "fabCompleteSeries");
    setLabel(els.btnAuto, expert ? "fabAuto" : "fabCompleteAuto");
    setLabel(els.btnCover, expert ? "fabCover" : "fabChangeCover");
    setLabel(els.btnWorkshop, "fabWorkshop");
    setLabel(els.btnMeta, "fabOpenMeta");
    setLabel(els.btnConfig, "fabConfig");
    setLabel(els.btnBmc, "fabBmc");
    els.btnLogo.setAttribute("aria-label", t("fabLogo"));
    els.btnLogo.title = "MetaKavita";
  }

  /**
   * Ouvre ou referme la constellation.
   *
   * Les callbacks relisent `state.els` au lieu de le capturer : un démontage
   * entre-temps remplace l'objet, et `mountGen` est là pour qu'un callback
   * d'une génération périmée ne touche rien.
   */
  function setMenuOpen(open) {
    const { state, uiAlive } = shell();
    const els = state.els;
    if (!uiAlive() || !els.fabActions) return;
    state.menuOpen = !!open;
    els.btnLogo.setAttribute("aria-expanded", state.menuOpen ? "true" : "false");
    if (state.menuOpen) {
      els.fabActions.hidden = false;
      rings().layout();
      const gen = state.mountGen;
      requestAnimationFrame(() => {
        if (gen !== state.mountGen || !state.els.fabStack) return;
        rings().layout();
        state.els.fabStack.classList.add("is-open");
      });
    } else {
      els.fabStack.classList.remove("is-open");
      const gen = state.mountGen;
      setTimeout(() => {
        if (gen !== state.mountGen || state.menuOpen || !state.els.fabActions) return;
        state.els.fabActions.hidden = true;
      }, 320);
    }
  }

  function wire(els) {
    els.btnLogo.addEventListener("click", () => {
      const { state, uiAlive } = shell();
      if (!uiAlive()) return;
      if (config().isOpen()) {
        config().close();
        return;
      }
      setMenuOpen(!state.menuOpen);
    });
    els.btnBmc.addEventListener("click", () => {
      window.open(BMC_URL, "_blank", "noopener,noreferrer");
    });
  }

  window.__mkCompanionFabMenu = { css, html, collect, applyLabels, setMenuOpen, wire };
})();
