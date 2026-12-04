const byId = id => document.getElementById(id);
const ms = value => value == null ? "—" : value.toFixed(1) + " ms";
const clamp01 = v => Math.min(1, Math.max(0, v));

const MARKER_TTL_MS = 3500;
const CLAUSE_SPLIT_RE = /,\s*(?:then\b)?|\b(?:and then|then|and)\b/i;

let latestEvent = 0;
let latestData = null;
let selectedPhone = null;
let selectedCard = null;
let mouseMode = "deploy";
let viewSchematic = false;
let latestPointer = null;
let lastPointerSentAt = 0;
let touchDrag = null;
let calibrationFrame = null;
let dragStart = null;
let pendingBounds = null;
let currentDeviceMessage = "";
let deviceActionError = "";
let previewRetryAt = 0;
let historyExpanded = false;
let eventFilter = "all";
let storedEvents = [];
let lastAnimatedCmdId = null;
let spacePttActive = false;
let savedMacros = {};
let cardsCatalog = {};
const markerExpiry = new Map();
let markerBootstrapped = false;
let markerCleanupTimer = null;

/* ---------------- API HELPERS ---------------- */
async function api(method, path, body) {
  const response = await fetch("/api/" + path, {
    method,
    headers: body === undefined ? undefined : {"Content-Type": "application/json"},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Invalid request.");
  return data;
}
const post = (path, body) => api("POST", path, body);
const del = path => api("DELETE", path);

function handle(action, errorTarget = "error") {
  return async event => {
    if (event) event.preventDefault();
    const errEl = byId(errorTarget);
    if (errEl) errEl.textContent = "";
    try { await action(); }
    catch (error) {
      if (errEl) errEl.textContent = formatError(error.message);
    }
  };
}

function item(tag, text, style) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (style) node.className = style;
  return node;
}

function formatError(msg) {
  if (!msg) return "";
  if (msg.includes("not currently in your hand") && latestData?.state?.hand) {
    const names = latestData.state.hand.map(c => c.card).filter(Boolean);
    if (names.length) return `${msg} Hand: ${names.join(", ")}.`;
  }
  return msg;
}

function activeCardName() {
  if (selectedCard) return selectedCard;
  const hand = latestData?.state?.hand || [];
  const firstKnown = hand.find(c => c.card);
  return firstKnown ? firstKnown.card : "Valkyrie";
}

function modeShortTag(mode) {
  if (mode === "Live") return "LIVE";
  if (mode === "Dry Run") return "DRY";
  return "SIM";
}

function cardPlacementMode(cardName, data = latestData) {
  const rules = data?.territory_rules;
  const anywhereTroops = rules?.anywhere_troops || ["Miner"];
  const territorySpells = rules?.territory_spells || ["The Log", "Barbarian Barrel"];
  if (anywhereTroops.includes(cardName)) return "anywhere";
  const details = cardsCatalog[cardName];
  if (details?.type === "spell" && !territorySpells.includes(cardName)) return "anywhere";
  return "territory";
}

function cellAccessState(x, y, cardName, data = latestData) {
  if (cardPlacementMode(cardName, data) === "anywhere") return "allowed";
  if (y >= 0.5) return "allowed";
  const minY = data?.territory_rules?.pocket_min_y ?? 0.25;
  if (y < minY) return "locked";
  const st = data?.state;
  const open = x < 0.5 ? Boolean(st?.enemy_left_destroyed) : Boolean(st?.enemy_right_destroyed);
  return open ? "pocket" : "locked";
}

/* ---------------- REUSABLE UI COMPONENTS ---------------- */
function setStatusChip(dotId, textId, color, label) {
  byId(dotId).className = `dot ${color}`;
  byId(textId).textContent = label;
}

function setSegPair(activeBtn, inactiveBtn) {
  activeBtn.classList.add("active");
  activeBtn.setAttribute("aria-pressed", "true");
  inactiveBtn.classList.remove("active");
  inactiveBtn.setAttribute("aria-pressed", "false");
}

function announce(message) {
  const region = byId("sr-status");
  if (region && message) region.textContent = message;
}

function buildCardSlot(card, elixir, isSelected) {
  const isUntaught = card.card == null && card.cost == null;
  const unaffordable = card.cost != null && elixir < card.cost;
  const cls = [
    "card",
    card.card ? "selectable" : "",
    isSelected ? "selected" : "",
    unaffordable ? "unaffordable" : "",
    isUntaught ? "untaught" : "",
  ].filter(Boolean).join(" ");

  const btn = item("button", "", cls);
  btn.type = "button";
  btn.setAttribute("aria-pressed", String(isSelected));
  const confPct = Math.round((card.confidence || 0) * 100);
  if (card.card) {
    btn.setAttribute(
      "aria-label",
      `Slot ${card.slot}: ${card.card}, ${card.cost} elixir, ${confPct}% confidence${unaffordable ? ", unaffordable" : ""}${isSelected ? ", selected" : ""}`
    );
  } else {
    btn.disabled = true;
    btn.setAttribute(
      "aria-label",
      isUntaught ? `Slot ${card.slot}: untaught card slot` : `Slot ${card.slot}: low recognition confidence`
    );
  }

  const top = item("div", "", "card-top");
  top.append(item("span", String(card.slot), "card-hotkey"));
  if (card.cost != null) top.append(item("span", String(card.cost), "card-cost"));
  btn.append(top);

  btn.append(item("div", card.card ?? "Unknown", "card-name"));
  const confLabel = isUntaught
    ? "Untaught slot"
    : card.card == null
      ? "Low conf"
      : `${Math.round(card.confidence * 100)}% conf`;
  btn.append(item("div", confLabel, "card-conf"));

  if (card.cost != null && card.cost > 0) {
    const pct = Math.min(100, Math.max(0, (elixir / card.cost) * 100));
    const bar = item("div", "", "card-fill");
    const fill = item("i");
    fill.style.width = pct.toFixed(0) + "%";
    bar.append(fill);
    btn.append(bar);
  }

  if (card.card) {
    btn.title = `Hotkey ${card.slot} · Select ${card.card}`;
    btn.onclick = () => {
      selectedCard = selectedCard === card.card ? null : card.card;
      if (latestData) render(latestData);
    };
  }
  return btn;
}

function buildQueueRow(cmd, mode, state, isCurrent, waitRemaining, waitTimeout) {
  const li = item("li", "", "queue-row");
  const left = item("div", "", "queue-row-main");
  left.append(
    item("span", modeShortTag(mode), "queue-mode-tag"),
    item("strong", `${cmd.card} → ${cmd.position?.zone || "?"}`),
  );
  const needCost = state?.hand?.find(c => c.card === cmd.card)?.cost;
  const waitingElixir = isCurrent && needCost != null && state.elixir < needCost;

  let pillText = isCurrent ? "DEPLOYING" : "QUEUED";
  let pillCls = isCurrent ? "deploying" : "queued";
  if (waitingElixir) {
    const rem = waitRemaining != null ? waitRemaining.toFixed(1) : Math.min(waitTimeout || 8, Math.max(0, (needCost - state.elixir) * 2.8)).toFixed(1);
    const total = (waitTimeout || 8).toFixed(0);
    pillText = `WAITING ELIXIR · ${rem}s / ${total}s`;
    pillCls = "waiting";
  } else if (isCurrent && mode === "Dry Run") {
    pillText = "DRY PREVIEW";
  }

  li.append(left, item("span", pillText, `queue-status-pill ${pillCls}`));
  return li;
}

function buildMetricBox(label, value, sub, hero = false) {
  const box = item("div", "", hero ? "metric-hero-box" : "metric-box");
  box.append(
    item("span", label, "metric-label"),
    item("strong", value, "metric-value"),
    item("span", sub, "metric-sub"),
  );
  return box;
}

/* ---------------- TABS ---------------- */
function switchTab(target) {
  document.querySelectorAll(".tab-btn").forEach(b => {
    const active = b.dataset.tab === target;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
    b.tabIndex = active ? 0 : -1;
  });
  document.querySelectorAll(".tab-panel").forEach(panel => {
    panel.hidden = panel.dataset.panel !== target;
  });
  try { sessionStorage.setItem("acr_tab", target); } catch {}
  if (latestData) renderMarkers(latestData);
}

const tabButtons = [...document.querySelectorAll(".tab-btn")];
tabButtons.forEach((btn, idx) => {
  btn.onclick = () => {
    switchTab(btn.dataset.tab);
    announce(`Switched to ${btn.textContent.trim()} tab.`);
  };
  btn.addEventListener("keydown", event => {
    let next = -1;
    if (event.key === "ArrowRight") next = (idx + 1) % tabButtons.length;
    else if (event.key === "ArrowLeft") next = (idx - 1 + tabButtons.length) % tabButtons.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabButtons.length - 1;
    if (next >= 0) {
      event.preventDefault();
      switchTab(tabButtons[next].dataset.tab);
      tabButtons[next].focus();
    }
  });
});

try {
  const savedTab = sessionStorage.getItem("acr_tab");
  if (savedTab && document.querySelector(`.tab-btn[data-tab="${savedTab}"]`)) switchTab(savedTab);
} catch {}

/* ---------------- ARENA GEOMETRY, GRID & MARKERS ---------------- */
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

function arenaRect(data = latestData) {
  const arenaEl = byId("arena");
  const w = arenaEl.clientWidth;
  const h = arenaEl.clientHeight;
  const phoneVisible = data && data.mode !== "Simulation" && !viewSchematic && data.frame_available && data.calibration?.arena;
  if (!phoneVisible) {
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
  if (!grid || grid.hidden) return;
  const box = arenaRect(data);
  Object.assign(grid.style, {
    left: box.left + "px",
    top: box.top + "px",
    width: Math.max(0, box.width) + "px",
    height: Math.max(0, box.height) + "px",
  });
}

function flashArenaTarget(position) {
  const flash = byId("grid-flash");
  if (!flash || !position) return;
  const box = arenaRect(latestData);
  flash.style.left = (box.left + position.x * box.width) + "px";
  flash.style.top = (box.top + position.y * box.height) + "px";
  flash.hidden = false;
  clearTimeout(flash._timer);
  flash._timer = setTimeout(() => { flash.hidden = true; }, 520);
}

function showDeployPointer(card, position) {
  const el = byId("deploy-pointer");
  if (!el || !position) return;
  const box = arenaRect(latestData);
  el.style.left = (box.left + position.x * box.width) + "px";
  el.style.top = (box.top + position.y * box.height) + "px";
  const prefix = latestData?.mode === "Dry Run" ? "[Dry] " : "";
  el.querySelector("span").textContent = `${prefix}${card} → ${position.zone}`;
  el.hidden = false;
  clearTimeout(el._timer);
  el._timer = setTimeout(() => { el.hidden = true; }, MARKER_TTL_MS);
}

function hideDeployPointer() {
  const el = byId("deploy-pointer");
  if (!el) return;
  clearTimeout(el._timer);
  el.hidden = true;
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
      cell.dataset.label = label;
      cell.dataset.gx = String(gx);
      cell.dataset.gy = String(gy);
      cell.setAttribute("aria-label", `Grid cell ${label}`);
      cell.title = `Click: Deploy at ${label} · Shift+Click: Draft command`;
      cell.append(item("span", label, "cell-label"));

      cell.onpointerenter = () => {
        const hud = byId("hover-target-hud");
        if (hud && !(mouseMode === "touch" && latestData?.mode !== "Simulation" && !viewSchematic)) {
          const card = activeCardName();
          const access = cellAccessState(gx, gy, card, latestData);
          const suffix = access === "pocket"
            ? " · Pocket Open"
            : access === "locked"
              ? (gy < (latestData?.territory_rules?.pocket_min_y ?? 0.25)
                ? " · Locked (Deep)"
                : ` · Locked (${gx < 0.5 ? "Left" : "Right"} Tower Up)`)
              : (cardPlacementMode(card, latestData) === "anywhere" ? " · Anywhere" : "");
          hud.textContent = `${card} → ${label}${suffix}`;
          hud.hidden = false;
        }
      };

      cell.onclick = async event => {
        if (mouseMode === "touch" && latestData?.mode !== "Simulation" && !viewSchematic) return;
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
        flashArenaTarget(latestPointer);
        setLifecycle("queued", `${card} → ${label} · queued`, "wait");
        byId("error").textContent = "";
        try {
          await post("commands", {text: `${card} ${label}`, pointer: latestPointer});
        } catch (error) {
          byId("error").textContent = formatError(error.message);
          setLifecycle("error", `${card} → ${label} ✗`, "err");
        }
      };
      cells.push(cell);
    }
  }
  grid.replaceChildren(...cells);
}
buildArenaGrid();

