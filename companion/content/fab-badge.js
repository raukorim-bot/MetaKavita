/**
 * La pastille d'état, sur le logo.
 *
 * C'est la seule information que le Companion donne sans qu'on ouvre le menu :
 * elle doit être juste, se taire quand elle ne sait pas, et ne jamais peindre
 * l'état d'une série qu'on vient de quitter.
 *
 * La règle de couleur elle-même n'est pas ici : elle vit côté serveur
 * (`badgeFor` dans `lib/handlers/status.js`), qui rend un `badge` déjà tranché.
 */
(function () {
  "use strict";

  if (window.__mkCompanionFabBadge) return;

  const shell = () => window.__mkCompanionUiShell;
  const rings = () => window.__mkCompanionFabRings;

  function css() {
    return `
    /* Pastille d'état : la seule information que le menu donne sans être ouvert. */
    .fab-logo::after {
      content: ""; position: absolute; right: 3px; bottom: 3px;
      width: 13px; height: 13px; border-radius: 50%;
      border: 2px solid rgba(15,23,42,.92);
      background: transparent; opacity: 0;
      transition: opacity .25s ease, background-color .25s ease;
    }
    .fab-logo[data-state]::after { opacity: 1; }
    .fab-logo[data-state="done"]::after { background: #34d399; }
    .fab-logo[data-state="working"]::after { background: #fbbf24; }
    .fab-logo[data-state="pending"]::after { background: #38bdf8; }
    .fab-logo[data-state="ignored"]::after { background: #f87171; }
    .fab-logo[data-state="unknown"]::after { background: #64748b; }
  `;
  }

  /** Libellé de la pastille, dans la langue de l'utilisateur. */
  function label(badge) {
    const key = {
      done: "badgeDone",
      working: "badgeWorking",
      pending: "badgePending",
      ignored: "badgeIgnored",
      unknown: "badgeUnknown",
    }[badge];
    return key ? shell().t(key) : "";
  }

  function apply() {
    const { state, t } = shell();
    const btnLogo = state.els.btnLogo;
    if (!btnLogo) return;
    const badge = state.seriesState && state.seriesState.badge;
    if (!badge) {
      btnLogo.removeAttribute("data-state");
      btnLogo.title = "MetaKavita";
      btnLogo.setAttribute("aria-label", t("fabLogo"));
      return;
    }
    const text = label(badge);
    btnLogo.setAttribute("data-state", badge);
    btnLogo.title = text ? "MetaKavita — " + text : "MetaKavita";
    // L'état part aussi dans le nom accessible : une pastille qui n'existe
    // qu'en couleur ne dit rien à qui ne la voit pas.
    btnLogo.setAttribute("aria-label", text ? t("fabLogo") + " — " + text : t("fabLogo"));
  }

  /** Interroge le serveur sur la série courante. Silencieux en cas d'échec. */
  async function refresh(sid) {
    const state = shell().state;
    state.seriesState = null;
    apply();
    const settings = state.settings;
    if (!sid || !settings || !settings.metaBaseUrl || !settings.webhookToken) return;
    try {
      const res = await chrome.runtime.sendMessage({
        type: "seriesStatus",
        seriesId: Number(sid),
      });
      // Série changée entre-temps : ne pas peindre l'état de la précédente.
      if (String(state.seriesId) !== String(sid)) return;
      if (res && res.ok) {
        state.seriesState = res;
        apply();
        // L'état peut retirer un bouton (pas d'Atelier sans enrichissement).
        rings().refresh();
      }
    } catch {
      /* extension rechargée : la pastille reste muette */
    }
  }

  window.__mkCompanionFabBadge = { css, label, apply, refresh };
})();
