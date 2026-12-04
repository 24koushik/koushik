const byId = id => document.getElementById(id);
const ms = value => value == null ? "—" : value.toFixed(1) + " ms";
let latestEvent = 0;
let latestData = null;
let selectedPhone = null;
let selectedCard = null;
let mouseMode = "deploy";
let latestPointer = null;
let lastPointerSentAt = 0;
let touchDrag = null;
let calibrationFrame = null;
let dragStart = null;
let pendingBounds = null;
let currentDeviceMessage = "";
let deviceActionError = "";
let previewRetryAt = 0;

function activeCardName() {
  if (selectedCard) return selectedCard;
  const hand = latestData?.state?.hand || [];
  const firstKnown = hand.find(c => c.card);
  return firstKnown ? firstKnown.card : "Valkyrie";
}

function arenaRect(data = latestData) {
  const arenaEl = byId("arena");
  const w = arenaEl.clientWidth;
  const h = arenaEl.clientHeight;
  if (!data || data.mode === "Simulation" || !data.frame_available || !data.calibration?.arena) {
    return {left: 0, top: 0, width: w, height: h, screenLeft: 0, screenTop: 0, screenWidth: w, screenHeight: h};
  }
  const rect = imageBoxRect(byId("capture"), arenaEl);
  const [al, at, ar, ab] = data.calibration.arena;
  return {
    left: rect.left + al * rect.width,
    top: rect.top + at * rect.height,
    width: (ar - al) * rect.width,
    height: (ab - at) * rect.height,
    screenLeft: rect.left,
    screenTop: rect.top,
    screenWidth: rect.width,
    screenHeight: rect.height,
  };
}

function layoutArenaGrid(data = latestData) {
  const grid = byId("arena-grid");
  if (!grid) return;
  const box = arenaRect(data);
  Object.assign(grid.style, {
    left: box.left + "px",
    top: box.top + "px",
    width: Math.max(0, box.width) + "px",
    height: Math.max(0, box.height) + "px",
  });
}

function showDeployPointer(card, position) {
  const el = byId("deploy-pointer");
  if (!el || !position) return;
  const box = arenaRect(latestData);
  el.style.left = (box.left + position.x * box.width) + "px";
  el.style.top = (box.top + position.y * box.height) + "px";
  const prefix = latestData?.mode === "Dry Run" ? "[Dry Run] " : "";
  el.querySelector("span").textContent = `${prefix}${card} → ${position.zone}`;
  el.hidden = false;
}

function showTouchRipple(clientX, clientY) {
  const ripple = byId("touch-ripple");
  const rect = byId("arena").getBoundingClientRect();
  if (!ripple) return;
  ripple.style.left = (clientX - rect.left) + "px";
  ripple.style.top = (clientY - rect.top) + "px";
  ripple.hidden = false;
  clearTimeout(ripple._timer);
  ripple._timer = setTimeout(() => { ripple.hidden = true; }, 450);
}

function buildArenaGrid() {
  const grid = byId("arena-grid");
  if (!grid) return;
  const rows = "ABCDEFGH";
  const cells = [];
  for (let r = 0; r < rows.length; r++) {
    for (let c = 1; c <= 6; c++) {
      const label = rows[r] + c;
      const gx = Number(((c - 0.5) / 6).toFixed(4));
      const gy = Number(((r + 0.5) / 8).toFixed(4));
      const cell = document.createElement("button");
      cell.type = "button";
      cell.className = "grid-cell" + (r === 3 ? " river-top" : "") + (r === 4 ? " river-bot" : "");
      cell.textContent = label;
      cell.title = `Deploy at ${label} (Shift+click to edit command)`;
      cell.onclick = async event => {
        if (mouseMode === "touch" && latestData?.mode !== "Simulation") return;
        const card = activeCardName();
        if (event.shiftKey) {
          const input = byId("text");
          const cur = input.value.trim();
          input.value = cur ? `${cur.replace(/\s+[A-Ha-h][1-6]$/, "")} ${label}` : `${card} ${label}`;
          input.focus();
          return;
        }
        latestPointer = {zone: label, x: gx, y: gy};
        showDeployPointer(card, latestPointer);
        byId("error").textContent = "";
        try {
          await post("commands", {text: `${card} ${label}`, pointer: latestPointer});
        } catch (error) {
          byId("error").textContent = error.message;
        }
      };
      cells.push(cell);
    }
  }
  grid.replaceChildren(...cells);
}
buildArenaGrid();

