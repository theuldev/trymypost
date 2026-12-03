const elements = {
  profileDot: document.getElementById("profile-dot"),
  profileTitle: document.getElementById("profile-title"),
  profileDetail: document.getElementById("profile-detail"),
  refreshProfile: document.getElementById("refresh-profile"),
  themeToggle: document.getElementById("theme-toggle"),
  closePanel: document.getElementById("close-panel"),
  themeIconSun: document.getElementById("theme-icon-sun"),
  themeIconMoon: document.getElementById("theme-icon-moon"),
  desktopConnection: document.getElementById("desktop-connection"),
  signinCard: document.getElementById("signin-card"),
  signinForm: document.getElementById("signin-form"),
  apiBase: document.getElementById("api-base"),
  signinEmail: document.getElementById("signin-email"),
  signinPassword: document.getElementById("signin-password"),
  signinError: document.getElementById("signin-error"),
  signinSubmit: document.getElementById("signin-submit"),
  signOut: document.getElementById("sign-out"),
  accountEmail: document.getElementById("account-email"),
  tabTitle: document.getElementById("tab-title"),
  tabSite: document.getElementById("tab-site"),
  scanFields: document.getElementById("scan-fields"),
  reviewSection: document.getElementById("review-section"),
  candidateCount: document.getElementById("candidate-count"),
  candidateList: document.getElementById("candidate-list"),
  selectionSummary: document.getElementById("selection-summary"),
  fillActions: document.getElementById("fill-actions"),
  suggestionsSection: document.getElementById("suggestions-section"),
  generateSuggestions: document.getElementById("generate-suggestions"),
  scanNote: document.getElementById("scan-note"),
  selectAll: document.getElementById("select-all"),
  clearSelection: document.getElementById("clear-selection"),
  fillSelected: document.getElementById("fill-selected"),
  emptyState: document.getElementById("empty-state"),
  emptyTitle: document.getElementById("empty-title"),
  emptyDetail: document.getElementById("empty-detail"),
  progressCard: document.getElementById("progress-card"),
  progressLabel: document.getElementById("progress-label"),
  resultCard: document.getElementById("result-card"),
  resultTitle: document.getElementById("result-title"),
  resultDiagnostics: document.getElementById("result-diagnostics"),
  resultDetail: document.getElementById("result-detail"),
  resultError: document.getElementById("result-error"),
  resultDiagnostic: document.getElementById("result-diagnostic"),
};

const progressLabels = {
  checking_tab: "Conferindo a página ativa…",
  injecting_script: "Preparando a leitura do formulário…",
  waiting_for_page: "Aguardando resposta da página…",
  page_message_received: "A página recebeu o pedido…",
  generating_suggestions: "Gerando sugestões com base no currículo…",
  filling_field: "Preenchendo: ",
};

