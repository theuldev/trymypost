const HOST_NAME = "com.trymypost.desktop";
const POLL_INTERVAL_MS = 1200;
const PROFILE_KEY = "tryMyPostCandidateProfileV1";
const SCAN_KEY = "tryMyPostAutofillScanV1";
const PROGRESS_KEY = "tryMyPostAutofillProgressV1";

let port = null;
let pollTimer = null;
let retryDelay = 1000;
let retryTimer = null;
let connecting = false;
let intentionallyClosedPort = null;
let pendingNativeOperation = null;
let profileSyncRequested = false;
let profileSyncWaiters = [];
let nativeRequestWaiter = null;
let nativeRequestPending = false;
let lastResponseAt = 0;
let lastResponseOk = false;
let lastNativeError = null;
let profileAvailable = null;
let profileSyncedAt = null;
let browserName = "chrome";
let activeTab = null;
let autofillStage = "idle";
let autofillTabId = null;
let autofillError = null;
let autofillDiagnostic = null;
let autofillField = null;
let activeCommandId = null;
let activeCommandTabId = null;
let activePopupOperation = null;
let activePopupTabId = null;
let selectionUpdateQueue = Promise.resolve();
const invalidatingTabIds = new Set();
let nextCommandId = Date.now();

void readProfileRecord();

function sessionStorage() {
  const area = chrome.storage?.session;
  if (!area) {
    const error = new Error("extension_reload_required");
    error.code = "extension_reload_required";
    throw error;
  }
  return area;
}

function errorCode(error) {
  if (typeof error?.code === "string") return error.code;
  const message = error instanceof Error ? error.message : String(error || "operation_failed");
  if (["page_timeout", "scan_page_changed", "page_unavailable"].includes(message)) return message;
  const normalized = message.toLowerCase();
  if (normalized.includes("storage.session")
    || normalized.includes("receiving end does not exist")
    || normalized.includes("could not establish connection")) return "extension_reload_required";
  if (normalized.includes("cannot access contents")
    || normalized.includes("missing host permission")
    || normalized.includes("host permission")) return "page_unavailable";
  return "operation_failed";
}

function errorDiagnostic(error) {
  const message = error instanceof Error ? error.message : String(error || "");
  return message.replace(/https?:\/\/\S+/gi, "[página]").replace(/\s+/g, " ").slice(0, 160);
}

function normalizeNativeError(error) {
  const message = error instanceof Error ? error.message : String(error || "native_host_unavailable");
  const normalized = message.toLowerCase();
  if (normalized.includes("specified native messaging host not found")
    || normalized.includes("native messaging host not found")
    || normalized.includes("access to the specified native messaging host is forbidden")
    || normalized.includes("no such native application")) {
    return { error: "native_host_unavailable", diagnostic: errorDiagnostic(message) };
  }
  if (normalized.includes("native host has exited")
    || normalized.includes("native messaging host has exited")
    || normalized.includes("port closed")
    || normalized.includes("disconnected")) {
    return { error: "native_host_disconnected", diagnostic: errorDiagnostic(message) };
  }
  if (/^[a-z][a-z0-9_]{1,63}$/.test(message)) return { error: message, diagnostic: "" };
  return { error: "native_host_unavailable", diagnostic: errorDiagnostic(message) };
}

function connect() {
  if (port || connecting) return;
  connecting = true;

  try {
    const connection = chrome.runtime.connectNative(HOST_NAME);
    port = connection;
    connecting = false;
    lastResponseAt = 0;
    lastResponseOk = false;
    connection.onMessage.addListener(handleNativeMessage);
    connection.onDisconnect.addListener(() => {
      const error = chrome.runtime.lastError?.message || "native_host_disconnected";
      if (intentionallyClosedPort === connection) {
        intentionallyClosedPort = null;
        return;
      }
      if (port !== connection) return;

      port = null;
      pendingNativeOperation = null;
      lastResponseOk = false;
      const nativeError = normalizeNativeError(error);
      lastNativeError = nativeError.error;
      profileSyncRequested = false;
      resolveProfileSyncWaiters({ ok: false, ...nativeError });
      if (nativeRequestWaiter) { nativeRequestWaiter({ ok: false, error: nativeError.error }); nativeRequestWaiter = null; }
      if (pollTimer !== null) clearInterval(pollTimer);
      pollTimer = null;
      broadcastStatus();
      scheduleReconnect();
    });

    if (pollTimer !== null) clearInterval(pollTimer);
    pollTimer = setInterval(() => void poll(), POLL_INTERVAL_MS);
    retryDelay = 1000;
    profileSyncRequested = true;
    void dispatchNextNativeRequest();
    broadcastStatus();
  } catch (error) {
    port = null;
    connecting = false;
    lastResponseOk = false;
    const nativeError = normalizeNativeError(error);
    lastNativeError = nativeError.error;
    profileSyncRequested = false;
    resolveProfileSyncWaiters({ ok: false, ...nativeError });
    broadcastStatus();
    scheduleReconnect();
  }
}