byId("toggle-grid").onclick = () => {
  const grid = byId("arena-grid");
  const btn = byId("toggle-grid");
  grid.hidden = !grid.hidden;
  btn.classList.toggle("active", !grid.hidden);
  btn.setAttribute("aria-pressed", String(!grid.hidden));
  if (latestData) layoutArenaGrid(latestData);
};

byId("view-mirror-btn").onclick = () => {
  viewSchematic = false;
  setSegPair(byId("view-mirror-btn"), byId("view-arena-btn"));
  if (latestData) render(latestData);
};
byId("view-arena-btn").onclick = () => {
  viewSchematic = true;
  setSegPair(byId("view-arena-btn"), byId("view-mirror-btn"));
  if (latestData) render(latestData);
};

byId("mouse-deploy-btn").onclick = () => {
  mouseMode = "deploy";
  setSegPair(byId("mouse-deploy-btn"), byId("mouse-touch-btn"));
  byId("arena").classList.remove("touch-active");
};
byId("mouse-touch-btn").onclick = () => {
  mouseMode = "touch";
  setSegPair(byId("mouse-touch-btn"), byId("mouse-deploy-btn"));
  byId("arena").classList.toggle("touch-active", latestData?.mode !== "Simulation" && !viewSchematic);
};

byId("expand-screen").onclick = () => {
  const main = byId("workspace-main");
  const btn = byId("expand-screen");
  const expanded = main.classList.toggle("expanded-screen");
  btn.textContent = expanded ? "Compact" : "Expand";
  btn.classList.toggle("active", expanded);
  btn.setAttribute("aria-pressed", String(expanded));
  requestAnimationFrame(() => { if (latestData) renderMarkers(latestData); });
};

byId("debug-feed").onchange = () => {
  delete byId("capture").dataset.frame;
  if (latestData) render(latestData);
};

byId("show-phone-markers").onchange = () => {
  if (latestData) renderMarkers(latestData);
};

byId("feed-switch-sim").onclick = handle(() => post("mode", {mode: "Simulation"}));
byId("feed-open-setup").onclick = () => switchTab("phone");
byId("battle-strip-action").onclick = () => switchTab("phone");

/* ---------------- MOUSE POINTER & PHONE TOUCH ---------------- */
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
  const hud = byId("hover-target-hud");
  const isTouch = mouseMode === "touch" && latestData?.mode !== "Simulation" && !viewSchematic;
  if (latestData && latestData.mode !== "Simulation" && !viewSchematic) {
    const px = Math.round(screenX * ((latestData.state?.screen_width || 1080) - 1));
    const py = Math.round(screenY * ((latestData.state?.screen_height || 2340) - 1));
    readout.textContent = isTouch ? `Touch (${px}, ${py})` : `${grid} · (${px}, ${py})`;
    if (hud) {
      hud.textContent = isTouch ? `Touch (${px}, ${py})` : `${activeCardName()} → ${grid}`;
      hud.hidden = false;
    }
  } else {
    readout.textContent = `${grid} · ${activeCardName()}`;
    if (hud) {
      hud.textContent = `${activeCardName()} → ${grid}`;
      hud.hidden = false;
    }
  }
  const now = Date.now();
  if (now - lastPointerSentAt >= 100) {
    lastPointerSentAt = now;
    post("pointer", latestPointer).catch(() => {});
  }
});

arenaEl.addEventListener("pointerleave", () => {
  const hud = byId("hover-target-hud");
  if (hud) hud.hidden = true;
});

arenaEl.addEventListener("pointerdown", event => {
  if (mouseMode !== "touch" || !latestData || latestData.mode === "Simulation" || viewSchematic) return;
  if (!latestData.frame_available) return;
  const {screenX, screenY} = coordsFromEvent(event);
  touchDrag = {x: screenX, y: screenY, clientX: event.clientX, clientY: event.clientY};
  arenaEl.setPointerCapture(event.pointerId);
});

