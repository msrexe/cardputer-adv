const $ = (id) => document.getElementById(id);

const OFFICIAL =
  "https://github.com/m5stack/M5Cardputer-UserDemo/releases/download/ADV-V0.3/K132-Adv-Cardputer-Adv-UserDemo-V0.3_0x0.bin";

let marketItems = [];
let marketFilter = "All";
let pendingInstall = null;
let lastDevice = null;
let polling = false;
let sawRunning = false;

function setPill(state, text) {
  const el = $("connPill");
  el.className = "pill " + state;
  el.textContent = text;
}

function pretty(value) {
  if (value === "Disabled") return "Off";
  if (value === "Enabled") return "On";
  return value;
}

function tile(label, value) {
  return `<div class="tile"><span>${label}</span><b>${pretty(value) || "—"}</b></div>`;
}

function showView(name) {
  for (const view of document.querySelectorAll(".view")) view.classList.add("hidden");
  $("view-" + name).classList.remove("hidden");
  for (const tab of document.querySelectorAll(".tab")) {
    tab.classList.toggle("active", tab.dataset.view === name);
  }
  if (name === "flash") scrollLog();
}

function scrollLog() {
  const log = $("log");
  if (log) log.scrollTop = log.scrollHeight;
}

function shortLogLine(line) {
  return line.replace(/https?:\/\/[^\s]+/g, (url) => {
    try {
      const parsed = new URL(url);
      const name = decodeURIComponent(parsed.pathname.split("/").filter(Boolean).pop() || "");
      return name || parsed.origin + parsed.pathname;
    } catch {
      return url.split("?")[0];
    }
  });
}

function renderLog(lines) {
  $("log").textContent = (lines || []).map(shortLogLine).join("\n");
  scrollLog();
}

function setInstallBanner(visible, title, text, progress) {
  $("installBanner").classList.toggle("hidden", !visible);
  if (!visible) return;
  $("installBannerTitle").textContent = title;
  $("installBannerText").textContent = text;
  $("installBannerBar").style.width = `${progress || 0}%`;
}

function renderDevice(data) {
  if (data.busy && lastDevice?.firmware && !data.firmware) {
    setPill("busy", "Reading device");
    return;
  }
  if (data.firmware) lastDevice = data;
  const connected = !!data.connected;
  setPill(connected ? "on" : "off", connected ? "Device connected" : "No device");
  $("fwTitle").textContent = data.firmware?.title || (connected ? "Version unavailable" : "Device not connected");
  $("fwSub").textContent = data.firmware?.subtitle || data.error || "No status information.";
  $("fwProject").textContent = data.firmware?.project || "—";
  $("fwBuild").textContent = data.firmware?.build || "—";
  $("fwIdf").textContent = data.firmware?.idf || "—";
  $("fwHint").textContent = data.firmware?.hint || "—";
  $("probeAge").textContent = data.probed_at ? `Last read ${data.probed_at}` : "Not read yet";

  const rows = [
    ["Connection", connected ? "USB connected" : "None"],
    ["Port", data.port],
    ["Chip", data.chip],
    ["MAC", data.mac],
    ["Features", data.features],
    ["USB mode", data.usb_mode],
    ["Crystal", data.crystal],
    ["Flash", data.flash_size],
    ["Flash type", data.flash_type],
    ["Flash vendor", data.flash_vendor],
    ["Secure boot", data.secure_boot],
    ["Flash encryption", data.flash_encryption],
    ["Partitions", data.partitions],
    ["USB serial", data.usb_serial],
  ];
  $("statusGrid").innerHTML = rows.map(([k, v]) => tile(k, v)).join("");
}

async function refreshPorts() {
  const res = await fetch("/api/ports");
  const data = await res.json();
  const sel = $("port");
  const current = sel.value;
  sel.innerHTML = "";
  if (!data.ports.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "No device found";
    sel.appendChild(opt);
    setPill("off", "No device");
    return;
  }
  for (const p of data.ports) {
    const opt = document.createElement("option");
    opt.value = p;
    opt.textContent = p;
    sel.appendChild(opt);
  }
  if ([...sel.options].some((o) => o.value === current)) sel.value = current;
}

