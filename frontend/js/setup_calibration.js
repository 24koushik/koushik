/** Phone connection wizard, ADB controls, region calibration, card teaching, and simulation controls. */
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
loadCalibration().catch(err => {
  if (byId("calibration-status")) byId("calibration-status").textContent = err.message;
});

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
  loadCalibration().catch(err => {
    if (byId("calibration-status")) byId("calibration-status").textContent = err.message;
  });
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
        loadCalibration().catch(err => { byId("calibration-status").textContent = err.message; });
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
    loadCalibration().catch(err => { byId("calibration-status").textContent = err.message; });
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