arenaEl.addEventListener("pointerup", async event => {
  if (touchDrag && mouseMode === "touch" && latestData?.mode !== "Simulation" && !viewSchematic) {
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
      setLifecycle("touch", res.message, res.executed ? "ok" : "wait");
    } catch (error) {
      byId("error").textContent = formatError(error.message);
    }
    return;
  }
  if (mouseMode === "deploy" && (event.target === arenaEl || event.target === byId("capture"))) {
    const {ax, ay, grid} = coordsFromEvent(event);
    const card = activeCardName();
    latestPointer = {zone: grid, x: Number(ax.toFixed(4)), y: Number(ay.toFixed(4))};
    showDeployPointer(card, latestPointer);
    flashArenaTarget(latestPointer);
    setLifecycle("queued", `${card} → ${grid} · Queued`, "wait");
    byId("error").textContent = "";
    try {
      await post("commands", {text: `${card} here`, pointer: latestPointer});
    } catch (error) {
      byId("error").textContent = formatError(error.message);
      setLifecycle("error", `${card} → ${grid} ✗`, "err");
    }
  }
});
arenaEl.addEventListener("pointercancel", () => { touchDrag = null; });

/* ---------------- LIFECYCLE, COMPOSER & MACROS ---------------- */
function setLifecycle(stage, text, tone = "") {
  const chip = byId("lifecycle-chip");
  if (!chip) return;
  chip.textContent = text || "Idle";
  chip.className = "lifecycle-chip" + (tone ? " " + tone : "");
}

function addRecentPreset(cmdText) {
  const row = byId("presets-row");
  if (!row || [...row.querySelectorAll(".preset")].some(b => b.dataset.cmd === cmdText)) return;
  const btn = item("button", cmdText, "preset");
  btn.type = "button";
  btn.dataset.cmd = cmdText;
  btn.onclick = handle(() => submitCommandText(cmdText));
  row.prepend(btn);
  while (row.children.length > 4) row.lastChild.remove();
}

async function submitCommandText(text) {
  const trimmed = text.trim();
  if (!trimmed) return;
  byId("error").textContent = "";
  const tEl = byId("transcript");
  tEl.textContent = `"${trimmed}"`;
  tEl.classList.remove("partial");
  byId("asr-conf-pill").hidden = true;
  setLifecycle("parsed", "Parsed → Sending", "");
  const res = await post("commands", {text: trimmed, pointer: latestPointer});
  if (res.commands?.length) {
    const first = res.commands[0];
    setLifecycle("queued", `${first.card} → ${first.position.zone} · Queued`, "wait");
    flashArenaTarget(first.position);
    showDeployPointer(first.card, first.position);
    if (res.commands.length === 1 && !trimmed.toLowerCase().includes("here")) {
      addRecentPreset(`${first.card} ${first.position.zone}`);
    }
  }
}

byId("command").onsubmit = handle(async () => {
  const text = byId("text").value;
  await submitCommandText(text);
  byId("text").value = "";
});

byId("cancel-next-btn").onclick = handle(() => submitCommandText("Cancel the next command"));

function initDefaultRecent() {
  ["Valkyrie E3", "Fireball B5"].forEach(cmd => addRecentPreset(cmd));
}
initDefaultRecent();

/* MACROS + TIMED STEPS PREVIEW */
function renderMacroStepsPreview(expansionText) {
  const list = byId("macro-steps-preview");
  const steps = expansionText.split(CLAUSE_SPLIT_RE).map(s => s.trim()).filter(Boolean);
  if (!steps.length) {
    list.replaceChildren(item("li", "Type steps separated by commas or 'then' (e.g. Knight left bridge, then Archers E3)"));
    return;
  }
  list.replaceChildren(...steps.map((step, idx) =>
    item("li", idx === 0 ? `t=0s · ${step}` : `After step ${idx} (waits up to 8s elixir) · ${step}`)
  ));
}

function renderSavedMacros(macrosMap) {
  savedMacros = macrosMap || {};
  const chipRow = byId("macros-row");
  const editorList = byId("macro-list");
  const entries = Object.entries(savedMacros).sort((a, b) => a[0].localeCompare(b[0]));

  chipRow.replaceChildren(...entries.map(([name, exp]) => {
    const btn = item("button", name, "preset macro-chip");
    btn.type = "button";
    btn.title = `Macro: ${exp}`;
    btn.onclick = handle(() => submitCommandText(name));
    return btn;
  }));

  editorList.replaceChildren(...entries.map(([name, exp]) => {
    const li = item("li");
    const info = item("span", `${name}: ${exp}`);
    const btns = item("div", "", "actions");
    const editBtn = item("button", "Edit", "mini-btn");
    editBtn.type = "button";
    editBtn.onclick = () => {
      byId("macro-name").value = name;
      byId("macro-expansion").value = exp;
      renderMacroStepsPreview(exp);
    };
    const delBtn = item("button", "×", "mini-btn danger-subtle");
    delBtn.type = "button";
    delBtn.setAttribute("aria-label", `Delete macro ${name}`);
    delBtn.onclick = async () => {
      const next = {...savedMacros};
      delete next[name];
      try {
        renderSavedMacros(await post("macros", next));
        byId("macro-status").textContent = `Deleted "${name}".`;
      } catch (e) { byId("macro-status").textContent = e.message; }
    };
    btns.append(editBtn, delBtn);
    li.append(info, btns);
    return li;
  }));
}

async function fetchMacros() {
  const res = await fetch("/api/macros");
  if (res.ok) renderSavedMacros(await res.json());
}
fetchMacros().catch(() => {});

byId("toggle-macro-editor").onclick = () => {
  const ed = byId("macro-editor");
  const btn = byId("toggle-macro-editor");
  ed.hidden = !ed.hidden;
  btn.setAttribute("aria-expanded", String(!ed.hidden));
  if (!ed.hidden) renderMacroStepsPreview(byId("macro-expansion").value);
};
byId("macro-cancel-edit").onclick = () => {
  byId("macro-editor").hidden = true;
  byId("toggle-macro-editor").setAttribute("aria-expanded", "false");
};
byId("macro-expansion").addEventListener("input", e => renderMacroStepsPreview(e.target.value));
byId("macro-form").onsubmit = handle(async () => {
  const name = byId("macro-name").value.trim();
  const expansion = byId("macro-expansion").value.trim();
  const next = {...savedMacros, [name]: expansion};
  const updated = await post("macros", next);
  renderSavedMacros(updated);
  byId("macro-status").textContent = `Saved "${name}".`;
  byId("macro-name").value = "";
  byId("macro-expansion").value = "";
  renderMacroStepsPreview("");
}, "macro-status");

/* ---------------- TOP BAR: MODE SWITCHER, LIVE MODAL & STOP/RESUME ---------------- */
const liveDialog = byId("live-dialog");

function liveBlockers(data) {
  const blockers = [];
  if (!data?.live_input_enabled) blockers.push("ALLOW_LIVE_INPUT=1 disabled");
  if (!(byId("device").value || data?.device_serial)) blockers.push("No ADB device");
  if (!data?.battle_reference) blockers.push("Battle HUD untaught");
  if (!Object.keys(data?.taught_cards || {}).length) blockers.push("0 card templates");
  return blockers;
}

let liveModalTrigger = null;

function openLiveConfirmModal(triggerEl = document.activeElement) {
  liveModalTrigger = triggerEl || document.activeElement;
  const data = latestData || {};
  const list = byId("live-preflight-list");
  const serial = data.device_serial || byId("device").value;
  const taughtCount = Object.keys(data.taught_cards || {}).length;
  const checks = [
    [Boolean(data.live_input_enabled), "ALLOW_LIVE_INPUT=1 enabled in environment", "Blocked: start server with ALLOW_LIVE_INPUT=1"],
    [Boolean(serial), `ADB device selected (${data.device_model || serial})`, "Blocked: connect an Android device in Phone & Setup"],
    [Boolean(data.battle_reference) && taughtCount > 0,
      `Battle HUD & ${taughtCount} card template(s) taught`,
      "Blocked: teach Battle HUD and at least 1 card in Dry Run first"],
    [Boolean(data.mode !== "Simulation" && data.state?.match_active),
      "Active battle foregrounded on phone",
      "Notice: open a Clash Royale battle before sending Live taps"],
  ];
  list.replaceChildren(...checks.map(([ok, okText, warnText]) =>
    item("li", (ok ? "✓ " : "⚠ ") + (ok ? okText : warnText), ok ? "ok" : "warn")
  ));
  const blockers = liveBlockers(data);
  byId("live-confirm").disabled = blockers.length > 0;
  byId("live-dialog-error").textContent = blockers.length ? `Cannot arm Live: ${blockers.join(" · ")}.` : "";
  if (typeof liveDialog.showModal === "function") liveDialog.showModal();
}

liveDialog.addEventListener("close", () => {
  if (liveModalTrigger && typeof liveModalTrigger.focus === "function") {
    liveModalTrigger.focus();
  }
  liveModalTrigger = null;
});

