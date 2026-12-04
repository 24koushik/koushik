# AutoClashRoyale — Voice-to-Action Clash Royale Controller

**Team Import Winners** · Clash of Commits (VIT Chennai, Dec 4–5, 2026) · Problem Statement **PS-AI-01**

An ultra-fast, completely local, hands-free AI controller for Clash Royale that recognizes natural voice commands, tracks elixir and hand cards via computer vision, maps arena coordinates, and executes actions through an Android emulator over ADB.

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

### 3. Run Tests
```bat
python -m pytest -v
python scripts\smoke_test.py
```

## Project Structure

```text
AutoClashRoyale/
├── backend/
│   ├── main.py              # FastAPI app, REST endpoints & WebSocket /ws/events
│   ├── models.py            # Shared Pydantic data contracts
│   ├── voice/               # Lakshith: VoskSpeech + deterministic/fuzzy CommandParser
│   ├── vision/              # Saaketh: OpenCV card template matching + HSV elixir
│   ├── controller/          # Koushik: Async AdbController + RealGameController
│   ├── core/                # Engine: validation, waiting queue, dedup, metrics
│   └── mock/                # MockGame: offline simulated match & card rotation
├── frontend/                # Live dark-theme gaming dashboard
├── data/
│   ├── cards.json           # Card costs, types, and voice aliases
│   ├── arena_config.json    # Normalized [0..1] arena zone coordinates
│   └── calibration.json     # Arena, hand slot, and elixir bar ROIs
├── assets/                  # Card templates, screenshots, local Vosk models
├── scripts/                 # CLI tools (smoke test, parser CLI, CV debug, template reg)
├── tests/                   # Automated pytest suite
└── docs/                    # Architecture, API contract, and team handovers
```

## Team Ownership

- **Lakshith** (`docs/LAKSHITH.md`): `backend/voice/`, core integration, orchestration.
- **Koushik** (`docs/KOUSHIK.md`): `backend/controller/`, ADB, screen capture, arena calibration.
- **Saaketh** (`docs/SAAKETH.md`): `backend/vision/`, `assets/cards/`, card & elixir detection.

## Local Speech Model Setup (Vosk)
1. Download `vosk-model-small-en-us-0.15` (~40 MB) from https://alphacephei.com/vosk/models.
2. Extract it to e.g. `C:\models\vosk-model-small-en-us-0.15` (or `assets/models/`).
3. Set `VOSK_MODEL` in your environment before running `start.bat`.

## Troubleshooting
- **No ADB devices**: Ensure Android `platform-tools` (`adb.exe`) is in `PATH` and USB debugging / ADB is enabled in your emulator settings.
- **Microphone not listed**: Install `sounddevice` (`setup.bat hardware`) and check Windows microphone privacy permissions.
- **Live input blocked**: Live emulator taps require `ALLOW_LIVE_INPUT=1` and switching the controller mode to `Live` in the dashboard. Use only in Training Camp or Friendly Battles.
