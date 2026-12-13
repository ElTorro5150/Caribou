"use strict";

const el = (id) => document.getElementById(id);
const names = {google: "Google Calendar", outlook: "Outlook", file: "Imported file"};

function message(text, kind="") {
  const notice = el("connection-status");
  notice.textContent = text;
  notice.className = "notice" + (kind ? " " + kind : "");
}

async function api(payload) {
  let options;
  if (payload instanceof FormData) options = {method: "POST", body: payload};
  else if (payload) options = {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)};
  const response = await fetch("/api/integrations", options);
  if (response.status === 401) throw new Error("Return to CSMP and unlock it again to manage connections.");
  if (!response.ok) throw new Error("The connection could not be updated. Check the address or file and try again.");
  return response.json();
}

async function render() {
  const {calendar, voice} = await api();
  const sources = el("calendar-sources");
  sources.replaceChildren();
  el("refresh-links").hidden = !Object.keys(calendar).length;
  for (const [provider, status] of Object.entries(calendar)) {
    const row = document.createElement("li");
    const label = status.status === "ready" ? "Ready" : status.status === "unavailable"
      ? "Could not sync. Check the frame’s internet connection and copy the link again if needed." : "Waiting for first sync";
    row.textContent = (names[provider] || provider) + " · " + label + " ";
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "button secondary compact";
    remove.textContent = "Remove " + (names[provider] || provider);
    remove.addEventListener("click", () => run(() => api({action:"calendar-remove", provider}), "Calendar removed."));
    row.append(remove);
    sources.append(row);
  }
  el("voice-status").textContent = voice ? "A voice key is active." : "Voice control is disabled.";
  el("disable-voice").disabled = !voice;
}

async function run(action, success) {
  try {
    await action();
    await render();
    message(success, "success");
  } catch (error) {
    message(error.message, "error");
  }
}

const provider = el("provider");
const feed = el("feed");
const help = el("feed-help");
const googleHelp = help.textContent;
const note = el("feed-message");
const privacy = note.textContent;
const paste = el("paste-link");
const show = el("show-link");
const connect = el("connect-link");

// Only the unsaved draft is present in this field. Saved links never come back from CSMP.
function maskDraft(mask=true) {
  feed.type = mask ? "password" : "text";
  show.textContent = mask ? "Show link" : "Hide link";
  show.disabled = !feed.value;
}

function feedMessage(text, kind="") {
  note.textContent = text;
  note.className = kind ? "notice " + kind : "fineprint";
}

// Explain common copy mistakes locally. The service still validates the complete URL.
function linkProblem(value) {
  if (!value || !/^https:\/\//i.test(value)) return "Copy the entire HTTPS link, starting with https://.";
  if (value.length > 2048) return "This link is too long. Copy just the calendar link.";
  if (/[\s\\]/.test(value)) return "The link contains spaces or extra text. Copy just the link.";
  let url;
  try { url = new URL(value); }
  catch { return "The link looks incomplete. Copy it again from your calendar settings."; }
  const google = ["calendar.google.com", "www.google.com"].includes(url.hostname);
  const outlook = ["outlook.live.com", "outlook.office.com", "outlook.office365.com"].includes(url.hostname);
  if (!google && !outlook) return "Use a calendar link from Google Calendar or Outlook.";
  if ((provider.value === "google") !== google) return "Change Provider to " + (google ? names.google : names.outlook) + " for this link.";
  if (url.username || url.password || url.port || url.hash ||
      !url.pathname.startsWith(google ? "/calendar/ical/" : "/owa/calendar/") ||
      !url.pathname.toLowerCase().endsWith(".ics")) {
    return google ? "Copy the secret iCal address ending in .ics from Google Calendar settings."
                  : "Copy the published ICS link from Outlook. The HTML link opens a web page.";
  }
  return "";
}

function checkDraft() {
  const value = feed.value.trim();
  const issue = linkProblem(value);
  if (!value) maskDraft();
  show.disabled = !feed.value;
  feed.setAttribute("aria-invalid", String(Boolean(value && issue)));
  if (!value) feedMessage(privacy);
  else if (issue) feedMessage(issue, "error");
  else feedMessage("Link format looks right (" + value.length + " characters). Select Connect calendar to save.");
  return Boolean(value && !issue);
}

provider.addEventListener("change", () => {
  help.textContent = provider.value === "google" ? googleHelp : "In Outlook calendar sharing settings, copy the published ICS link.";
  checkDraft();
});
feed.addEventListener("input", checkDraft);
show.addEventListener("click", () => maskDraft(feed.type !== "password"));
document.addEventListener("visibilitychange", () => { if (document.hidden) maskDraft(); });
window.addEventListener("pagehide", () => {
  feed.value = "";
  checkDraft();
});

// Read the clipboard only on this button press. Never submit pasted data automatically.
paste.addEventListener("click", async () => {
  paste.disabled = connect.disabled = true;
  try {
    const value = (await navigator.clipboard.readText()).trim();
    if (!/^https:\/\//i.test(value) || value.length > 2048) {
      feedMessage(linkProblem(value), "error");
      return;
    }
    feed.value = value;
    maskDraft();
    checkDraft();
  } catch {
    feed.focus();
    feed.select();
    feedMessage("Touch and hold the link field and choose Paste, or press Ctrl+V or ⌘V.");
  } finally {
    paste.disabled = connect.disabled = false;
  }
});

el("subscribe").addEventListener("submit", async event => {
  event.preventDefault();
  if (connect.disabled || !checkDraft()) return;
  maskDraft();
  connect.disabled = paste.disabled = feed.disabled = provider.disabled = show.disabled = true;
  try {
    await api({action:"calendar-connect", provider:provider.value, url:feed.value.trim()});
    feed.value = "";
    feedMessage("Link saved. Caribou checks calendars every five minutes. Refresh the status below to check the first sync.", "success");
    await render().catch(() => message("Reopen Connections to check sync status.", "error"));
  } catch (error) {
    feedMessage(error.message, "error");
  } finally {
    connect.disabled = paste.disabled = feed.disabled = provider.disabled = false;
    maskDraft();
  }
});

el("refresh-links").addEventListener("click", async () => {
  const refresh = el("refresh-links");
  refresh.disabled = true;
  try {
    await render();
    if (!feed.value) feedMessage("Calendar status refreshed. The frame checks for updates every five minutes.");
  } catch (error) {
    feedMessage(error.message, "error");
  } finally {
    refresh.disabled = false;
  }
});
el("import").addEventListener("submit", event => {
  event.preventDefault();
  void run(async () => {
    await api(new FormData(event.target));
    event.target.reset();
  }, "Calendar imported.");
});
el("create-voice").addEventListener("click", () => {
  if (!el("disable-voice").disabled && !window.confirm("Replace the active voice key?")) return;
  void run(async () => {
    const {token} = await api({action:"voice-create"});
    const key = el("voice-key");
    key.textContent = "Authorization: Bearer " + token;
    key.hidden = false;
  }, "Copy the key to Home Assistant. This page shows it once.");
});
el("disable-voice").addEventListener("click", () => void run(async () => {
  await api({action:"voice-disable"});
  el("voice-key").textContent = "";
  el("voice-key").hidden = true;
}, "Voice key disabled."));
render().catch(error => message(error.message,"error"));