byId("live-cancel").onclick = () => liveDialog.close();
byId("live-confirm").onclick = async () => {
  byId("live-dialog-error").textContent = "";
  try {
    let state;
    if (latestData?.mode === "Simulation") {
      const serial = byId("device").value || selectedPhone;
      if (!serial) throw new Error("Select a phone or emulator in Phone & Setup first.");
      state = await post("controller/connect", {serial, mode: "Live"});
    } else {
      state = await post("mode", {mode: "Live"});
    }
    liveDialog.close();
    render(state);
  } catch (error) {
    byId("live-dialog-error").textContent = error.message;
  }
};

document.querySelectorAll(".seg-btn").forEach(btn => {
  btn.onclick = async () => {
    const targetMode = btn.dataset.mode;
    if (!latestData || latestData.mode === targetMode) return;
    byId("error").textContent = "";
    if (targetMode === "Live") {
      openLiveConfirmModal();
      return;
    }
    try {
      if (targetMode === "Simulation") {
        render(await post("mode", {mode: "Simulation"}));
      } else if (targetMode === "Dry Run") {
        if (latestData.mode === "Live") {
          render(await post("mode", {mode: "Dry Run"}));
        } else {
          const serial = byId("device").value || selectedPhone;
          if (!serial) {
            switchTab("phone");
            byId("devices-status").textContent = "Select or connect a phone/emulator to enter Dry Run.";
            return;
          }
          render(await post("controller/connect", {serial, mode: "Dry Run"}));
        }
      }
    } catch (error) {
      byId("error").textContent = formatError(error.message);
      switchTab("phone");
    }
  };
});

byId("stop").onclick = handle(() => post("emergency-stop"));
byId("resume").onclick = handle(() => post("resume"));
byId("clear").onclick = handle(() => post("queue/clear"));
byId("mute").onclick = handle(() => post("listening/stop"));

/* ---------------- VOICE / PTT / MIC SETTINGS ---------------- */
byId("audio-settings-btn").onclick = () => {
  const pop = byId("audio-settings-pop");
  pop.hidden = !pop.hidden;
  byId("audio-settings-btn").setAttribute("aria-expanded", String(!pop.hidden));
};

byId("tts-toggle").onchange = handle(() => post("tts", {enabled: byId("tts-toggle").checked}));
if (byId("wake-toggle")) {
  byId("wake-toggle").onchange = handle(() => post("listening/noise-filter", {
    noise_gate: true,
    require_wake_word: byId("wake-toggle").checked,
  }));
}

byId("listen-toggle").onclick = handle(async () => {
  if (latestData?.listening) await post("listening/stop");
  else await post("listening/start", {device: byId("mic").value || null, mode: "continuous"});
});

const pttBtn = byId("ptt");
pttBtn.onpointerdown = async event => {
  event.preventDefault();
  pttBtn.classList.add("ptt-active");
  try {
    if (!latestData?.listening) {
      await post("listening/start", {device: byId("mic").value || null, mode: "ptt"});
    }
    await post("listening/push-to-talk", {active: true});
    setLifecycle("heard", "Listening (PTT)…", "");
  } catch (e) { byId("error").textContent = e.message; }
};
const endPtt = () => {
  pttBtn.classList.remove("ptt-active");
  post("listening/push-to-talk", {active: false}).catch(() => {});
};
pttBtn.onpointerup = endPtt;
pttBtn.onpointerleave = endPtt;
pttBtn.onpointercancel = endPtt;

/* ---------------- QUEUE COLLAPSE & HISTORY ---------------- */
byId("toggle-history").onclick = () => {
  historyExpanded = !historyExpanded;
  byId("toggle-history").setAttribute("aria-expanded", String(historyExpanded));
  byId("history").hidden = !historyExpanded;
  if (latestData) render(latestData);
};

/* ---------------- SIMULATION & PHONE SETUP WIZARD ---------------- */
document.querySelectorAll(".step-pill[data-step]").forEach(pill => {
  pill.onclick = () => {
    const target = byId(pill.dataset.step);
    if (target) target.scrollIntoView({behavior: "smooth", block: "nearest"});
  };
});

byId("simulation").onsubmit = handle(() => post("simulation", {
  active: byId("active").checked,
  connected: byId("connected").checked,
  elixir: Number(byId("set-elixir").value),
  enemy_left_destroyed: byId("sim-left-down").checked,
  enemy_right_destroyed: byId("sim-right-down").checked,
}));

const toggleLeftTower = handle(() => post("territory", {
  enemy_left_destroyed: !latestData?.state?.enemy_left_destroyed,
}));
const toggleRightTower = handle(() => post("territory", {
  enemy_right_destroyed: !latestData?.state?.enemy_right_destroyed,
}));
byId("tower-left-btn").onclick = toggleLeftTower;
byId("tower-right-btn").onclick = toggleRightTower;
byId("arena-tower-left").onclick = toggleLeftTower;
byId("arena-tower-right").onclick = toggleRightTower;

byId("sim-enemy-apply").onclick = handle(() => {
  const val = byId("sim-enemy-zone").value;
  return post("threats", {zones: val ? [val] : []});
});

byId("ai-play-btn").onclick = handle(async () => {
  const res = await post("ai/execute");
  if (res.commands?.length) {
    const first = res.commands[0];
    flashArenaTarget(first.position);
    showDeployPointer(first.card, first.position);
    setLifecycle("queued", `${first.card} → ${first.position.zone} · AI queued`, "wait");
  }
});

byId("ai-auto-btn").onclick = handle(() => post("ai/auto", {enabled: !latestData?.auto_counter}));

byId("controller").onsubmit = handle(async () => {
  const serial = byId("device").value;
  deviceActionError = "";
  byId("devices-status").textContent = "Connecting to phone…";
  const canArmLive = Boolean(
    latestData?.live_input_enabled
    && latestData?.battle_reference
    && Object.keys(latestData?.taught_cards || {}).length > 0
  );
  try {
    const state = await post("controller/connect", {serial, mode: canArmLive ? "Live" : "Dry Run"});
    selectedPhone = serial;
    clearCalibrationFrame();
    render(state);
  } catch (error) {
    deviceActionError = error.message;
    byId("devices-status").textContent = deviceActionError;
  }
});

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

byId("verify-dry-run").onclick = handle(async () => {
  const card = activeCardName();
  await submitCommandText(`${card} E3`);
  switchTab("play");
});

