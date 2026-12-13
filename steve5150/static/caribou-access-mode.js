(() => {
  "use strict";
  if (location.pathname !== "/") return;
  const card = document.getElementById("accessModeCard");
  const form = document.getElementById("accessModeForm");
  const mode = document.getElementById("accessMode");
  const password = document.getElementById("accessModePassword");
  const toggle = document.getElementById("toggleAccessPassword");
  const save = document.getElementById("saveAccessMode");
  const message = document.getElementById("accessModeMessage");
  const system = document.getElementById("systemCard");
  const lock = document.getElementById("lockButton");

  function reveal(visible) {
    password.type = visible ? "text" : "password";
    toggle.textContent = visible ? "Hide Password" : "Show Password";
  }

  function clearPassword() {
    reveal(false);
    password.value = "";
  }

  function disableControls(disabled) {
    for (const control of [mode, password, toggle, save]) control.disabled = disabled;
  }

  function hideCard() {
    clearPassword();
    disableControls(true);
    card.classList.add("hidden");
  }

  toggle.addEventListener("click", () => reveal(password.type === "password"));
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) reveal(false);
  });
  window.addEventListener("pagehide", clearPassword);
  if (lock) lock.addEventListener("click", hideCard);

  async function load() {
    try {
      const response = await fetch("/api/access-mode", {cache:"no-store"});
      if (!response.ok) return hideCard();
      const state = await response.json();
      if (system?.classList.contains("hidden")) return hideCard();
      mode.value = state.home ? "home" : "paired";
      card.classList.remove("hidden");
      if (!state.configured) clearPassword();
      disableControls(!state.configured);
      message.textContent = state.configured ? "" : "Create an access password in CSMP → Access Mode on the frame.";
    } catch (_) {
      hideCard();
    }
  }

  async function refresh() {
    if (system?.classList.contains("hidden")) return hideCard();
    try {
      const response = await fetch("/api/me", {cache:"no-store"});
      const info = await response.json();
      if (lock) lock.classList.toggle("hidden", info.homeNetwork === true);
    } catch (_) {}
    await load();
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (save.disabled) return;
    const body = JSON.stringify({home:mode.value === "home", password:password.value});
    clearPassword();
    disableControls(true);
    try {
      const response = await fetch("/api/access-mode", {
        method:"POST", headers:{"Content-Type":"application/json"}, body,
      });
      const result = await response.json();
      if (response.ok) {
        location.replace(location.pathname);
        return;
      }
      message.textContent = result.error === "try_later" ? "Too many attempts. Try again in 30 seconds." :
        "Could not save the access mode. Check the password and try again.";
    } catch (_) {
      message.textContent = "Could not save the access mode. Try again.";
    } finally {
      if (!card.classList.contains("hidden")) disableControls(false);
    }
  });

  // The primary panel already toggles its system card when a session opens or locks.
  if (system) new MutationObserver(refresh).observe(system, {attributes:true, attributeFilter:["class"]});
  if (!location.search) void refresh();
})();