async function probe(force = false, attempt = 0) {
  setPill("busy", "Reading device");
  $("refreshBtn").disabled = true;
  try {
    const port = $("port").value;
    const res = await fetch(`/api/device?refresh=${force ? 1 : 0}&port=${encodeURIComponent(port || "")}`);
    const data = await res.json();
    if ((data.busy || data.error === "The device is busy.") && !data.firmware && attempt < 10) {
      await new Promise((resolve) => setTimeout(resolve, 700));
      return probe(force, attempt + 1);
    }
    renderDevice(data);
  } catch (err) {
    setPill("off", "Read error");
    $("fwSub").textContent = String(err);
  } finally {
    $("refreshBtn").disabled = false;
  }
}

function setBusy(busy) {
  $("go").disabled = busy;
  $("previewBtn").disabled = busy;
  for (const btn of document.querySelectorAll("[data-install]")) btn.disabled = busy;
}

async function pollJob() {
  if (polling) return;
  polling = true;
  try {
    const res = await fetch("/api/job");
    const data = await res.json();
    renderLog(data.log);
    $("progressBar").style.width = `${data.progress || 0}%`;
    if (data.running) {
      sawRunning = true;
      $("jobState").textContent = data.progress ? `Installing ${data.progress}%` : "Installing…";
      setInstallBanner(true, "Installing firmware", data.progress ? `${data.progress}% complete` : "Keep the Cardputer ADV connected.", data.progress);
      setBusy(true);
      setPill("busy", "Installing");
      setTimeout(() => {
        polling = false;
        pollJob();
      }, 350);
      return;
    }
    setBusy(false);
    if (data.ok === true) $("jobState").textContent = "Done";
    else if (data.ok === false) $("jobState").textContent = "Failed";
    else $("jobState").textContent = "Ready";
    if (sawRunning && data.ok === true) {
      sawRunning = false;
      setInstallBanner(true, "Install complete", "Reading the new firmware from the device.", 100);
      showView("device");
      await probe(true);
      setInstallBanner(false);
    } else if (sawRunning && data.ok === false) {
      sawRunning = false;
      setInstallBanner(true, "Install failed", "Check the activity log, then try again.", data.progress || 0);
    } else {
      setInstallBanner(false);
    }
  } catch (err) {
    $("jobState").textContent = String(err);
  } finally {
    if (!sawRunning) polling = false;
  }
}

function renderPreview(data) {
  $("preview").classList.remove("hidden");
  if (!data.ok) {
    $("preview").textContent = data.error || "Inspect failed";
    return;
  }
  $("preview").innerHTML = `
    <b>${data.title || "Firmware"}</b><br>
    Size: ${data.size_h}<br>
    Type: ${data.kind} · write address ${data.offset}<br>
    Project: ${data.project || "—"} · version: ${data.version || "—"}<br>
    Build: ${data.build || "—"} · IDF: ${data.idf || "—"}
  `;
}

async function inspectUrl(url) {
  $("preview").classList.remove("hidden");
  $("preview").textContent = "Inspecting firmware…";
  const res = await fetch("/api/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
  const data = await res.json();
  renderPreview(data);
  return data;
}

function openModal(item) {
  pendingInstall = item;
  $("modalTitle").textContent = `Install ${item.name}?`;
  $("modalBody").textContent =
    `${item.vendor} ${item.version || ""} will replace the firmware currently on the Cardputer ADV. Keep the device connected until the write finishes.`;
  $("modal").classList.remove("hidden");
  $("modal").setAttribute("aria-hidden", "false");
}

function closeModal() {
  pendingInstall = null;
  $("modal").classList.add("hidden");
  $("modal").setAttribute("aria-hidden", "true");
}

async function startFlash(url) {
  if (!url) {
    $("jobState").textContent = "A firmware URL is required";
    return;
  }
  $("url").value = url;
  setBusy(true);
  setInstallBanner(true, "Installing firmware", "Keep the Cardputer ADV connected.", 0);
  const res = await fetch("/api/flash", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, port: $("port").value }),
  });
  const data = await res.json();
  if (!data.ok) {
    $("jobState").textContent = data.error || "Could not start";
    setBusy(false);
    setInstallBanner(false);
    return;
  }
  pollJob();
}