async function refreshDevices() {
  deviceActionError = "";
  const response = await fetch("/api/devices");
  if (!response.ok) throw new Error("Could not list devices.");
  const {adb, adb_issue, microphones} = await response.json();
  const selection = byId("device").value || selectedPhone;
  const ready = adb.filter(device => device.status === "device");
  byId("device").replaceChildren(
    new Option("Select USB / ADB device", ""),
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

  currentDeviceMessage = adb_issue || (ready.length ? "Device detected. Click Connect (Dry Run) to mirror."
    : adb.some(device => device.status === "unauthorized") ? "Unlock phone and tap Allow USB debugging."
    : "Plug in USB phone or connect wireless ADB above.");
  byId("devices-status").textContent = currentDeviceMessage;
}
byId("refresh").onclick = handle(refreshDevices);
refreshDevices().catch(error => { byId("devices-status").textContent = error.message; });

/* ---------------- CALIBRATION & CARD TEACHING ---------------- */
async function loadCalibration() {
  const res = await fetch("/api/calibration");
  if (res.ok && document.activeElement !== byId("calib-json")) {
    byId("calib-json").value = JSON.stringify(await res.json(), null, 2);
  }
}
byId("load-calib").onclick = handle(loadCalibration);
byId("save-calib").onclick = handle(async () => {
  const parsed = JSON.parse(byId("calib-json").value);
  await post("calibration", parsed);
});
loadCalibration().catch(() => {});

function clearCalibrationFrame() {
  calibrationFrame = pendingBounds = dragStart = null;
  byId("calibration-controls").hidden = true;
  byId("close-frame").hidden = true;
  byId("selection-box").hidden = true;
  byId("calibration-overlays").replaceChildren();
  byId("save-region").disabled = true;
  byId("teach-submit-btn").disabled = true;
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
  if (latestData.battle_reference) boxes.push(["HUD", latestData.battle_reference, "battle"]);
  container.replaceChildren(...boxes.map(([label, bounds, cls]) => {
    const [l, t, r, b] = bounds;
    const div = item("div", "", `cal-box ${cls}`);
    Object.assign(div.style, {
      left: l * 100 + "%", top: t * 100 + "%",
      width: (r - l) * 100 + "%", height: (b - t) * 100 + "%",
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
  byId("teach-submit-btn").disabled = false;
  drawCalibrationOverlays();
  byId("calibration-status").textContent = "Frame frozen. Drag regions above or teach card slots in Step 3.";
}, "calibration-status");

byId("close-frame").onclick = () => clearCalibrationFrame();

let resetConfirmPending = false;
let resetConfirmTimer = null;

byId("reset-calibration").onclick = handle(async () => {
  const btn = byId("reset-calibration");
  if (!resetConfirmPending) {
    resetConfirmPending = true;
    btn.textContent = "Confirm Reset?";
    byId("calibration-status").textContent = "Click 'Confirm Reset?' within 4 seconds to restore default calibration.";
    announce("Click Confirm Reset again to restore default calibration.");
    clearTimeout(resetConfirmTimer);
    resetConfirmTimer = setTimeout(() => {
      resetConfirmPending = false;
      btn.textContent = "Reset defaults";
    }, 4000);
    return;
  }
  resetConfirmPending = false;
  clearTimeout(resetConfirmTimer);
  btn.textContent = "Reset defaults";
  const saved = await post("calibration/reset");
  if (latestData) latestData.calibration = saved;
  drawCalibrationOverlays();
  loadCalibration().catch(() => {});
  byId("calibration-status").textContent = "Calibration reset to defaults.";
  announce("Calibration reset to defaults.");
}, "calibration-status");

const frozenImage = byId("frozen-frame");
function point(event) {
  const rect = frozenImage.getBoundingClientRect();
  return [clamp01((event.clientX - rect.left) / rect.width), clamp01((event.clientY - rect.top) / rect.height)];
}

byId("calibration-region").onchange = () => {
  pendingBounds = null;
  byId("selection-box").hidden = true;
  byId("save-region").disabled = true;
  const mode = byId("calibration-region").value;
  byId("save-region").hidden = mode === "elixir-color";
  byId("calibration-status").textContent = mode === "elixir-color"
    ? "Click inside a bright filled segment of the elixir bar."
    : mode === "card-row"
      ? "Drag one box tightly around all 4 cards to auto-split Slots 1–4."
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
        byId("calibration-status").textContent = "Elixir HSV color calibrated.";
        loadCalibration().catch(() => {});
      })
      .catch(error => { byId("calibration-status").textContent = error.message; });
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
  Object.assign(box.style, {
    left: l * 100 + "%", top: t * 100 + "%",
    width: (r - l) * 100 + "%", height: (b - t) * 100 + "%",
  });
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
    loadCalibration().catch(() => {});
  }
  drawCalibrationOverlays();
  const label = byId("calibration-region").selectedOptions[0].textContent.replace(/^Drag:\s*/, "");
  byId("calibration-status").textContent = `${label} saved.`;
  pendingBounds = null;
  byId("selection-box").hidden = true;
  byId("save-region").disabled = true;
}, "calibration-status");

byId("teach-card").onsubmit = handle(async () => {
  if (calibrationFrame == null) throw new Error("Freeze a battle frame in Step 2 first.");
  const card = byId("teach-name").value;
  await post("controller/teach", {frame: calibrationFrame, slot: Number(byId("teach-slot").value), card});
  byId("calibration-status").textContent = `${card} taught from slot ${byId("teach-slot").value}.`;
}, "calibration-status");

fetch("/api/cards").then(response => response.json()).then(cards => {
  cardsCatalog = cards || {};
  byId("teach-name").replaceChildren(
    new Option("Choose card name", ""),
    ...Object.keys(cardsCatalog).sort().map(card => new Option(card, card))
  );
  if (latestData) renderTerritoryState(latestData);
}).catch(error => { byId("calibration-status").textContent = error.message; });

/* ---------------- EVENT LOG FILTERING ---------------- */
document.querySelectorAll("[data-filter]").forEach(btn => {
  btn.onclick = () => {
    eventFilter = btn.dataset.filter;
    document.querySelectorAll("[data-filter]").forEach(b => {
      const active = b === btn;
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", String(active));
    });
    renderEventLog();
  };
});

function eventCategory(ev) {
  if (ev.type === "voice_error" || ev.type === "vision_error" || ev.type === "emergency_stop" ||
      (ev.type === "result" && ["rejected", "failed", "unconfirmed"].includes(ev.result?.status))) {
    return "errors";
  }
  if (ev.type === "touch" || ev.type === "vision") return "vision";
  if (["transcription", "parsed", "result", "resumed"].includes(ev.type)) return "commands";
  return "vision";
}

function summarizeEvent(ev) {
  if (ev.type === "transcription") {
    const pct = ev.confidence != null ? ` (${Math.round(ev.confidence * 100)}%)` : "";
    return `${ev.final ? "Final" : "Partial"} ASR: "${ev.text}"${pct}`;
  }
  if (ev.type === "parsed") return `Parsed ${ev.count} action(s) in ${(ev.latency_ms || 0).toFixed(1)} ms`;
  if (ev.type === "result" && ev.result) {
    return `${ev.result.card}: ${ev.result.status.toUpperCase()} — ${ev.result.message}`;
  }
  if (ev.type === "vision") return `${ev.source} · ${ev.match_active ? "Battle Active" : "Out of Battle"}`;
  if (ev.message) return ev.message;
  return JSON.stringify(ev);
}

function renderEventLog() {
  const logList = byId("event-log");
  const filtered = storedEvents.filter(ev => eventFilter === "all" || eventCategory(ev) === eventFilter);
  if (!filtered.length) {
    const empty = item("li");
    empty.append(item("span", "—", "ev-time"), item("span", "INFO", "ev-tag"), item("span", "No events recorded for this filter."));
    logList.replaceChildren(empty);
    return;
  }
  logList.replaceChildren(...filtered.slice(0, 40).map(ev => {
    const cat = eventCategory(ev);
    const ts = new Date((ev.timestamp || Date.now() / 1000) * 1000).toLocaleTimeString();
    const li = item("li");
    li.append(
      item("span", ts, "ev-time"),
      item("span", ev.type.toUpperCase(), `ev-tag ${cat}`),
      item("span", summarizeEvent(ev)),
    );
    return li;
  }));
}

/* ---------------- MARKERS (3.5s AUTO-CLEAR) ---------------- */
function syncMarkerExpiries(rows) {
  const now = Date.now();
  let nextExpiry = Infinity;
  for (const row of rows) {
    if (!markerExpiry.has(row.command_id)) {
      let expiresAt = now + MARKER_TTL_MS;
      if (row.completed_at != null) {
        const ageMs = Math.max(0, now - row.completed_at * 1000);
        expiresAt = ageMs >= MARKER_TTL_MS ? 0 : now + (MARKER_TTL_MS - ageMs);
      } else if (!markerBootstrapped) {
        expiresAt = 0;
      }
      markerExpiry.set(row.command_id, expiresAt);
      while (markerExpiry.size > 80) {
        markerExpiry.delete(markerExpiry.keys().next().value);
      }
    }
    const exp = markerExpiry.get(row.command_id);
    if (exp > now && exp < nextExpiry) nextExpiry = exp;
  }
  markerBootstrapped = true;
  clearTimeout(markerCleanupTimer);
  if (Number.isFinite(nextExpiry)) {
    markerCleanupTimer = setTimeout(() => {
      if (latestData) renderMarkers(latestData);
    }, Math.max(30, nextExpiry - now + 20));
  }
}

function renderMarkers(data) {
  layoutArenaGrid(data);
  const phoneVisible = data.mode !== "Simulation" && !viewSchematic;
  const markersEl = byId("markers");
  const enemyEl = byId("enemy-markers");
  if (phoneVisible && (!byId("show-phone-markers").checked || !data.frame_available || !data.calibration?.arena)) {
    markersEl.replaceChildren();
    enemyEl.replaceChildren();
    return;
  }
  const box = arenaRect(data);
  const threats = data.state?.enemy_threats || [];
  enemyEl.replaceChildren(...threats.map(t => {
    const marker = item("div", `Enemy ${t.zone}`, "marker enemy-threat");
    marker.style.left = (box.left + t.x * box.width) + "px";
    marker.style.top = (box.top + t.y * box.height) + "px";
    return marker;
  }));

  const rows = data.history
    .filter(row => row.status === "simulated" || row.status === "success" || row.status === "input_sent")
    .slice(0, 5)
    .reverse();

  syncMarkerExpiries(rows);
  const now = Date.now();
  const activeRows = rows.filter(row => (markerExpiry.get(row.command_id) || 0) > now);

  markersEl.replaceChildren(...activeRows.map(row => {
    const marker = item("div", `${row.card} (${row.position.zone})`, "marker");
    marker.style.left = (box.left + row.position.x * box.width) + "px";
    marker.style.top = (box.top + row.position.y * box.height) + "px";
    return marker;
  }));
}

/* ---------------- PHONE WIZARD RENDER ---------------- */
function renderSetupWizard(data) {
  const phoneMode = data.mode !== "Simulation";
  const cal = data.calibration;
  const taughtCount = Object.keys(data.taught_cards || {}).length;
  const hasConnected = phoneMode && data.state?.connected;
  const hasCalib = Boolean(cal?.arena && cal?.slots?.length === 4 && cal?.elixir && data.battle_reference);
  const hasCards = taughtCount > 0;
  const verified = Boolean(hasConnected && data.state?.match_active && data.state?.hand?.some(c => c.card));

  byId("step-1").classList.toggle("done", hasConnected);
  byId("step-2").classList.toggle("done", hasCalib);
  byId("step-3").classList.toggle("done", hasCards);
  byId("step-4").classList.toggle("done", verified);
  byId("taught-count-pill").textContent = `${taughtCount} card${taughtCount === 1 ? "" : "s"}`;

  const checks = [
    ["Arena", Boolean(cal?.arena), false],
    ["4 Slots", cal?.slots?.length === 4, false],
    ["Elixir", Boolean(cal?.elixir), false],
    ["Battle HUD", Boolean(data.battle_reference), true],
  ];
  byId("calibration-checklist").replaceChildren(...checks.map(([label, ready, canClear]) => {
    const chip = item("span", (ready ? "✓ " : "○ ") + label, "check-chip" + (ready ? " ready" : ""));
    if (ready && canClear) {
      const clearBtn = item("button", "×");
      clearBtn.type = "button";
      clearBtn.title = "Clear Battle HUD reference";
      clearBtn.disabled = data.mode === "Live";
      clearBtn.onclick = async () => {
        try {
          await del("controller/teach/battle-reference");
          byId("calibration-status").textContent = "Battle HUD reference cleared.";
        } catch (err) { byId("calibration-status").textContent = err.message; }
      };
      chip.append(clearBtn);
    }
    return chip;
  }));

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
      } catch (error) { byId("calibration-status").textContent = error.message; }
    };
    chip.append(remove);
    return chip;
  }));

  const verifyRows = [
    [hasConnected, hasConnected ? "Device connected over ADB" : "No phone connected in Dry Run", "step-connect", "Step 1"],
    [hasCalib, hasCalib ? "Arena, slots, elixir & Battle HUD calibrated" : "Calibration or Battle HUD incomplete", "step-calibrate", "Step 2"],
    [hasCards, hasCards ? `${taughtCount} deck card template(s) taught` : "No card templates taught", "step-teach", "Step 3"],
    [verified, verified ? "Live hand & elixir recognized in battle" : "Open active Clash Royale battle to confirm HUD & hand", "step-connect", "Step 1"],
  ];
  byId("verify-checklist").replaceChildren(...verifyRows.map(([ok, text, stepId, stepLabel]) => {
    const li = item("li", "", ok ? "ok" : "warn");
    li.append(item("span", (ok ? "✓ " : "⚠ ") + text));
    if (!ok) {
      const fix = item("button", `Fix in ${stepLabel}`, "link-btn");
      fix.type = "button";
      fix.onclick = () => byId(stepId)?.scrollIntoView({behavior: "smooth", block: "nearest"});
      li.append(fix);
    }
    return li;
  }));

  byId("verify-summary").textContent = !phoneMode
    ? "Connect a phone in Step 1 to run Dry Run & Live hardware checks."
    : !data.state?.match_active
      ? "Phone connected — open a Clash Royale battle to test hand & elixir detection."
      : `Battle HUD verified · ${data.state.hand.filter(c => c.card).length}/4 slots recognized · Elixir ${data.state.elixir.toFixed(0)}/10.`;
}