if (byId("toggle-grid")) {
  byId("toggle-grid").onclick = () => {
    const grid = byId("arena-grid");
    grid.hidden = !grid.hidden;
    byId("toggle-grid").textContent = grid.hidden ? "Grid: Off" : "Grid: On";
  };
}

if (byId("mouse-mode")) {
  byId("mouse-mode").onclick = () => {
    mouseMode = mouseMode === "deploy" ? "touch" : "deploy";
    const btn = byId("mouse-mode");
    const touchOn = mouseMode === "touch";
    btn.textContent = touchOn ? "Mouse: Touch Phone" : "Mouse: Deploy";
    btn.classList.toggle("touch-on", touchOn);
    byId("arena").classList.toggle("touch-active", touchOn && latestData?.mode !== "Simulation");
  };
}

function clamp01(v) { return Math.min(1, Math.max(0, v)); }

function coordsFromEvent(event) {
  const arenaRectBox = byId("arena").getBoundingClientRect();
  const box = arenaRect(latestData);
  const localX = event.clientX - arenaRectBox.left;
  const localY = event.clientY - arenaRectBox.top;
  const screenX = clamp01((localX - box.screenLeft) / Math.max(1, box.screenWidth));
  const screenY = clamp01((localY - box.screenTop) / Math.max(1, box.screenHeight));
  const ax = clamp01((localX - box.left) / Math.max(1, box.width));
  const ay = clamp01((localY - box.top) / Math.max(1, box.height));
  const col = Math.min(6, Math.max(1, Math.floor(ax * 6) + 1));
  const rowIdx = Math.min(7, Math.max(0, Math.floor(ay * 8)));
  const grid = "ABCDEFGH"[rowIdx] + col;
  return {screenX, screenY, ax, ay, grid};
}

const arenaEl = byId("arena");
arenaEl.addEventListener("pointermove", event => {
  const {screenX, screenY, ax, ay, grid} = coordsFromEvent(event);
  latestPointer = {zone: grid, x: Number(ax.toFixed(4)), y: Number(ay.toFixed(4))};
  const readout = byId("pointer-readout");
  if (latestData && latestData.mode !== "Simulation") {
    const px = Math.round(screenX * ((latestData.state?.screen_width || 1080) - 1));
    const py = Math.round(screenY * ((latestData.state?.screen_height || 2340) - 1));
    readout.textContent = mouseMode === "touch"
      ? `Phone touch pointer: (${px}, ${py}) · click to tap, drag to swipe`
      : `Arena pointer: ${grid} (${px}, ${py}) · click cell or say "${activeCardName()} ${grid}" / "${activeCardName()} here"`;
  } else {
    readout.textContent = `Arena pointer: ${grid} · click cell or say "${activeCardName()} ${grid}" / "${activeCardName()} here"`;
  }
  const now = Date.now();
  if (now - lastPointerSentAt >= 100) {
    lastPointerSentAt = now;
    post("pointer", latestPointer).catch(() => {});
  }
});

arenaEl.addEventListener("pointerdown", event => {
  if (mouseMode !== "touch" || !latestData || latestData.mode === "Simulation") return;
  if (!latestData.frame_available) return;
  const {screenX, screenY} = coordsFromEvent(event);
  touchDrag = {x: screenX, y: screenY, clientX: event.clientX, clientY: event.clientY};
  arenaEl.setPointerCapture(event.pointerId);
});

arenaEl.addEventListener("pointerup", async event => {
  if (touchDrag && mouseMode === "touch" && latestData?.mode !== "Simulation") {
    const start = touchDrag;
    touchDrag = null;
    const {screenX, screenY} = coordsFromEvent(event);
    const dist = Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY);
    showTouchRipple(event.clientX, event.clientY);
    byId("error").textContent = "";
    try {
      const payload = dist >= 12
        ? {action: "swipe", x: start.x, y: start.y, x2: screenX, y2: screenY}
        : {action: "tap", x: screenX, y: screenY};
      const res = await post("controller/touch", payload);
      byId("devices-status").textContent = res.message;
    } catch (error) {
      byId("error").textContent = error.message;
    }
    return;
  }
  if (mouseMode === "deploy" && (event.target === arenaEl || event.target === byId("capture"))) {
    const {ax, ay, grid} = coordsFromEvent(event);
    const card = activeCardName();
    latestPointer = {zone: grid, x: Number(ax.toFixed(4)), y: Number(ay.toFixed(4))};
    showDeployPointer(card, latestPointer);
    byId("error").textContent = "";
    try {
      await post("commands", {text: `${card} here`, pointer: latestPointer});
    } catch (error) {
      byId("error").textContent = error.message;
    }
  }
});

