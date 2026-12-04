# AutoClashRoyale — Voice-to-Action Clash Royale Controller

**Team Import Winners** · Clash of Commits (VIT Chennai, Dec 4–5, 2026) · Problem Statement **PS-AI-01**

A local, hands-free controller for Clash Royale that recognizes voice commands, tracks elixir and hand cards, maps arena coordinates, and uses ADB to preview and control an Android phone or emulator.

## Quick Start (Windows)

### 1. Setup
```bat
setup.bat
```
For full hardware support (Vosk speech recognition, SoundDevice mic input, OpenCV):
```bat
setup.bat hardware
```
> Note: The mock simulation pipeline runs without a microphone, Vosk model, or Android emulator.

### 2. Launch
```bat
start.bat
```
Open **http://127.0.0.1:8000** in your browser.

### Connect a real Android phone

1. Enable USB debugging, connect with a data cable, and approve the prompt on the unlocked phone.
2. In **Android Phone**, click **Refresh**, select the phone by model, and click **Connect phone** in **Dry Run**. The **Phone Screen** panel shows continuous USB video when scrcpy is available. It retries the selected phone after a connection drop and falls back to screenshots while restoring video. **Show detection overlay** switches to annotated snapshots.
3. For voice testing, open an authorized battle test environment. Under **Calibrate phone and teach cards**, freeze a frame and save the arena bounds, all four card slots, the elixir track, and a small static battle-only HUD detail. Teach the card(s) visible in the frozen slots. Phone calibration and examples are stored locally.
4. Click **Start listening** and say a command such as “play knight left bridge.” Dry Run reports the mapped taps while leaving the phone untouched. Actual touches require `ALLOW_LIVE_INPUT=1` and choosing **Live**, after calibration in the authorized environment.

Set `ADB` to the path of `adb.exe` or have it on `PATH`. For continuous video, put the scrcpy **5.0.1** server beside ADB or set `SCRCPY_SERVER_PATH` to the server file. In the hackathon workspace, `start.bat` can reuse the adjacent portable scrcpy bundle and extracted offline model.

### 3. Run Tests
```bat
python -m pytest -v
python scripts\smoke_test.py
```

## Project Structure

```text
AutoClashRoyale/
├── backend/
│   ├── main.py              # FastAPI app, security middleware, REST & WebSocket API
│   ├── schemas.py           # Strict Pydantic input schemas (ADB/coordinate/macro validation)
│   ├── models.py            # Shared state, threat, hand-card & telemetry models
│   ├── voice/               # Vosk/Whisper speech engine, noise gate, grammar & parser
│   ├── vision/              # Card/elixir CV, threat detection & capture runtime loop
│   ├── controller/          # Async AdbController, scrcpy video, phone setup & RealGameController
│   ├── core/                # Engine: territory rules, queue, tactical advisor (tactics.py)
│   └── mock/                # MockGame: offline simulated match & card rotation
├── frontend/                # Desktop-first esports control desk (vanilla JS/CSS, no external scripts)
├── data/
│   ├── cards.json           # Card costs, types, placement modes & voice aliases
│   ├── arena_config.json    # Normalized [0..1] arena zone coordinates
│   └── calibration.json     # Arena, hand slot, and elixir bar ROIs
├── assets/                  # Card templates, screenshots, local Vosk models
├── scripts/                 # CLI tools (smoke test, parser CLI, CV debug, template reg)
└── tests/                   # Automated pytest unit, integration & security test suite
```

## Team Ownership

- **Lakshith** (`docs/LAKSHITH.md`): `backend/voice/`, core integration, orchestration.
- **Koushik** (`docs/KOUSHIK.md`): `backend/controller/`, ADB, screen capture, arena calibration.
- **Saaketh** (`docs/SAAKETH.md`): `backend/vision/`, `assets/cards/`, card & elixir detection.

## Accessibility & Safety Controls (PS-AI-01)

- **Keyboard & Screen-Reader Accessibility**: Skip link (`Skip to main workspace`), semantic landmarks (`header`, `main`, `nav`), complete WAI-ARIA `tablist`/`tabpanel` linkage with `ArrowLeft`/`ArrowRight`/`Home`/`End` navigation, accessible `<button>` grid cells and tower toggles, high-contrast `:focus-visible` indicators, `prefers-reduced-motion` and `prefers-contrast: more` media support, and live `aria-live` status regions.
- **Security & Input Guardrails**: Same-origin CSRF & WebSocket hijacking (CSWSH) checks (`127.0.0.1`/`localhost`), strict `Content-Security-Policy` + `X-Content-Type-Options: nosniff` + `X-Frame-Options: DENY` headers, `ConfigDict(extra="forbid")` Pydantic request validation rejecting flag injection & `NaN`/`Inf` values, path-containment (`is_relative_to`) for templates, symlink guards for calibration/preferences, and `ALLOW_LIVE_INPUT=1` + `Esc` emergency stop before live ADB taps.

## Local Speech Model Setup (Vosk)
1. Download `vosk-model-small-en-us-0.15` (~40 MB) from https://alphacephei.com/vosk/models.
2. Extract it to e.g. `C:\models\vosk-model-small-en-us-0.15` (or `assets/models/`).
3. Set `VOSK_MODEL` in your environment before running `start.bat`.

## Troubleshooting
- **No ADB devices**: Ensure Android `platform-tools` (`adb.exe`) is in `PATH` and USB debugging / ADB is enabled in your emulator settings.
- **Microphone not listed**: Install `sounddevice` (`setup.bat hardware`) and check Windows microphone privacy permissions.
- **Live input blocked**: Live emulator taps require `ALLOW_LIVE_INPUT=1` and switching the controller mode to `Live` in the dashboard. Use only in Training Camp or Friendly Battles.
