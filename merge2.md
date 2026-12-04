# `merge2` — Full Team Integration Status & Remaining Items

**Merged branches:** `merge1` (Lakshith + Saaketh) + `feature/controller-koushik` (`e594e33`)

---

## Completed & Verified in `merge2`

- **Voice & NLP (Lakshith):**
  - Offline streaming speech recognition (`VoskSpeech`) with auto-model discovery (`assets/models/vosk-model-small-en-us-0.15`), Clash Royale domain grammar, and `[unk]` noise filtering.
  - Full 80+ Clash Royale card roster (`data/cards.json`), `A1`–`H6` grid coordinates (`Valkyrie E3`, `Fireball A 3`, `Knight e five`), `"<card>, <position>"` comma syntax, chained commands, voice macros (`data/macros.json`), relative position modifiers, Push-to-Talk (`POST /api/listening/push-to-talk`), opt-in offline TTS (`POST /api/tts`), and optional `FasterWhisperSpeech` interface.
- **Computer Vision (Saaketh):**
  - OpenCV `VisionEngine` with cached 48×48 card template matching, strict unknown/flat/ambiguous rejection, HSV elixir segmentation with gap/detachment diagnostics, and annotated debug overlays (`HUD: Battle` / `HUD: Idle`).
- **Controller & Phone Preview (Koushik):**
  - Async `AdbController` (USB & Wi-Fi `adb connect`), `RealGameController` with Dry Run / Live modes (`ALLOW_LIVE_INPUT=1`), foreground check, and post-tap card rotation verification.
  - `PhoneSetup` (teachable Battle HUD reference & calibration frame freeze/sample), `PhoneVideo` (USB scrcpy 5.0.1 streaming preview with automatic reconnect), and visual calibration overlays in the dashboard.
- **Dashboard & Tests:**
  - Compact laptop-friendly layout, interactive `A1`–`H6` arena grid overlay (**Grid: On/Off**), **Expand/Compact** toggle, **Hold to Talk**, **TTS**, live **Mic level**, **Calibration JSON & Event Log**, and **76 passed, 1 skipped** in `pytest tests/ -v` + `scripts/smoke_test.py` passing.

---

## Remaining / Pending Items

1. **Real Card Templates (`assets/cards/`):**
   - Capture an active Clash Royale match frame from the connected phone/emulator and teach/register templates for all 8 deck cards (via the dashboard Teach tool or `scripts/register_card_template.py`).
2. **Live Training Camp Verification (`ALLOW_LIVE_INPUT=1`):**
   - Test end-to-end voice → CV → ADB two-tap deployment in a live Training Camp / Friendly Battle.
3. **Optional Continuous USB Video (`PyAV` + `scrcpy-server`):**
   - `av` (PyAV) is listed in `requirements-hardware.txt`; without it (or `scrcpy-server`), the controller automatically falls back to ADB `screencap` snapshots (`USB snapshots`).
4. **Optional `faster-whisper` Weights & Stretch Features:**
   - `faster-whisper` package/weights are optional (`SPEECH_ENGINE=faster-whisper`); stretch features (enemy troop detection, command replay, local LLM fallback) remain post-MVP.
