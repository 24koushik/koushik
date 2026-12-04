const byId = id => document.getElementById(id);
const ms = value => value == null ? "—" : value.toFixed(1) + " ms";
let latestEvent = 0;

function buildArenaGrid() {
  const grid = byId("arena-grid");
  const rows = "ABCDEFGH";
  const cells = [];
  for (let r = 0; r < rows.length; r++) {
    for (let c = 1; c <= 6; c++) {
      const label = rows[r] + c;
      const cell = document.createElement("button");
      cell.type = "button";
      cell.className = "grid-cell" + (r === 3 ? " river-top" : "") + (r === 4 ? " river-bot" : "");
      cell.textContent = label;
      cell.title = `Grid ${label}`;
      cell.onclick = () => {
        const input = byId("text");
        const cur = input.value.trim();
        input.value = cur ? `${cur.replace(/\s+[A-Ha-h][1-6]$/, "")} ${label}` : `Valkyrie ${label}`;
        input.focus();
      };
      cells.push(cell);
    }
  }
  grid.replaceChildren(...cells);
}
buildArenaGrid();

byId("toggle-grid").onclick = () => {
  const grid = byId("arena-grid");
  grid.hidden = !grid.hidden;
  byId("toggle-grid").textContent = grid.hidden ? "Grid: Off" : "Grid: On";
};

async function post(path, body) {
  const response = await fetch("/api/" + path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Invalid request.");
  return data;
}

function handle(action) {
  return async event => {
    event.preventDefault();
    byId("error").textContent = "";
    try { await action(); }
    catch (error) { byId("error").textContent = error.message; }
  };
}

byId("command").onsubmit = handle(async () => {
  await post("commands", {text: byId("text").value});
  byId("text").value = "";
});

document.querySelectorAll(".preset").forEach(btn => {
  btn.onclick = handle(() => post("commands", {text: btn.dataset.cmd}));
});

for (const [id, path] of Object.entries({
  stop: "emergency-stop",
  resume: "resume",
  clear: "queue/clear",
  mute: "listening/stop",
  disconnect: "controller/disconnect"
})) {
  byId(id).onclick = handle(() => post(path));
}

byId("listen").onclick = handle(() => post("listening/start", {device: byId("mic").value || null}));

const pttBtn = byId("ptt");
pttBtn.onpointerdown = () => post("listening/push-to-talk", {active: true}).catch(() => {});
pttBtn.onpointerup = () => post("listening/push-to-talk", {active: false}).catch(() => {});
pttBtn.onpointerleave = () => post("listening/push-to-talk", {active: false}).catch(() => {});

byId("tts-toggle").onchange = handle(() => post("tts", {enabled: byId("tts-toggle").checked}));

byId("simulation").onsubmit = handle(() => post("simulation", {
  active: byId("active").checked,
  connected: byId("connected").checked,
  elixir: Number(byId("set-elixir").value)
}));

byId("controller").onsubmit = handle(() => post("controller/connect", {
  serial: byId("device").value,
  mode: byId("target-mode").value
}));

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
  const response = await fetch("/api/devices");
  if (!response.ok) throw new Error("Could not list devices.");
  const {adb, adb_issue, microphones} = await response.json();
  byId("device").replaceChildren(
    new Option("Select device", ""),
    ...adb.filter(d => d.status === "device").map(d => new Option(d.serial, d.serial))
  );
  byId("mic").replaceChildren(
    new Option("Default microphone", ""),
    ...microphones.map(d => new Option(d.name, d.id))
  );
  byId("devices-status").textContent = adb_issue || (adb.length ? `${adb.length} ADB device(s) detected.` : "No ADB devices connected.");
}
byId("refresh").onclick = handle(refreshDevices);
refreshDevices().catch(error => { byId("devices-status").textContent = error.message; });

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

function render(data) {
  const {state, history, metrics} = data;
  byId("mode").textContent = data.mode === "Simulation" ? "SIMULATION (Mock Arena)" : data.mode;
  byId("mode-badge").textContent = data.mode;
  byId("status").textContent =
    (state.connected ? "Connected" : "Disconnected") +
    " · " + (data.listening ? "Mic Listening" : "Mic Off") +
    (data.stopped ? " · EMERGENCY STOPPED" : "");
  byId("state-updated").textContent = "Updated " + new Date(state.timestamp * 1000).toLocaleTimeString();

  byId("amount").textContent = state.elixir.toFixed(1) + " / 10";
  byId("elixir").value = state.elixir;

  byId("hand").replaceChildren(...state.hand.map(card => {
    const node = item("div", card.card ?? "Unknown", "card");
    node.append(item("small", card.cost == null
      ? "Slot " + card.slot
      : `${card.cost} elixir · ${Math.round(card.confidence * 100)}%`));
    return node;
  }));

  const camera = byId("capture");
  camera.hidden = data.mode === "Simulation" || !data.frame_id;
  if (!camera.hidden && camera.dataset.frame !== String(data.frame_id)) {
    camera.dataset.frame = data.frame_id;
    camera.src = "/api/frame?debug=1&v=" + data.frame_id;
  }

  byId("markers").replaceChildren(
    ...history
      .filter(row => (row.status === "simulated" || row.status === "success" || row.status === "input_sent"))
      .slice(0, 5)
      .reverse()
      .map(row => {
        const marker = item("div", `${row.card} (${row.position.zone})`, "marker");
        marker.style.left = row.position.x * 100 + "%";
        marker.style.top = row.position.y * 100 + "%";
        return marker;
      })
  );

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

  if (data.controller_error) byId("devices-status").textContent = data.controller_error;

  const logList = byId("event-log");
  for (const event of data.events) {
    if (event.sequence <= latestEvent) continue;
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