const errorLabels = {
  panel_not_authorized: "Abra o painel pelo ícone do TryMyPost na barra do navegador.",
  extension_reload_required: "Recarregue a extensão TryMyPost em chrome://extensions ou brave://extensions e tente novamente.",
  active_tab_unsupported: "Abra uma página HTTP ou HTTPS de candidatura no navegador.",
  application_link_missing_vacancy: "Esse link do Pandapé está sem o identificador da vaga. Volte ao anúncio e abra a candidatura pelo botão da vaga; o endereço deve incluir o código, como /ApplyCT/3898584.",
  profile_unavailable: "Perfil indisponível. Preencha seu perfil de candidato no TryMyPost e escolha Atualizar perfil.",
  resume_unavailable: "Não foi possível carregar o currículo. Confira o arquivo no perfil do TryMyPost e atualize o perfil na extensão.",
  profile_cache_failed: "Não foi possível guardar o perfil nesta sessão. Tente atualizar novamente.",
  autofill_busy: "Já existe uma operação de preenchimento em andamento.",
  scan_required: "Identifique os campos antes de preencher.",
  scan_page_changed: "A aba ou página mudou desde a identificação. Identifique os campos novamente.",
  no_fields_selected: "Marque pelo menos um campo para preencher.",
  invalid_field_selection: "A seleção mudou. Identifique os campos novamente.",
  page_unavailable: "Não foi possível acessar esta página. Atualize-a e identifique os campos novamente.",
  page_timeout: "A página não respondeu. Ela pode ter navegado ou estar ocupada; atualize e tente novamente.",
  preview_expired: "A prévia expirou. Identifique os campos novamente.",
  page_fill_failed: "A página recusou o preenchimento. Confira os campos manualmente.",
  operation_failed: "A extensão não recebeu uma resposta válida. Recarregue-a e tente novamente.",
  not_signed_in: "Entre na sua conta do TryMyPost para continuar.",
  api_unreachable: "Não foi possível falar com o servidor do TryMyPost. Confira o endereço e a conexão.",
  invalid_api_url: "Endereço do servidor inválido. Use https:// (ou http://localhost para testes).",
  invalid_credentials: "E-mail ou senha incorretos.",
  too_many_attempts: "Muitas tentativas. Aguarde alguns minutos.",
  sign_in_failed: "Não foi possível entrar. Tente novamente.",
  suggestions_unavailable: "Não foi possível gerar sugestões. Confira o provedor de IA nas configurações do TryMyPost e tente novamente.",
  provider_missing_credentials: "Configure a chave e o modelo de IA nas configurações do TryMyPost.",
};

let snapshot = {
  status: {},
  profile: { available: false, syncing: false },
  activeTab: null,
  scan: null,
  lastResult: null,
  selectedIds: [],
  progress: { stage: "idle" },
};
let busyOperation = null;
let selectionRevision = 0;
let activeTheme = "dark";
let panelAuthorized = false;
const panelToken = new URLSearchParams(location.hash.slice(1)).get("panel") || "";

const THEME_STORAGE_KEY = "tryMyPostPopupTheme";

function isBusy() {
  return Boolean(busyOperation || snapshot?.busy);
}

function send(type, payload = {}) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage({ type, ...payload, panelToken }, (response) => {
      const error = chrome.runtime.lastError;
      if (error) {
        const diagnostic = safeDiagnostic(error.message);
        const normalized = error.message.toLowerCase();
        const code = normalized.includes("receiving end does not exist")
          || normalized.includes("could not establish connection")
          || normalized.includes("message port closed before a response")
          ? "extension_reload_required"
          : "operation_failed";
        resolve({ ok: false, error: code, diagnostic });
        return;
      }
      resolve(response || { ok: false, error: "operation_failed" });
    });
  });
}

function safeDiagnostic(value) {
  if (typeof value !== "string") return "";
  return value
    .replace(/https?:\/\/[^\s"']+/gi, "[página]")
    .replace(/\s+/g, " ")
    .slice(0, 160);
}

function setTheme(theme) {
  activeTheme = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = activeTheme;
  elements.themeIconSun.hidden = activeTheme !== "dark";
  elements.themeIconMoon.hidden = activeTheme !== "light";
  elements.themeToggle.setAttribute("aria-label", activeTheme === "dark" ? "Usar tema claro" : "Usar tema escuro");
  if (window.parent !== window) window.parent.postMessage({ type: "TRYMYPOST_PANEL_THEME", theme: activeTheme }, "*");
}

function closePanel() {
  // Only lifecycle/theme messages cross the frame boundary, never profile data.
  if (window.parent !== window) window.parent.postMessage({ type: "TRYMYPOST_CLOSE_PANEL" }, "*");
}

elements.closePanel.addEventListener("click", closePanel);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    closePanel();
  }
});

async function loadTheme() {
  try {
    const values = await chrome.storage.local.get(THEME_STORAGE_KEY);
    setTheme(values[THEME_STORAGE_KEY]);
  } catch {
    setTheme("dark");
  }
}