function scheduleReconnect() {
  if (retryTimer !== null) return;
  const delay = retryDelay;
  retryDelay = Math.min(retryDelay * 2, 15000);
  retryTimer = setTimeout(() => {
    retryTimer = null;
    connect();
  }, delay);
}

function resolveProfileSyncWaiters(result) {
  const waiters = profileSyncWaiters;
  profileSyncWaiters = [];
  for (const resolve of waiters) resolve(result);
}

function requestProfileSync() {
  const result = new Promise((resolve) => profileSyncWaiters.push(resolve));
  if (pendingNativeOperation !== "profile") profileSyncRequested = true;
  if (!port) connect();
  if (port) void dispatchNextNativeRequest();
  return result;
}

async function dispatchNextNativeRequest() {
  if (!port || pendingNativeOperation) return;
  if (profileSyncRequested) {
    profileSyncRequested = false;
    pendingNativeOperation = "profile";
    try {
      port.postMessage({ operation: "profile" });
    } catch (error) {
      pendingNativeOperation = null;
      const nativeError = normalizeNativeError(error);
      lastNativeError = nativeError.error;
      resolveProfileSyncWaiters({ ok: false, ...nativeError });
      broadcastStatus();
      scheduleReconnect();
    }
    return;
  }
  if (!nativeRequestPending) await poll();
}

async function poll() {
  if (!port || pendingNativeOperation || profileSyncRequested || nativeRequestPending) return;
  try {
    const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    browserName = "chrome";
    try {
      if (navigator.brave) browserName = "brave";
    } catch {
      // Keep Chrome as the Chromium fallback.
    }
    activeTab = tab && Number.isInteger(tab.id)
      ? { id: tab.id, title: tab.title || "", url: tab.url || "" }
      : null;
    if (!port || pendingNativeOperation || profileSyncRequested) return;
    pendingNativeOperation = "poll";
    port.postMessage({ operation: "poll", browser: browserName, active_tab: activeTab });
  } catch (error) {
    lastNativeError = error instanceof Error ? error.message : "poll_failed";
    broadcastStatus();
  }
}

async function handleNativeMessage(response) {
  const operation = pendingNativeOperation;
  pendingNativeOperation = null;
  lastResponseAt = Date.now();
  lastResponseOk = response?.ok === true;
  lastNativeError = lastResponseOk ? null : response?.error || "invalid_native_response";
  if (lastResponseOk) retryDelay = 1000;

  if (operation === "profile") {
    const profile = response?.ok === true ? sanitizeProfile(response.data) : null;
    if (profile) {
      const record = { profile, syncedAt: Date.now() };
      try {
        await sessionStorage().set({ [PROFILE_KEY]: record });
        profileAvailable = true;
        profileSyncedAt = record.syncedAt;
        resolveProfileSyncWaiters({ ok: true, available: true, syncedAt: record.syncedAt });
      } catch {
        resolveProfileSyncWaiters({ ok: false, error: "profile_cache_failed" });
      }
    } else {
      const record = await readProfileRecord();
      profileAvailable = Boolean(record?.profile);
      profileSyncedAt = record?.syncedAt || null;
      resolveProfileSyncWaiters({
        ok: false,
        available: Boolean(record?.profile),
        syncedAt: record?.syncedAt || null,
        error: response?.error || "profile_unavailable",
      });
    }
  }
  if (["suggest", "resume"].includes(operation) && nativeRequestWaiter) {
    nativeRequestWaiter(response);
    nativeRequestWaiter = null;
  }

  broadcastStatus();
  if (profileSyncRequested) void dispatchNextNativeRequest();
  else if (!nativeRequestPending) void poll();
}