/* ---------------- HISTORY STATUS HELPER ---------------- */
function historyLabel(row) {
  if (row.status === "success") return "VERIFIED";
  if (row.status === "input_sent") return latestData?.mode === "Dry Run" ? "DRY PREVIEW" : "SENT";
  if (row.status === "simulated") return "SIMULATED";
  if (row.status === "unconfirmed") return "UNCONFIRMED";
  if (row.status === "rejected") {
    return /requires \d+ elixir/i.test(row.message || "") ? "TIMEOUT" : "BLOCKED";
  }
  return row.status.toUpperCase();
}

function renderTerritoryState(data) {
  const st = data?.state;
  const leftDown = Boolean(st?.enemy_left_destroyed);
  const rightDown = Boolean(st?.enemy_right_destroyed);
  const card = activeCardName();
  const mode = cardPlacementMode(card, data);

  const leftTowerEl = byId("arena-tower-left");
  const rightTowerEl = byId("arena-tower-right");
  leftTowerEl.classList.toggle("destroyed", leftDown);
  leftTowerEl.setAttribute("aria-pressed", String(leftDown));
  rightTowerEl.classList.toggle("destroyed", rightDown);
  rightTowerEl.setAttribute("aria-pressed", String(rightDown));

  const lBtn = byId("tower-left-btn");
  const rBtn = byId("tower-right-btn");
  lBtn.classList.toggle("down", leftDown);
  lBtn.setAttribute("aria-pressed", String(leftDown));
  lBtn.textContent = leftDown ? "L Pocket ✓" : "L Tower";

  rBtn.classList.toggle("down", rightDown);
  rBtn.setAttribute("aria-pressed", String(rightDown));
  rBtn.textContent = rightDown ? "R Pocket ✓" : "R Tower";

  const rulePill = byId("card-rule-pill");
  if (mode === "anywhere") {
    rulePill.textContent = `${card}: Anywhere`;
    rulePill.className = "rule-pill mono anywhere";
  } else if (leftDown && rightDown) {
    rulePill.textContent = `${card}: Own + Both Pockets`;
    rulePill.className = "rule-pill mono expanded";
  } else if (leftDown) {
    rulePill.textContent = `${card}: Own + Left Pocket`;
    rulePill.className = "rule-pill mono expanded";
  } else if (rightDown) {
    rulePill.textContent = `${card}: Own + Right Pocket`;
    rulePill.className = "rule-pill mono expanded";
  } else {
    rulePill.textContent = `${card}: Own Side Only`;
    rulePill.className = "rule-pill mono";
  }

  document.querySelectorAll("#arena-grid .grid-cell").forEach(cell => {
    const gx = Number(cell.dataset.gx);
    const gy = Number(cell.dataset.gy);
    const access = cellAccessState(gx, gy, card, data);
    cell.classList.toggle("pocket-unlocked", access === "pocket");
    cell.classList.toggle("locked-zone", access === "locked");
  });

  if (document.activeElement !== byId("sim-left-down")) byId("sim-left-down").checked = leftDown;
  if (document.activeElement !== byId("sim-right-down")) byId("sim-right-down").checked = rightDown;
}

/* ---------------- MAIN RENDER LOOP (MODULAR SECTION RENDERERS) ---------------- */
function renderTopBar(data, phoneMode) {
  const {state} = data;
  byId("topbar").classList.toggle("stopped", data.stopped);
  byId("stop-banner-label").hidden = !data.stopped;
  byId("resume").hidden = !data.stopped;

  const badge = byId("mode-badge");
  badge.textContent = data.stopped ? "STOPPED" : data.mode;
  badge.classList.toggle("live", data.mode === "Live" || data.stopped);

  document.querySelectorAll(".seg-btn").forEach(btn => {
    const active = btn.dataset.mode === data.mode;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  });

  const blockers = liveBlockers(data);
  const gatePill = byId("live-gate-pill");
  if (data.mode !== "Live" && blockers.length) {
    gatePill.hidden = false;
    gatePill.textContent = `Live gated: ${blockers[0]}`;
  } else {
    gatePill.hidden = true;
  }

  const phoneLabel = phoneMode ? (data.device_model || data.device_serial || "Phone") : "Simulation";
  setStatusChip(
    "dot-phone", "status-phone",
    state.connected ? (phoneMode ? "green" : "blue") : "amber",
    phoneMode ? (state.connected ? `${phoneLabel} · Connected` : `${phoneLabel} · Disconnected`) : "Simulation",
  );
  setStatusChip(
    "dot-vision", "status-vision",
    !phoneMode ? (state.match_active ? "blue" : "amber") : (state.match_active ? "green" : "amber"),
    !phoneMode ? (state.match_active ? "Arena Ready" : "Sim Paused")
      : state.match_active ? "Battle Active"
        : data.battle_reference ? "Out of Battle" : "Needs HUD",
  );
  setStatusChip(
    "dot-mic", "status-mic",
    data.stopped ? "red" : data.listening ? "green" : "blue",
    data.stopped ? "STOPPED" : data.listening ? "Mic Listening" : "Mic Ready",
  );

  const phoneDot = byId("tab-phone-dot");
  phoneDot.className = "tab-dot" + (phoneMode && state.connected ? (data.mode === "Live" ? " live" : " on") : "");
}

