/**
 * Le panneau de réglages : son gabarit, ses champs, ses trois gestes.
 *
 * **Le jeton webhook n'atterrit dans le DOM que pendant que le panneau est
 * ouvert.** Il délivre des jetons d'embed pour n'importe quelle série, et cette
 * interface vit dans la page Kavita : le monde isolé protège nos variables, pas
 * les nœuds que nous insérons. D'où le shadow root FERMÉ (`page-ui.js`) et le
 * champ vidé à la fermeture.
 */
(function () {
  "use strict";

  if (window.__mkCompanionUiConfig) return;

  // Lus DANS les callbacks, jamais au chargement : voir la règle de couplage.
  const shell = () => window.__mkCompanionUiShell;
  const menu = () => window.__mkCompanionFabMenu;
  const rings = () => window.__mkCompanionFabRings;

  function css() {
    return `
    .panel {
      position: fixed; right: 20px; bottom: 88px; width: min(320px, calc(100vw - 32px));
      max-height: min(58vh, 420px); overflow: auto; display: none; pointer-events: auto;
      background: rgba(30,41,59,.92); -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px);
      border: 1px solid rgba(148,163,184,.28); border-radius: 16px; padding: 14px;
      box-shadow: 0 18px 48px rgba(2,6,23,.55); color: #e2e8f0;
    }
    .panel.is-open { display: block; }
    .panel h2 { margin: 0 0 12px; font-size: 15px; }
    .field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; }
    .field label { font-size: 11px; color: #94a3b8; font-weight: 600; }
    .field input, .field select {
      width: 100%; padding: 8px 10px; border-radius: 8px;
      border: 1px solid rgba(148,163,184,.35); background: #0f172a; color: #e2e8f0; font: inherit;
    }
    .check { display: flex; gap: 8px; align-items: center; font-size: 12px; margin-bottom: 8px; }
    .row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
    .btn {
      border: 0; border-radius: 8px; padding: 8px 12px; font-weight: 650; cursor: pointer;
      background: #38bdf8; color: #0b1220; font-size: 12px;
    }
    .btn-secondary { background: transparent; color: #e2e8f0; border: 1px solid rgba(148,163,184,.4); }
  `;
  }

  /** Les étiquettes sont des `data-i18n` : `ui-shell.js` les remplit. */
  function html() {
    return `
      <div class="panel" id="configPanel" role="dialog">
        <h2 data-i18n="configTitle"></h2>
        <div class="field">
          <label for="metaUrl" data-i18n="configMetaUrl"></label>
          <input type="text" id="metaUrl" autocomplete="off" spellcheck="false" placeholder="http://192.168.x.x:5011">
        </div>
        <div class="field">
          <label for="token" data-i18n="configToken"></label>
          <input type="password" id="token" autocomplete="off" spellcheck="false">
        </div>
        <label class="check"><input type="checkbox" id="showFabs" checked> <span data-i18n="configShowFabs"></span></label>
        <label class="check"><input type="checkbox" id="cacheBust" checked> <span data-i18n="configCacheBust"></span></label>
        <div class="field">
          <label for="uiMode" data-i18n="configMode"></label>
          <select id="uiMode">
            <option value="simple" data-i18n="configModeSimple"></option>
            <option value="expert" data-i18n="configModeExpert"></option>
          </select>
        </div>
        <div class="field">
          <label for="uiLang" data-i18n="configLang"></label>
          <select id="uiLang">
            <option value="auto" data-i18n="configLangAuto"></option>
            <option value="fr" data-i18n="configLangFr"></option>
            <option value="en" data-i18n="configLangEn"></option>
          </select>
        </div>
        <div class="row">
          <button type="button" class="btn" id="btnSave" data-i18n="configSave"></button>
          <button type="button" class="btn btn-secondary" id="btnTest" data-i18n="configTest"></button>
          <button type="button" class="btn btn-secondary" id="btnEnableSite" data-i18n="configEnableSite"></button>
          <button type="button" class="btn btn-secondary" id="btnCloseConfig" data-i18n="close"></button>
        </div>
      </div>
    `;
  }

  function collect(shadow) {
    return {
      configPanel: shadow.getElementById("configPanel"),
      metaUrl: shadow.getElementById("metaUrl"),
      token: shadow.getElementById("token"),
      showFabs: shadow.getElementById("showFabs"),
      cacheBust: shadow.getElementById("cacheBust"),
      uiLang: shadow.getElementById("uiLang"),
      uiMode: shadow.getElementById("uiMode"),
      btnSave: shadow.getElementById("btnSave"),
      btnTest: shadow.getElementById("btnTest"),
      btnEnableSite: shadow.getElementById("btnEnableSite"),
      btnCloseConfig: shadow.getElementById("btnCloseConfig"),
    };
  }

  function isOpen() {
    const panel = shell().state.els.configPanel;
    return !!(panel && panel.classList.contains("is-open"));
  }

  function open() {
    const { state, uiAlive } = shell();
    if (!uiAlive()) return;
    menu().setMenuOpen(false);
    fillForm({ includeToken: true });
    state.els.configPanel.classList.add("is-open");
  }

  function close() {
    const els = shell().state.els;
    if (!els.configPanel) return;
    els.configPanel.classList.remove("is-open");
    if (els.token) els.token.value = "";
  }

  /**
   * The webhook token only lands in the DOM while the panel is open. It grants
   * embed tokens for any series, and this UI lives inside the Kavita page: the
   * isolated world keeps our variables out of reach, not the nodes we insert.
   */
  function fillForm(opts) {
    const state = shell().state;
    const els = state.els;
    const settings = state.settings;
    if (!els.metaUrl || !els.token || !els.showFabs || !els.cacheBust || !els.uiLang) return;
    els.metaUrl.value = (settings && settings.metaBaseUrl) || "";
    if (opts && opts.includeToken) {
      els.token.value = (settings && settings.webhookToken) || "";
    }
    els.showFabs.checked = !settings || settings.showActionFabs !== false;
    els.cacheBust.checked = !settings || settings.cacheBustOnConfirm !== false;
    els.uiLang.value = (settings && settings.uiLang) || "auto";
    // Le champ montre le mode EFFECTIF, y compris quand il est déduit : laisser
    // le sélecteur vide sur une valeur non choisie ne dirait rien à personne.
    els.uiMode.value = state.uiMode;
  }

  /** Réglages, langue résolue et table de traductions, en un seul aller-retour. */
  async function reload() {
    const state = shell().state;
    const res = await chrome.runtime.sendMessage({ type: "uiBootstrap" });
    state.settings = (res && res.settings) || {};
    if (res && res.strings) state.strings = res.strings;
    if (res && res.uiMode) state.uiMode = res.uiMode;
    applyAllLabels();
    fillForm({ includeToken: isOpen() });
    rings().refresh();
  }

  /** Les étiquettes des boutons (mode) puis celles du gabarit (`data-i18n`). */
  function applyAllLabels() {
    menu().applyLabels();
    shell().applyMarkupLabels();
  }

  /**
   * Normalisation d'une URL SAISIE, faite par le service worker.
   *
   * Ce fichier portait une copie de `normalizeBaseUrl`, `tokenFromPastedUrl`,
   * `originFromUrl` et `isMetaKavitaUrl` — quatre fonctions qu'aucun test ne
   * comparait à leur original, contrairement à la table de traductions. Tous
   * les appelants sont des gestionnaires `async` : l'aller-retour est gratuit.
   */
  async function urlInfo(url, extra) {
    try {
      const res = await chrome.runtime.sendMessage({ type: "urlInfo", url, ...(extra || {}) });
      if (res && res.ok) return res;
    } catch {
      /* extension rechargée */
    }
    return { base: "", origin: "", token: "", isMeta: false };
  }

  // chrome.permissions is NOT available in content scripts — always go via SW.
  async function hasHostPermission(origin) {
    if (!origin) return false;
    try {
      const res = await chrome.runtime.sendMessage({ type: "hasHostPermission", origin });
      return !!(res && res.granted);
    } catch {
      return false;
    }
  }

  async function requestHostPermission(origin) {
    if (!origin) return false;
    if (await hasHostPermission(origin)) return true;
    try {
      const res = await chrome.runtime.sendMessage({ type: "requestHostPermission", origin });
      return !!(res && res.granted);
    } catch {
      return false;
    }
  }

  function wire(els) {
    els.btnConfig.addEventListener("click", () => {
      if (!shell().uiAlive()) return;
      menu().setMenuOpen(false);
      if (isOpen()) close();
      else open();
    });
    els.btnCloseConfig.addEventListener("click", close);

    els.btnSave.addEventListener("click", async () => {
      const { state, t, showToast } = shell();
      const typed = await urlInfo(els.metaUrl.value);
      const partial = {
        metaBaseUrl: els.metaUrl.value,
        webhookToken: (els.token.value || typed.token).trim(),
        showActionFabs: els.showFabs.checked,
        cacheBustOnConfirm: els.cacheBust.checked,
        uiLang: els.uiLang.value,
        uiMode: els.uiMode.value,
      };
      if (partial.webhookToken && !els.token.value) els.token.value = partial.webhookToken;
      const metaOrigin = typed.origin;
      const res = await chrome.runtime.sendMessage({ type: "saveSettings", settings: partial });
      if (!res || !res.ok) {
        showToast(t("toastTestFail"), true);
        return;
      }
      state.settings = res.settings;
      // La langue a pu changer : redemander la table plutôt que la déduire.
      await reload();
      applyAllLabels();
      rings().refresh();
      showToast(t("toastSaved"));
      if (metaOrigin && res.permissionOk === false) {
        const granted = await requestHostPermission(metaOrigin);
        showToast(granted ? t("toastSaved") : t("toastUsePopupForPermission"), !granted);
      }
    });

    els.btnTest.addEventListener("click", async () => {
      const { state, t, showToast } = shell();
      const settings = state.settings;
      const typedToken = (els.token.value || "").trim();
      const typed = await urlInfo(els.metaUrl.value);
      const webhookToken =
        typedToken || typed.token || ((settings && settings.webhookToken) || "").trim();
      if (!els.token.value && webhookToken) els.token.value = webhookToken;
      const trial = { metaBaseUrl: els.metaUrl.value, webhookToken };
      if (!typed.base) {
        showToast(t("toastTestFailNoUrl"), true);
        return;
      }
      if (!webhookToken) {
        showToast(t("toastTestFailNoToken"), true);
        return;
      }
      await chrome.runtime.sendMessage({ type: "saveSettings", settings: trial });
      const metaOrigin = typed.origin;
      if (metaOrigin && !(await hasHostPermission(metaOrigin))) {
        const granted = await requestHostPermission(metaOrigin);
        if (!granted) {
          showToast(t("toastUsePopupForPermission"), true);
          return;
        }
      }
      const res = await chrome.runtime.sendMessage({ type: "testConnection", settings: trial });
      const result = res && res.result;
      const reason = result && result.reason;
      const version = (result && result.server && result.server.version) || "";
      if (result && result.ok) {
        showToast(version ? t("toastTestOkVersion").replace("$1$", version) : t("toastTestOk"));
      }
      else if (reason === "permission") showToast(t("toastUsePopupForPermission"), true);
      else if (reason === "no_url") showToast(t("toastTestFailNoUrl"), true);
      else if (reason === "no_token" || reason === "config") showToast(t("toastTestFailNoToken"), true);
      else if (reason === "token") showToast(t("toastTestFailToken"), true);
      else if (reason === "healthz") showToast(t("toastTestFailHealth"), true);
      else if (reason === "network") showToast(t("toastTestFailNetwork"), true);
      else if (reason === "unexpected") {
        showToast(t("toastTestFailUnexpected").replace("$1$", String(result.status || "?")), true);
      } else showToast(t("toastTestFail"), true);
    });

    els.btnEnableSite.addEventListener("click", async () => {
      const { state, t, showToast } = shell();
      const origin = location.origin;
      const here = await urlInfo(location.href, { pageUrl: location.href });
      if (here.isMeta) {
        showToast(t("toastMetaIsNotKavita"), true);
        return;
      }
      // Already injected here ⇒ site is usable; persist it without chrome.permissions
      // (unavailable in content scripts — was causing a false "Permission denied").
      const already = (state.settings.kavitaOrigins || []).map((o) =>
        String(o).replace(/\/+$/, "")
      );
      const clean = String(origin).replace(/\/+$/, "");
      if (already.includes(clean)) {
        showToast(t("toastSiteAlreadyEnabled"));
        return;
      }
      const res = await chrome.runtime.sendMessage({
        type: "enableKavitaOrigin",
        origin,
        pageUrl: location.href,
      });
      if (res && res.ok) {
        state.settings =
          (await chrome.runtime.sendMessage({ type: "getSettings" })).settings || state.settings;
        showToast(t("toastSiteEnabled"));
      } else {
        showToast(t("toastEnableFail"), true);
      }
    });
  }

  window.__mkCompanionUiConfig = {
    css,
    html,
    collect,
    isOpen,
    open,
    close,
    fillForm,
    reload,
    wire,
  };
})();
