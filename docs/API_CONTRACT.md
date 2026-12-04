# API & Data Contract

Base URL: `http://127.0.0.1:8000`

## REST Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/health` | Health check & current mode |
| `GET` | `/api/state` | Full dashboard state snapshot |
| `GET` | `/api/devices` | Discovered ADB devices & audio input devices |
| `GET` | `/api/cards` | Supported cards, elixir costs, types, aliases |
| `GET` | `/api/metrics` | Measured latency percentiles & capture FPS |
| `GET` | `/api/frame?debug=1` | Latest captured PNG frame (annotated if `debug=1`) |
| `GET` | `/api/calibration` | Current normalized arena/slot/elixir ROIs |
| `POST` | `/api/calibration` | Update & persist `data/calibration.json` |
| `POST` | `/api/commands` | Submit text command (`{"text": "..."}`) |
| `POST` | `/api/listening/start` | Start microphone (`{"device": null}`) |
| `POST` | `/api/listening/stop` | Stop microphone |
| `POST` | `/api/controller/connect` | Connect ADB (`{"serial": "...", "mode": "Dry Run"|"Live"}`) |
| `POST` | `/api/controller/disconnect` | Disconnect ADB & return to Simulation mode |
| `POST` | `/api/mode` | Switch mode (`{"mode": "Simulation"|"Dry Run"|"Live"}`) |
| `POST` | `/api/simulation` | Update mock state (`active`, `connected`, `elixir`) |
| `POST` | `/api/queue/clear` | Cancel all pending commands |
| `POST` | `/api/emergency-stop` | Stop mic, clear queue, block execution |
| `POST` | `/api/resume` | Clear emergency stop |

## WebSocket

- `WS /ws/events`: Pushes the full `snapshot()` JSON every `250ms` containing `mode`, `listening`, `stopped`, `state` (`GameState`), `pending`, `current`, `history` (`ExecutionResult` list), `events`, `metrics`, `frame_id`, `vision_ms`, `capture_ms`, `capture_fps`, and `controller_error`.