function formatTime(timestamp) {
  if (!timestamp) return "";
  try {
    return new Intl.DateTimeFormat("pt-BR", { hour: "2-digit", minute: "2-digit" }).format(new Date(timestamp));
  } catch {
    return "";
  }
}

function errorLabel(error) {
  if (!error) return "";
  if (errorLabels[error]) return errorLabels[error];
  const code = String(error).replace(/[^a-z0-9_.-]/gi, " ").trim().slice(0, 48);
  return `Falha da extensão${code ? ` (${code})` : ""}. Recarregue TryMyPost na página de extensões e tente novamente.`;
}

function isSupportedTab(tab) {
  return /^https?:\/\//i.test(tab?.url || "");
}

function renderConnection(status = snapshot?.status) {
  const signedOut = status?.connection === "signed_out";
  const connected = status?.connection === "connected";
  elements.desktopConnection.textContent = signedOut ? "Sem login" : connected ? "Servidor conectado" : "Servidor offline";
  elements.desktopConnection.dataset.state = connected ? "connected" : "disconnected";
  document.querySelector(".panel").dataset.signedOut = String(signedOut);
  elements.signinCard.hidden = !signedOut;
  if (signedOut && !elements.apiBase.value) elements.apiBase.value = status?.account?.apiBase || "";
  elements.accountEmail.textContent = status?.account?.email || "";
  if (typeof status?.profileAvailable === "boolean") snapshot.profile.available = status.profileAvailable;
  if (typeof status?.profileSyncedAt === "number" || status?.profileSyncedAt === null) {
    snapshot.profile.syncedAt = status.profileSyncedAt;
  }
  if (typeof status?.profileSyncing === "boolean") snapshot.profile.syncing = status.profileSyncing;
  renderProfile();
}

function renderProfile() {
  const profile = snapshot?.profile || { available: false, syncing: false };
  elements.profileDot.dataset.state = profile.available ? "ready" : profile.syncing ? "" : "missing";
  elements.refreshProfile.disabled = Boolean(profile.syncing || busyOperation === "profile");
  elements.refreshProfile.textContent = profile.syncing || busyOperation === "profile" ? "Sincronizando…" : "Atualizar perfil";
  if (profile.available) {
    elements.profileTitle.textContent = "Perfil pronto para preencher";
    const time = formatTime(profile.syncedAt);
    elements.profileDetail.textContent = `Sincronizado${time ? ` às ${time}` : ""} nesta sessão.`;
  } else if (profile.syncing || busyOperation === "profile") {
    elements.profileTitle.textContent = "Sincronizando perfil…";
    elements.profileDetail.textContent = "Buscando os dados da sua conta no TryMyPost.";
  } else {
    elements.profileTitle.textContent = "Perfil ainda não sincronizado";
    elements.profileDetail.textContent = "Escolha Atualizar perfil para carregar seus dados do TryMyPost.";
  }
}

function renderTab() {
  const tab = snapshot?.activeTab;
  if (!tab) {
    elements.tabTitle.textContent = "Nenhuma aba ativa identificada";
    elements.tabSite.textContent = "";
    return;
  }
  elements.tabTitle.textContent = tab.title || "Página sem título";
  try {
    const url = new URL(tab.url);
    elements.tabSite.textContent = isSupportedTab(tab) ? url.hostname : "Abra uma página HTTP ou HTTPS";
  } catch {
    elements.tabSite.textContent = "Abra uma página HTTP ou HTTPS";
  }
}

