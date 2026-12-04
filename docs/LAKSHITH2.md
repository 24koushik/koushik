# Lakshith2 Task Spec — Advanced Voice & NLP Features

**Branch:** `feature/voice-lakshith2`  
**Owner:** Lakshith2 (for ChatGPT Codex)  
**Shared Contract:** Do **not** break `backend/models.py` or existing `tests/` (`python -m pytest -v` must stay 100% green).

---

## Assigned Features to Implement

### 1. Voice Macros (`data/macros.json` + `backend/voice/macros.py`)
- Create `data/macros.json` mapping short voice phrases to full command chains, e.g.:
  - `"tank push"` -> `"Knight left bridge, then Archers behind king tower"`
  - `"valk defense"` -> `"Valkyrie defensive center, then Cannon middle"`
  - `"fireball cycle"` -> `"Fireball right tower"`
- Expand macros before calling `parse()` in `backend/voice/parser.py` (or a dedicated `expand_macros(text)` helper).
- Add `GET /api/macros` and `POST /api/macros` endpoints in `backend/main.py` so macros can be inspected/updated from the dashboard.

### 2. Relative Position Modifiers (`backend/voice/parser.py` + `backend/core/engine.py`)
- Support follow-up phrases relative to the **most recently deployed/parsed command** in `Engine`:
  - `"a little further left"` / `"more left"` (`x - 0.10`, clamped to `[0.0, 1.0]`)
  - `"a little further right"` / `"more right"` (`x + 0.10`, clamped to `[0.0, 1.0]`)
  - `"a bit higher"` / `"further up"` (`y - 0.08`, clamped to `[0.0, 1.0]`)
  - `"a bit lower"` / `"further back"` (`y + 0.08`, clamped to `[0.0, 1.0]`)
- Example: `"Valkyrie middle"` followed by `"Knight a little further left"` deploys Knight at `(0.40, 0.65)`.

### 3. Push-to-Talk Mode (`backend/voice/speech.py` + `backend/main.py`)
- Add `POST /api/listening/push-to-talk` (`{"active": true | false}`) or `mode="ptt"` in `/api/listening/start`.
- In PTT mode, audio chunks are only forwarded to the recognizer while PTT is active, and releasing PTT triggers finalization (`recognizer.FinalResult()`) immediately for lower latency.

### 4. Optional `FasterWhisperSpeech` Backend (`backend/voice/speech.py`)
- Implement `FasterWhisperSpeech` conforming to the `SpeechEngine` Protocol (`listen`, `stop`, `transcribe`) as an optional drop-in replacement for `VoskSpeech` when `SPEECH_ENGINE=faster-whisper` is set.
- Keep `faster-whisper` as an optional import so the app and tests still run without it installed.

### 5. Offline Spoken Confirmation (`backend/voice/tts.py`)
- Add an optional, non-blocking local TTS announcer (e.g., Windows SAPI via PowerShell/COM or `pyttsx3` if installed, failing gracefully if unavailable) that speaks short confirmations like `"Valkyrie deployed"` or `"Not enough elixir"` when enabled via `ENABLE_TTS=1`.

---

## Verification Checklist for Codex
1. Add unit tests in `tests/test_macros_and_relative.py` covering macros, relative position clamping, and `FasterWhisperSpeech` interface.
2. Run `python -m pytest -v` and `python scripts/smoke_test.py` and confirm all tests pass.
3. Commit to `feature/voice-lakshith2` and push to `origin`.

## Running the voice features

- Use `GET /api/macros` to read the phrase-to-command map. `POST /api/macros`
  accepts the same JSON object and replaces the map. Aliases match whole clauses
  case-insensitively and expand once. For example, say `tank push, then fireball cycle`.
- A relative command uses the position of the most recently accepted parsed
  command, including an earlier command in the same chain. It still goes through
  the normal placement and elixir checks.
- Start push-to-talk with `POST /api/listening/start` and `{"mode":"ptt"}`.
  Send `{"active":true}` to `POST /api/listening/push-to-talk` on press and
  `{"active":false}` on release. The microphone stays open between presses.
  Omit `mode` to retain continuous listening.
- Vosk is the default. To use Faster-Whisper, install `faster-whisper`, set
  `SPEECH_ENGINE=faster-whisper`, and set `FASTER_WHISPER_MODEL` to a local
  model directory or a cached model name. The default model name is `base.en`.
  The app loads models from disk and does not download weights during listening.
- Set `ENABLE_TTS=1` for spoken deployment and insufficient-elixir messages.
  Windows can use its built-in speech synthesizer. On other platforms, install
  `pyttsx3` and its native speech engine.
