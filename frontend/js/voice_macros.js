/** Command composer, voice push-to-talk controls, saved macros, and event log filtering. */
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
fetchMacros().catch(err => {
  if (byId("macro-status")) byId("macro-status").textContent = err.message;
});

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
  post("listening/push-to-talk", {active: false}).catch(err => {
    if (byId("error")) byId("error").textContent = err.message;
  });
};
pttBtn.onpointerup = endPtt;
pttBtn.onpointerleave = endPtt;
pttBtn.onpointercancel = endPtt;

byId("toggle-history").onclick = () => {
  historyExpanded = !historyExpanded;
  byId("toggle-history").setAttribute("aria-expanded", String(historyExpanded));
  byId("history").hidden = !historyExpanded;
  if (latestData) render(latestData);
};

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