function renderCandidates() {
  const scan = snapshot?.scan;
  const candidates = scan?.candidates || [];
  const selected = new Set(snapshot?.selectedIds || []);
  const hasScan = Boolean(scan);
  elements.reviewSection.hidden = !hasScan || candidates.length === 0;
  elements.fillActions.hidden = elements.reviewSection.hidden;
  elements.suggestionsSection.hidden = !candidates.some((candidate) => candidate.field === "question");
  elements.emptyState.hidden = !hasScan || candidates.length > 0;
  const missingProfileFields = [...new Set((scan?.skipped || [])
    .filter((item) => item.endsWith(":profile_value_missing"))
    .map((item) => item.slice(0, -":profile_value_missing".length)))];
  if (missingProfileFields.length > 0) {
    const fieldLabels = {
      email: "e-mail",
      phone: "telefone",
      "postal code": "CEP",
      resume: "arquivo do currículo",
      tel: "telefone",
      "full name": "nome completo",
      "first name": "nome",
      "given name": "nome",
      "last name": "sobrenome",
      "family name": "sobrenome",
      city: "cidade",
      state: "estado",
      country: "país",
      "desired position": "cargo desejado",
      "job title": "cargo desejado",
      "minimum salary": "pretensão salarial mínima",
      "maximum salary": "pretensão salarial máxima",
      "salary min": "pretensão salarial mínima",
      "salary max": "pretensão salarial máxima",
      "salary expectation": "pretensão salarial",
      salary: "pretensão salarial",
      availability: "disponibilidade",
      "work mode": "modalidade de trabalho",
      linkedin: "LinkedIn",
      github: "GitHub",
      portfolio: "portfólio",
    };
    const labels = [...new Set(missingProfileFields.map((field) => fieldLabels[field] || field))];
    elements.emptyTitle.textContent = labels.length === 1
      ? "Campo reconhecido, mas falta dado no perfil"
      : "Campos reconhecidos, mas faltam dados no perfil";
    const joinedLabels = labels.length > 1 ? `${labels.slice(0, -1).join(", ")} e ${labels.at(-1)}` : labels[0];
    elements.emptyDetail.textContent = labels.length === 1
      ? `O campo “${joinedLabels}” não tem valor no perfil sincronizado. Preencha-o manualmente nesta candidatura.`
      : `Os campos “${joinedLabels}” não têm valores no perfil sincronizado. Preencha-os manualmente nesta candidatura.`;
  } else {
    elements.emptyTitle.textContent = "Nenhum campo compatível encontrado";
    elements.emptyDetail.textContent = "Verifique se a página está carregada e se há dados correspondentes no seu perfil.";
  }
  elements.candidateCount.textContent = String(candidates.length);
  elements.candidateList.replaceChildren();

  for (const candidate of candidates) {
    const row = document.createElement("div");
    row.className = "candidate-row";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = selected.has(candidate.id);
    checkbox.disabled = isBusy() || (candidate.field === "question" && !candidate.value);
    checkbox.dataset.fieldId = candidate.id;
    checkbox.id = `candidate-${candidate.id}`;
    checkbox.setAttribute("aria-label", `Preencher ${candidate.label}`);
    const copy = document.createElement("span");
    copy.className = "candidate-copy";
    const label = document.createElement("label");
    label.htmlFor = checkbox.id;
    label.className = "candidate-label";
    label.textContent = candidate.label;
    const value = document.createElement("span");
    value.className = "candidate-value";
    if (candidate.field === "question") {
      let editor;
      if (["radio", "select"].includes(candidate.type) && candidate.options?.length) {
        editor = document.createElement("select");
        const blank = document.createElement("option"); blank.value = ""; blank.textContent = "Responda ou gere uma sugestão"; editor.append(blank);
        for (const option of candidate.options) { const item = document.createElement("option"); item.value = option; item.textContent = option; editor.append(item); }
      } else {
        editor = document.createElement("textarea"); editor.rows = 2;
        editor.placeholder = candidate.type === "checkbox"
          ? "Uma opção por linha"
          : candidate.options?.length ? `Opções: ${candidate.options.join(", ")}` : "Escreva sua resposta ou gere uma sugestão";
      }
      editor.className = "candidate-answer";
      editor.setAttribute("aria-label", `Resposta: ${candidate.label}`);
      editor.value = candidate.value || "";
      editor.disabled = isBusy();
      const hint = document.createElement("small");
      hint.textContent = "Escreva uma resposta ou gere uma sugestão para habilitar a seleção.";
      hint.hidden = Boolean(candidate.value);
      const updateAnswer = async () => {
        const currentCandidate = snapshot?.scan?.candidates?.find((item) => item.id === candidate.id);
        if (!currentCandidate || isBusy()) return;
        const value = editor.value.trim();
        if (currentCandidate.value === value) return;
        currentCandidate.value = value;
        hint.hidden = Boolean(value);
        renderSelectionControls();
        const response = await send("TRYMYPOST_UPDATE_ANSWER", { id: candidate.id, value: currentCandidate.value });
        if (!response.ok) showTransientError(response.error, response.diagnostic);
      };
      editor.addEventListener("input", updateAnswer);
      editor.addEventListener("change", updateAnswer);
      value.append(editor, hint);
    } else value.textContent = candidate.value;
    copy.append(label, value);
    row.append(checkbox, copy);
    row.addEventListener("click", (event) => {
      if (event.target.closest("input, textarea, select, option, label, button, a")) return;
      checkbox.click();
    });
    checkbox.addEventListener("change", () => {
      const next = new Set(snapshot?.selectedIds || []);
      if (checkbox.checked) next.add(candidate.id);
      else next.delete(candidate.id);
      persistSelection([...next]);
    });
    elements.candidateList.append(row);
  }

  const skipped = scan?.skipped || [];
  elements.scanNote.textContent = skipped.some((item) => item === "resume:profile_value_missing")
    ? "Selecione o PDF ou DOCX em Currículo para anexar às candidaturas no perfil do TryMyPost e atualize o perfil na extensão."
    : "";
  renderSelectionControls();
}