function sanitizeProfile(value) {
  if (!value || typeof value !== "object") return null;
  const pickText = (source, key, maxLength = 500) => {
    const candidate = source && typeof source[key] === "string" ? source[key].trim() : "";
    return candidate ? candidate.slice(0, maxLength) : undefined;
  };
  const personalSource = value.personal && typeof value.personal === "object" ? value.personal : {};
  const professionalSource = value.professional && typeof value.professional === "object" ? value.professional : {};
  const linksSource = value.links && typeof value.links === "object" ? value.links : {};
  const personal = Object.fromEntries(["full_name", "email", "phone", "postal_code", "city", "state", "country"]
    .map((key) => [key, pickText(personalSource, key)])
    .filter(([, field]) => field));
  const professional = Object.fromEntries(["desired_position", "availability", "work_mode"]
    .map((key) => [key, pickText(professionalSource, key)])
    .filter(([, field]) => field));
  const salarySource = professionalSource.salary_expectation;
  if (salarySource && typeof salarySource === "object") {
    const salary = {};
    for (const key of ["min", "max"]) {
      const number = Number(salarySource[key]);
      if (salarySource[key] != null && Number.isFinite(number)) salary[key] = number;
    }
    const currency = pickText(salarySource, "currency", 10);
    if (currency) salary.currency = currency;
    if (Object.keys(salary).length > 0) professional.salary_expectation = salary;
  }
  const links = Object.fromEntries(["linkedin", "github", "portfolio"]
    .map((key) => [key, pickText(linksSource, key, 2000)])
    .filter(([, field]) => field));
  const resume = value.resume && typeof value.resume.id === "string"
    && typeof value.resume.filename === "string" && Number.isInteger(value.resume.size)
    && value.resume.size > 0 && value.resume.size <= 25 * 1024 * 1024
    ? { id: value.resume.id, filename: value.resume.filename, mime_type: value.resume.mime_type, size: value.resume.size } : null;
  const profile = { personal, professional, links, ...(resume ? { resume } : {}) };
  return Object.values(profile).some((group) => Object.keys(group).length > 0) ? profile : null;
}

async function readProfileRecord() {
  try {
    const values = await sessionStorage().get(PROFILE_KEY);
    const record = values[PROFILE_KEY];
    profileAvailable = Boolean(record?.profile);
    profileSyncedAt = record?.syncedAt || null;
    return record?.profile ? record : null;
  } catch {
    profileAvailable = false;
    profileSyncedAt = null;
    return null;
  }
}

function statusSnapshot() {
  const responseIsFresh = Date.now() - lastResponseAt < 5000;
  const connection = port && responseIsFresh && lastNativeError !== "desktop_unavailable"
    ? "connected"
    : port && lastResponseAt === 0
      ? "connecting"
      : "disconnected";
  return {
    connection,
    browser: browserName,
    activeTab,
    error: lastNativeError,
    profileSyncing: pendingNativeOperation === "profile" || profileSyncRequested,
    autofillBusy: activePopupOperation !== null,
    autofillTabId,
    ...(profileAvailable === null ? {} : { profileAvailable, profileSyncedAt }),
    autofillStage,
    autofillError,
    autofillDiagnostic,
    autofillField,
  };
}

function broadcastStatus() {
  chrome.runtime.sendMessage({ type: "TRYMYPOST_STATUS_CHANGED", status: statusSnapshot() }, () => {
    void chrome.runtime.lastError;
  });
}

function setAutofillStage(stage, error = null, field = null, context = {}, diagnostic = null) {
  autofillStage = stage;
  autofillError = error;
  autofillDiagnostic = diagnostic;
  autofillField = field;
  const tabId = Number.isInteger(context.tabId) ? context.tabId : activeCommandTabId ?? activePopupTabId;
  autofillTabId = Number.isInteger(tabId) ? tabId : null;
  let persistence = Promise.resolve();
  try {
    persistence = sessionStorage().set({
      [PROGRESS_KEY]: {
        stage,
        error,
        field,
        diagnostic,
        tabId: Number.isInteger(tabId) ? tabId : null,
        url: typeof context.url === "string" ? context.url : null,
        updatedAt: Date.now(),
      },
    }).catch(() => {});
  } catch {
    persistence = Promise.resolve();
  }
  broadcastStatus();
  return persistence;
}

function reconnect() {
  if (retryTimer !== null) clearTimeout(retryTimer);
  retryTimer = null;
  if (pollTimer !== null) clearInterval(pollTimer);
  pollTimer = null;
  pendingNativeOperation = null;
  lastResponseAt = 0;
  lastResponseOk = false;
  lastNativeError = null;
  profileSyncRequested = true;

  const previousPort = port;
  port = null;
  if (previousPort) {
    intentionallyClosedPort = previousPort;
    previousPort.disconnect();
  }
  connect();
}

function nextOperationId() {
  nextCommandId = Math.max(Date.now(), nextCommandId + 1);
  return nextCommandId;
}

async function getActiveWebTab(tabId = null) {
  const tab = await getActiveTabSafe(tabId);
  return tab && /^https?:\/\//i.test(tab.url || "") ? tab : null;
}

