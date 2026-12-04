# `merge1` — Integration Status & Remaining Features

**Merged branches:** `feature/voice-lakshith`, `feature/voice-lakshith2`, `lakshithmerged`, and `feature/vision-saaketh`  
**Excluded (in progress):** `feature/controller-koushik`

---

## Completed & Verified in `merge1`

- **Voice & NLP (Lakshith):**
  - Local streaming speech recognition (`VoskSpeech`) with auto-model discovery (`assets/models/vosk-model-small-en-us-0.15`), domain-constrained Clash Royale grammar, and `[unk]` noise filtering.
  - Push-to-Talk (`POST /api/listening/push-to-talk` + **Hold to Talk** UI), opt-in offline TTS (`POST /api/tts`), and optional `FasterWhisperSpeech` interface.
  - Full 80+ Clash Royale card roster (`data/cards.json`), `"<card>, <position>"` comma syntax, chained commands, fuzzy matching, voice macros (`data/macros.json`), and relative position modifiers (`"a little further left"`, etc.).
- **Computer Vision (Saaketh):**
  - OpenCV `VisionEngine` with cached 48×48 card template matching, strict unknown/flat/ambiguous rejection, HSV elixir segmentation with gap/detachment diagnostics, and annotated debug overlays.
  - CLI utilities (`scripts/register_card_template.py`, `scripts/debug_vision.py`) and synthetic verification suite (`tests/test_vision_synthetic.py`).
- **Core, Mock & Dashboard:**
  - Command validation, elixir waiting queue, duplicate voice suppression, emergency stop, measured latency metrics, and live WebSocket dashboard (`http://127.0.0.1:8000`).
  - **70 passed, 1 skipped** in `pytest tests/ -v`, plus `scripts/smoke_test.py` passed.

---

## Features Not Yet Completed / Pending Integration

1. **Real Android Emulator & ADB Gameplay Execution (Koushik — `feature/controller-koushik`):**
   - Live ADB device connection, `screencap` latency/FPS benchmarking, and calibrated two-tap deployment on a real Clash Royale Training Camp / Friendly Battle.
   - Final calibrated `data/calibration.json` coordinates (`arena`, `slots`, `elixir`) measured from actual emulator screenshots.
2. **Real Card Templates (`assets/cards/`):**
   - `assets/cards/` currently has no real Clash Royale card screenshots; templates must be captured and registered from Koushik's emulator screenshots once Clash Royale is running.
3. **Real-Frame Elixir HSV Tuning:**
   - `VisionEngine` is verified on synthetic frames; `elixir_hsv` thresholds need final validation on real emulator screenshots.
4. **Optional `faster-whisper` Runtime Weights:**
   - `FasterWhisperSpeech` interface is implemented, but `faster-whisper` package and model weights are not installed by default (Vosk is the active default).
5. **Later / Stretch Features (Post-MVP):**
   - Context-aware commands (e.g., `"defend left lane"`), enemy troop detection, command history replay, multiple emulator support, automatic arena calibration, and local LLM fallback.