function renderSelectionControls() {
  const candidates = snapshot?.scan?.candidates || [];
  const selected = new Set(snapshot?.selectedIds || []);
  const selectable = candidates.filter((candidate) => Boolean(candidate.value));
  const count = selectable.filter((candidate) => selected.has(candidate.id)).length;
  const busy = isBusy();
  elements.selectAll.disabled = busy || selectable.length === 0 || count === selectable.length;
  elements.clearSelection.disabled = busy || selected.size === 0;
  elements.fillSelected.disabled = busy || count === 0;
  elements.fillSelected.textContent = busyOperation === "fill" ? "Preenchendo…"
    : count ? `Preencher ${count} ${count === 1 ? "campo" : "campos"}` : "Selecione os campos";
  elements.selectionSummary.textContent = count ? `${count} de ${candidates.length} selecionados` : "Nenhum campo selecionado";
  elements.generateSuggestions.disabled = busy || !candidates.some((candidate) => candidate.field === "question");
  for (const checkbox of elements.candidateList.querySelectorAll("input[data-field-id]")) {
    const candidate = candidates.find((item) => item.id === checkbox.dataset.fieldId);
    checkbox.disabled = busy || (candidate?.field === "question" && !candidate.value);
  }
  for (const editor of elements.candidateList.querySelectorAll("textarea, select")) {
    editor.disabled = busy;
  }
}

function renderProgress() {
  const progress = snapshot?.progress || {};
  const stage = progress.stage || "idle";
  const active = ["checking_tab", "injecting_script", "waiting_for_page", "page_message_received", "filling_field", "generating_suggestions"].includes(stage);
  elements.progressCard.hidden = !active;
  elements.progressCard.dataset.running = String(active);
  const label = progressLabels[stage] || "";
  elements.progressLabel.textContent = stage === "filling_field" && progress.field
    ? `${label}${progress.field}`
    : label;
}