async function readScanRecord() {
  try {
    const values = await sessionStorage().get(SCAN_KEY);
    return values[SCAN_KEY] || null;
  } catch {
    return null;
  }
}

async function writeScanRecord(record) {
  await sessionStorage().set({ [SCAN_KEY]: record });
}

async function clearScanRecord() {
  await sessionStorage().remove(SCAN_KEY);
}

async function invalidateScanForTab(tabId) {
  invalidatingTabIds.add(tabId);
  try {
    const scan = await readScanRecord();
    if (scan?.tabId !== tabId) return;
    await clearScanRecord();
    await setAutofillStage("page_error", "scan_page_changed", null, { tabId: scan.tabId, url: scan.url });
    chrome.runtime.sendMessage({ type: "TRYMYPOST_SCAN_INVALIDATED", tabId }, () => {
      void chrome.runtime.lastError;
    });
  } finally {
    invalidatingTabIds.delete(tabId);
  }
}

async function popupSnapshot(tabId = null) {
  const [tab, profileRecord, scan, progressResult] = await Promise.all([
    getActiveTabSafe(tabId),
    readProfileRecord(),
    readScanRecord(),
    sessionStorage().get(PROGRESS_KEY).catch(() => ({})),
  ]);
  let currentScan = scan && Array.isArray(scan.candidates) ? scan : null;
  let lastResult = scan?.lastResult || null;
  if (scan && (!tab || scan.tabId !== tab.id || scan.url !== tab.url || invalidatingTabIds.has(scan.tabId))) {
    currentScan = null;
    lastResult = null;
    if (scan.tabId === tab?.id || invalidatingTabIds.has(scan.tabId)) await clearScanRecord();
  }
  let progress = progressResult[PROGRESS_KEY] || {
    stage: autofillStage,
    error: autofillError,
    diagnostic: autofillDiagnostic,
    field: autofillField,
  };
  if (progress.tabId != null && progress.tabId !== tab?.id) progress = { stage: "idle" };
  const progressIsActive = ["checking_tab", "injecting_script", "waiting_for_page", "page_message_received", "filling_field", "generating_suggestions"].includes(progress.stage)
    && Date.now() - (progress.updatedAt || 0) < (progress.stage === "generating_suggestions" ? 120000 : 20000);
  profileAvailable = Boolean(profileRecord?.profile);
  profileSyncedAt = profileRecord?.syncedAt || null;
  return {
    status: statusSnapshot(),
    profile: {
      available: Boolean(profileRecord?.profile),
      syncedAt: profileRecord?.syncedAt || null,
      syncing: pendingNativeOperation === "profile" || profileSyncRequested,
    },
    activeTab: tab,
    scan: currentScan,
    lastResult,
    selectedIds: currentScan?.selectedIds || [],
    progress,
    busy: activePopupOperation !== null || progressIsActive,
  };
}

async function getActiveTabSafe(tabId = null) {
  try {
    const tab = Number.isInteger(tabId) ? await chrome.tabs.get(tabId)
      : (await chrome.tabs.query({ active: true, lastFocusedWindow: true }))[0];
    return tab && Number.isInteger(tab.id)
      ? { id: tab.id, title: tab.title || "", url: tab.url || "" }
      : null;
  } catch {
    return null;
  }
}

function withTimeout(promise, milliseconds) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error("page_timeout")), milliseconds);
    }),
  ]).finally(() => clearTimeout(timer));
}

async function sendPageCommand(tabId, expectedUrl, message, onPageReady = () => {}) {
  await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
  const beforeMessage = await chrome.tabs.get(tabId);
  if (beforeMessage.url !== expectedUrl) throw new Error("scan_page_changed");
  onPageReady();
  const result = await withTimeout(chrome.tabs.sendMessage(tabId, { ...message, expectedUrl }, { frameId: 0 }), 15000);
  const afterMessage = await chrome.tabs.get(tabId);
  if (afterMessage.url !== expectedUrl) throw new Error("scan_page_changed");
  return result;
}