function categories() {
  return ["All", ...new Set(marketItems.map((item) => item.category))];
}

function renderFilters() {
  $("marketFilters").innerHTML = categories()
    .map((name) => `<button class="filter${name === marketFilter ? " active" : ""}" data-filter="${name}" type="button">${name}</button>`)
    .join("");
}

function visibleItems() {
  const q = $("marketSearch").value.trim().toLowerCase();
  return marketItems.filter((item) => {
    const hay = `${item.name} ${item.vendor} ${item.summary} ${item.category}`.toLowerCase();
    const catOk = marketFilter === "All" || item.category === marketFilter;
    return catOk && (!q || hay.includes(q));
  });
}

function renderMarket() {
  const items = visibleItems();
  if (!items.length) {
    $("marketGrid").innerHTML = `<section class="panel"><p class="muted">No firmware matches that search.</p></section>`;
    return;
  }
  $("marketGrid").innerHTML = items.map((item) => `
    <article class="card">
      <div class="card-top">
        <div>
          <h3>${item.name}</h3>
          <div class="vendor">${item.vendor}</div>
        </div>
        <span class="chip">${item.category}</span>
      </div>
      <p>${item.summary}</p>
      <div class="card-meta">
        <span class="chip">${item.version || "Resolving…"}</span>
        <span class="chip">${item.size_h || "Size pending"}</span>
        <span class="chip">${item.board}</span>
      </div>
      ${item.note ? `<div class="note">${item.note}</div>` : ""}
      ${item.error ? `<div class="note">${item.error}</div>` : ""}
      <div class="card-actions">
        <button class="ghost" type="button" data-inspect="${item.id}">Inspect</button>
        <button type="button" data-install="${item.id}" ${item.url ? "" : "disabled"}>Install</button>
      </div>
    </article>
  `).join("");
}

async function loadMarketplace() {
  $("marketGrid").innerHTML = `<section class="panel"><p class="muted">Loading marketplace…</p></section>`;
  const res = await fetch("/api/marketplace");
  const data = await res.json();
  marketItems = data.items || [];
  renderFilters();
  renderMarket();
}

document.querySelector(".tabs").onclick = (event) => {
  const tab = event.target.closest(".tab");
  if (tab) showView(tab.dataset.view);
};

$("marketFilters").onclick = (event) => {
  const btn = event.target.closest("[data-filter]");
  if (!btn) return;
  marketFilter = btn.dataset.filter;
  renderFilters();
  renderMarket();
};

$("marketSearch").oninput = renderMarket;

$("marketGrid").onclick = async (event) => {
  const inspect = event.target.closest("[data-inspect]");
  const install = event.target.closest("[data-install]");
  const id = inspect?.dataset.inspect || install?.dataset.install;
  if (!id) return;
  const item = marketItems.find((entry) => entry.id === id);
  if (!item?.url) return;
  if (inspect) {
    showView("flash");
    $("url").value = item.url;
    await inspectUrl(item.url);
    return;
  }
  openModal(item);
};

$("refreshBtn").onclick = () => probe(true);
$("restoreBtn").onclick = () => {
  $("url").value = OFFICIAL;
  $("previewBtn").click();
};

$("previewBtn").onclick = async () => {
  const url = $("url").value.trim();
  if (!url) return;
  await inspectUrl(url);
};

$("go").onclick = async () => {
  const url = $("url").value.trim();
  if (!url) {
    $("jobState").textContent = "A firmware URL is required";
    return;
  }
  openModal({ name: "this firmware", vendor: "Custom", version: "", url });
};

$("modalCancel").onclick = closeModal;
$("modal").onclick = (event) => {
  if (event.target === $("modal")) closeModal();
};
$("modalConfirm").onclick = async () => {
  const item = pendingInstall;
  closeModal();
  if (item?.url) await startFlash(item.url);
};

refreshPorts().then(() => probe(false));
setInterval(refreshPorts, 4000);
pollJob();
loadMarketplace();