function renderResult() {
  const result = snapshot?.lastResult;
  elements.resultDiagnostics.hidden = true;
  if (!result) {
    const progress = snapshot?.progress;
    const progressBelongsToTab = progress?.tabId == null || progress.tabId === snapshot?.activeTab?.id;
    const progressError = progress?.stage === "page_error" && progressBelongsToTab ? progress.error : null;
    elements.resultCard.hidden = !progressError;
    elements.resultCard.dataset.state = "error";
    elements.resultTitle.textContent = "Não foi possível continuar";
    elements.resultDetail.textContent = "";
    elements.resultError.textContent = errorLabel(progressError);
    elements.resultDiagnostic.textContent = progressError ? safeDiagnostic(progress.diagnostic) : "";
    elements.resultDiagnostics.hidden = !elements.resultDiagnostic.textContent;
    return;
  }
  elements.resultCard.hidden = false;
  const filled = result.filled?.length || 0;
  const skipped = result.skipped?.length || 0;
  elements.resultCard.dataset.state = result.error ? "error" : skipped || !filled ? "warning" : "success";
  elements.resultTitle.textContent = result.error
    ? result.kind === "scan" ? "Não foi possível identificar os campos" : filled ? "Preenchimento interrompido" : "Não foi possível preencher"
    : filled ? `${filled} ${filled === 1 ? "campo preenchido" : "campos preenchidos"}` : "Nenhum campo preenchido";
  if (result.error) {
    elements.resultDetail.textContent = result.kind === "scan"
      ? "A identificação não foi concluída."
      : filled ? `${filled} ${filled === 1 ? "campo preenchido" : "campos preenchidos"} antes da interrupção. Confira o formulário antes de tentar novamente.`
        : "Nenhum campo confirmado como preenchido. Confira o formulário e tente novamente.";
    elements.resultError.textContent = errorLabel(result.error);
    elements.resultDiagnostic.textContent = safeDiagnostic(result.diagnostic);
    elements.resultDiagnostics.hidden = !elements.resultDiagnostic.textContent;
  } else {
    elements.resultDetail.textContent = skipped
      ? `${skipped} ${skipped === 1 ? "campo precisa" : "campos precisam"} de revisão manual. Confira o formulário antes de enviar.`
      : "Confira os dados no formulário. O envio da candidatura é feito por você.";
    elements.resultError.textContent = "";
    elements.resultDiagnostic.textContent = "";
  }
}

function render() {
  renderConnection();
  renderTab();
  const ready = Boolean(isSupportedTab(snapshot?.activeTab));
  elements.scanFields.disabled = !ready || isBusy();
  const hasCandidates = Boolean(snapshot?.scan?.candidates?.length);
  document.querySelector(".panel").dataset.review = String(hasCandidates);
  elements.scanFields.classList.toggle("rescan-button", hasCandidates);
  elements.scanFields.textContent = busyOperation === "scan" ? "Identificando…" : hasCandidates ? "Identificar campos novamente" : "Identificar campos";
  renderCandidates();
  renderProgress();
  renderResult();
}

async function readSnapshot() {
  const response = await send("TRYMYPOST_GET_POPUP_STATE");
  panelAuthorized = response.ok === true;
  if (response.snapshot) snapshot = response.snapshot;
  render();
  if (!response.ok) showTransientError(response.error, response.diagnostic);
}

function showTransientError(error, diagnostic = "") {
  elements.resultCard.hidden = false;
  elements.resultCard.dataset.state = "error";
  elements.resultTitle.textContent = "Não foi possível continuar";
  elements.resultDetail.textContent = "";
  elements.resultError.textContent = errorLabel(error);
  elements.resultDiagnostic.textContent = safeDiagnostic(diagnostic);
  elements.resultDiagnostics.hidden = !elements.resultDiagnostic.textContent;
}

async function persistSelection(selectedIds) {
  if (!snapshot) return;
  const revision = ++selectionRevision;
  snapshot.selectedIds = selectedIds;
  const selected = new Set(selectedIds);
  for (const checkbox of elements.candidateList.querySelectorAll("input[data-field-id]")) {
    checkbox.checked = selected.has(checkbox.dataset.fieldId);
  }
  renderSelectionControls();
  const response = await send("TRYMYPOST_UPDATE_SELECTION", { selectedIds });
  if (revision !== selectionRevision) return;
  if (response.snapshot) snapshot = response.snapshot;
  if (!response.ok) {
    render();
    showTransientError(response.error, response.diagnostic);
  }
}