async function scanActiveTab(tabId = null) {
  setAutofillStage("checking_tab");
  let tab;
  let profileRecord;
  try {
    tab = await getActiveWebTab(tabId);
  } catch {
    setAutofillStage("page_error", "active_tab_unsupported");
    return { ok: false, error: "active_tab_unsupported" };
  }
  if (!tab) {
    setAutofillStage("page_error", "active_tab_unsupported");
    return { ok: false, error: "active_tab_unsupported" };
  }

  const previousScan = await readScanRecord();
  await clearScanRecord();
  if (previousScan && previousScan.tabId !== tab.id) {
    chrome.runtime.sendMessage({ type: "TRYMYPOST_SCAN_INVALIDATED", tabId: previousScan.tabId }, () => {
      void chrome.runtime.lastError;
    });
  }
  const sync = await requestProfileSync();
  if (!sync.ok) {
    const error = sync.error || "profile_unavailable";
    setAutofillStage("page_error", error, null, {}, sync.diagnostic || null);
    return { ok: false, error, ...(sync.diagnostic ? { diagnostic: sync.diagnostic } : {}) };
  }
  profileRecord = await readProfileRecord();
  const commandId = nextOperationId();
  activeCommandId = commandId;
  activeCommandTabId = tab.id;
  setAutofillStage("injecting_script");
  try {
    const result = await sendPageCommand(tab.id, tab.url, {
      type: "TRYMYPOST_SCAN_FIELDS_V2",
      profile: profileRecord?.profile || {},
      commandId,
    }, () => setAutofillStage("waiting_for_page"));
    if (!result || !Array.isArray(result.candidates)) throw new Error("page_unavailable");
    if (result.error) {
      await clearScanRecord();
      await storeScanError(tab, result.error);
      setAutofillStage("page_error", result.error);
      return { ok: false, error: result.error };
    }
    const fixedCandidates = result.candidates.filter((candidate) =>
      candidate && typeof candidate.id === "string" && typeof candidate.label === "string"
      && typeof candidate.value === "string");
    const questions = (result.questions || []).filter((question) =>
      question && typeof question.id === "string" && typeof question.label === "string");
    const candidates = [...fixedCandidates, ...questions.map((question) => ({
      id: question.id, field: "question", label: question.label, value: "",
      type: question.type, options: question.options || [],
    }))];
    const record = {
      tabId: tab.id,
      url: tab.url,
      title: tab.title,
      candidates,
      job: result.job || { title: tab.title || "", description: "" },
      skipped: Array.isArray(result.skipped) ? result.skipped : [],
      selectedIds: fixedCandidates.map(({ id }) => id),
      scannedAt: Date.now(),
      lastResult: null,
    };
    await writeScanRecord(record);
    setAutofillStage("complete");
    return { ok: true, scan: record };
  } catch (error) {
    const code = error instanceof Error && ["page_timeout", "scan_page_changed", "resume_unavailable"].includes(error.message)
      ? error.message
      : "page_unavailable";
    const diagnostic = errorDiagnostic(error);
    await storeScanError(tab, code, diagnostic);
    setAutofillStage("page_error", code, null, {}, diagnostic);
    return { ok: false, error: code, diagnostic };
  } finally {
    activeCommandId = null;
    activeCommandTabId = null;
  }
}

async function callNativeRequest(operation, payload) {
  nativeRequestPending = true;
  if (!port) connect();
  const deadline = Date.now() + 10000;
  while (pendingNativeOperation && Date.now() < deadline) await new Promise((resolve) => setTimeout(resolve, 100));
  if (!port || pendingNativeOperation) { nativeRequestPending = false; return { ok: false, error: "desktop_unavailable" }; }
  return new Promise((resolve) => {
    let settled = false;
    const finish = (result) => { if (settled) return; settled = true; nativeRequestPending = false; clearTimeout(timer); resolve(result); };
    const timer = setTimeout(() => {
      nativeRequestWaiter = null;
      pendingNativeOperation = null;
      finish({ ok: false, error: "suggestions_unavailable" });
      reconnect();
    }, 95000);
    nativeRequestWaiter = finish;
    pendingNativeOperation = operation;
    try { port.postMessage({ operation, [operation === "resume" ? "resume_request" : "suggestion_request"]: payload }); }
    catch { nativeRequestWaiter = null; pendingNativeOperation = null; finish({ ok: false, error: "desktop_unavailable" }); }
  });
}