function renderArenaAndHand(data, phoneMode, showPhone) {
  const {state} = data;
  byId("feed-heading").textContent = showPhone ? "Phone Mirror" : "Simulated Arena";
  byId("mode").textContent = data.mode;
  byId("feed-source-switch").hidden = !phoneMode;
  byId("mouse-mode-switch").hidden = !showPhone;
  byId("feed-toggles").hidden = !showPhone;
  byId("arena").classList.toggle("touch-active", showPhone && mouseMode === "touch");
  byId("arena").classList.toggle("phone-mode", showPhone);
  byId("state-updated").textContent = new Date(state.timestamp * 1000).toLocaleTimeString();

  const pill = byId("stream-pill");
  if (!phoneMode) {
    pill.textContent = state.connected ? "Mock Engine · Live" : "Mock Disconnected";
    pill.className = "stream-pill mono" + (state.match_active ? " battle" : " warn");
  } else {
    const fpsText = data.capture_fps ? ` · ${data.capture_fps} fps` : "";
    const srcText = data.capture_source || (data.frame_available ? "Snapshot" : "Connecting");
    pill.textContent = srcText + fpsText;
    pill.className = "stream-pill mono" + (state.match_active ? " battle" : !data.frame_available ? " warn" : "");
  }

  const strip = byId("battle-strip");
  if (phoneMode && state.connected && data.frame_available && !state.match_active) {
    strip.hidden = false;
    byId("battle-strip-text").textContent = data.battle_reference
      ? "Out of battle — Live deploys held until Clash Royale enters a match."
      : "Battle HUD untaught — freeze a battle frame in Step 2 to enable match detection.";
    byId("battle-strip-action").textContent = data.battle_reference ? "Setup" : "Teach HUD";
  } else {
    strip.hidden = true;
  }

  const stateCard = byId("feed-state-card");
  const showUnavailableCard = showPhone && !data.frame_available;
  stateCard.hidden = !showUnavailableCard;
  if (showUnavailableCard) {
    if (!state.connected && data.controller_error) {
      byId("feed-state-kicker").textContent = "DISCONNECTED";
      byId("feed-state-title").textContent = "Phone Disconnected";
      byId("feed-state-reason").textContent = data.controller_error;
    } else if (data.controller_error) {
      byId("feed-state-kicker").textContent = "CAPTURE UNAVAILABLE";
      byId("feed-state-title").textContent = "Video Stream Unavailable";
      byId("feed-state-reason").textContent = data.controller_error;
    } else {
      byId("feed-state-kicker").textContent = "CONNECTING";
      byId("feed-state-title").textContent = "Connecting to Phone Feed…";
      byId("feed-state-reason").textContent = "Starting ADB/scrcpy capture stream from Android device.";
    }
  }

  byId("hand").replaceChildren(...state.hand.map(card =>
    buildCardSlot(card, state.elixir, Boolean(card.card && selectedCard === card.card))
  ));
  renderTerritoryState(data);

  const threats = state.enemy_threats || [];
  const threatPill = byId("ai-threat-pill");
  threatPill.classList.toggle("active", threats.length > 0);
  threatPill.textContent = threats.length ? `Enemy: ${threats.map(t => t.zone).join(", ")}` : "No threats";

  const rec = data.ai_suggestion;
  byId("ai-suggest-text").textContent = rec
    ? `${rec.card} → ${rec.zone} · ${rec.reason}`
    : "Waiting for enemy threat or 9+ elixir";
  byId("ai-play-btn").disabled = !rec || data.stopped;

  const autoBtn = byId("ai-auto-btn");
  const autoOn = Boolean(data.auto_counter);
  autoBtn.classList.toggle("auto-on", autoOn);
  autoBtn.setAttribute("aria-pressed", String(autoOn));
  autoBtn.textContent = autoOn ? "Auto: On" : "Auto: Off";

  const elixirAvailable = state.connected && (state.simulated || state.match_active || state.elixir_confidence >= 0.5);
  byId("amount").textContent = elixirAvailable ? `${state.elixir.toFixed(1)} / 10` : "— / 10";
  byId("elixir").value = elixirAvailable ? state.elixir : 0;
  byId("elixir-bar").classList.toggle("unavailable", !elixirAvailable);
  byId("elixir-bar").setAttribute("aria-valuenow", elixirAvailable ? state.elixir.toFixed(1) : "0");
  byId("elixir-bar").setAttribute(
    "aria-valuetext",
    elixirAvailable ? `${state.elixir.toFixed(1)} of 10 elixir` : "Elixir unavailable"
  );
  byId("elixir-state-tag").hidden = elixirAvailable;
  byId("elixir-state-tag").textContent = !state.connected ? "Disconnected" : !state.match_active ? "Out of battle" : "Low confidence";
  byId("elixir-fill").style.width = elixirAvailable
    ? Math.min(100, Math.max(0, state.elixir * 10)).toFixed(1) + "%"
    : "0%";

  const camera = byId("capture");
  camera.hidden = !showPhone || !data.frame_available;
  if (camera.hidden) {
    camera.removeAttribute("src");
    delete camera.dataset.frame;
  } else {
    const debug = Number(byId("debug-feed").checked);
    const frameKey = data.preview_video ? `video-${debug}` : `${data.frame_id}-${debug}`;
    if (camera.dataset.frame !== frameKey && Date.now() >= previewRetryAt) {
      camera.dataset.frame = frameKey;
      camera.src = data.preview_video ? `/api/preview?debug=${debug}` : `/api/frame?debug=${debug}&v=${frameKey}`;
    }
  }
}

function renderVoiceAndPhone(data, phoneMode) {
  const {state} = data;
  const listenBtn = byId("listen-toggle");
  listenBtn.textContent = data.listening ? "Continuous: On" : "Continuous: Off";
  listenBtn.classList.toggle("listening", data.listening);
  listenBtn.setAttribute("aria-pressed", String(Boolean(data.listening)));
  byId("mute").disabled = !data.listening;
  const micVal = data.listening ? (data.mic_level || 0) : 0;
  byId("mic-level").value = micVal;
  byId("mic-level-val").textContent = `${micVal}%`;
  byId("speech-engine-value").textContent = `${data.speech_engine || "Vosk"} (offline)`;
  if (document.activeElement !== byId("tts-toggle") && data.tts_enabled != null) {
    byId("tts-toggle").checked = Boolean(data.tts_enabled);
  }

  selectedPhone = data.device_serial;
  const deviceLabel = data.device_model || [...byId("device").options].find(o => o.value === selectedPhone)?.text;
  byId("phone-badge").textContent = phoneMode
    ? (state.connected ? (deviceLabel || "Phone connected") : "Reconnecting…") : "Simulation active";
  const feedDesc = data.capture_source === "USB video" ? "Continuous USB video" : "USB snapshots";
  byId("devices-status").textContent = deviceActionError
    || (data.controller_error ? `Reconnecting to phone · ${data.controller_error}` : "")
    || (phoneMode
      ? (data.frame_available
        ? (!data.vision_available ? "Phone screen live · install hardware deps for vision"
          : state.match_active ? `${feedDesc} · battle detected`
            : `${feedDesc} · out of battle or needs HUD reference`)
        : "Waiting for initial phone frame…")
      : currentDeviceMessage);

  const gateHint = byId("live-gate-hint");
  gateHint.hidden = data.live_input_enabled;
  if (!data.live_input_enabled) {
    gateHint.textContent = "Live phone input blocked: start the server with ALLOW_LIVE_INPUT=1 (start.bat sets Dry Run by default).";
  }

  byId("simulation-section").hidden = phoneMode;
  byId("freeze-frame").disabled = data.mode !== "Dry Run" || !data.frame_available || !data.vision_available;
  byId("reset-calibration").disabled = data.mode === "Live";
  renderMarkers(data);
  renderSetupWizard(data);
}

