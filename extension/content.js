(() => {
  const CONTENT_VERSION = 3;
  if (window.__tryMyPostAutofillInstalled === CONTENT_VERSION) return;
  if (typeof window.__tryMyPostAutofillListener === "function") {
    chrome.runtime.onMessage.removeListener(window.__tryMyPostAutofillListener);
  }
  window.__tryMyPostAutofillInstalled = CONTENT_VERSION;

  const normalise = (value) => (value || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();

  const profileValues = (profile) => {
    const personal = profile?.personal || {};
    const professional = profile?.professional || {};
    const links = profile?.links || {};
    const fullName = (personal.full_name || "").trim();
    const nameParts = fullName.split(/\s+/).filter(Boolean);
    const salary = professional.salary_expectation || {};
    const salaryNumber = (value) => value == null ? "" : String(Number(value));
    const salaryText = salary.min != null && salary.max != null
      ? `${salary.currency || ""} ${salaryNumber(salary.min)} - ${salaryNumber(salary.max)}`.trim()
      : salary.min != null
        ? `${salary.currency || ""} ${salaryNumber(salary.min)}`.trim()
        : salary.max != null
          ? `${salary.currency || ""} ${salaryNumber(salary.max)}`.trim()
          : "";

    return [
      ["email", personal.email],
      ["phone", personal.phone],
      ["postal code", personal.postal_code],
      ["full name", fullName],
      ["first name", nameParts[0]],
      ["last name", nameParts.length > 1 ? nameParts.slice(1).join(" ") : ""],
      ["city", personal.city],
      ["state", personal.state],
      ["country", personal.country],
      ["desired position", professional.desired_position],
      ["job title", professional.desired_position],
      ["minimum salary", salary.min == null ? "" : salaryNumber(salary.min)],
      ["maximum salary", salary.max == null ? "" : salaryNumber(salary.max)],
      ["salary min", salary.min == null ? "" : salaryNumber(salary.min)],
      ["salary max", salary.max == null ? "" : salaryNumber(salary.max)],
      ["salary expectation", salaryText],
      ["salary", salaryText],
      ["availability", professional.availability],
      ["work mode", professional.work_mode],
      ["linkedin", links.linkedin],
      ["github", links.github],
      ["portfolio", links.portfolio],
    ].map(([field, value]) => [field, typeof value === "string" ? value.trim() : value == null ? "" : String(value)]);
  };

  const fieldAliases = {
    email: ["email", "e mail"],
    phone: ["phone", "tel", "telephone", "telefone", "celular"],
    "postal code": ["postal code", "postal", "zip", "zip code", "cep", "codigo postal"],
    "full name": ["full name", "nome completo"],
    "first name": ["first name", "given name", "primeiro nome"],
    "last name": ["last name", "family name", "surname", "sobrenome", "apelido"],
    city: ["city", "cidade"],
    state: ["state", "estado", "provincia"],
    country: ["country", "pais"],
    "desired position": ["desired position", "cargo desejado", "cargo pretendido", "posicao desejada"],
    "job title": ["job title"],
    "minimum salary": ["minimum salary", "salario minimo"],
    "maximum salary": ["maximum salary", "salario maximo"],
    "salary min": ["salary min"],
    "salary max": ["salary max"],
    "salary expectation": ["salary expectation", "pretensao salarial", "expectativa salarial"],
    salary: ["salary", "salario"],
    availability: ["availability", "disponibilidade"],
    "work mode": ["work mode", "modalidade de trabalho", "modelo de trabalho"],
  };

  function matchesField(field, description, type) {
    // A current/previous job is not the candidate's desired position.
    if (["job title", "desired position"].includes(type)
      && /\b(current|previous|last|atual|ultimo|anterior)\b/.test(description)) return false;
    if ((fieldAliases[type] || [type]).some((alias) => ` ${description} `.includes(` ${alias} `))) return true;
    if (type !== "first name" && type !== "full name") return false;
    if (["first name", "given name", "last name", "family name", "surname", "sobrenome"]
      .some((alias) => ` ${description} `.includes(` ${alias} `))) return false;
    const names = [field.getAttribute("name"), field.id, field.getAttribute("aria-label"),
      ...Array.from(field.labels || [], (label) => label.textContent)];
    return names.some((name) => ["name", "nome"].includes(normalise(name)))
      && type === (location.hostname === "job-boards.greenhouse.io" ? "first name" : "full name");
  }

  const scannedFields = new Map();
  const highlightedFields = new Map();
  const THEME_STORAGE_KEY = "tryMyPostPopupTheme";
  let markerHost = null;
  let markerRoot = null;

  function removePageMarker() {
    markerHost?.remove();
    markerHost = null;
    markerRoot = null;
  }

  function clearVisualHighlights() {
    for (const [field, styles] of highlightedFields) {
      for (const [property, original] of Object.entries(styles.original)) {
        if (field.style.getPropertyValue(property) !== styles.applied[property]
          || field.style.getPropertyPriority(property) !== "important") continue;
        if (original.value) field.style.setProperty(property, original.value, original.priority);
        else field.style.removeProperty(property);
      }
    }
    highlightedFields.clear();
    removePageMarker();
  }

  function highlightField(field) {
    const applied = {
      outline: "3px solid #5e6ad2",
      "outline-offset": "2px",
      "box-shadow": "0 0 0 4px rgba(94, 106, 210, 0.2)",
    };
    const original = {};
    for (const [property, value] of Object.entries(applied)) {
      original[property] = {
        value: field.style.getPropertyValue(property),
        priority: field.style.getPropertyPriority(property),
      };
      field.style.setProperty(property, value, "important");
    }
    highlightedFields.set(field, { applied, original });
  }

  function showPageMarker(count) {
    const isEnglish = normalise(document.documentElement.lang).startsWith("en");
    if (!markerHost?.isConnected) {
      markerHost?.remove();
      markerHost = document.createElement("div");
      markerHost.style.cssText = "all: initial !important; position: fixed !important; top: 16px !important; right: 16px !important; z-index: 2147483647 !important;";
      markerRoot = markerHost.attachShadow({ mode: "closed" });
      const style = document.createElement("style");
      style.textContent = `
        .panel { box-sizing: border-box; width: min(350px, calc(100vw - 32px)); padding: 12px 14px; border: 1px solid #252527; border-left: 3px solid #5e6ad2; border-radius: 8px; background: #121213; color: #f1f1f2; box-shadow: 0 8px 28px rgba(0, 0, 0, .24); font: 13px/1.4 "Inter", "Segoe UI", sans-serif; }
        .row { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
        .title { font-weight: 700; }
        .hint { display: block; margin-top: 4px; color: #929295; }
        button { flex: none; border: 0; border-radius: 999px; padding: 5px 9px; background: transparent; color: #aeb5ff; cursor: pointer; font: inherit; }
        button:hover { background: #252528; color: #f1f1f2; }
        button:focus-visible { outline: 2px solid #5e6ad2; outline-offset: 2px; }
        :host([data-theme="light"]) .panel { border-color: #dbe4ee; border-left-color: #5e6ad2; background: #fff; color: #233044; box-shadow: 0 8px 28px rgba(29, 34, 40, .12); }
        :host([data-theme="light"]) .hint { color: #50637b; }
        :host([data-theme="light"]) button { color: #4e59b8; }
        :host([data-theme="light"]) button:hover { background: #ebf1f8; color: #233044; }
      `;
      const panel = document.createElement("div");
      panel.className = "panel";
      panel.setAttribute("role", "status");
      panel.setAttribute("aria-live", "polite");
      const row = document.createElement("div");
      row.className = "row";
      const title = document.createElement("span");
      title.className = "title";
      title.dataset.markerTitle = "true";
      const clearButton = document.createElement("button");
      clearButton.type = "button";
      clearButton.addEventListener("click", clearVisualHighlights);
      clearButton.dataset.markerClear = "true";
      const hint = document.createElement("span");
      hint.className = "hint";
      hint.textContent = isEnglish
        ? "Review the selected fields in the TryMyPost extension panel."
        : "Revise os campos selecionados no painel da extensão TryMyPost.";
      row.append(title, clearButton);
      panel.append(row, hint);
      markerRoot.append(style, panel);
      (document.documentElement || document.body).append(markerHost);
      try {
        void chrome.storage.local.get(THEME_STORAGE_KEY).then((values) => {
          if (markerHost?.isConnected) markerHost.dataset.theme = values[THEME_STORAGE_KEY] === "light" ? "light" : "dark";
        }).catch(() => {
          if (markerHost?.isConnected) markerHost.dataset.theme = "dark";
        });
      } catch {
        markerHost.dataset.theme = "dark";
      }
    }

    const title = markerRoot.querySelector("[data-marker-title]");
    const clearButton = markerRoot.querySelector("[data-marker-clear]");
    const hint = markerRoot.querySelector(".hint");
    title.textContent = isEnglish
      ? `TryMyPost identified ${count} field${count === 1 ? "" : "s"}`
      : `TryMyPost identificou ${count} campo${count === 1 ? "" : "s"}`;
    hint.textContent = isEnglish
      ? "Review the selected fields in the TryMyPost extension panel."
      : "Revise os campos selecionados no painel da extensão TryMyPost.";
    clearButton.textContent = isEnglish ? "Clear highlights" : "Limpar marcações";
    clearButton.setAttribute("aria-label", clearButton.textContent);
  }

  function fieldDescription(field) {
    const parts = [
      field.getAttribute("autocomplete"),
      field.getAttribute("aria-label"),
      (field.getAttribute("aria-labelledby") || "").split(/\s+/)
        .map((id) => document.getElementById(id)?.textContent || "").join(" "),
      field.getAttribute("placeholder"),
      field.getAttribute("name"),
      field.id,
      field.labels ? Array.from(field.labels).map((label) => label.textContent).join(" ") : "",
      field.closest("label")?.textContent,
      fieldLabelText(field),
    ];
    return normalise(parts.filter(Boolean).join(" "));
  }

  function setFieldValue(field, value) {
    if (field instanceof HTMLSelectElement) {
      const option = Array.from(field.options).find((candidate) =>
        normalise(candidate.value) === normalise(value)
        || normalise(candidate.textContent) === normalise(value));
      if (!option) return false;
      field.value = option.value;
    } else {
      if (field instanceof HTMLInputElement && field.type === "number") {
        const numeric = Number(String(value).replace(/[^0-9,.-]/g, "").replace(",", "."));
        if (!Number.isFinite(numeric)) return false;
        value = String(numeric);
      }
      const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value")?.set;
      if (setter) setter.call(field, value);
      else field.value = value;
    }

    // Framework expando properties are not visible from Chrome's isolated world.
    // Native setters and bubbling events also work for ordinary DOM forms.
    field.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: String(value) }));
    field.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  function comboboxSelection(field) {
    if (field.getAttribute("role") !== "combobox") return "";
    return field.closest(".select-shell")?.querySelector(".select__single-value, .select__multi-value")?.textContent?.trim() || "";
  }

  function selectedValue(field) {
    // Phone widgets seed a country calling code before a number is entered.
    if (field instanceof HTMLInputElement && field.type === "tel"
      && /^\+\d{1,3}$/.test(field.value.trim())) return "";
    return String(field.value || "").trim() || comboboxSelection(field);
  }

  function questionLabel(field) {
    const legend = field.closest('fieldset')?.querySelector('legend')?.textContent?.trim();
    if (legend) return legend;
    const labelledGroup = field.closest('[role="radiogroup"], [data-component-name="RadioGroup"]');
    const groupLabel = labelledGroup?.getAttribute('aria-label')
      || labelledGroup?.parentElement?.querySelector('label:not([for]):not(:has(input)), legend')?.textContent?.trim();
    return groupLabel || nearbyFieldLabel(field) || readableFieldLabel(field, 'Pergunta');
  }

  function workAvailability(label, preference) {
    const question = normalise(label);
    const mode = normalise(preference);
    const allowed = { remote: ['remoto', 'remote', 'somente remoto'], hybrid: ['hibrido', 'hybrid', 'somente hibrido'], both: ['ambos', 'both', 'remoto e hibrido'] };
    const selected = Object.keys(allowed).find((key) => allowed[key].includes(mode));
    if (!selected || !/\b(disponibilidade|available|availability|willing)\b/.test(question)) return '';
    if (/\b(hibrido|hybrid)\b/.test(question)) return selected === 'remote' ? 'Não' : 'Sim';
    if (/\b(remoto|remote)\b/.test(question)) return selected === 'hybrid' ? 'Não' : 'Sim';
    return '';
  }

  function optionMatches(text, value, type) {
    let option = normalise(text);
    const expected = normalise(value);
    if (type === "country") {
      option = option.replace(/\s+\d+$/, "");
      const brazil = ["br", "brasil", "brazil"];
      if (brazil.includes(option) && brazil.includes(expected)) return true;
    }
    return option === expected;
  }

  async function setComboboxValue(field, value, type, locationHint) {
    const original = field.value;
    const pressKey = (key) => {
      for (const event of ["keydown", "keyup"]) {
        field.dispatchEvent(new KeyboardEvent(event, { key, code: key, bubbles: true, cancelable: true }));
      }
    };
    field.focus();
    // Greenhouse controls menuIsOpen from keyup; React Select also handles keydown.
    pressKey("ArrowDown");
    // Search asynchronously loaded city options. Inspect countries without
    // filtering away a translated label (Brasil / Brazil).
    if (type !== "country") setFieldValue(field, value);
    const searchValue = field.value;
    const findOption = () => {
      const list = document.getElementById(field.getAttribute("aria-controls") || "")
        || field.closest(".select-shell")?.querySelector('[role="listbox"]');
      if (!list) return null;
      const options = Array.from(list.querySelectorAll('[role="option"]'))
        .filter((option) => option.getAttribute("aria-disabled") !== "true");
      const exact = options.filter((option) => optionMatches(option.textContent, value, type));
      if (exact.length === 1) return exact[0];
      if (type !== "city") return null;
      const cities = options.filter((option) => {
        const parts = option.textContent.split(",").map((part) => part.trim());
        if (normalise(parts[0]) !== normalise(value)) return false;
        if (locationHint?.country && !optionMatches(parts.at(-1), locationHint.country, "country")) return false;
        return true;
      });
      return cities.length === 1 ? cities[0] : null;
    };
    const option = await new Promise((resolve) => {
      const ready = findOption();
      if (ready) { resolve(ready); return; }
      const observer = new MutationObserver(() => {
        const found = findOption();
        if (found) { observer.disconnect(); clearTimeout(timer); resolve(found); }
      });
      const timer = setTimeout(() => { observer.disconnect(); resolve(null); }, 2000);
      observer.observe(document.body, { subtree: true, childList: true, attributes: true });
    });
    // A selection or edit made while options load belongs to the user.
    if (comboboxSelection(field) || field.value !== searchValue) return false;
    if (option && field.isConnected && !field.disabled && !field.readOnly) {
      option.click();
      pressKey("Escape");
      await new Promise((resolve) => setTimeout(resolve, 0));
      const committed = comboboxSelection(field);
      if (committed || (field.getAttribute("aria-expanded") === "false" && selectedValue(field))) return true;
    }
    setFieldValue(field, original);
    pressKey("Escape");
    field.blur();
    return false;
  }

  function reportPageProgress(commandId, stage, fieldLabel = null) {
    if (!Number.isInteger(commandId)) return;
    chrome.runtime.sendMessage({
      type: "TRYMYPOST_PAGE_PROGRESS",
      commandId,
      stage,
      fieldLabel,
    }, () => {
      // Progress is diagnostic only; the page fill does not depend on its acknowledgement.
      void chrome.runtime.lastError;
    });
  }

  function proposedValue(field, matchedField, value, profile) {
    if (field.type !== 'number' && matchedField.includes('salary') && /r\$|\bbrl\b|0[.,]00/i.test(field.placeholder || '')) {
      const salary = profile?.professional?.salary_expectation || {};
      const amount = matchedField.includes('max') ? salary.max ?? salary.min : salary.min ?? salary.max;
      if (amount != null) return Number(amount).toFixed(2).replace('.', ',');
    }
    if (matchedField === 'phone' && field.type === 'tel' && /^\+\d{1,3}$/.test(field.value.trim())) {
      const digits = String(value).replace(/\D/g, '');
      if (field.value.trim() === '+55' && [10, 11].includes(digits.length)) return `+55${digits}`;
    }
    if (!(field instanceof HTMLInputElement) || field.type !== "number") return String(value);

    const salary = matchedField.includes("salary") ? profile?.professional?.salary_expectation || {} : {};
    const label = normalise(matchedField);
    if ((label.includes("maximum") || label.includes("max")) && salary.max != null) value = salary.max;
    else if ((label.includes("minimum") || label.includes("min")) && salary.min != null) value = salary.min;
    else if (salary.min != null) value = salary.min;
    else if (salary.max != null) value = salary.max;

    const numeric = Number(String(value).replace(/[^0-9,.-]/g, "").replace(",", "."));
    return Number.isFinite(numeric) ? String(numeric) : "";
  }

  function canSetFieldValue(field, value) {
    if (field instanceof HTMLSelectElement) {
      return Array.from(field.options).some((candidate) =>
        normalise(candidate.value) === normalise(value)
        || normalise(candidate.textContent) === normalise(value));
    }
    if (field instanceof HTMLInputElement && field.type === "number") {
      return value !== "" && Number.isFinite(Number(value));
    }
    return true;
  }

  function nearbyFieldLabel(field) {
    // Some forms (including Quickin) put an unassociated label above a
    // component. Only use it when the container owns this one control/group.
    for (let container = field.parentElement, depth = 0;
      container && !container.matches('form, body, html') && depth < 8;
      container = container.parentElement, depth++) {
      const controls = Array.from(container.querySelectorAll('input, textarea, select'))
        .filter((control) => !control.matches('[type="hidden"], [type="search"], [hidden], [aria-hidden="true"], [readonly]'));
      const sameGroup = (control) => control === field || (field.type === 'radio'
        && field.name && control.type === 'radio' && control.name === field.name && control.form === field.form);
      if (!controls.every(sameGroup)) return '';
      const labels = Array.from(container.querySelectorAll('label:not([for])'))
        .filter((label) => !label.querySelector('input, textarea, select')
          && !label.closest('[hidden], [aria-hidden="true"]') && label.textContent?.trim());
      if (labels.length === 1) return labels[0].textContent.trim();
      if (labels.length > 1) return '';
    }
    return '';
  }

  function fieldLabelText(field) {
    const labelText = field.labels
      ? Array.from(field.labels).map((label) => label.textContent?.trim() || "").find(Boolean)
      : "";
    return labelText
      || field.getAttribute("aria-label")?.trim()
      || (field.getAttribute("aria-labelledby") || "").split(/\s+/)
        .map((id) => document.getElementById(id)?.textContent?.trim() || "").filter(Boolean).join(" ")
      || nearbyFieldLabel(field);
  }

  function readableFieldLabel(field, fallback) {
    const candidate = fieldLabelText(field)
      || field.getAttribute("placeholder")?.trim()
      || field.getAttribute("name")?.trim()
      || field.id
      || fallback;
    return candidate.replace(/\s+/g, " ").slice(0, 100);
  }

  function newCandidateId() {
    const random = new Uint32Array(4);
    crypto.getRandomValues(random);
    return Array.from(random, (part) => part.toString(36)).join("-");
  }

  function isPandapeMissingVacancyPage() {
    if (!location.hostname.toLowerCase().endsWith(".pandape.infojobs.com.br")
      || location.pathname.replace(/\/+$/, "").toLowerCase() !== "/apply") return false;
    const pageText = normalise(document.body?.innerText?.slice(0, 1200) || "");
    return pageText.includes("pagina nao encontrada")
      || pageText.includes("a pagina que voce esta tentando acessar nao existe");
  }

  function scan(profile) {
    scannedFields.clear();
    clearVisualHighlights();
    if (isPandapeMissingVacancyPage()) {
      return { candidates: [], skipped: [], error: "application_link_missing_vacancy" };
    }
    const values = profileValues(profile);
    const candidates = [];
    const questions = [];
    const skipped = [];
    const fields = Array.from(document.querySelectorAll("input, textarea, select"));
    const grouped = new Set();

    for (const field of fields) {
      if (field instanceof HTMLInputElement && field.type === "file") {
        if (fieldDescription(field).includes("resume") || fieldDescription(field).includes("curriculo") || fieldDescription(field).includes("cv")) {
          if (field.disabled || field.files?.length) continue;
          if (!profile?.resume) { skipped.push("resume:profile_value_missing"); continue; }
          const id = newCandidateId();
          const label = readableFieldLabel(field, 'Currículo');
          scannedFields.set(id, { element: field, field: 'resume', label, value: profile.resume.filename, resumeId: profile.resume.id, description: fieldDescription(field), type: 'file' });
          candidates.push({ id, field: 'resume', label, value: profile.resume.filename });
        }
        continue;
      }
      if (field.disabled || field.readOnly || field.closest('[aria-hidden="true"], [hidden], [inert]')) continue;
      if (field instanceof HTMLInputElement && ["hidden", "password", "search", "submit", "button", "reset"].includes(field.type)) continue;
      if (field instanceof HTMLInputElement && !['text', 'email', 'tel', 'number', 'url', 'date', 'radio', 'checkbox'].includes(field.type)) continue;

      if (field instanceof HTMLInputElement && ["checkbox", "radio"].includes(field.type)) {
        const fieldset = field.closest('fieldset');
        const groupKey = `${field.type}:${field.name || fieldset?.textContent || field.id || fields.indexOf(field)}`;
        if (grouped.has(groupKey)) continue;
        grouped.add(groupKey);
        const group = fields.filter((candidate) => candidate instanceof HTMLInputElement
          && candidate.type === field.type && (field.name ? candidate.name === field.name && candidate.form === field.form : fieldset ? candidate.closest('fieldset') === fieldset : candidate === field));
        const label = questionLabel(field);
        const options = group.map((item) => readableFieldLabel(item, item.value)).filter(Boolean);
        if (!label || group.some((item) => item.checked)) continue;
        const id = newCandidateId();
        const availability = workAvailability(label, profile?.professional?.work_mode);
        const answer = options.find((option) => normalise(option) === normalise(availability));
        const fieldType = answer ? 'work availability' : 'question';
        scannedFields.set(id, { id, element: field, elements: group, field: fieldType, label, value: answer || '', description: fieldDescription(field), type: field.type, options });
        if (answer) { candidates.push({ id, field: fieldType, label, value: answer }); highlightField(field); }
        else questions.push({ id, label, type: field.type, options });
        continue;
      }

      const description = fieldDescription(field);
      if (!description) continue;
      const match = values.find(([label, value]) => value && matchesField(field, description, label));
      if (!match) {
        const missingProfileValue = values.find(([label, value]) => !value && matchesField(field, description, label));
        if (missingProfileValue) skipped.push(`${missingProfileValue[0]}:profile_value_missing`);
        if (!selectedValue(field)) {
          const label = readableFieldLabel(field, 'Pergunta');
          if (label) {
            const id = newCandidateId();
            const type = field instanceof HTMLSelectElement ? 'select' : field instanceof HTMLTextAreaElement ? 'textarea' : field.type || 'text';
            const options = field instanceof HTMLSelectElement ? Array.from(field.options).filter((option) => option.value && !option.disabled).map((option) => option.textContent?.trim() || option.value) : [];
            scannedFields.set(id, { id, element: field, field: 'question', label, value: '', description, type, options });
            questions.push({ id, label, type, options });
          }
        }
        continue;
      }
      const [fieldType] = match;
      const value = proposedValue(field, fieldType, match[1], profile);
      if (selectedValue(field)) {
        skipped.push(`${fieldType}:already_filled`);
        continue;
      }
      if (!canSetFieldValue(field, value)) {
        skipped.push(`${fieldType}:option_not_found`);
        continue;
      }

      const id = newCandidateId();
      const label = readableFieldLabel(field, fieldType);
      highlightField(field);
      const locationHint = { country: profile?.personal?.country || "" };
      scannedFields.set(id, { element: field, field: fieldType, label, value, description, locationHint });
      candidates.push({ id, field: fieldType, label, value });
    }

    if (candidates.length > 0) showPageMarker(candidates.length);
    const jobDescription = document.querySelector('[data-testid*="job-description"], #job-description, .job-post, article')?.textContent?.trim() || '';
    return {
      candidates, questions, skipped: [...new Set(skipped)], error: null,
      job: { title: document.title.slice(0, 300), description: jobDescription.slice(0, 8000) },
    };
  }

  async function fillSelected(fieldIds, commandId, answers = {}, resume = null) {
    if (!Array.isArray(fieldIds)) return { filled: [], skipped: [], error: "invalid_field_selection" };

    const selected = [...new Set(fieldIds)];
    const candidates = selected.map((id) => scannedFields.get(id));
    if (candidates.some((candidate) => !candidate)) {
      scannedFields.clear();
      clearVisualHighlights();
      return { filled: [], skipped: [], error: "preview_expired" };
    }

    const filled = [];
    const skipped = [];
    for (const candidate of candidates) {
      const { element, field, label, description, locationHint } = candidate;
      const value = field === 'question' ? String(answers[candidate.id] || '').trim() : candidate.value;
      reportPageProgress(commandId, "filling_field", label);
      if (!element.isConnected || fieldDescription(element) !== description) {
        skipped.push(`${label}:field_changed`);
      } else if (element.disabled || element.readOnly) {
        skipped.push(`${label}:field_unavailable`);
      } else if (!value) {
        skipped.push(`${label}:answer_missing`);
      } else if (candidate.type === 'file') {
        if (element.files?.length) { skipped.push(`${label}:already_filled`); continue; }
        if (!resume || resume.id !== candidate.resumeId || typeof resume.data !== 'string') {
          skipped.push(`${label}:resume_unavailable`); continue;
        }
        const bytes = Uint8Array.from(atob(resume.data), (character) => character.charCodeAt(0));
        if (bytes.length !== resume.size) { skipped.push(`${label}:resume_unavailable`); continue; }
        const extension = `.${resume.filename.split('.').at(-1).toLowerCase()}`;
        const accepted = element.accept.split(',').map((type) => type.trim().toLowerCase()).filter(Boolean);
        if (accepted.length && !accepted.some((type) => type === extension || type === resume.mime_type || type === '*/*')) {
          skipped.push(`${label}:file_type_unsupported`); continue;
        }
        const transfer = new DataTransfer();
        transfer.items.add(new File([bytes], resume.filename, { type: resume.mime_type }));
        element.files = transfer.files;
        element.dispatchEvent(new Event('input', { bubbles: true }));
        element.dispatchEvent(new Event('change', { bubbles: true }));
        if (element.files?.length) filled.push(label);
        else skipped.push(`${label}:fill_rejected`);
      } else if (candidate.elements?.some((item) => item.checked) || (candidate.type !== 'radio' && candidate.type !== 'checkbox' && selectedValue(element))) {
        skipped.push(`${label}:already_filled`);
      } else if (candidate.type === 'radio' || candidate.type === 'checkbox') {
        const requested = (candidate.type === 'checkbox' ? value.split(/\r?\n/) : [value])
          .map((part) => normalise(part.trim())).filter(Boolean);
        const selected = candidate.elements.filter((item) => requested.includes(normalise(readableFieldLabel(item, item.value))));
        if (!requested.length || selected.length !== requested.length || (candidate.type === 'radio' && selected.length !== 1)) {
          skipped.push(`${label}:option_not_found`);
        } else {
          for (const item of selected) {
            if (!item.isConnected || item.disabled) continue;
            if (!item.checked) item.click();
          }
          if (selected.every((item) => item.isConnected && item.checked)) filled.push(label);
          else skipped.push(`${label}:fill_rejected`);
        }
      } else if (element.getAttribute("role") === "combobox"
        ? await setComboboxValue(element, value, field, locationHint)
        : setFieldValue(element, value)) {
        filled.push(label);
      } else {
        skipped.push(`${label}:${selectedValue(element) ? "already_filled" : "option_not_found"}`);
      }
    }

    scannedFields.clear();
    clearVisualHighlights();
    return { filled: [...new Set(filled)], skipped: [...new Set(skipped)], error: null };
  }

  const messageListener = (message, _sender, sendResponse) => {
    try {
      if (["TRYMYPOST_SCAN_FIELDS_V2", "TRYMYPOST_FILL_SELECTED_V2"].includes(message?.type)
        && typeof message.expectedUrl === "string"
        && window.location.href !== message.expectedUrl) {
        scannedFields.clear();
        clearVisualHighlights();
        sendResponse({ candidates: [], filled: [], skipped: [], error: "scan_page_changed" });
        return false;
      }
      if (message?.type === "TRYMYPOST_SCAN_FIELDS_V2") {
        reportPageProgress(message.commandId, "page_message_received");
        sendResponse(scan(message.profile));
      } else if (message?.type === "TRYMYPOST_FILL_SELECTED_V2") {
        reportPageProgress(message.commandId, "page_message_received");
        void fillSelected(message.fieldIds, message.commandId, message.answers, message.resume).then(sendResponse).catch(() => {
          clearVisualHighlights();
          sendResponse({ filled: [], skipped: [], error: "page_fill_failed" });
        });
        return true;
      }
    } catch {
      clearVisualHighlights();
      sendResponse({ candidates: [], filled: [], skipped: [], error: "page_fill_failed" });
    }
  };
  window.__tryMyPostAutofillListener = messageListener;
  chrome.runtime.onMessage.addListener(messageListener);
})();