async function generateSuggestions(tabId = null) {
  const record = await readScanRecord();
  const tab = await getActiveWebTab(tabId);
  if (!record || !tab || record.tabId !== tab.id || record.url !== tab.url) return { ok: false, error: "scan_page_changed" };
  const questions = record.candidates.filter((candidate) => candidate.field === "question");
  if (!questions.length) return { ok: true };
  setAutofillStage("generating_suggestions");
  for (let start = 0; start < questions.length; start += 5) {
    const batch = questions.slice(start, start + 5);
    const response = await callNativeRequest("suggest", {
      page_url: record.url,
      job_title: record.job?.title || record.title || "",
      job_description: record.job?.description || "",
      questions: batch.map(({ id, label, type, options }) => ({ id, label, type, options })),
    });
    if (!response?.ok || !Array.isArray(response.data?.answers)) {
      setAutofillStage("page_error", response?.error || "suggestions_unavailable");
      return { ok: false, error: response?.error || "suggestions_unavailable" };
    }
    const current = await readScanRecord();
    const active = await getActiveWebTab(tabId);
    if (!current || !active || active.url !== record.url || active.id !== record.tabId) return { ok: false, error: "scan_page_changed" };
    for (const answer of response.data.answers) {
      const candidate = current.candidates.find((item) => item.id === answer.id && item.field === "question");
      if (candidate && !candidate.value && answer.supported && (typeof answer.answer === "string" || Array.isArray(answer.answer))) {
        candidate.value = Array.isArray(answer.answer) ? answer.answer.join("\n") : answer.answer;
        candidate.sources = answer.sources || [];
      }
    }
    await writeScanRecord(current);
  }
  setAutofillStage("complete");
  return { ok: true };
}

async function updateSelection(selectedIds, tabId = null) {
  const queuedUpdate = selectionUpdateQueue.then(() => updateSelectionRecord(selectedIds, tabId));
  selectionUpdateQueue = queuedUpdate.then(() => undefined, () => undefined);
  return queuedUpdate;
}

async function updateSelectionRecord(selectedIds, tabId = null) {
  const record = await readScanRecord();
  const tab = await getActiveWebTab(tabId);
  if (!record || !tab || invalidatingTabIds.has(tab.id) || record.tabId !== tab.id || record.url !== tab.url) {
    if (record?.tabId === tab?.id) await clearScanRecord();
    return { ok: false, error: "scan_page_changed" };
  }
  if (!Array.isArray(selectedIds)) return { ok: false, error: "invalid_field_selection" };
  const allowed = new Set(record.candidates.map(({ id }) => id));
  const uniqueIds = [...new Set(selectedIds)];
  if (uniqueIds.some((id) => typeof id !== "string" || !allowed.has(id))) {
    return { ok: false, error: "invalid_field_selection" };
  }
  record.selectedIds = uniqueIds;
  await writeScanRecord(record);
  return { ok: true, selectedIds: uniqueIds };
}

async function storeScanError(tab, error, diagnostic = null) {
  await sessionStorage().set({
    [SCAN_KEY]: {
      tabId: tab.id,
      url: tab.url,
      lastResult: { kind: "scan", error, diagnostic, filled: [], skipped: [], completedAt: Date.now() },
    },
  });
}

async function withAutofillLock(operation, action, tabId = null) {
  if (activePopupOperation) return { ok: false, error: "autofill_busy" };
  activePopupOperation = operation;
  activePopupTabId = tabId;
  broadcastStatus();
  try {
    return await action();
  } catch (error) {
    const code = errorCode(error);
    const diagnostic = errorDiagnostic(error);
    console.error(`[TryMyPost Autofill] ${operation} failed (${code}): ${diagnostic}`);
    setAutofillStage("page_error", code, null, {}, diagnostic);
    return { ok: false, error: code, diagnostic };
  } finally {
    activePopupOperation = null;
    activePopupTabId = null;
    broadcastStatus();
  }
}