async function runOperation(operation, type, payload = {}) {
  if (snapshot?.busy && ["scan", "fill", "suggest"].includes(operation)) {
    showTransientError("autofill_busy");
    return;
  }
  busyOperation = operation;
  snapshot.progress = { stage: operation === "profile" ? "idle" : "waiting_for_page" };
  render();
  const response = await send(type, payload);
  busyOperation = null;
  if (response.snapshot) snapshot = response.snapshot;
  render();
  if (!response.ok && !(response.error && response.snapshot?.lastResult?.error === response.error)) {
    showTransientError(response.error, response.diagnostic);
  }
  if (operation === "fill") elements.resultCard.scrollIntoView({ block: "start" });
}

elements.signinForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (elements.signinSubmit.disabled) return;
  elements.signinSubmit.disabled = true;
  elements.signinError.hidden = true;
  const response = await send("TRYMYPOST_SIGN_IN", {
    apiBase: elements.apiBase.value,
    email: elements.signinEmail.value,
    password: elements.signinPassword.value,
  });
  elements.signinSubmit.disabled = false;
  if (response.ok) {
    elements.signinPassword.value = "";
    if (response.snapshot) snapshot = response.snapshot;
    render();
    return;
  }
  elements.signinError.textContent = errorLabel(response.error);
  elements.signinError.hidden = false;
});

elements.signOut.addEventListener("click", async () => {
  const response = await send("TRYMYPOST_SIGN_OUT");
  if (response.snapshot) snapshot = response.snapshot;
  render();
});

elements.refreshProfile.addEventListener("click", async () => {
  await runOperation("profile", "TRYMYPOST_REFRESH_PROFILE");
});

elements.themeToggle.addEventListener("click", async () => {
  const nextTheme = activeTheme === "dark" ? "light" : "dark";
  setTheme(nextTheme);
  try {
    await chrome.storage.local.set({ [THEME_STORAGE_KEY]: nextTheme });
  } catch {
    // Keep the current popup theme even if the browser cannot persist this preference.
  }
});

elements.scanFields.addEventListener("click", async () => {
  await runOperation("scan", "TRYMYPOST_SCAN_ACTIVE_TAB");
});
elements.generateSuggestions.addEventListener("click", async () => {
  await runOperation("suggest", "TRYMYPOST_GENERATE_SUGGESTIONS");
});

elements.selectAll.addEventListener("click", () => {
  void persistSelection((snapshot?.scan?.candidates || []).filter(({ value }) => value).map(({ id }) => id));
});

elements.clearSelection.addEventListener("click", () => {
  void persistSelection([]);
});

elements.fillSelected.addEventListener("click", async () => {
  await runOperation("fill", "TRYMYPOST_FILL_SELECTED", { selectedIds: [...(snapshot?.selectedIds || [])] });
});

chrome.runtime.onMessage.addListener((message) => {
  if (!panelAuthorized) return;
  if (message?.type === "TRYMYPOST_SCAN_INVALIDATED") {
    if (snapshot?.activeTab?.id === message.tabId) void readSnapshot();
    return;
  }
  if (message?.type !== "TRYMYPOST_STATUS_CHANGED") return;
  if (!snapshot) return;
  snapshot.status = message.status;
  snapshot.busy = Boolean(message.status?.autofillBusy);
  renderConnection(message.status);
  renderSelectionControls();
  const ready = Boolean(isSupportedTab(snapshot.activeTab));
  elements.scanFields.disabled = !ready || isBusy();
  if (message.status?.autofillTabId != null && message.status.autofillTabId !== snapshot.activeTab?.id) return;
  if (["page_message_received", "filling_field", "generating_suggestions", "page_error"].includes(message.status?.autofillStage)) {
    snapshot.progress = {
      stage: message.status.autofillStage,
      field: message.status.autofillField,
      error: message.status.autofillError,
      diagnostic: message.status.autofillDiagnostic,
    };
    renderProgress();
    renderResult();
  }
});

void loadTheme();
void readSnapshot();
