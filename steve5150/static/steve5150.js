(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const lockedCard = $("lockedCard");
  const pairCard = $("pairCard");
  const uploadCard = $("uploadCard");
  const photoPage = window.location.pathname === "/photos";
  const managePhotosLinkCard = $("managePhotosLinkCard");
  const managePhotosCard = $("managePhotosCard");
  const slideshowCard = $("slideshowCard");
  const scheduleCard = $("scheduleCard");
  const weatherCard = $("weatherCard");
  const statusCard = $("statusCard");
  const systemCard = $("systemCard");
  const scheduleEnabled = $("scheduleEnabled");
  const wakeTime = $("wakeTime");
  const sleepTime = $("sleepTime");
  const saveScheduleButton = $("saveScheduleButton");
  const scheduleStatus = $("scheduleStatus");
  const wakeDisplayButton = $("wakeDisplayButton");
  const sleepDisplayButton = $("sleepDisplayButton");
  const resumeDisplayButton = $("resumeDisplayButton");
  const displayControlStatus = $("displayControlStatus");
  const displayButtons = [wakeDisplayButton, sleepDisplayButton, resumeDisplayButton];
  const slideshowInterval = $("slideshowInterval");
  const slideshowOrder = $("slideshowOrder");
  const saveOrderButton = $("saveOrderButton");
  const orderStatus = $("orderStatus");
  const saveSlideshowButton = $("saveSlideshowButton");
  const slideshowStatus = $("slideshowStatus");
  const weatherEnabled = $("weatherEnabled");
  const hourlyForecastEnabled = $("hourlyForecastEnabled");
  const weatherCorner = $("weatherCorner");
  const weatherUnits = $("weatherUnits");
  const clockEnabled=$("clockEnabled"),clockStyle=$("clockStyle"),clockFormat=$("clockFormat"),clockCorner=$("clockCorner"),combineWidgets=$("combineWidgets");
  const weatherShowLocation=$("weatherShowLocation"),weatherShowSource=$("weatherShowSource"),weatherSource=$("weatherSource"),clockPreview=$("clockPreview");
  function widgetControls() {
    clockCorner.disabled = clockEnabled.checked && weatherEnabled.checked && combineWidgets.checked;
    clockFormat.disabled = clockStyle.value === "analog";
  }
  [clockEnabled,clockStyle,weatherEnabled,combineWidgets].forEach(control=>control.addEventListener("change",widgetControls));
  const saveWeatherButton = $("saveWeatherButton");
  const refreshWeatherButton = $("refreshWeatherButton");
  const weatherTemperature = $("weatherTemperature");
  const weatherDescription = $("weatherDescription");
  const weatherLocation = $("weatherLocation");
  const weatherStatus = $("weatherStatus");
  const weatherCountry = $("weatherCountry");
  const weatherQuery = $("weatherQuery");
  const weatherMatches = $("weatherMatches");
  const weatherTimezone = $("weatherTimezone");
  const weatherSearchStatus = $("weatherSearchStatus");
  const searchWeatherLocation = $("searchWeatherLocation");
  let scheduleTimezone = "America/Chicago";
  let activeTimezone = "America/Chicago";
  let locationChoices = [];
  let matchedLocationQuery = "";
  let matchedLocationCountry = "";
  const countryNames = new Intl.DisplayNames(["en"], {type:"region"});
  const countries = "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW".split(" ");
  countries.sort((a,b)=>countryNames.of(a).localeCompare(countryNames.of(b))).forEach(code=>weatherCountry.add(new Option(countryNames.of(code), code)));
  weatherCountry.value = "US";
  weatherMatches.addEventListener("change", ()=>{
    const choice=locationChoices.find(loc=>String(loc.id)===weatherMatches.value);
    if(choice) weatherTimezone.textContent="Selected time zone: "+choice.timezone+". Save to apply.";
  });
  searchWeatherLocation.addEventListener("click", async ()=>{
    searchWeatherLocation.disabled=true;
    weatherSearchStatus.textContent="Finding locations…";
    try {
      const query=weatherQuery.value.trim(),country=weatherCountry.value;
      const data=await jsonFetch("/api/weather/locations?"+new URLSearchParams({query,country}));
      if(weatherQuery.value.trim()!==query || weatherCountry.value!==country) throw new Error("Search changed. Find Location again.");
      matchedLocationQuery=query;matchedLocationCountry=country;
      locationChoices=data.locations;
      weatherMatches.replaceChildren(new Option("Choose a matching location", ""));
      locationChoices.forEach(loc=>weatherMatches.add(new Option(loc.label+" · "+loc.timezone, String(loc.id))));
      weatherSearchStatus.textContent=locationChoices.length ? "Choose the matching location, then save weather settings." : "No matches. Try the nearest city or check the country.";
    } catch(error) {weatherSearchStatus.textContent=error.message || "Location search failed.";}
    finally {searchWeatherLocation.disabled=false;}
  });
  const refreshStatusButton = $("refreshStatusButton");
  const statusFrameOS = $("statusFrameOS");
  const statusScene = $("statusScene");
  const statusPhotos = $("statusPhotos");
  const statusPhotoBytes = $("statusPhotoBytes");
  const statusStorageFree = $("statusStorageFree");
  const statusUptime = $("statusUptime");
  const statusUploader = $("statusUploader");
  const statusNetwork = $("statusNetwork");
  const statusInterval = $("statusInterval");
  const statusScreen = $("statusScreen");
  const statusLastUpload = $("statusLastUpload");
  const restartFrameosButton = $("restartFrameosButton");
  const restartUploaderButton = $("restartUploaderButton");
  const rebootSteveButton = $("rebootSteveButton");
  const shutdownSteveButton = $("shutdownSteveButton");
  const systemControlStatus = $("systemControlStatus");
  const systemButtons = [restartFrameosButton, restartUploaderButton, rebootSteveButton, shutdownSteveButton];
  const statusMessage = $("statusMessage");
  const unlockButton = $("unlockButton");
  const pairButton = $("pairButton");
  const lockButton = $("lockButton");
  const deviceName = $("deviceName");
  const deviceLabel = $("deviceLabel");
  const fileInput = $("fileInput");
  const dropZone = $("dropZone");
  const selection = $("selection");
  const uploadButton = $("uploadButton");
  const progressWrap = $("progressWrap");
  const progressBar = $("progressBar");
  const progressText = $("progressText");
  const results = $("results");
  const refreshPhotosButton = $("refreshPhotosButton");
  const photoGrid = $("photoGrid");
  const photoManagerStatus = $("photoManagerStatus");
  const notice = $("notice");
  const pairingToken = new URLSearchParams(window.location.search).get("pair") || "";
  // A public shortcut can request one fixed page. Only follow it after CSMP unlocks.
  const calendarShortcut = !pairingToken && window.location.pathname === "/" &&
    window.location.search === "?open=calendar" && Boolean(systemCard.querySelector('a[href="/integrations"]'));
  if (pairingToken) {
    // Keep the one-time enrollment secret in memory only. Do not leave it in
    // browser history, screenshots of the address bar, or copied page URLs.
    history.replaceState({}, "", window.location.pathname || "/");
  }

  let selectedFiles = [];

  function showNotice(message, kind = "") {
    notice.textContent = message;
    notice.className = "notice" + (kind ? " " + kind : "");
  }

  function clearNotice() {
    notice.textContent = "";
    notice.className = "notice hidden";
  }

  function setUnlocked(name) {
    if (calendarShortcut) {
      window.location.replace("/integrations");
      return;
    }
    if (!photoPage) { $("remoteAccessCard").classList.remove("hidden"); refreshRemoteAccess(); }
    $("startupCard").classList.remove("hidden");
    $("supportCard").classList.remove("hidden");
    lockedCard.classList.add("hidden");
    pairCard.classList.add("hidden");
    uploadCard.classList.remove("hidden");
    managePhotosCard.classList.add("hidden");
    managePhotosLinkCard.classList.remove("hidden");
    slideshowCard.classList.remove("hidden");
    scheduleCard.classList.remove("hidden");
    weatherCard.classList.remove("hidden");
    statusCard.classList.remove("hidden");
    systemCard.classList.remove("hidden");
    deviceLabel.textContent = "Unlocked for " + name;
    if (photoPage) {
      $("startupCard").classList.add("hidden");
      $("supportCard").classList.add("hidden");
      [uploadCard, managePhotosLinkCard, slideshowCard, scheduleCard, weatherCard, statusCard, systemCard].forEach((card) => card.classList.add("hidden"));
      managePhotosCard.classList.remove("hidden");
      document.querySelector("h1").textContent = "Manage Photos";
      document.title = "Manage Photos - Caribou";
      document.querySelector(".hero p").textContent = "Browse Caribou's display copies.";
      void loadPhotos();
      return;
    }
    void loadDisplaySchedule();
    void loadDisplayControl();
    void loadSlideshow();
    void loadWeather();
    void loadStatus();
    void loadSupport();
    void loadStartup();
    void loadSystemControl();
  }

  function setLocked() {
    $("remoteAccessCard").classList.add("hidden"); clearRemoteQr();
    $("startupCard").classList.add("hidden");
    $("supportCard").classList.add("hidden");
    loadedPhotos = [];
    photoGrid.replaceChildren();
    photoSummary.textContent = "";
    uploadCard.classList.add("hidden");
    managePhotosLinkCard.classList.add("hidden");
    managePhotosCard.classList.add("hidden");
    slideshowCard.classList.add("hidden");
    scheduleCard.classList.add("hidden");
    weatherCard.classList.add("hidden");
    statusCard.classList.add("hidden");
    renderSecurityUpdates(null);
    systemCard.classList.add("hidden");
    lockedCard.classList.remove("hidden");
  }

  function base64urlToBytes(value) {
    const pad = "=".repeat((4 - (value.length % 4)) % 4);
    const base64 = (value + pad).replace(/-/g, "+").replace(/_/g, "/");
    const raw = atob(base64);
    return Uint8Array.from(raw, (ch) => ch.charCodeAt(0));
  }

  function bytesToBase64url(value) {
    if (value == null) return null;
    const bytes = new Uint8Array(value);
    let binary = "";
    for (const byte of bytes) binary += String.fromCharCode(byte);
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }

  function creationOptionsFromJSON(options) {
    const copy = structuredClone(options);
    delete copy.flowId;
    delete copy.deviceName;
    copy.challenge = base64urlToBytes(copy.challenge);
    copy.user.id = base64urlToBytes(copy.user.id);
    if (Array.isArray(copy.excludeCredentials)) {
      copy.excludeCredentials = copy.excludeCredentials.map((item) => ({
        ...item,
        id: base64urlToBytes(item.id),
      }));
    }
    return copy;
  }

  function requestOptionsFromJSON(options) {
    const copy = structuredClone(options);
    delete copy.flowId;
    copy.challenge = base64urlToBytes(copy.challenge);
    if (Array.isArray(copy.allowCredentials)) {
      copy.allowCredentials = copy.allowCredentials.map((item) => ({
        ...item,
        id: base64urlToBytes(item.id),
      }));
    }
    return copy;
  }

  function registrationCredentialToJSON(credential) {
    return {
      id: credential.id,
      rawId: bytesToBase64url(credential.rawId),
      type: credential.type,
      authenticatorAttachment: credential.authenticatorAttachment,
      clientExtensionResults: credential.getClientExtensionResults(),
      response: {
        clientDataJSON: bytesToBase64url(credential.response.clientDataJSON),
        attestationObject: bytesToBase64url(credential.response.attestationObject),
        transports:
          typeof credential.response.getTransports === "function"
            ? credential.response.getTransports()
            : [],
      },
    };
  }

  function authenticationCredentialToJSON(credential) {
    return {
      id: credential.id,
      rawId: bytesToBase64url(credential.rawId),
      type: credential.type,
      authenticatorAttachment: credential.authenticatorAttachment,
      clientExtensionResults: credential.getClientExtensionResults(),
      response: {
        clientDataJSON: bytesToBase64url(credential.response.clientDataJSON),
        authenticatorData: bytesToBase64url(credential.response.authenticatorData),
        signature: bytesToBase64url(credential.response.signature),
        userHandle: bytesToBase64url(credential.response.userHandle),
      },
    };
  }

  async function jsonFetch(url, options = {}) {
    const response = await fetch(url, {
      credentials: "same-origin",
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(payload.error || "Request failed");
      error.status = response.status;
      throw error;
    }
    return payload;
  }

  let remoteNodeId=null, remoteTimer=null;
  function clearRemoteQr() {
    if(remoteTimer) clearTimeout(remoteTimer);
    remoteTimer=null;
    $("remoteAccessQr").removeAttribute("src");$("remoteAccessQr").classList.add("hidden");
    $("remoteAccessLink").removeAttribute("href");$("remoteAccessLink").classList.add("hidden");
    $("remoteAccountLabel").textContent="";remoteNodeId=null;
  }
  function remoteQr(qr,url,label) {
    $("remoteAccessQr").src=qr;$("remoteAccessQr").classList.remove("hidden");
    $("remoteAccessLink").href=url;$("remoteAccessLink").textContent=label;
    $("remoteAccessLink").classList.remove("hidden");
  }
  async function refreshRemoteAccess() {
    clearRemoteQr();
    try {
      const data=await jsonFetch("/api/remote-access"),r=data.remoteAccess;
      const messages={unavailable:"Remote access needs the administrator update.","needs-sign-in":"Sign in to your Tailscale account.","signing-in":"Scan the private sign-in code, then refresh.",disconnected:"Tailscale is disconnected. Check Caribou's Internet connection.","confirm-account":"Check the account below, then confirm it.","https-setup-required":"Enable HTTPS certificates in your Tailscale account, then refresh.",paused:"Remote uploads are paused.",connected:"Remote uploads are ready. Connect your phone to Tailscale."};
      $("remoteAccessMessage").textContent=messages[r.state]||"Remote access unavailable.";
      if(r.state==="device-approval-required") $("remoteAccessMessage").textContent="Approve Caribou in your Tailscale admin console, then Refresh.";
      if(r.state==="pause-pending") $("remoteAccessMessage").textContent="Pausing has not finished. Try Pause Remote Uploads again.";
      if(r.state==="web-unavailable") $("remoteAccessMessage").textContent="Tailscale is connected but the uploader is not ready. Try Enable Remote Uploads.";
      $("remoteAccountLabel").textContent=data.localOwner ? (r.accountLabel||"") : "Manage remote access from Caribou's local address.";
      remoteNodeId=r.nodeId||null;
      $("remoteSignIn").disabled=!data.localOwner||!r.installed||r.connected||r.state==="device-approval-required";
      $("remoteCancel").disabled=!data.localOwner||r.state!=="signing-in";
      $("remoteConfirm").disabled=!data.localOwner||!r.canConfirm;
      $("remoteEnable").disabled=!data.localOwner||!r.canEnable;
      $("remotePause").disabled=!data.localOwner||!r.installed;
      $("remoteSignOut").disabled=!data.localOwner||!r.installed;
      $("remoteInvite").disabled=!data.localOwner||!r.webEnabled;
      if(r.loginQr&&r.loginUrl) remoteQr(r.loginQr,r.loginUrl,"Open Tailscale sign-in");
      else if(r.webEnabled&&r.accessQr&&r.url) remoteQr(r.accessQr,r.url,"Open remote photo uploader");
      if(data.localOwner&&r.state==="signing-in") remoteTimer=setTimeout(refreshRemoteAccess,10000);
    } catch(error) {$("remoteAccessMessage").textContent="Remote access status is unavailable. Try Refresh.";}
  }
  function confirmAction(message) {
    const dialog = $("actionConfirmation");
    if (dialog.open) return Promise.resolve(false);
    $("actionConfirmationMessage").textContent = message;
    dialog.returnValue = "no";
    return new Promise((resolve) => {
      dialog.addEventListener("close", () => resolve(dialog.returnValue === "yes"), { once: true });
      dialog.showModal();
    });
  }

  async function remoteAction(action,confirmation) {
    const descriptions = {
      "begin-login": "Start signing Caribou in to Tailscale?",
      "cancel-login": "Cancel the pending Tailscale sign-in?",
      "confirm-account": "Approve this Tailscale account for Caribou?",
      "enable-web": "Enable photo uploads from your Tailscale network?",
      "disable-web": "Pause remote photo uploads? Caribou will stay signed in.",
      "sign-out": "Sign Caribou out of Tailscale? Remote uploads will stop."
    };
    if (!await confirmAction(descriptions[action])) return;
    const payload={action,confirmation};if(action==="confirm-account")payload.nodeId=remoteNodeId;
    clearRemoteQr();$("remoteAccessMessage").textContent="Working...";
    try {await jsonFetch("/api/remote-access",{method:"POST",body:JSON.stringify(payload)});await refreshRemoteAccess();}
    catch(error) {$("remoteAccessMessage").textContent="Could not finish. Refresh status before trying again.";}
  }
  $("remoteRefresh").addEventListener("click",refreshRemoteAccess);
  [["remoteSignIn","begin-login","Sign in"],["remoteCancel","cancel-login","Cancel"],["remoteConfirm","confirm-account","Connect"],["remoteEnable","enable-web","Enable"],["remotePause","disable-web","Pause"],["remoteSignOut","sign-out","Sign out"]].forEach(([id,action,confirmation])=>$(id).addEventListener("click",()=>remoteAction(action,confirmation)));
  $("remoteInvite").addEventListener("click",async()=>{
    if (!await confirmAction("Create a one-time remote phone pairing invitation that expires in five minutes?")) return;
    clearRemoteQr();
    try {const invite=await jsonFetch("/api/remote-access/invite",{method:"POST",body:JSON.stringify({confirmation:"Pair"})});remoteQr(invite.qr,invite.url,"Open remote phone pairing");$("remoteAccessMessage").textContent="Scan this private invitation with your Tailscale-connected phone. It can be used once and expires in five minutes.";remoteTimer=setTimeout(refreshRemoteAccess,300000);}
    catch(error) {$("remoteAccessMessage").textContent="Enable remote access before pairing your phone.";}
  });

  async function checkSession() {
    const response = await fetch("/api/me", { credentials: "same-origin" });
    const payload = await response.json();
    if (response.ok && payload.authenticated === true) {
      setUnlocked(payload.deviceName);
      return true;
    }
    setLocked();
    if (calendarShortcut) showNotice("Unlock CSMP to connect a calendar.");
    return false;
  }

  function renderDisplayControl(control) {
    activeTimezone = control.timezone || "America/Chicago";
    $("scheduleTimezoneNotice").textContent = control.timezoneSupported ? "Active schedule time zone: " + activeTimezone : "Schedule currently follows America/Chicago. The location-linked scheduler awaits an administrator update.";
    displayButtons.forEach((button) => { button.disabled = !control.ready || (button !== resumeDisplayButton && !control.timezoneSupported && scheduleTimezone !== "America/Chicago"); });
    if (!control.ready) {
      displayControlStatus.textContent = "Screen controls need the administrator helper update, or the helper is unavailable.";
    } else if (control.error) {
      displayControlStatus.textContent = "The screen command failed. You can retry.";
    } else if (control.mode === "auto") {
      displayControlStatus.textContent = "Following the saved schedule" +
        (control.screenAwake === null ? " (automatic control is disabled)." : control.screenAwake ? "; screen on." : "; screen off.");
    } else {
      const until = control.overrideUntil === null ? "until Resume Schedule or a reboot" : "until " +
        new Date(control.overrideUntil * 1000).toLocaleTimeString([], { timeZone: activeTimezone, hour: "2-digit", minute: "2-digit" }) + " " + activeTimezone;
      displayControlStatus.textContent = (control.mode === "awake" ? "Screen on " : "Screen off ") + until + ".";
    }
  }

  async function loadDisplayControl() {
    try {
      renderDisplayControl(await jsonFetch("/api/display-control"));
    } catch (error) {
      displayButtons.forEach((button) => { button.disabled = true; });
      if (error.status === 401) setLocked();
      displayControlStatus.textContent = "Could not load screen control status.";
    }
  }

  async function requestDisplayControl(mode) {
    displayButtons.forEach((button) => { button.disabled = true; });
    displayControlStatus.textContent = "Requesting screen control…";
    try {
      const requested = await jsonFetch("/api/display-control", { method: "POST", body: JSON.stringify({ mode }) });
      for (let attempt = 0; attempt < 15; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        const control = await jsonFetch("/api/display-control");
        if (control.ready && control.requestId === requested.requestId) {
          renderDisplayControl(control);
          if (!control.applied) showNotice("The screen command failed. You can retry.", "error");
          return;
        }
      }
      displayControlStatus.textContent = "Request saved; awaiting the helper. The next timer check is within about a minute.";
      displayButtons.forEach((button) => { button.disabled = false; });
    } catch (error) {
      if (error.status === 401) setLocked();
      showNotice(error.message || "Could not control the screen.", "error");
      await loadDisplayControl();
    }
  }

  async function loadDisplaySchedule() {
    scheduleStatus.textContent = "Loading saved schedule…";
    try {
      const schedule = await jsonFetch("/api/display-schedule");
      scheduleTimezone = schedule.timezone || "America/Chicago";
      scheduleEnabled.checked = Boolean(schedule.enabled);
      wakeTime.value = schedule.wakeTime || "07:30";
      sleepTime.value = schedule.sleepTime || "19:30";
      scheduleStatus.textContent = schedule.enabled
        ? "Saved schedule: wake " + schedule.wakeTime + " / sleep " + schedule.sleepTime + " (" + (schedule.timezone || "America/Chicago") + " time)."
        : "Saved schedule is disabled.";
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your uploader session expired. Unlock again.", "error");
        return;
      }
      scheduleStatus.textContent = "Could not load the display schedule.";
      showNotice(error.message || "Could not load the display schedule.", "error");
    }
  }

  async function saveDisplaySchedule() {
    clearNotice();
    saveScheduleButton.disabled = true;
    scheduleStatus.textContent = "Saving…";
    try {
      if (!wakeTime.value || !sleepTime.value) {
        throw new Error("Choose both a wake time and a sleep time.");
      }
      const schedule = await jsonFetch("/api/display-schedule", {
        method: "POST",
        body: JSON.stringify({
          enabled: scheduleEnabled.checked,
          wakeTime: wakeTime.value,
          sleepTime: sleepTime.value,
        }),
      });
      scheduleTimezone = schedule.timezone || "America/Chicago";
      scheduleEnabled.checked = Boolean(schedule.enabled);
      scheduleTimezone = schedule.timezone || "America/Chicago";
      wakeTime.value = schedule.wakeTime;
      sleepTime.value = schedule.sleepTime;
      void loadDisplayControl();
      scheduleStatus.textContent = schedule.enabled
        ? "Saved wake " + schedule.wakeTime + " / sleep " + schedule.sleepTime + " (" + (schedule.timezone || "America/Chicago") + " time)."
        : "Saved. Automatic display sleep / wake is disabled.";
      showNotice("Display schedule saved.", "success");
      void loadDisplayControl();
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your uploader session expired. Unlock again.", "error");
        return;
      }
      scheduleStatus.textContent = "Schedule was not saved.";
      showNotice(error.message || "Could not save the display schedule.", "error");
    } finally {
      saveScheduleButton.disabled = false;
    }
  }

  let loadedPhotos = [];
  const photoSort = $("photoSort");
  const photoSummary = $("photoSummary");
  photoSort.addEventListener("change", () => renderPhotoGrid(loadedPhotos));

  function renderPhotoGrid(photos) {
    const sorted = [...photos].sort((a, b) => {
      const byName = String(a.name).localeCompare(String(b.name), undefined, {numeric:true});
      if (photoSort.value === "name") return byName;
      if (photoSort.value === "largest") return Number(b.bytes) - Number(a.bytes) || byName;
      const byDate = Number(b.modifiedNs) - Number(a.modifiedNs);
      return (photoSort.value === "oldest" ? -byDate : byDate) || byName;
    });
    photoSummary.textContent = photos.length + (photos.length === 1 ? " photo · " : " photos · ") +
      formatBytes(photos.reduce((total, photo) => total + Number(photo.bytes || 0), 0));
    photoGrid.textContent = "";
    if (!photos.length) {
      photoManagerStatus.textContent = "No photos are stored on Caribou.";
      return;
    }

    for (const photo of sorted) {
      const card = document.createElement("article");
      card.className = "photoTile";

      const image = document.createElement("img");
      image.className = "photoThumb";
      image.loading = "lazy";
      image.alt = photo.name;
      image.src =
        "/api/photos/view?name=" +
        encodeURIComponent(photo.name) +
        "&v=" +
        encodeURIComponent(String(photo.modifiedNs || ""));
      card.appendChild(image);

      const meta = document.createElement("div");
      meta.className = "photoMeta";

      const name = document.createElement("strong");
      name.className = "photoName";
      name.textContent = photo.name;
      meta.appendChild(name);

      const size = document.createElement("span");
      size.className = "fineprint";
      const modified = new Date(Number(photo.modifiedNs) / 1000000);
      size.textContent = formatBytes(Number(photo.bytes || 0)) +
        (Number.isFinite(modified.getTime()) ? " · " + modified.toLocaleDateString([], {year:"numeric",month:"short",day:"numeric"}) : "");
      meta.appendChild(size);

      const remove = document.createElement("button");
      remove.className = "button danger compact photoDelete";
      remove.textContent = "Delete";
      remove.addEventListener("click", () => deletePhoto(photo.name, remove));
      meta.appendChild(remove);

      card.appendChild(meta);
      photoGrid.appendChild(card);
    }
    photoManagerStatus.textContent =
      photos.length === 1 ? "1 photo on Caribou." : photos.length + " photos on Caribou.";
  }

  async function loadPhotos() {
    refreshPhotosButton.disabled = true;
    photoManagerStatus.textContent = "Loading photos…";
    try {
      const payload = await jsonFetch("/api/photos");
      loadedPhotos = Array.isArray(payload.photos) ? payload.photos : [];
      renderPhotoGrid(loadedPhotos);
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your CSMP session expired. Unlock again.", "error");
        return;
      }
      photoManagerStatus.textContent = "Could not load photos.";
    } finally {
      refreshPhotosButton.disabled = false;
    }
  }

  async function deletePhoto(filename, button) {
    const confirmed = window.confirm(
      'Delete "' + filename + '" from Caribou?\n\nThis removes only Caribou\'s optimized display copy.'
    );
    if (!confirmed) return;

    clearNotice();
    button.disabled = true;
    try {
      const payload = await jsonFetch("/api/photos/delete", {
        method: "POST",
        body: JSON.stringify({ filename, confirmName: filename }),
      });
      showNotice('Deleted "' + payload.deleted + '" from Caribou.', "success");
      await loadPhotos();
      void loadStatus();
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your CSMP session expired. Unlock again.", "error");
        return;
      }
      if (error.status === 409) {
        showNotice("Caribou keeps at least one photo. Upload another photo before deleting the last one.", "error");
      } else {
        showNotice(error.message || "Could not delete that photo.", "error");
      }
      button.disabled = false;
    }
  }

  async function loadSlideshow() {
    slideshowStatus.textContent = "Loading current slideshow settings…";
    try {
      const slideshow = await jsonFetch("/api/slideshow");
      slideshowInterval.value = String(slideshow.intervalSeconds);
      slideshowOrder.value = slideshow.imageOrder || "";
      orderStatus.textContent = slideshow.imageOrder ? "Current order: " + (slideshow.imageOrder === "random" ? "Random." : "Alphabetical.") : "Current photo order unavailable. Choose an order to set it.";
      slideshowStatus.textContent =
        slideshow.intervalSeconds === null
          ? "Current interval is unavailable. Choose a preset to set it."
          : "Current interval: " + intervalLabel(slideshow.intervalSeconds) + ".";
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your CSMP session expired. Unlock again.", "error");
        return;
      }
      slideshowStatus.textContent = "Could not load slideshow settings.";
    }
  }

  async function savePhotoOrder() {
    saveOrderButton.disabled = true;
    orderStatus.textContent = "Saving photo order…";
    try {
      const payload = await jsonFetch("/api/slideshow/order", {method:"POST",body:JSON.stringify({imageOrder:slideshowOrder.value})});
      slideshowOrder.value = payload.imageOrder;
      orderStatus.textContent = "Saved. Photo order: " + (payload.imageOrder === "random" ? "Random." : "Alphabetical.");
      void loadStatus();
    } catch (error) {
      if (error.status === 401) setLocked();
      orderStatus.textContent = "Photo order was not saved. " + (error.message || "Try again.");
    } finally { saveOrderButton.disabled = false; }
  }

  async function saveSlideshow() {
    clearNotice();
    saveSlideshowButton.disabled = true;
    slideshowStatus.textContent = "Saving…";
    try {
      const intervalSeconds = Number(slideshowInterval.value);
      const slideshow = await jsonFetch("/api/slideshow", {
        method: "POST",
        body: JSON.stringify({ intervalSeconds }),
      });
      slideshowInterval.value = String(slideshow.intervalSeconds);
      slideshowStatus.textContent =
        "Saved. Caribou is running at " + intervalLabel(slideshow.intervalSeconds) + ".";
      showNotice("Slideshow interval saved.", "success");
      void loadStatus();
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your CSMP session expired. Unlock again.", "error");
        return;
      }
      slideshowStatus.textContent = "Slideshow interval was not saved.";
      showNotice(error.message || "Could not change the slideshow interval.", "error");
    } finally {
      saveSlideshowButton.disabled = false;
    }
  }

  function renderWeather(payload) {
    weatherEnabled.checked = Boolean(payload.enabled);
    hourlyForecastEnabled.checked = payload.hourlyForecastEnabled !== false;
    const clock=payload.clock || {};
    clockStyle.value = clock.style === "analog" ? "analog" : "digital";
    clockEnabled.checked=Boolean(clock.enabled);clockFormat.value=clock.format || "12";clockCorner.value=clock.corner || "upper-left";combineWidgets.checked=Boolean(clock.combined);
    weatherShowLocation.checked=payload.showLocation !== false;weatherShowSource.checked=payload.showSource !== false;
    weatherSource.textContent=payload.sourceLabel ? "Weather source: "+payload.sourceLabel : "Source available after weather refresh.";
    clockPreview.textContent="Local time: "+(clock.text || "—")+" · "+(clock.timezone || payload.timezone || "America/Chicago");
    widgetControls();
    weatherCorner.value = payload.corner || "lower-right";
    weatherUnits.value = payload.units || "fahrenheit";
    weatherLocation.textContent = payload.location || "Chicago, IL 60601";
    weatherQuery.value=payload.locationQuery || "";
    weatherTimezone.textContent="Weather time zone: "+(payload.timezone || "America/Chicago");
    weatherMatches.replaceChildren(new Option(payload.location || "Current location", payload.selectedLocation ? String(payload.selectedLocation.id) : ""));
    locationChoices=payload.selectedLocation ? [payload.selectedLocation] : [];
    if(payload.selectedLocation && payload.selectedLocation.country) weatherCountry.value=payload.selectedLocation.country;
    matchedLocationQuery=weatherQuery.value.trim();matchedLocationCountry=weatherCountry.value;
    const current = payload.weather || null;
    if (current && Number.isFinite(Number(current.temperatureF))) {
      const celsius = weatherUnits.value === "celsius";
      weatherTemperature.textContent = Math.round(celsius ? (Number(current.temperatureF) - 32) * 5 / 9 : Number(current.temperatureF)) + (celsius ? "\u00b0C" : "\u00b0F");
      weatherDescription.textContent = current.description || "Current conditions";
      weatherStatus.textContent = payload.enabled
        ? "Overlay enabled · " + (current.fetchedAt ? "updated " + new Date(current.fetchedAt).toLocaleTimeString([], {timeZone:payload.timezone || activeTimezone, hour:"numeric", minute:"2-digit"}) : "weather loaded")
        : "Weather loaded; overlay is disabled.";
    } else {
      weatherTemperature.textContent = "—";
      weatherDescription.textContent = "No weather loaded";
      weatherStatus.textContent = payload.enabled
        ? "Overlay enabled; refresh weather to load current conditions."
        : "Weather overlay is disabled.";
    }
  }

  const frameTimeZone = $("frameTimeZone");
  const saveFrameTimeZone = $("saveFrameTimeZone");
  const frameTimeZoneStatus = $("frameTimeZoneStatus");

  async function loadFrameTimeZone() {
    if (!frameTimeZone) return;
    frameTimeZone.disabled = true;
    saveFrameTimeZone.disabled = true;
    try {
      const payload = await jsonFetch("/api/time-zone");
      frameTimeZone.replaceChildren(...payload.timeZones.map(zone => new Option(zone.replaceAll("_", " "), zone)));
      frameTimeZone.value = payload.timeZone;
      frameTimeZone.disabled = false;
      saveFrameTimeZone.disabled = false;
      frameTimeZoneStatus.textContent = "";
    } catch (error) {
      frameTimeZoneStatus.textContent = error.message || "Could not load the frame time zone.";
    }
  }

  if (saveFrameTimeZone) {
    saveFrameTimeZone.addEventListener("click", async () => {
      frameTimeZone.disabled = true;
      saveFrameTimeZone.disabled = true;
      frameTimeZoneStatus.textContent = "Saving time zone…";
      try {
        const result = await jsonFetch("/api/time-zone", {
          method: "POST", body: JSON.stringify({ timeZone: frameTimeZone.value }),
        });
        frameTimeZone.value = result.timeZone;
        frameTimeZoneStatus.textContent = "Frame time zone saved.";
        void jsonFetch("/api/weather").then(payload => {
          clockPreview.textContent = "Local time: " + (payload.clock?.text || "—") + " · " + result.timeZone;
        }).catch(() => {});
        void loadDisplaySchedule();
        void loadDisplayControl();
      } catch (error) {
        if (error.status === 401) setLocked();
        frameTimeZoneStatus.textContent = error.message || "Could not save the frame time zone.";
      } finally {
        frameTimeZone.disabled = false;
        saveFrameTimeZone.disabled = false;
      }
    });
  }

  async function loadWeather() {
    void loadFrameTimeZone();
    weatherStatus.textContent = "Loading weather settings…";
    try {
      renderWeather(await jsonFetch("/api/weather"));
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your CSMP session expired. Unlock again.", "error");
        return;
      }
      weatherStatus.textContent = "Could not load weather settings.";
    }
  }

  async function saveWeather() {
    clearNotice();
    saveWeatherButton.disabled = true;
    try {
      if(locationChoices.length && !weatherMatches.value) throw new Error("Choose a matching location before saving.");
      if(weatherQuery.value.trim()!==matchedLocationQuery || weatherCountry.value!==matchedLocationCountry) throw new Error("Find Location and choose a match before saving a changed location.");
      const payload = await jsonFetch("/api/weather", {
        method: "POST",
        body: JSON.stringify({
          enabled: weatherEnabled.checked,
          hourlyForecastEnabled: hourlyForecastEnabled.checked,
          corner: weatherCorner.value,
          units: weatherUnits.value,
          clockEnabled:clockEnabled.checked,clockStyle:clockStyle.value,clockFormat:clockFormat.value,
          clockCorner:clockCorner.value,combineWidgets:combineWidgets.checked,
          showLocation:weatherShowLocation.checked,showSource:weatherShowSource.checked,
          locationQuery:weatherQuery.value.trim(),
          ...(weatherMatches.value ? {locationId:Number(weatherMatches.value)} : {}),
        }),
      });
      renderWeather(payload);
      weatherSearchStatus.textContent="Location and weather settings saved.";
      showNotice("Weather and clock settings saved.", "success");
      void loadDisplaySchedule();
      void loadDisplayControl();
      void refreshWeather();
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your CSMP session expired. Unlock again.", "error");
        return;
      }
      showNotice(error.message || "Could not save weather settings.", "error");
    } finally {
      saveWeatherButton.disabled = false;
    }
  }

  async function refreshWeather() {
    clearNotice();
    refreshWeatherButton.disabled = true;
    weatherStatus.textContent = "Refreshing weather…";
    try {
      const payload = await jsonFetch("/api/weather/refresh", {
        method: "POST",
        body: "{}",
      });
      renderWeather(payload);
      showNotice("Weather refreshed.", "success");
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your CSMP session expired. Unlock again.", "error");
        return;
      }
      weatherStatus.textContent = "Weather refresh failed; the previous reading is unchanged.";
      showNotice(error.message || "Could not refresh weather.", "error");
    } finally {
      refreshWeatherButton.disabled = false;
    }
  }

  function intervalLabel(seconds) {
    const value = Number(seconds);
    if (value < 60) return value + " seconds";
    const minutes = value / 60;
    return minutes === 1 ? "1 minute" : minutes + " minutes";
  }

  function formatUptime(seconds) {
    const value = Number(seconds);
    if (!Number.isFinite(value) || value < 0) return "—";
    const days = Math.floor(value / 86400);
    const hours = Math.floor((value % 86400) / 3600);
    const minutes = Math.floor((value % 3600) / 60);
    if (days) return days + "d " + hours + "h";
    if (hours) return hours + "h " + minutes + "m";
    return minutes + "m";
  }

  async function loadSystemControl() {
    try {
      const capability = await jsonFetch("/api/system-control");
      const allowed = (action) => capability.ready && (capability.actions || []).includes(action);
      restartFrameosButton.disabled = !allowed("restart-frameos");
      restartUploaderButton.disabled = !allowed("restart-uploader");
      rebootSteveButton.disabled = !allowed("reboot");
      shutdownSteveButton.disabled = !allowed("shutdown");
      systemControlStatus.textContent = capability.powerPaused
        ? "Reboot and shutdown are paused during security updates. Refresh Status to check again."
        : capability.ready ? "Ready. Choose an action, then confirm."
        : "System controls require the administrator service update.";
    } catch (error) {
      systemButtons.forEach((button) => { button.disabled = true; });
      if (error.status === 401) setLocked();
      systemControlStatus.textContent = "System controls are unavailable.";
    }
  }

  async function requestSystemControl(action) {
    clearNotice();
    const phrases = { "restart-frameos": "Restart", "restart-uploader": "Restart Uploader", reboot: "Reboot", shutdown: "Shut Down" };
    const descriptions = { "restart-frameos": "Restart the slideshow service?", "restart-uploader": "Restart local and remote CSMP? Finish any uploads first. CSMP will briefly disconnect; the slideshow keeps running.", reboot: "Reboot Caribou? He will briefly go offline.", shutdown: "Shut down Caribou? He will need a physical power-on." };
    if (!await confirmAction(descriptions[action])) return;
    systemButtons.forEach((button) => { button.disabled = true; });
    systemControlStatus.classList.remove("resultBad");
    systemControlStatus.textContent = "Requesting system action...";
    try {
      const outcome = await jsonFetch("/api/system-control", { method: "POST", body: JSON.stringify({ action, confirmation: phrases[action] }) });
      if (!outcome.ok) throw new Error("The action was not confirmed.");
      systemControlStatus.textContent = action === "restart-frameos" ? "FrameOS restarted. Power controls pause for one minute."
        : action === "restart-uploader" ? "Uploader restart scheduled. CSMP will briefly disconnect; refresh in a few seconds."
        : action === "reboot" ? "Reboot requested. Reopen CSMP after Caribou comes back online."
        : "Shutdown requested. Caribou will need a physical power-on.";
      if (action === "restart-frameos" || action === "restart-uploader") {
        void loadStatus();
        if (action === "restart-uploader") setTimeout(async () => {
          const deadline = Date.now() + 30000;
          while (Date.now() < deadline) {
            try {
              await jsonFetch("/api/system-control");
              await loadSystemControl(); await loadStatus();
              systemButtons.forEach(button => { button.disabled = true; });
              systemControlStatus.textContent = "Uploader reconnected. Controls pause for one minute after a restart.";
              return;
            } catch (error) {
              if (error.status === 401) { setLocked(); return; }
              await new Promise(resolve => setTimeout(resolve, 1000));
            }
          }
          systemControlStatus.textContent = "Still waiting for CSMP. Refresh this page shortly.";
        }, 4000);
        setTimeout(loadSystemControl, 60000);
      }
    } catch (error) {
      if (error.status === 401) setLocked();
      await loadSystemControl();
      systemControlStatus.classList.add("resultBad");
      systemControlStatus.textContent = error.status === 429 ? "Power controls are temporarily paused. Try again shortly."
        : error.message === "security_update_in_progress" ? "Keep the frame on until the security update finishes."
        : error.message === "system_control_not_ready" ? "System controls need the administrator helper update."
        : "The system action was not confirmed. Refresh status before trying again.";
    }
  }

  let startupCatalog = null;
  const artworkNames = {
    "paper-cut-midnight-fjord.png": "Paper-cut Caribou Across the Midnight Fjord",
    "paper-fjord.png": "Paper Fjord",
    "1970s-cowbell-concert.png": "Caribou’s 1970s Cowbell Concert",
    "pirate-cowbell.png": "Pirate Cowbell",
    "cranberry-ribbon-bridge.png": "Caribou Crossing a Cranberry Ribbon Bridge",
    "midnight-cowbell.png": "Caribou’s Midnight Cowbell"
  };
  const artworkName = (name) => startupCatalog?.previewOnly?.[name] || startupCatalog?.titles?.[name] || artworkNames[name] || name.replace(/.png$/, "").replaceAll("-", " ");
  function startupPreviewGroup(label) {
    const group = document.createElement("optgroup");
    group.label = label;
    return group;
  }
  function previewStartup() {
    const name = $("startupPreviewChoice").value;
    if (name) {
      $("startupPreview").src = "/api/startup-splash/preview/" + encodeURIComponent(name);
      $("startupPreview").alt = artworkName(name);
    }
    $("useStartupPreviewButton").hidden = !startupCatalog?.general.includes(name);
  }
  function syncStartupMode() {
    const fixed = $("startupFixed");
    fixed.disabled = $("startupMode").value !== "fixed";
    if (!fixed.disabled && fixed.value) {
      $("startupPreviewChoice").value = fixed.value;
    }
    previewStartup();
  }
  $("startupPreviewChoice").addEventListener("change", previewStartup);
  $("startupMode").addEventListener("change", syncStartupMode);
  $("startupFixed").addEventListener("change", syncStartupMode);
  $("useStartupPreviewButton").addEventListener("click", () => {
    const name = $("startupPreviewChoice").value;
    if (!startupCatalog?.general.includes(name)) return;
    $("startupMode").value = "fixed";
    $("startupFixed").value = name;
    syncStartupMode();
    $("startupMessage").textContent = $("startupEnabled").checked
      ? "Save to use this screen on regular boots."
      : "Turn on the startup screen and save to use this choice.";
  });
  $("startupHolidays").addEventListener("change", () => {
    $("startupHolidayChoices").disabled = !$("startupHolidays").checked;
  });
  async function loadStartup() {
    try {
      const value = await jsonFetch("/api/startup-splash");
      $("startupEnabled").checked = value.enabled;
      startupCatalog = value.catalog;
      $("startupArtwork").classList.toggle("hidden", !startupCatalog);
      if (startupCatalog) {
        const choices = $("startupPreviewChoice");
        const fixed = $("startupFixed");
        const regularPreviews = startupPreviewGroup("Regular screens");
        choices.replaceChildren();
        fixed.replaceChildren();
        for (const name of startupCatalog.general) {
          regularPreviews.append(new Option(artworkName(name), name));
          fixed.add(new Option(artworkName(name), name));
        }
        if (regularPreviews.childElementCount) choices.append(regularPreviews);
        const holidays = $("startupHolidayChoices");
        const holidayPreviews = startupPreviewGroup("Holiday screens");
        holidays.querySelectorAll("label").forEach((label) => label.remove());
        for (const [key, representative] of Object.entries(startupCatalog.holidays)) {
          const labelText = startupCatalog.holidayWindows?.[key]?.label || key;
          for (const name of startupCatalog.holidayPools?.[key] || [representative]) {
            holidayPreviews.append(new Option(artworkName(name) + " (" + labelText + ")", name));
          }
          const label = document.createElement("label");
          label.className = "toggleRow";
          const checkbox = document.createElement("input");
          checkbox.type = "checkbox";
          checkbox.value = key;
          checkbox.checked = !value.disabledHolidays.includes(key);
          label.append(labelText, checkbox);
          holidays.append(label);
        }
        if (holidayPreviews.childElementCount) choices.append(holidayPreviews);
        const otherPreviews = startupPreviewGroup("Preview only");
        for (const [name, title] of Object.entries(startupCatalog.previewOnly || {})) {
          otherPreviews.append(new Option(title, name));
        }
        if (otherPreviews.childElementCount) choices.append(otherPreviews);
        $("startupMode").value = value.mode;
        fixed.value = value.fixed;
        choices.value = value.fixed;
        $("startupHolidays").checked = value.holidaysEnabled;
        holidays.disabled = !value.holidaysEnabled;
        syncStartupMode();
      }
      $("startupMessage").textContent = value.installed ? "Ready for the next startup." : "Preview ready. Startup service needs administrator installation.";
    } catch (_) { $("startupMessage").textContent = "Could not load startup settings."; }
  }
  $("saveStartupButton").addEventListener("click", async () => {
    const button = $("saveStartupButton");button.disabled = true;
    try {
      const payload = {enabled: $("startupEnabled").checked};
      if (startupCatalog) {
        Object.assign(payload, {
          mode: $("startupMode").value,
          fixed: $("startupFixed").value,
          holidaysEnabled: $("startupHolidays").checked,
          disabledHolidays: [...$("startupHolidayChoices").querySelectorAll("input:not(:checked)")].map((input) => input.value)
        });
      }
      await jsonFetch("/api/startup-splash", {method:"POST", body:JSON.stringify(payload)});
      $("startupMessage").textContent = "Saved for the next startup.";
    } catch (_) { $("startupMessage").textContent = "Could not save. Unlock and try again."; }
    finally { button.disabled = false; }
  });

  async function loadSupport() {
    const button = $("refreshSupportButton");
    button.disabled = true;
    $("supportMessage").textContent = "Checking support status…";
    try {
      const result = await jsonFetch("/api/support");
      const remote = result.remoteSupport, health = result.diagnostics;
      const states = {connected: "Connected", disconnected: "Disconnected", "sign-in-required": "Sign-in required", "approval-required": "Approval required", starting: "Starting", "not-installed": "Not set up", unavailable: "Unavailable"};
      $("supportInstalled").textContent = remote.installed ? "Installed" : "Not installed";
      $("supportConnection").textContent = states[remote.state] || "Unavailable";
      $("supportName").textContent = remote.deviceName || "Unavailable";
      $("supportAddress").textContent = remote.addresses.join(" · ") || "Not connected";
      $("supportLastSeen").textContent = remote.lastSeen ? new Date(remote.lastSeen).toLocaleString() : "Not reported";
      const controls = result.controls || {};
      $("supportSetupNote").textContent = !controls.ready
        ? "Remote Support needs administrator setup. Normal local use continues to work."
        : controls.paused ? "Remote Support is paused. Local access remains available."
        : "Remote Support is enabled for your designated support person.";
      $("pauseSupportButton").disabled = !controls.installed || controls.paused;
      $("resumeSupportButton").disabled = !controls.ready || !controls.paused;
      const remoteLink = $("remoteSupportLink");
      if (controls.ready && /^https:\/\/[a-z0-9.-]+\.ts\.net$/.test(controls.webUrl || "")) {
        remoteLink.href = controls.webUrl; remoteLink.classList.remove("hidden");
      } else { remoteLink.removeAttribute("href"); remoteLink.classList.add("hidden"); }
      $("supportInternet").textContent = {online: "Online", "portal-or-limited": "Sign-in or limited connection", unavailable: "Could not verify"}[health.internet] || "Unavailable";
      $("supportWifi").textContent = health.wifi.signalDbm != null ? health.wifi.signalDbm + " dBm"
        : health.wifi.signalPercent != null ? "Connected · " + health.wifi.signalPercent + "%"
        : health.wifi.state === "connected" ? "Connected · signal not reported" : health.wifi.state === "disconnected" ? "Disconnected" : "Not reported";
      $("supportSlideshow").textContent = health.services.slideshow;
      $("supportUploader").textContent = health.services.uploader;
      $("supportWeatherUpdate").textContent = health.lastWeatherUpdateAt ? new Date(health.lastWeatherUpdateAt).toLocaleString() : "No successful update recorded";
      $("supportBuild").textContent = health.build;
      $("supportChecked").textContent = new Date(health.checkedAt).toLocaleString();
      $("supportMessage").textContent = "Support status updated.";
    } catch (error) {
      if (error.status === 401) setLocked();
      $("supportMessage").textContent = "Could not load support status. Unlock and try again.";
    } finally { button.disabled = false; }
  }

  $("refreshSupportButton").addEventListener("click", loadSupport);
  async function changeSupportAccess(action) {
    const word = action === "pause" ? "Pause" : "Resume";
    if (!await confirmAction(word + " Remote Support? This changes remote access to the support panel.")) return;
    $("pauseSupportButton").disabled = $("resumeSupportButton").disabled = true;
    try {
      await jsonFetch("/api/support/action", {method:"POST", body:JSON.stringify({action,confirmation:word})});
      await loadSupport();
    } catch (_) {
      $("supportMessage").textContent = "Request not confirmed. Refresh from local CSMP to check remote access.";
    }
  }
  $("pauseSupportButton").addEventListener("click", () => changeSupportAccess("pause"));
  $("resumeSupportButton").addEventListener("click", () => changeSupportAccess("resume"));
  $("downloadSupportButton").addEventListener("click", async () => {
    const button = $("downloadSupportButton");
    button.disabled = true;
    try {
      const response = await fetch("/api/support/bundle", {method: "POST", credentials: "same-origin"});
      if (!response.ok) throw new Error("download_failed");
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url; link.download = "frameos-support.json"; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      $("supportMessage").textContent = "Support bundle downloaded. Review it before sharing.";
    } catch (_) { $("supportMessage").textContent = "Could not download snapshot. Unlock and try again."; }
    finally { button.disabled = false; }
  });

  function renderSecurityUpdates(updates) {
    const panel = $("securityUpdates");
    if (!panel) return;
    const labels = {
      idle: "Waiting for first check", checking: "Checking", queued: "Queued",
      installing: "Installing", current: "No pending fixes", pending: "Updates available",
      scheduled: "Scheduled", review: "Review needed", error: "Check failed",
      reboot: "Restart needed", unavailable: "Unavailable"
    };
    const known = updates && Object.prototype.hasOwnProperty.call(labels, updates.state);
    const attention = known && (updates.attention || updates.rebootRequired);
    panel.classList.toggle("attention", Boolean(attention));
    $("updatesBadge").textContent = !known ? "Unavailable" : updates.rebootRequired
      ? "Restart needed" : attention ? "Action needed" : labels[updates.state];
    $("updatesMessage").textContent = known ? updates.message : "Could not read update status. Try Refresh.";
    $("updatesDetails").classList.toggle("hidden", !known || updates.state === "unavailable");
    $("updatesCount").textContent = known && (updates.lastCheck || updates.available)
      ? String(updates.available) : "—";
    $("updatesChecked").textContent = known && updates.lastCheck || "No successful check yet";
    $("updatesNext").textContent = known && updates.nextRun || "Not scheduled";
  }

  async function loadStatus() {
    refreshStatusButton.disabled = true;
    statusMessage.textContent = "Refreshing…";
    try {
      const status = await jsonFetch("/api/status");
      renderSecurityUpdates(status.securityUpdates);
      const frame = status.frameos || {};
      const photos = status.photos || {};
      const storage = status.storage || {};
      statusFrameOS.textContent = frame.available ? "Online" : "Unavailable";
      statusScene.textContent = frame.sceneName || "—";
      statusPhotos.textContent = Number.isFinite(Number(photos.count)) ? String(photos.count) : "—";
      statusPhotoBytes.textContent = Number.isFinite(Number(photos.bytes))
        ? formatBytes(Number(photos.bytes))
        : "—";
      statusStorageFree.textContent = typeof storage.freeBytes === 'number' && Number.isFinite(storage.freeBytes)
        ? formatBytes(Number(storage.freeBytes))
        : "—";
      statusUptime.textContent = status.uptimeSeconds == null ? "Unavailable" : formatUptime(status.uptimeSeconds);
      statusUploader.textContent = status.uploader && status.uploader.available ? "Online" : "Unavailable";
      window.renderSteveStorage($("statusDrives"), status.drives);
      const network = status.network || {};
      statusNetwork.textContent = network.available
        ? (network.addresses || []).map((entry) => (entry.label || entry.interface) + ": " + entry.address).join("; ") || "No local address"
        : "Unavailable";
      statusInterval.textContent = frame.slideshowInterval == null ? "Unavailable" : intervalLabel(frame.slideshowInterval);
      const backups = status.backups || {};
      const backupDate = (value) => value == null ? "None recorded" : new Date(value * 1000).toLocaleString([], {timeZone:(status.display && status.display.timezone) || activeTimezone,year:"numeric",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"});
      $("statusBackupHealth").textContent = !backups.available ? "Status unavailable" : backups.issue || (backups.running ? "Backup in progress" : "Ready");
      $("statusLastBackup").textContent = backupDate(backups.lastBackupAt);
      $("statusNextBackup").textContent = backups.timerActive ? backupDate(backups.nextRunAt) : "Not scheduled";
      $("statusBackupCount").textContent = backups.count == null ? "Unavailable" : backups.count + " bundles · " + formatBytes(Number(backups.bytes || 0)) + " · keeps newest " + backups.retainedLimit;
      $("backupStatusNote").textContent = !backups.available ? "Refresh status to check again." : backups.lastScheduledAt == null ? "First automatic nightly run pending. Bundles are verified when created and remain private on Caribou." : "Automatic timer has run. Bundles are verified when created and remain private on Caribou.";
      const display = status.display || {};
      statusScreen.textContent = !display.ready ? "Helper unavailable" : !display.applied ? "Needs attention"
        : display.screenAwake == null ? "Automatic control off" : display.screenAwake ? "On" : "Off";
      statusLastUpload.textContent = status.lastUploadAt == null ? "None recorded"
        : new Date(status.lastUploadAt * 1000).toLocaleString([], { timeZone: (status.display && status.display.timezone) || activeTimezone, year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
      statusMessage.textContent = frame.available
        ? "Live status loaded."
        : "CSMP is online, but FrameOS did not answer the status request.";
    } catch (error) {
      if (error.status === 401) {
        setLocked();
        showNotice("Your CSMP session expired. Unlock again.", "error");
        return;
      }
      renderSecurityUpdates(null);
      statusMessage.textContent = "Could not load status.";
    } finally {
      refreshStatusButton.disabled = false;
    }
  }

  async function unlock() {
    clearNotice();
    unlockButton.disabled = true;
    try {
      if (!window.isSecureContext) throw new Error(passkeyTrustMessage);
      if (!window.PublicKeyCredential || !navigator.credentials) {
        throw new Error("This browser does not support passkeys/WebAuthn.");
      }
      const options = await jsonFetch("/api/auth/options", {
        method: "POST",
        body: "{}",
      });
      const flowId = options.flowId;
      const credential = await navigator.credentials.get({
        publicKey: requestOptionsFromJSON(options),
      });
      if (!credential) throw new Error("Passkey authentication was cancelled.");
      const verified = await jsonFetch("/api/auth/verify", {
        method: "POST",
        body: JSON.stringify({
          flowId,
          credential: authenticationCredentialToJSON(credential),
        }),
      });
      setUnlocked(verified.deviceName);
      showNotice("Uploader unlocked.", "success");
    } catch (error) {
      showNotice(passkeyErrorMessage(error, "Could not unlock the uploader."), "error");
    } finally {
      unlockButton.disabled = false;
    }
  }

  async function pairDevice() {
    clearNotice();
    pairButton.disabled = true;
    try {
      if (!pairingToken) throw new Error("No active pairing token.");
      if (!window.isSecureContext) throw new Error(passkeyTrustMessage);
      if (!window.PublicKeyCredential || !navigator.credentials) {
        throw new Error("This browser does not support passkeys/WebAuthn.");
      }
      const label = deviceName.value.trim();
      if (!label) throw new Error("Give this device a name first.");

      const options = await jsonFetch("/api/register/options", {
        method: "POST",
        body: JSON.stringify({ pairingToken, deviceName: label }),
      });
      const flowId = options.flowId;
      const credential = await navigator.credentials.create({
        publicKey: creationOptionsFromJSON(options),
      });
      if (!credential) throw new Error("Passkey enrollment was cancelled.");
      const verified = await jsonFetch("/api/register/verify", {
        method: "POST",
        body: JSON.stringify({
          pairingToken,
          deviceName: label,
          flowId,
          credential: registrationCredentialToJSON(credential),
        }),
      });
      if (verified.authenticated) {
        history.replaceState({}, "", "/");
        setUnlocked(verified.deviceName);
        showNotice("Device paired and uploader unlocked.", "success");
      } else {
        showNotice("Device paired. Tap Unlock Uploader to continue.", "success");
        pairCard.classList.add("hidden");
        lockedCard.classList.remove("hidden");
      }
    } catch (error) {
      showNotice(passkeyErrorMessage(error, "Could not pair this device."), "error");
    } finally {
      pairButton.disabled = false;
    }
  }

  const passkeyTrustMessage = "Passkeys require a trusted HTTPS connection. Install this frame's HTTPS root certificate on this device, then reopen this page.";

  function passkeyErrorMessage(error, fallback) {
    const message = error.message || "";
    if (!window.isSecureContext || /\bTLS certificate errors?\b/i.test(message)) {
      return passkeyTrustMessage;
    }
    return message || fallback;
  }

  function updateSelection(files) {
    selectedFiles = Array.from(files || []);
    results.textContent = "";
    if (!selectedFiles.length) {
      selection.classList.add("hidden");
      uploadButton.classList.add("hidden");
      selection.textContent = "";
      return;
    }

    selection.textContent = "";
    const strong = document.createElement("strong");
    strong.textContent =
      selectedFiles.length === 1 ? "1 photo selected" : selectedFiles.length + " photos selected";
    selection.appendChild(strong);

    const list = document.createElement("ul");
    for (const file of selectedFiles) {
      const item = document.createElement("li");
      item.textContent = file.name + " — " + formatBytes(file.size);
      list.appendChild(item);
    }
    selection.appendChild(list);
    selection.classList.remove("hidden");
    uploadButton.classList.remove("hidden");
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  }

  function renderResults(payload) {
    results.textContent = "";
    const heading = document.createElement("strong");
    heading.textContent = payload.uploaded + " of " + payload.total + " uploaded";
    results.appendChild(heading);
    const list = document.createElement("ul");
    for (const result of payload.results || []) {
      const item = document.createElement("li");
      item.className = result.ok ? "resultOk" : "resultBad";
      item.textContent = result.ok
        ? result.originalName + " → " + result.storedName
        : result.originalName + ": " + result.error;
      list.appendChild(item);
    }
    results.appendChild(list);
  }

  function uploadSelected() {
    if (!selectedFiles.length) return;
    clearNotice();
    uploadButton.disabled = true;
    progressWrap.classList.remove("hidden");
    progressBar.style.width = "0%";
    progressText.textContent = "Starting upload…";

    const form = new FormData();
    for (const file of selectedFiles) form.append("files", file, file.name);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    xhr.withCredentials = true;

    xhr.upload.onprogress = (event) => {
      if (!event.lengthComputable) return;
      const percent = Math.max(0, Math.min(100, Math.round((event.loaded / event.total) * 100)));
      progressBar.style.width = percent + "%";
      progressText.textContent = "Uploading… " + percent + "%";
    };

    xhr.onload = () => {
      uploadButton.disabled = false;
      progressBar.style.width = "100%";
      let payload = {};
      try {
        payload = JSON.parse(xhr.responseText || "{}");
      } catch (_) {}

      if (xhr.status === 401) {
        setLocked();
        showNotice("Your uploader session expired. Unlock again.", "error");
        return;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        progressText.textContent = "Upload complete.";
        renderResults(payload);
        selectedFiles = [];
        fileInput.value = "";
        selection.classList.add("hidden");
        uploadButton.classList.add("hidden");
        showNotice("Photos sent to Caribou.", "success");
        if (photoPage) void loadPhotos();
        void loadStatus();
      } else {
        progressText.textContent = "Upload failed.";
        if (payload.results) renderResults(payload);
        showNotice(payload.error || "Caribou rejected the upload.", "error");
      }
    };

    xhr.onerror = () => {
      uploadButton.disabled = false;
      progressText.textContent = "Network error.";
      showNotice("Could not reach Caribou.", "error");
    };

    xhr.send(form);
  }

  async function logout() {
    clearNotice();
    try {
      await jsonFetch("/api/logout", { method: "POST", body: "{}" });
    } catch (_) {}
    selectedFiles = [];
    updateSelection([]);
    setLocked();
    showNotice("Uploader locked.", "success");
  }

  async function initializePairing() {
    if (!pairingToken) return;
    try {
      const response = await fetch("/api/pairing/status?token=" + encodeURIComponent(pairingToken));
      const payload = await response.json();
      if (payload.pairing) {
        lockedCard.classList.add("hidden");
        pairCard.classList.remove("hidden");
        deviceName.value = "My phone";
      } else {
        showNotice("That pairing link is expired or already used.", "error");
      }
    } catch (_) {
      showNotice("Could not check pairing status.", "error");
    }
  }

  unlockButton.addEventListener("click", unlock);
  pairButton.addEventListener("click", pairDevice);
  lockButton.addEventListener("click", logout);
  uploadButton.addEventListener("click", uploadSelected);
  refreshPhotosButton.addEventListener("click", loadPhotos);
  saveScheduleButton.addEventListener("click", saveDisplaySchedule);
  wakeDisplayButton.addEventListener("click", () => requestDisplayControl("awake"));
  sleepDisplayButton.addEventListener("click", () => requestDisplayControl("asleep"));
  resumeDisplayButton.addEventListener("click", () => requestDisplayControl("auto"));
  saveSlideshowButton.addEventListener("click", saveSlideshow);
  saveOrderButton.addEventListener("click", savePhotoOrder);
  saveWeatherButton.addEventListener("click", saveWeather);
  refreshWeatherButton.addEventListener("click", refreshWeather);
  refreshStatusButton.addEventListener("click", () => {
    void loadStatus();
    void loadSystemControl();
  });
  restartFrameosButton.addEventListener("click", () => requestSystemControl("restart-frameos"));
  restartUploaderButton.addEventListener("click", () => requestSystemControl("restart-uploader"));
  rebootSteveButton.addEventListener("click", () => requestSystemControl("reboot"));
  shutdownSteveButton.addEventListener("click", () => requestSystemControl("shutdown"));
  fileInput.addEventListener("change", () => updateSelection(fileInput.files));

  ["dragenter", "dragover"].forEach((eventName) => {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.add("drag");
    });
  });
  ["dragleave", "drop"].forEach((eventName) => {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.remove("drag");
    });
  });
  dropZone.addEventListener("drop", (event) => {
    updateSelection(event.dataTransfer.files);
  });

  (async () => {
    if (pairingToken) await initializePairing();
    else await checkSession();
  })();
})();