async function fillSelected(requestedIds, tabId = null) {
  await selectionUpdateQueue;
  setAutofillStage("checking_tab");
  const record = await readScanRecord();
  const tab = await getActiveWebTab(tabId);
  if (!record) {
    setAutofillStage("page_error", "scan_required");
    return { ok: false, error: "scan_required" };
  }
  if (!tab || invalidatingTabIds.has(tab.id) || record.tabId !== tab.id || record.url !== tab.url) {
    if (record.tabId === tab?.id) await clearScanRecord();
    setAutofillStage("page_error", "scan_page_changed");
    return { ok: false, error: "scan_page_changed" };
  }
  if (!Array.isArray(requestedIds)) {
    setAutofillStage("page_error", "invalid_field_selection");
    return { ok: false, error: "invalid_field_selection" };
  }
  const allowed = new Set(record.candidates.map(({ id }) => id));
  const selectedIds = [...new Set(requestedIds)];
  if (selectedIds.some((id) => typeof id !== "string" || !allowed.has(id))) {
    setAutofillStage("page_error", "invalid_field_selection");
    return { ok: false, error: "invalid_field_selection" };
  }
  if (selectedIds.length === 0) {
    setAutofillStage("page_error", "no_fields_selected");
    return { ok: false, error: "no_fields_selected" };
  }

  const commandId = nextOperationId();
  activeCommandId = commandId;
  activeCommandTabId = tab.id;
  setAutofillStage("injecting_script");
  try {
    let resume = null;
    if (record.candidates.some((candidate) => selectedIds.includes(candidate.id) && candidate.field === "resume")) {
      const profileRecord = await readProfileRecord();
      const metadata = profileRecord?.profile?.resume;
      const preview = record.candidates.find((candidate) => selectedIds.includes(candidate.id) && candidate.field === "resume");
      if (!metadata || preview?.value !== metadata.filename) throw new Error("resume_unavailable");
      const chunks = [];
      let offset = 0;
      while (offset < metadata.size) {
        const response = await callNativeRequest("resume", { resume_id: metadata.id, offset });
        const chunk = response?.data;
        if (!response?.ok || chunk?.id !== metadata.id || chunk.offset !== offset
          || chunk.next_offset <= offset || chunk.next_offset > metadata.size
          || typeof chunk.data !== "string") throw new Error("resume_unavailable");
        chunks.push(chunk.data);
        offset = chunk.next_offset;
      }
      resume = { ...metadata, data: chunks.join("") };
    }
    const result = await sendPageCommand(tab.id, record.url, {
      type: "TRYMYPOST_FILL_SELECTED_V2",
      resume,
      fieldIds: selectedIds,
      answers: Object.fromEntries(record.candidates.filter((candidate) => candidate.field === "question").map((candidate) => [candidate.id, candidate.value])),
      commandId,
    }, () => setAutofillStage("waiting_for_page"));
    if (!result || !Array.isArray(result.filled)) throw new Error("page_unavailable");
    const completed = {
      kind: "fill",
      tabId: tab.id,
      url: tab.url,
      filled: result.filled,
      skipped: Array.isArray(result.skipped) ? result.skipped : [],
      error: result.error || null,
      completedAt: Date.now(),
    };
    await clearScanRecord();
    await sessionStorage().set({ [SCAN_KEY]: { tabId: tab.id, url: tab.url, lastResult: completed } });
    setAutofillStage(result.error ? "page_error" : "complete", result.error || null);
    return { ok: !result.error, result: completed };
  } catch (error) {
    const code = error instanceof Error && ["page_timeout", "scan_page_changed", "resume_unavailable"].includes(error.message)
      ? error.message
      : "page_unavailable";
    const diagnostic = errorDiagnostic(error);
    const failed = { kind: "fill", tabId: tab.id, url: tab.url, filled: [], skipped: [], error: code, diagnostic, completedAt: Date.now() };
    await clearScanRecord();
    await sessionStorage().set({ [SCAN_KEY]: { tabId: tab.id, url: tab.url, lastResult: failed } });
    setAutofillStage("page_error", code, null, {}, diagnostic);
    return { ok: false, error: code, diagnostic, result: failed };
  } finally {
    activeCommandId = null;
    activeCommandTabId = null;
  }
}

async function handlePopupMessage(message, tabId = null) {
  sessionStorage();
  switch (message.type) {
    case "TRYMYPOST_GET_POPUP_STATE":
      return { ok: true, snapshot: await popupSnapshot(tabId) };
    case "TRYMYPOST_REFRESH_PROFILE": {
      const result = await requestProfileSync();
      return { ...result, snapshot: await popupSnapshot(tabId) };
    }
    case "TRYMYPOST_SCAN_ACTIVE_TAB":
      return { ...(await withAutofillLock("scan", () => scanActiveTab(tabId), tabId)), snapshot: await popupSnapshot(tabId) };
    case "TRYMYPOST_UPDATE_SELECTION":
      return { ...(await updateSelection(message.selectedIds, tabId)), snapshot: await popupSnapshot(tabId) };
    case "TRYMYPOST_UPDATE_ANSWER": {
      const queued = selectionUpdateQueue.then(async () => {
      const record = await readScanRecord();
      const tab = await getActiveWebTab(tabId);
      if (!record || !tab || record.tabId !== tab.id || record.url !== tab.url) return { ok: false, error: "scan_page_changed" };
      const candidate = record?.candidates?.find((item) => item.id === message.id && item.field === "question");
      if (!candidate || typeof message.value !== "string" || message.value.length > 3000) return { ok: false, error: "invalid_field_selection" };
      candidate.value = message.value;
      await writeScanRecord(record);
      return { ok: true, snapshot: await popupSnapshot(tabId) };
      });
      selectionUpdateQueue = queued.then(() => undefined, () => undefined);
      return queued;
    }
    case "TRYMYPOST_GENERATE_SUGGESTIONS":
      return { ...(await withAutofillLock("suggest", () => generateSuggestions(tabId), tabId)), snapshot: await popupSnapshot(tabId) };
    case "TRYMYPOST_FILL_SELECTED":
      return { ...(await withAutofillLock("fill", () => fillSelected(message.selectedIds, tabId), tabId)), snapshot: await popupSnapshot(tabId) };
    case "TRYMYPOST_RECONNECT":
      reconnect();
      return { ok: true, snapshot: await popupSnapshot(tabId) };
    default:
      return { ok: false, error: "unknown_request" };
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === "TRYMYPOST_PAGE_PROGRESS") {
    if (message.commandId === activeCommandId
      && sender.tab?.id === activeCommandTabId
      && ["page_message_received", "filling_field"].includes(message.stage)) {
      const field = typeof message.fieldLabel === "string" ? message.fieldLabel.slice(0, 100) : null;
      setAutofillStage(message.stage, null, field);
    }
    return false;
  }
  if ([
    "TRYMYPOST_GET_POPUP_STATE",
    "TRYMYPOST_REFRESH_PROFILE",
    "TRYMYPOST_SCAN_ACTIVE_TAB",
    "TRYMYPOST_UPDATE_SELECTION",
    "TRYMYPOST_UPDATE_ANSWER",
    "TRYMYPOST_GENERATE_SUGGESTIONS",
    "TRYMYPOST_FILL_SELECTED",
    "TRYMYPOST_RECONNECT",
  ].includes(message?.type)) {
    void handlePanelRequest(message, sender)
      .then(sendResponse)
      .catch((error) => {
        const code = errorCode(error);
        const diagnostic = errorDiagnostic(error);
        console.error(`[TryMyPost Autofill] ${message.type} failed (${code}): ${diagnostic}`);
        sendResponse({ ok: false, error: code, diagnostic });
      });
    return true;
  }
  return false;
});

