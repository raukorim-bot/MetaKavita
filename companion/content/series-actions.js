/**
 * Ce que les boutons d'action font : webhook, Super Review, jaquette,
 * navigations vers MetaKavita.
 *
 * Ce fichier est le seul à écrire chez MetaKavita depuis la page, et le seul à
 * ouvrir une fenêtre. Il ne dessine ni le menu ni le panneau — il ne connaît
 * des boutons que leurs gestionnaires.
 */
(function () {
  "use strict";

  if (window.__mkCompanionSeriesActions) return;

  // Lus DANS les callbacks, jamais au chargement : voir la règle de couplage.
  const shell = () => window.__mkCompanionUiShell;
  const menu = () => window.__mkCompanionFabMenu;
  const config = () => window.__mkCompanionUiConfig;

  function css() {
    return `
    .mk-confirm {
      position: absolute; right: 20px; bottom: 88px; width: min(320px, calc(100vw - 32px));
      padding: 16px; border-radius: 14px; background: #1e293b; color: #e2e8f0;
      border: 1px solid rgba(148,163,184,.28); box-shadow: 0 18px 48px rgba(2,6,23,.55);
      font: 500 13px/1.45 "Segoe UI", system-ui, sans-serif;
    }
    .mk-confirm p { margin: 0 0 14px; color: #cbd5e1; }
    .mk-confirm .mk-row { display: flex; flex-wrap: wrap; gap: 8px; }
    .mk-confirm .mk-btn--warn { background: #fbbf24; }
  `;
  }

  /**
   * Origine d'une URL DÉJÀ normalisée (celle des réglages). Ce n'est pas un
   * doublon de `lib/storage.js::originFromUrl`, qui normalise d'abord — ici il
   * n'y a rien à normaliser, et rien à attendre.
   */
  function originOf(url) {
    try {
      return new URL(url).origin;
    } catch {
      return "";
    }
  }

  async function runWebhook(payload) {
    const { state, t, showToast } = shell();
    if (!state.seriesId) {
      showToast(t("toastNeedSeriesPage"), true);
      return false;
    }
    try {
      const res = await chrome.runtime.sendMessage({
        type: "webhook",
        payload: { ...payload, seriesId: Number(state.seriesId) },
      });
      if (!res || !res.ok) {
        const err = (res && res.error) || "error";
        const code = res && res.code;
        if (err === "not_configured") {
          showToast(t("toastNeedConfig"), true);
          config().open();
          return false;
        }
        if (code === "kavita_unreachable" || code === "kavita_auth") {
          showToast(t("toastKavitaUnreachable"), true);
          return false;
        }
        if (code === "series_not_found") {
          showToast(t("toastSeriesNotFound"), true);
          return false;
        }
        showToast(t("toastError").replace("$1$", err), true);
        return false;
      }
      return true;
    } catch {
      showToast(t("toastExtensionReloaded"), true);
      return false;
    }
  }

  /**
   * An HTTP MetaKavita iframe cannot live in an HTTPS Kavita page — no extension
   * trick gets around it (the mixed-content check looks at the top frame, so an
   * extension-hosted iframe is blocked too). A script-opened popup window is the
   * closest thing to a modal: chromeless, centered over Kavita, and still an
   * opener-linked window, which is what lets Super Review close itself.
   */
  function openReviewWindow() {
    const screenW = (window.screen && window.screen.availWidth) || 1440;
    const screenH = (window.screen && window.screen.availHeight) || 900;
    const w = Math.max(720, Math.min(1180, Math.round(screenW * 0.68)));
    const h = Math.max(620, Math.min(1000, Math.round(screenH * 0.88)));
    const hostW = window.outerWidth || screenW;
    const hostH = window.outerHeight || screenH;
    const left = Math.max(0, Math.round((window.screenX || 0) + (hostW - w) / 2));
    const top = Math.max(0, Math.round((window.screenY || 0) + (hostH - h) / 2));
    let win = null;
    try {
      win = window.open(
        "",
        "mkCompanionSuperReview",
        `popup=1,width=${w},height=${h},left=${left},top=${top}`
      );
    } catch {
      return null;
    }
    if (!win) return null;
    try {
      // about:blank inherits this origin, so the placeholder avoids a white flash
      // while the embed page loads.
      win.document.write(
        '<!doctype html><meta charset="utf-8"><title>MetaKavita — Super Review</title>' +
          '<body style="margin:0;height:100vh;display:flex;align-items:center;' +
          'justify-content:center;background:#0f172a;color:#94a3b8;' +
          'font:600 13px/1.4 Segoe UI,system-ui,sans-serif">Super Review…</body>'
      );
      win.document.close();
    } catch {
      /* placeholder is cosmetic */
    }
    return win;
  }

  async function openMr() {
    const { state, t, showToast } = shell();
    const settings = state.settings;
    if (!settings || !settings.metaBaseUrl) {
      showToast(t("toastNeedConfig"), true);
      config().open();
      return;
    }
    if (!state.seriesId) {
      showToast(t("toastNeedSeriesPage"), true);
      return;
    }
    config().close();
    menu().setMenuOpen(false);
    // `settings.metaBaseUrl` est DÉJÀ normalisée : lib/storage.js::saveSettings
    // la normalise à l'écriture. Rien à recalculer, et surtout rien à attendre —
    // la décision « contenu mixte » doit précéder le window.open tant que le
    // clic compte encore comme une activation utilisateur, sinon le bloqueur de
    // popups tue la fenêtre.
    const base = String((settings && settings.metaBaseUrl) || "");
    const needsWindow = location.protocol === "https:" && /^http:/i.test(base);
    let reviewWin = null;
    if (needsWindow) {
      showToast(t("toastMixedContentWindow"));
      reviewWin = openReviewWindow();
    }
    const parentOrigin = chrome.runtime.getURL("").replace(/\/$/, "");
    let embedToken = "";
    try {
      const tokRes = await chrome.runtime.sendMessage({
        type: "embedToken",
        seriesId: Number(state.seriesId),
        parentOrigin,
      });
      if (tokRes && tokRes.ok && tokRes.embed_token) embedToken = tokRes.embed_token;
    } catch {
      /* ignore */
    }
    const url = new URL(base + "/companion/embed");
    url.searchParams.set("series_id", String(state.seriesId));
    url.searchParams.set("parent_origin", parentOrigin);
    url.searchParams.set("top_origin", location.origin);
    if (embedToken) url.searchParams.set("embed_token", embedToken);
    const finalUrl = url.toString();
    if (needsWindow) {
      // Keep opener so Super Review can focus Kavita and window.close() itself
      // when the review finishes (noopener would block both).
      if (reviewWin && !reviewWin.closed) {
        try {
          reviewWin.location.replace(finalUrl);
          reviewWin.focus();
        } catch {
          reviewWin = window.open(finalUrl, "_blank");
        }
      } else {
        showToast(t("toastMixedContentTab"));
        reviewWin = window.open(finalUrl, "_blank");
      }
      // Le pont n'accepte un `mk:mr-done` que de CETTE fenêtre : sans cette
      // référence, la branche « fenêtre dédiée » ne vérifiait ni l'origine ni
      // l'émetteur, alors que la doc affirmait le contraire.
      if (typeof window.__mkCompanionRememberReviewWindow === "function") {
        window.__mkCompanionRememberReviewWindow(reviewWin);
      }
      return;
    }
    if (typeof window.__mkCompanionOpenMr === "function") {
      window.__mkCompanionOpenMr({
        url: finalUrl,
        metaOrigin: originOf(base),
        seriesId: Number(state.seriesId),
        cacheBust: !(settings && settings.cacheBustOnConfirm === false),
        labels: {
          blocked: t("mrEmbedBlocked"),
          openTab: t("mrOpenInTab"),
          close: t("close"),
          timeout: t("toastMrTimeout"),
          login: t("toastNeedMetaLogin"),
        },
      });
    }
  }

  /**
   * Demande confirmation avant un geste qui écrit sans rien montrer.
   *
   * Dans le shadow root, et non via `window.confirm` : une boîte du navigateur
   * s'annonce au nom de Kavita, pas au nôtre — on demanderait à l'utilisateur
   * d'autoriser une écriture au nom d'un site qui n'en est pas l'auteur.
   *
   * Rend `"go"`, `"review"` (l'utilisateur préfère voir d'abord) ou `"cancel"`.
   */
  function confirmBlindWrite() {
    return new Promise((resolve) => {
      const { t, createOverlayLayer } = shell();
      const layer = createOverlayLayer("confirm", () => resolve("cancel"));
      if (!layer) {
        resolve("go");
        return;
      }
      let settled = false;
      const answer = (value) => {
        if (settled) return;
        settled = true;
        resolve(value);
        layer.destroy();
      };

      const card = document.createElement("div");
      card.className = "mk-confirm";
      const text = document.createElement("p");
      text.textContent = t("confirmAutoBody");

      const row = document.createElement("div");
      row.className = "mk-row";
      const go = document.createElement("button");
      go.type = "button";
      go.className = "mk-btn mk-btn--warn";
      go.textContent = t("confirmGo");
      go.addEventListener("click", () => answer("go"));

      const review = document.createElement("button");
      review.type = "button";
      review.className = "mk-btn mk-btn--ghost";
      review.textContent = t("confirmAutoSeeFirst");
      review.addEventListener("click", () => answer("review"));

      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.className = "mk-btn mk-btn--ghost";
      cancel.textContent = t("confirmCancel");
      cancel.addEventListener("click", () => answer("cancel"));

      row.append(go, review, cancel);
      card.append(text, row);
      layer.node.className = "mk-layer mk-layer--confirm";
      layer.node.appendChild(card);
      layer.node.addEventListener("click", (e) => {
        if (e.target === layer.node) answer("cancel");
      });
      go.focus?.();
    });
  }

  /**
   * Ouvre une page MetaKavita dans un onglet, `$1$` remplacé par la série.
   *
   * `settings.metaBaseUrl` est déjà normalisée en stockage : rien à calculer,
   * donc rien à attendre — le `window.open` reste dans le geste de clic.
   */
  function openMetaPage(pathTemplate) {
    const { state, t, showToast } = shell();
    const base = String((state.settings && state.settings.metaBaseUrl) || "");
    if (!base) {
      showToast(t("toastNeedConfig"), true);
      config().open();
      return;
    }
    if (!state.seriesId) {
      showToast(t("toastNeedSeriesPage"), true);
      return;
    }
    menu().setMenuOpen(false);
    window.open(base + pathTemplate.replace("$1$", String(state.seriesId)), "_blank", "noopener");
  }

  /**
   * INDICE seulement : le nom fait foi côté serveur, qui l'obtient de Kavita.
   * Celui-ci ne sert que de texte d'attente dans le champ, et de repli quand
   * MetaKavita n'arrive pas à joindre Kavita.
   */
  function seriesNameGuess() {
    const h1 = document.querySelector("h1, .series-name, app-series-detail h4");
    if (h1 && h1.textContent) return h1.textContent.trim();
    const title = (document.title || "").split("|")[0].trim();
    return title || "#" + shell().state.seriesId;
  }

  async function openCover() {
    const { state, t, showToast } = shell();
    if (!state.settings || !state.settings.metaBaseUrl) {
      showToast(t("toastNeedConfig"), true);
      config().open();
      return;
    }
    if (!state.seriesId) {
      showToast(t("toastNeedSeriesPage"), true);
      return;
    }
    config().close();
    menu().setMenuOpen(false);
    if (typeof window.__mkCompanionOpenCover === "function") {
      window.__mkCompanionOpenCover({
        seriesId: Number(state.seriesId),
        seriesName: seriesNameGuess(),
        labels: {
          title: t("coverTitle"),
          search: t("coverSearch"),
          searching: t("coverSearching"),
          empty: t("coverEmpty"),
          close: t("close"),
          applied: t("coverApplied"),
          fail: t("coverApplyFail"),
          previewFail: t("coverPreviewFail"),
          previewLogin: t("coverPreviewLogin"),
          count: t("coverCount"),
          needConfig: t("toastNeedConfig"),
        },
      });
    }
  }

  function wire(els) {
    // Atelier et fiche MetaKavita : de simples navigations de premier niveau.
    // Le cookie de session MetaKavita part avec (SameSite=Lax), donc aucune
    // API, aucun jeton, rien à émettre.
    els.btnWorkshop.addEventListener("click", () => openMetaPage("/series/$1$/volumes"));
    els.btnMeta.addEventListener("click", () => openMetaPage("/?series=$1$"));

    els.btnSuper.addEventListener("click", async () => {
      els.btnSuper.disabled = true;
      try {
        const ok = await runWebhook({ force: true, super_review: true });
        if (ok) await openMr();
      } finally {
        els.btnSuper.disabled = false;
      }
    });

    els.btnAuto.addEventListener("click", async () => {
      els.btnAuto.disabled = true;
      try {
        // Auto écrit dans Kavita sans rien montrer d'abord. En mode expert
        // c'est le geste attendu ; en mode simplifié, on demande — et on offre
        // la sortie utile : voir avant d'écrire.
        if (shell().state.uiMode !== "expert") {
          menu().setMenuOpen(false);
          const answer = await confirmBlindWrite();
          if (answer === "cancel") return;
          if (answer === "review") {
            const started = await runWebhook({ force: true, super_review: true });
            if (started) await openMr();
            return;
          }
        }
        const ok = await runWebhook({ force: true, auto: true });
        if (ok) {
          menu().setMenuOpen(false);
          shell().showToast(shell().t("toastQueued"));
        }
      } finally {
        els.btnAuto.disabled = false;
      }
    });

    els.btnCover.addEventListener("click", async () => {
      els.btnCover.disabled = true;
      try {
        await openCover();
      } finally {
        els.btnCover.disabled = false;
      }
    });
  }

  window.__mkCompanionSeriesActions = {
    css,
    runWebhook,
    openMr,
    openCover,
    openMetaPage,
    confirmBlindWrite,
    wire,
  };
})();
