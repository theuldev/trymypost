(() => {
  if (window.__tryMyPostPanelInstalled) return;
  window.__tryMyPostPanelInstalled = true;

  let host = null;
  let frame = null;
  let shell = null;
  let previousFocus = null;
  let frameOrigin = "";

  function close() {
    if (!host) return;
    host.remove();
    host = frame = shell = null;
    if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });
    previousFocus = null;
  }

  function toggle(panelUrl) {
    if (host?.isConnected) { close(); return; }
    const expected = new URL(chrome.runtime.getURL("popup.html"));
    const url = new URL(panelUrl);
    if (url.protocol !== expected.protocol || url.host !== expected.host || url.pathname !== expected.pathname) return;
    frameOrigin = `${url.protocol}//${url.host}`;
    previousFocus = document.activeElement;
    host = document.createElement("div");
    host.style.setProperty("all", "initial", "important");
    const shadow = host.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = `
      .shell { all: initial; box-sizing: border-box; position: fixed; inset: 16px 16px auto auto; margin: 0;
        width: min(440px, calc(100vw - 32px)); height: min(780px, calc(100dvh - 32px)); padding: 0;
        border: 1px solid var(--panel-border, #252527); border-radius: 24px; overflow: hidden;
        background: var(--panel-background, #080809); box-shadow: 0 18px 60px rgb(0 0 0 / .3); z-index: 2147483647;
      }
      .shell::backdrop { background: transparent; pointer-events: none; }
      iframe { display: block; box-sizing: border-box; width: 100%; height: 100%; border: 0; border-radius: 23px; background: transparent; }
      @media (max-width: 480px), (max-height: 360px) {
        .shell { inset: 8px 8px auto auto; width: min(440px, calc(100vw - 16px)); height: min(780px, calc(100dvh - 16px)); }
      }
    `;
    shell = document.createElement("div");
    shell.className = "shell";
    shell.setAttribute("popover", "manual");
    shell.setAttribute("role", "dialog");
    shell.setAttribute("aria-label", "TryMyPost — preencher candidatura");
    shell.setAttribute("aria-modal", "false");
    frame = document.createElement("iframe");
    frame.title = "TryMyPost — preencher candidatura";
    frame.src = url.href;
    frame.addEventListener("load", () => frame?.focus({ preventScroll: true }), { once: true });
    shell.append(frame);
    shadow.append(style, shell);
    document.documentElement.append(host);
    // A manual popover joins the top layer without blocking the application form.
    if (typeof shell.showPopover === "function") shell.showPopover();
  }

  document.addEventListener("keydown", (event) => {
    if (host && event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
    }
  }, true);
  window.addEventListener("message", (event) => {
    if (!frame || event.source !== frame.contentWindow || event.origin !== frameOrigin) return;
    if (event.data?.type === "TRYMYPOST_CLOSE_PANEL") close();
    if (event.data?.type === "TRYMYPOST_PANEL_THEME" && shell) {
      const light = event.data.theme === "light";
      shell.style.setProperty("--panel-background", light ? "#f4f7fb" : "#080809");
      shell.style.setProperty("--panel-border", light ? "#dbe4ee" : "#252527");
    }
  });
  chrome.runtime.onMessage.addListener((message, _sender, reply) => {
    if (message?.type === "TRYMYPOST_TOGGLE_PANEL") {
      toggle(message.panelUrl);
      reply({ open: Boolean(host?.isConnected) });
    } else if (message?.type === "TRYMYPOST_CLOSE_PANEL") {
      close();
      reply({ open: false });
    }
  });
})();