function wakeConnection() {
  if (!port) connect();
  else if (profileSyncRequested) void dispatchNextNativeRequest();
  else void poll();
}

chrome.runtime.onInstalled.addListener(wakeConnection);
chrome.runtime.onStartup.addListener(wakeConnection);
chrome.tabs.onActivated.addListener(wakeConnection);
chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading" || changeInfo.url) void invalidateScanForTab(tabId);
  if (changeInfo.status === "complete" || changeInfo.url) wakeConnection();
});

const PANEL_TOKEN_PREFIX = "tryMyPostPanelToken:";

async function togglePanel(tab) {
  if (!Number.isInteger(tab?.id)) return;
  const unavailable = async (title) => {
    await chrome.action.setBadgeText({ tabId: tab.id, text: "!" });
    await chrome.action.setBadgeBackgroundColor({ tabId: tab.id, color: "#5e6ad2" });
    await chrome.action.setTitle({ tabId: tab.id, title });
  };
  if (!/^https?:\/\//i.test(tab.url || "")) {
    await unavailable("Abra uma página de candidatura HTTP ou HTTPS para usar o TryMyPost.");
    return;
  }
  try {
    const token = crypto.randomUUID();
    await sessionStorage().set({ [`${PANEL_TOKEN_PREFIX}${tab.id}`]: token });
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["panel.js"] });
    await chrome.tabs.sendMessage(tab.id, {
      type: "TRYMYPOST_TOGGLE_PANEL",
      panelUrl: `${chrome.runtime.getURL("popup.html")}#panel=${token}`,
    }, { frameId: 0 });
    await chrome.action.setBadgeText({ tabId: tab.id, text: "" });
    await chrome.action.setTitle({ tabId: tab.id, title: "Abrir ou fechar TryMyPost Autofill" });
  } catch {
    await unavailable("Não foi possível abrir o TryMyPost nesta página. Recarregue a página e tente novamente.");
  }
}

async function handlePanelRequest(message, sender) {
  const tabId = sender?.tab?.id;
  if (sender?.id !== chrome.runtime.id || !Number.isInteger(tabId)
    || sender.url?.split(/[?#]/, 1)[0] !== chrome.runtime.getURL("popup.html")
    || typeof message.panelToken !== "string" || !message.panelToken) {
    return { ok: false, error: "panel_not_authorized" };
  }
  const key = `${PANEL_TOKEN_PREFIX}${tabId}`;
  const values = await sessionStorage().get(key);
  if (values[key] !== message.panelToken) return { ok: false, error: "panel_not_authorized" };
  return handlePopupMessage(message, tabId);
}

chrome.action?.onClicked.addListener((tab) => { void togglePanel(tab); });
chrome.tabs.onRemoved?.addListener((tabId) => {
  void sessionStorage().remove(`${PANEL_TOKEN_PREFIX}${tabId}`);
});

connect();