arenaEl.addEventListener("pointercancel", () => { touchDrag = null; });

async function api(method, path, body) {
  const response = await fetch("/api/" + path, {
    method,
    headers: body === undefined ? undefined : {"Content-Type": "application/json"},
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Invalid request.");
  return data;
}

const post = (path, body) => api("POST", path, body);
const del = path => api("DELETE", path);

function handle(action, errorTarget = "error") {
  return async event => {
    event.preventDefault();
    byId(errorTarget).textContent = "";
    try { await action(); }
    catch (error) { byId(errorTarget).textContent = error.message; }
  };
}

byId("command").onsubmit = handle(async () => {
  await post("commands", {text: byId("text").value, pointer: latestPointer});
  byId("text").value = "";
});

document.querySelectorAll(".preset").forEach(btn => {
  btn.onclick = handle(() => post("commands", {text: btn.dataset.cmd, pointer: latestPointer}));
});

for (const [id, path] of Object.entries({
  stop: "emergency-stop",
  resume: "resume",
  clear: "queue/clear",
  mute: "listening/stop"
})) {
  byId(id).onclick = handle(() => post(path));
}

byId("listen").onclick = handle(() => post("listening/start", {device: byId("mic").value || null}));

const pttBtn = byId("ptt");
pttBtn.onpointerdown = async () => {
  try {
    if (!latestData?.listening) {
      await post("listening/start", {device: byId("mic").value || null, mode: "ptt"});
    }
    await post("listening/push-to-talk", {active: true});
  } catch (error) {
    byId("error").textContent = error.message;
  }
};
pttBtn.onpointerup = () => post("listening/push-to-talk", {active: false}).catch(() => {});
pttBtn.onpointerleave = () => post("listening/push-to-talk", {active: false}).catch(() => {});

byId("tts-toggle").onchange = handle(() => post("tts", {enabled: byId("tts-toggle").checked}));
if (byId("wake-toggle")) {
  byId("wake-toggle").onchange = handle(() => post("listening/noise-filter", {
    noise_gate: true,
    require_wake_word: byId("wake-toggle").checked,
  }));
}

byId("simulation").onsubmit = handle(() => post("simulation", {
  active: byId("active").checked,
  connected: byId("connected").checked,
  elixir: Number(byId("set-elixir").value)
}));

byId("expand-screen").onclick = () => {
  const main = document.querySelector("main");
  const expanded = main.classList.toggle("expanded-screen");
  byId("expand-screen").textContent = expanded ? "Compact" : "Expand";
  if (latestData) {
    layoutArenaGrid(latestData);
    renderMarkers(latestData);
  }
};

byId("debug-feed").onchange = () => {
  delete byId("capture").dataset.frame;
  if (latestData) render(latestData);
};

byId("show-phone-markers").onchange = () => {
  if (latestData) renderMarkers(latestData);
};

byId("controller").onsubmit = handle(async () => {
  const serial = byId("device").value;
  deviceActionError = "";
  byId("devices-status").textContent = "Connecting to phone…";
  try {
    const state = await post("controller/connect", {serial, mode: byId("target-mode").value});
    selectedPhone = serial;
    clearCalibrationFrame();
    render(state);
  } catch (error) {
    deviceActionError = error.message;
    byId("devices-status").textContent = deviceActionError;
  }
});

byId("target-mode").onchange = async () => {
  if (!latestData || latestData.mode === "Simulation") return;
  const requested = byId("target-mode").value;
  deviceActionError = "";
  try {
    const state = await post("mode", {mode: requested});
    render(state);
  } catch (error) {
    byId("target-mode").value = latestData.mode;
    deviceActionError = error.message;
    byId("devices-status").textContent = deviceActionError;
    byId("error").textContent = error.message;
  }
};

byId("quick-live-toggle").onclick = async () => {
  if (!latestData || latestData.mode === "Simulation") return;
  const requested = latestData.mode === "Live" ? "Dry Run" : "Live";
  deviceActionError = "";
  byId("error").textContent = "";
  try {
    const state = await post("mode", {mode: requested});
    render(state);
  } catch (error) {
    deviceActionError = error.message;
    byId("devices-status").textContent = deviceActionError;
    byId("error").textContent = error.message;
  }
};

byId("adb-connect-form").onsubmit = async event => {
  event.preventDefault();
  const address = byId("adb-address").value.trim();
  if (!address) return;
  deviceActionError = "";
  byId("devices-status").textContent = `Connecting ADB to ${address}…`;
  try {
    const res = await post("devices/connect", {address});
    await refreshDevices();
    if (res.message) byId("devices-status").textContent = res.message;
  } catch (error) {
    deviceActionError = error.message;
    byId("devices-status").textContent = deviceActionError;
  }
};

byId("disconnect").onclick = handle(async () => {
  const state = await post("controller/disconnect");
  selectedPhone = null;
  deviceActionError = "";
  clearCalibrationFrame();
  render(state);
});

async function loadCalibration() {
  const res = await fetch("/api/calibration");
  if (res.ok) byId("calib-json").value = JSON.stringify(await res.json(), null, 2);
}
byId("load-calib").onclick = handle(loadCalibration);
byId("save-calib").onclick = handle(async () => {
  const parsed = JSON.parse(byId("calib-json").value);
  await post("calibration", parsed);
});
loadCalibration().catch(() => {});

async function refreshDevices() {
  deviceActionError = "";
  const response = await fetch("/api/devices");
  if (!response.ok) throw new Error("Could not list devices.");
  const {adb, adb_issue, microphones} = await response.json();
  const selection = byId("device").value || selectedPhone;
  const ready = adb.filter(device => device.status === "device");
  byId("device").replaceChildren(
    new Option("Select device", ""),
    ...ready.map(device => new Option(device.model ? `${device.model} (${device.serial})` : device.serial, device.serial))
  );
  if (ready.some(device => device.serial === selection)) byId("device").value = selection;
  else if (ready.length === 1) byId("device").value = ready[0].serial;
  const microphone = byId("mic").value;
  byId("mic").replaceChildren(
    new Option("Default microphone", ""),
    ...microphones.map(d => new Option(d.name, d.id))
  );
  if ([...byId("mic").options].some(option => option.value === microphone)) byId("mic").value = microphone;
  currentDeviceMessage = adb_issue || (ready.length ? "Device ready. Choose Dry Run and click Connect phone."
    : adb.some(device => device.status === "unauthorized") ? "Unlock the phone and tap Allow USB debugging."
    : "Connect a phone over USB or enter an emulator address (127.0.0.1:5555).");
  byId("devices-status").textContent = currentDeviceMessage;
}
byId("refresh").onclick = handle(refreshDevices);
refreshDevices().catch(error => { byId("devices-status").textContent = error.message; });

function clearCalibrationFrame() {
  calibrationFrame = pendingBounds = dragStart = null;
  byId("calibration-controls").hidden = true;
  byId("close-frame").hidden = true;
  byId("selection-box").hidden = true;
  byId("calibration-overlays").replaceChildren();
  byId("save-region").disabled = true;
  byId("calibration-status").textContent = "";
}

function drawCalibrationOverlays() {
  const container = byId("calibration-overlays");
  if (!container || calibrationFrame == null || !latestData?.calibration) return;
  const cal = latestData.calibration;
  const boxes = [
    ["Arena", cal.arena, "arena"],
    ...cal.slots.map((slot, index) => [`S${index + 1}`, slot, "slot"]),
    ["Elixir", cal.elixir, "elixir"],
  ];
  if (latestData.battle_reference) {
    boxes.push(["HUD", latestData.battle_reference, "battle"]);
  }
  container.replaceChildren(...boxes.map(([label, bounds, cls]) => {
    const [l, t, r, b] = bounds;
    const div = item("div", "", `cal-box ${cls}`);
    Object.assign(div.style, {
      left: l * 100 + "%",
      top: t * 100 + "%",
      width: (r - l) * 100 + "%",
      height: (b - t) * 100 + "%",
    });
    div.append(item("span", label));
    return div;
  }));
}

byId("freeze-frame").onclick = handle(async () => {
  const {frame} = await post("controller/calibration-frame");
  clearCalibrationFrame();
  calibrationFrame = frame;
  byId("frozen-frame").src = "/api/controller/calibration-frame/" + frame;
  byId("calibration-controls").hidden = false;
  byId("close-frame").hidden = false;
  drawCalibrationOverlays();
  byId("calibration-status").textContent = "Frame frozen. Drag a region, sample elixir color, or teach a card.";
}, "calibration-status");

byId("close-frame").onclick = () => clearCalibrationFrame();

byId("reset-calibration").onclick = handle(async () => {
  if (!confirm("Reset arena, card slots, and elixir regions to defaults?")) return;
  const saved = await post("calibration/reset");
  if (latestData) latestData.calibration = saved;
  drawCalibrationOverlays();
  byId("calibration-status").textContent = "Calibration reset to defaults.";
}, "calibration-status");

const frozenImage = byId("frozen-frame");
function point(event) {
  const rect = frozenImage.getBoundingClientRect();
  const clamp = number => Math.min(1, Math.max(0, number));
  return [clamp((event.clientX - rect.left) / rect.width), clamp((event.clientY - rect.top) / rect.height)];
}

byId("calibration-region").onchange = () => {
  pendingBounds = null;
  byId("selection-box").hidden = true;
  byId("save-region").disabled = true;
  const mode = byId("calibration-region").value;
  byId("save-region").hidden = mode === "elixir-color";
  byId("calibration-status").textContent = mode === "elixir-color"
    ? "Click directly inside a bright filled purple segment of the elixir bar."
    : mode === "card-row"
      ? "Drag one box tightly around all 4 playable cards to auto-split Slots 1–4."
      : "";
};

frozenImage.onpointerdown = event => {
  if (!frozenImage.naturalWidth) return;
  if (byId("calibration-region").value === "elixir-color") {
    const [x, y] = point(event);
    byId("calibration-status").textContent = "Sampling elixir color…";
    post("controller/sample-elixir", {frame: calibrationFrame, x, y})
      .then(saved => {
        if (latestData) latestData.calibration = saved;
        byId("calibration-status").textContent = "Elixir fill color calibrated.";
      })
      .catch(error => {
        byId("calibration-status").textContent = error.message;
      });
    return;
  }
  dragStart = point(event);
  frozenImage.setPointerCapture(event.pointerId);
};

frozenImage.onpointermove = event => {
  if (!dragStart) return;
  const [x, y] = point(event);
  const [startX, startY] = dragStart;
  const l = Math.min(startX, x), t = Math.min(startY, y);
  const r = Math.max(startX, x), b = Math.max(startY, y);
  pendingBounds = [l, t, r, b];
  const box = byId("selection-box");
  Object.assign(box.style, {left: l * 100 + "%", top: t * 100 + "%",
    width: (r - l) * 100 + "%", height: (b - t) * 100 + "%"});
  box.hidden = false;
};

frozenImage.onpointerup = () => {
  if (!dragStart) return;
  dragStart = null;
  if (pendingBounds && (pendingBounds[2] - pendingBounds[0] < 0.015 || pendingBounds[3] - pendingBounds[1] < 0.01)) {
    pendingBounds = null;
    byId("selection-box").hidden = true;
  }
  byId("save-region").disabled = !pendingBounds;
};
frozenImage.onpointercancel = () => { dragStart = null; };

byId("save-region").onclick = handle(async () => {
  const region = byId("calibration-region").value;
  if (region === "battle") {
    await post("controller/teach", {frame: calibrationFrame, bounds: pendingBounds});
    if (latestData) latestData.battle_reference = pendingBounds;
  } else {
    const response = await fetch("/api/calibration");
    if (!response.ok) throw new Error("Could not load calibration.");
    const config = await response.json();
    if (region === "card-row") {
      const [l, t, r, b] = pendingBounds;
      const width = r - l;
      const slotW = width * 0.22;
      const stride = (width - slotW) / 3;
      config.slots = [0, 1, 2, 3].map(i => [l + i * stride, t, l + i * stride + slotW, b]);
    } else if (region.startsWith("slot-")) {
      config.slots[Number(region.slice(5)) - 1] = pendingBounds;
    } else {
      config[region] = pendingBounds;
    }
    const saved = await post("calibration", config);
    if (latestData) latestData.calibration = saved;
  }
  drawCalibrationOverlays();
  const label = byId("calibration-region").selectedOptions[0].textContent.replace(/^Drag:\s*/, "");
  byId("calibration-status").textContent = `${label} saved.`;
  pendingBounds = null;
  byId("selection-box").hidden = true;
  byId("save-region").disabled = true;
}, "calibration-status");

byId("teach-card").onsubmit = handle(async () => {
  const card = byId("teach-name").value;
  await post("controller/teach", {frame: calibrationFrame, slot: Number(byId("teach-slot").value), card});
  byId("calibration-status").textContent = `${card} saved from slot ${byId("teach-slot").value}.`;
}, "calibration-status");

fetch("/api/cards").then(response => response.json()).then(cards => {
  byId("teach-name").replaceChildren(new Option("Choose a card", ""),
    ...Object.keys(cards).sort().map(card => new Option(card, card)));
}).catch(error => { byId("calibration-status").textContent = error.message; });

function item(tag, text, style) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (style) node.className = style;
  return node;
}

function metricBox(label, value) {
  const box = item("div", "", "metric-box");
  box.append(item("span", label, "metric-label"), item("strong", value, "metric-value"));
  return box;
}

function imageBoxRect(img, container) {
  const cw = container.clientWidth;
  const ch = container.clientHeight;
  const nw = img.naturalWidth || 1080;
  const nh = img.naturalHeight || 2340;
  if (!cw || !ch) return {left: 0, top: 0, width: cw, height: ch};
  const scale = Math.min(cw / nw, ch / nh);
  const width = nw * scale;
  const height = nh * scale;
  return {left: (cw - width) / 2, top: (ch - height) / 2, width, height};
}

function positionArenaGrid(data) {
  const grid = byId("arena-grid");
  if (!grid) return;
  const phoneMode = data.mode !== "Simulation";
  if (phoneMode && data.frame_available && data.calibration?.arena) {
    const arena = data.calibration.arena;
    const rect = imageBoxRect(byId("capture"), byId("arena"));
    grid.style.left = (rect.left + arena[0] * rect.width) + "px";
    grid.style.top = (rect.top + arena[1] * rect.height) + "px";
    grid.style.width = ((arena[2] - arena[0]) * rect.width) + "px";
    grid.style.height = ((arena[3] - arena[1]) * rect.height) + "px";
  } else {
    grid.style.left = "0";
    grid.style.top = "0";
    grid.style.width = "100%";
    grid.style.height = "100%";
  }
}

function renderMarkers(data) {
  layoutArenaGrid(data);
  const phoneMode = data.mode !== "Simulation";
  const markersEl = byId("markers");
  if (phoneMode && (!byId("show-phone-markers").checked || !data.frame_available || !data.calibration?.arena)) {
    markersEl.replaceChildren();
    return;
  }
  const rows = data.history
    .filter(row => row.status === "simulated" || row.status === "success" || row.status === "input_sent")
    .slice(0, 5)
    .reverse();

  const box = arenaRect(data);
  markersEl.replaceChildren(...rows.map(row => {
    const marker = item("div", `${row.card} (${row.position.zone})`, "marker");
    marker.style.left = (box.left + row.position.x * box.width) + "px";
    marker.style.top = (box.top + row.position.y * box.height) + "px";
    return marker;
  }));
  if (rows.length) {
    const latest = rows[rows.length - 1];
    showDeployPointer(latest.card, latest.position);
  }
}

function renderSetupStatus(data) {
  const cal = data.calibration;
  const taughtCount = Object.keys(data.taught_cards || {}).length;
  const checks = [
    ["Arena", Boolean(cal?.arena)],
    ["4 Slots", cal?.slots?.length === 4],
    ["Elixir", Boolean(cal?.elixir)],
    ["Battle HUD", Boolean(data.battle_reference)],
    [`Cards (${taughtCount})`, taughtCount > 0],
  ];
  byId("calibration-checklist").replaceChildren(...checks.map(([label, ready]) =>
    item("span", (ready ? "✓ " : "○ ") + label, "check-chip" + (ready ? " ready" : ""))
  ));

  const entries = Object.entries(data.taught_cards || {}).sort((a, b) => a[0].localeCompare(b[0]));
  byId("taught-cards").replaceChildren(...entries.map(([name, count]) => {
    const chip = item("span", `${name} (${count})`, "card-chip");
    const remove = item("button", "×");
    remove.type = "button";
    remove.title = `Delete templates for ${name}`;
    remove.disabled = data.mode === "Live";
    remove.onclick = async () => {
      try {
        await del("controller/teach/card/" + encodeURIComponent(name));
        byId("calibration-status").textContent = `Removed templates for ${name}.`;
      } catch (error) {
        byId("calibration-status").textContent = error.message;
      }
    };
    chip.append(remove);
    return chip;
  }));
}

function render(data) {
  latestData = data;
  const {state, history, metrics} = data;
  const phoneMode = data.mode !== "Simulation";
  byId("feed-heading").firstChild.nodeValue = phoneMode ? "Phone Screen " : "Arena ";
  byId("mode").textContent = data.mode === "Simulation" ? "SIMULATION (Mock Arena)" : data.mode;
  const badge = byId("mode-badge");
  badge.textContent = data.mode;
  badge.classList.toggle("live", data.mode === "Live");

  byId("status").textContent =
    (state.connected ? "Connected" : "Disconnected") +
    " · " + (data.listening ? "Mic Listening" : "Mic Off") +
    (data.stopped ? " · EMERGENCY STOPPED" : "");
  byId("state-updated").textContent = "Updated " + new Date(state.timestamp * 1000).toLocaleTimeString();

  const pill = byId("stream-pill");
  pill.hidden = !phoneMode;
  if (phoneMode) {
    const fpsText = data.capture_fps ? ` · ${data.capture_fps} fps` : "";
    const srcText = data.capture_source || "Connecting";
    pill.textContent = (state.match_active ? "Battle Detected · " : "") + srcText + fpsText;
    pill.classList.toggle("battle", state.match_active);
  }

  byId("feed-toggles").hidden = !phoneMode;
  byId("mouse-mode").hidden = !phoneMode;
  byId("arena").classList.toggle("touch-active", phoneMode && mouseMode === "touch");
  byId("simulation-section").hidden = phoneMode;

  if (phoneMode && document.activeElement !== byId("target-mode")) {
    byId("target-mode").value = data.mode;
  }
  const liveBtn = byId("quick-live-toggle");
  liveBtn.hidden = !phoneMode;
  if (phoneMode) {
    const isLive = data.mode === "Live";
    liveBtn.textContent = isLive ? "Live Taps ON (Switch to Dry Run)" : "Go Live (Enable Phone Taps)";
    liveBtn.className = isLive ? "live-on" : "live-cta";
  }

  byId("listen").disabled = data.listening;
  byId("mute").disabled = !data.listening;
  byId("mic-level").value = data.listening ? (data.mic_level || 0) : 0;

  byId("amount").textContent = state.elixir.toFixed(1) + " / 10";
  byId("elixir").value = state.elixir;

  byId("hand").replaceChildren(...state.hand.map(card => {
    const isSelected = Boolean(card.card && selectedCard === card.card);
    const cls = "card" + (card.card ? " selectable" : "") + (isSelected ? " selected" : "");
    const node = item("div", card.card ?? "Unknown", cls);
    node.append(item("small", card.cost == null
      ? "Slot " + card.slot
      : `${card.cost} elixir · ${Math.round(card.confidence * 100)}%`));
    if (card.card) {
      node.title = `Click to select ${card.card} for grid/pointer deploy`;
      node.onclick = () => {
        selectedCard = selectedCard === card.card ? null : card.card;
        if (latestData) render(latestData);
      };
    }
    return node;
  }));

  const camera = byId("capture");
  camera.hidden = !phoneMode || !data.frame_available;
  byId("arena").classList.toggle("phone-mode", phoneMode);
  const placeholder = byId("feed-placeholder");
  placeholder.hidden = !phoneMode || data.frame_available;
  if (!placeholder.hidden) {
    placeholder.textContent = data.controller_error
      ? `Waiting for phone (${data.controller_error})…`
      : "Waiting for the phone screen…";
  }

  if (camera.hidden) {
    camera.removeAttribute("src");
    delete camera.dataset.frame;
  } else {
    const debug = Number(byId("debug-feed").checked);
    const continuous = data.preview_video;
    const frameKey = continuous ? `video-${debug}` : `${data.frame_id}-${debug}`;
    if (camera.dataset.frame !== frameKey && Date.now() >= previewRetryAt) {
      camera.dataset.frame = frameKey;
      camera.src = continuous ? `/api/preview?debug=${debug}` : `/api/frame?debug=${debug}&v=${frameKey}`;
    }
  }

  selectedPhone = data.device_serial;
  const deviceLabel = data.device_model || [...byId("device").options].find(option => option.value === selectedPhone)?.text;
  byId("phone-badge").textContent = phoneMode
    ? (state.connected ? (deviceLabel || "Phone connected") : "Waiting for phone") : "No phone connected";
  const feed = data.capture_source === "USB video" ? "Continuous USB video" : "USB snapshots";
  byId("devices-status").textContent = deviceActionError || (data.controller_error
    ? "Reconnecting to phone · " + data.controller_error : "") || (phoneMode
    ? (data.frame_available ? (!data.vision_available ? "Phone screen live · install hardware support for calibration" :
      state.match_active ? feed + " · battle detected" :
      feed + " · battle reference needed or out of battle") : "Waiting for a phone frame…")
    : currentDeviceMessage);

  const gateHint = byId("live-gate-hint");
  gateHint.hidden = data.live_input_enabled;
  if (!data.live_input_enabled) {
    gateHint.textContent = "Safe mode: Live taps locked (set ALLOW_LIVE_INPUT=1 before start.bat to enable Live mode).";
  }

  byId("freeze-frame").disabled = data.mode !== "Dry Run" || !data.frame_available || !data.vision_available;
  byId("reset-calibration").disabled = data.mode === "Live";

  renderMarkers(data);
  renderSetupStatus(data);

  const pending = data.pending.map(row => row.card);
  byId("pending").textContent =
    (data.current ? "Executing " + data.current.card + " · " : "") +
    (pending.length ? "Pending: " + pending.join(", ") : "Queue empty");

  byId("history").replaceChildren(...history.map(row => {
    const li = item("li", "", `hist-${row.status}`);
    li.append(
      item("span", row.status.toUpperCase(), "pill"),
      item("span", ` ${row.card} · ${row.message} (${ms(row.total_latency_ms)})`)
    );
    return li;
  }));

  const rate = metrics.success_rate == null ? "—" : Math.round(metrics.success_rate * 100) + "%";
  byId("metrics-grid").replaceChildren(
    metricBox("E2E p50", ms(metrics.p50_ms)),
    metricBox("E2E p95", ms(metrics.p95_ms)),
    metricBox("Parse p50", ms(metrics.parse_p50_ms)),
    metricBox("Speech p50", ms(metrics.speech_p50_ms)),
    metricBox("Controller p50", ms(metrics.controller_p50_ms)),
    metricBox("Success Rate", `${rate} (${metrics.samples})`),
    metricBox("Vision", ms(data.vision_ms)),
    metricBox("Capture FPS", data.capture_fps == null ? "—" : data.capture_fps + " fps")
  );

  const logList = byId("event-log");
  for (const event of data.events) {
    if (event.sequence <= latestEvent) continue;
    if (event.type === "parsed") {
      byId("error").textContent = "";
    }
    if (event.type === "transcription") {
      const conf = event.confidence == null ? "" : ` (${Math.round(event.confidence * 100)}%)`;
      byId("transcript").textContent = `"${event.text}" · ${event.final ? "final" : "partial"}${conf} · ${ms(event.latency_ms)}`;
    }
    if (event.type === "voice_error") byId("error").textContent = event.message;
    const li = item("li", `#${event.sequence} [${event.type}] ${JSON.stringify(event)}`);
    logList.prepend(li);
    while (logList.children.length > 25) logList.lastChild.remove();
    latestEvent = event.sequence;
  }
}

byId("capture").onload = () => {
  if (latestData) renderMarkers(latestData);
};

byId("capture").onerror = () => {
  delete byId("capture").dataset.frame;
  previewRetryAt = Date.now() + 750;
};

window.addEventListener("resize", () => {
  if (latestData) renderMarkers(latestData);
});

function connect() {
  latestEvent = 0;
  const socket = new WebSocket((location.protocol === "https:" ? "wss:" : "ws:") + "//" + location.host + "/ws/events");
  socket.onmessage = event => render(JSON.parse(event.data));
  socket.onclose = () => {
    byId("status").textContent = "Dashboard disconnected · reconnecting...";
    setTimeout(connect, 1000);
  };
}
connect();
