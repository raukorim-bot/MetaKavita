/**
 * Quels boutons existent, dans quelle couronne, et où ils se posent.
 *
 * `composeRings()` est le **seul endroit qui décide**. Trois choses filtrent la
 * même chose — le mode d'interface, la case « masquer les boutons », et l'état
 * du serveur (pas d'Atelier si l'enrichissement des tomes est coupé) — et les
 * laisser décider chacun de son côté recréerait exactement le désordre retiré
 * en 1.1.0.
 *
 * Le placement, lui, n'est pas ici : `constellation.js` le calcule sans DOM, et
 * ce fichier ne fait que lui demander puis poser le résultat en variables CSS.
 */
(function () {
  "use strict";

  if (window.__mkCompanionFabRings) return;

  const shell = () => window.__mkCompanionUiShell;
  const geometry = () => window.__mkCompanionConstellation;

  /** Boutons qui ÉCRIVENT ou ouvrent un chantier — ce que « masquer » masque. */
  const ACTION_BUTTONS = ["btnSuper", "btnAuto", "btnCover", "btnWorkshop"];

  /**
   * En mode simplifié, `Auto` descend sur la couronne extérieure : c'est le
   * geste qui écrit SANS montrer, et il demande confirmation. « Fais-le sans me
   * demander » n'a de sens qu'une fois qu'on fait confiance à l'outil.
   */
  function composeRings() {
    const state = shell().state;
    const els = state.els;
    const settings = state.settings;
    const expert = state.uiMode === "expert";
    const showActions = !settings || settings.showActionFabs !== false;
    const rings = expert
      ? {
          inner: ["btnSuper", "btnAuto", "btnCover", "btnWorkshop"],
          outer: ["btnMeta", "btnConfig", "btnBmc"],
        }
      : {
          inner: ["btnSuper", "btnCover"],
          outer: ["btnAuto", "btnConfig", "btnBmc"],
        };
    // L'Atelier répond 403 quand l'enrichissement des tomes est coupé côté
    // serveur : un bouton qui mène à une erreur ne vaut pas mieux que pas de
    // bouton. On ne retire que sur un `false` explicite — tant que le serveur
    // n'a rien dit, on ne présume pas de ce qu'il sait faire.
    const seriesState = state.seriesState;
    const volumesOff =
      seriesState && seriesState.status && seriesState.status.volumes_enabled === false;
    const keep = (name) =>
      (showActions || !ACTION_BUTTONS.includes(name)) &&
      !(name === "btnWorkshop" && volumesOff) &&
      els[name];
    return {
      inner: rings.inner.filter(keep).map((n) => els[n]),
      outer: rings.outer.filter(keep).map((n) => els[n]),
    };
  }

  /**
   * Applique la composition : affiche ce qui existe, masque le reste, et note
   * les deux couronnes dans l'état pour que le placement les retrouve.
   */
  function refresh() {
    const state = shell().state;
    const els = state.els;
    if (!els.btnLogo) return;
    const { inner, outer } = composeRings();
    const shown = new Set([...inner, ...outer]);
    for (const name of Object.keys(els)) {
      if (!name.startsWith("btn") || name === "btnLogo" || name === "btnCloseConfig") continue;
      const el = els[name];
      if (el && el.classList && el.classList.contains("fab")) {
        el.style.display = shown.has(el) ? "" : "none";
      }
    }
    // La couronne extérieure porte des disques plus petits et plus sourds : la
    // classe suit la couronne, pas le bouton, puisque Auto change de camp.
    inner.forEach((el) => el.classList.remove("fab--outer"));
    outer.forEach((el) => el.classList.add("fab--outer"));
    els.ringInner = inner;
    els.ringOuter = outer;
    if (state.menuOpen) layout();
  }

  /**
   * Pose la constellation. Seul endroit qui touche `--x` / `--y` / `--delay`.
   *
   * Les couronnes vides sont écartées AVANT d'appeler la géométrie : c'est
   * cette dernière qui attribue les rayons, et elle le fait sur ce qu'elle
   * reçoit — décocher « Afficher les boutons » fait donc simplement remonter
   * la couronne extérieure, sans cas particulier nulle part.
   */
  function layout() {
    const els = shell().state.els;
    if (!els.fabActions) return;
    const geo = geometry();
    const visible = (el) => el && el.style.display !== "none";
    const rings = [
      { items: (els.ringInner || []).filter(visible), diameter: geo.FAB_DIAMETER },
      { items: (els.ringOuter || []).filter(visible), diameter: geo.FAB_DIAMETER_OUTER },
    ].filter((ring) => ring.items.length);
    if (!rings.length) return;

    const spots = geo.places(
      rings.map((ring) => ({ count: ring.items.length, diameter: ring.diameter })),
      { width: window.innerWidth, height: window.innerHeight }
    );

    let index = 0;
    for (const ring of rings) {
      for (const el of ring.items) {
        const spot = spots[index];
        index += 1;
        if (!spot) continue;
        el.style.setProperty("--x", `${spot.x}px`);
        el.style.setProperty("--y", `${spot.y}px`);
        el.style.setProperty("--delay", spot.delay);
      }
    }
  }

  window.__mkCompanionFabRings = { ACTION_BUTTONS, composeRings, refresh, layout };
})();