function renderQueueAndHistory(data) {
  const {state, history} = data;
  const pending = data.pending || [];
  const hasActiveQueue = Boolean(data.current || pending.length);
  byId("pending").textContent = data.stopped && !hasActiveQueue
    ? "Stopped (pending actions cancelled)"
    : !hasActiveQueue ? "empty" : `${(data.current ? 1 : 0) + pending.length} active`;

  const queueList = byId("active-queue-list");
  queueList.hidden = !hasActiveQueue;
  if (hasActiveQueue) {
    const queueItems = [];
    if (data.current) queueItems.push(buildQueueRow(data.current, data.mode, state, true, data.wait_remaining_s, data.wait_timeout_s));
    pending.forEach(cmd => queueItems.push(buildQueueRow(cmd, data.mode, state, false, null, data.wait_timeout_s)));
    queueList.replaceChildren(...queueItems);
    if (data.current && data.wait_remaining_s != null) {
      setLifecycle("waiting", `${data.current.card} → waiting elixir (${data.wait_remaining_s.toFixed(1)}s)`, "wait");
    }
  }

  byId("clear").hidden = !pending.length;
  byId("toggle-history").textContent = `History (${history.length})`;
  byId("queue-card").classList.toggle("collapsed", !hasActiveQueue && !historyExpanded);
  byId("queue-card").classList.toggle("expanded", hasActiveQueue || historyExpanded);
  byId("history").hidden = !historyExpanded;

  byId("history").replaceChildren(...history.map(row => {
    const li = item("li", "", `hist-${row.status}`);
    const left = item("div", "", "hist-left");
    left.append(item("span", historyLabel(row), "pill"), item("span", `${row.card} · ${formatError(row.message)}`));
    li.append(left, item("span", ms(row.total_latency_ms), "muted mono"));
    return li;
  }));

  if (history.length && history[0].command_id !== lastAnimatedCmdId) {
    lastAnimatedCmdId = history[0].command_id;
    const latest = history[0];
    if (["simulated", "success", "input_sent"].includes(latest.status)) {
      const label = latest.status === "success" ? "Verified ✓" : latest.status === "input_sent" ? "Dry Preview ✓" : "Simulated ✓";
      setLifecycle(latest.status, `${latest.card} → ${latest.position.zone} · ${label}`, "ok");
      if ((markerExpiry.get(latest.command_id) || 0) > Date.now()) {
        flashArenaTarget(latest.position);
        showDeployPointer(latest.card, latest.position);
      }
    } else if (["rejected", "failed", "unconfirmed", "cancelled"].includes(latest.status)) {
      setLifecycle(latest.status, `${latest.card} · ${historyLabel(latest)} ✗`, "err");
      byId("error").textContent = formatError(latest.message);
      hideDeployPointer();
    }
  }
}

function renderMetricsAndEvents(data) {
  const {metrics} = data;
  const rate = metrics.success_rate == null ? "—" : Math.round(metrics.success_rate * 100) + "%";
  byId("metrics-hero").replaceChildren(
    buildMetricBox("E2E p50", ms(metrics.p50_ms), metrics.samples ? `${metrics.samples} completed` : "Unavailable · no samples", true),
    buildMetricBox("Success Rate", rate, metrics.samples ? `${metrics.samples} verified runs` : "Unavailable · no runs", true),
    buildMetricBox("Capture FPS", data.capture_fps == null ? "—" : `${data.capture_fps} fps`, data.capture_source || "Unavailable · Simulation", true),
  );
  byId("metrics-grid").replaceChildren(
    buildMetricBox("E2E p95", ms(metrics.p95_ms), metrics.p95_ms == null ? "Unavailable" : "95th percentile"),
    buildMetricBox("Parse p50", ms(metrics.parse_p50_ms), metrics.parse_p50_ms == null ? "Unavailable" : "NLP parser"),
    buildMetricBox("Speech p50", ms(metrics.speech_p50_ms), metrics.speech_p50_ms == null ? "Unavailable" : `${data.speech_engine || "Vosk"}`),
    buildMetricBox("Controller p50", ms(metrics.controller_p50_ms), metrics.controller_p50_ms == null ? "Unavailable" : "Execution"),
    buildMetricBox("Vision", ms(data.vision_ms), data.vision_ms == null ? "Unavailable" : "Frame analysis"),
    buildMetricBox("Capture Latency", ms(data.capture_ms), data.capture_ms == null ? "Unavailable" : "Decode delta"),
  );

  let eventsAdded = false;
  for (const event of data.events) {
    if (event.sequence <= latestEvent) continue;
    eventsAdded = true;
    storedEvents.unshift(event);
    if (storedEvents.length > 60) storedEvents.pop();
    if (event.type === "parsed") {
      byId("error").textContent = "";
      setLifecycle("parsed", `Parsed ${event.count} action`, "");
    }
    if (event.type === "transcription") {
      const tEl = byId("transcript");
      const confPill = byId("asr-conf-pill");
      tEl.textContent = `"${event.text}"`;
      tEl.classList.toggle("partial", !event.final);
      if (event.final && event.confidence != null) {
        confPill.hidden = false;
        confPill.textContent = `${Math.round(event.confidence * 100)}% ASR`;
      } else {
        confPill.hidden = true;
      }
      setLifecycle("heard", event.final ? "Heard · Parsing" : "Listening…", "");
    }
    if (event.type === "voice_error") {
      byId("error").textContent = formatError(event.message);
      setLifecycle("error", "Parse Failed ✗", "err");
    }
    latestEvent = event.sequence;
  }
  if (eventsAdded) renderEventLog();
}

function render(data) {
  latestData = data;
  const phoneMode = data.mode !== "Simulation";
  const showPhone = phoneMode && !viewSchematic;
  renderTopBar(data, phoneMode);
  renderArenaAndHand(data, phoneMode, showPhone);
  renderVoiceAndPhone(data, phoneMode);
  renderQueueAndHistory(data);
  renderMetricsAndEvents(data);
}

/* ---------------- KEYBOARD SHORTCUTS ---------------- */
function isTypingElement(el) {
  return el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

window.addEventListener("keydown", async event => {
  if (event.key === "Escape") {
    if (liveDialog.open) { liveDialog.close(); return; }
    post("emergency-stop").catch(() => {});
    return;
  }
  if (isTypingElement(document.activeElement)) return;
  if (["1", "2", "3", "4"].includes(event.key)) {
    const idx = Number(event.key) - 1;
    const card = latestData?.state?.hand?.[idx];
    if (card?.card) {
      selectedCard = selectedCard === card.card ? null : card.card;
      render(latestData);
    }
    return;
  }
  if (event.key === "Enter") {
    event.preventDefault();
    byId("text").focus();
    return;
  }
  if (event.code === "Space" && !event.repeat) {
    event.preventDefault();
    if (spacePttActive) return;
    spacePttActive = true;
    pttBtn.classList.add("ptt-active");
    try {
      if (!latestData?.listening) {
        await post("listening/start", {device: byId("mic").value || null, mode: "ptt"});
      }
      await post("listening/push-to-talk", {active: true});
      setLifecycle("heard", "Listening (PTT)…", "");
    } catch (error) {
      byId("error").textContent = error.message;
    }
  }
});

window.addEventListener("keyup", event => {
  if (event.code === "Space" && spacePttActive) {
    spacePttActive = false;
    pttBtn.classList.remove("ptt-active");
    post("listening/push-to-talk", {active: false}).catch(() => {});
  }
});

/* ---------------- OBSERVERS & WEBSOCKET ---------------- */
byId("capture").onload = () => {
  if (latestData) renderMarkers(latestData);
};
byId("capture").onerror = () => {
  delete byId("capture").dataset.frame;
  previewRetryAt = Date.now() + 750;
};
if (typeof ResizeObserver === "function") {
  new ResizeObserver(() => {
    if (latestData) renderMarkers(latestData);
  }).observe(byId("arena"));
}
window.addEventListener("resize", () => {
  if (latestData) renderMarkers(latestData);
});

renderEventLog();

function connect() {
  latestEvent = 0;
  const socket = new WebSocket((location.protocol === "https:" ? "wss:" : "ws:") + "//" + location.host + "/ws/events");
  socket.onmessage = event => render(JSON.parse(event.data));
  socket.onclose = () => {
    setStatusChip("dot-phone", "status-phone", "amber", "Reconnecting…");
    setTimeout(connect, 1000);
  };
}
connect();
