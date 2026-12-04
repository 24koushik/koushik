# Architecture Overview

## Event-Driven Pipeline

1. **Voice / Text Input (`backend/voice/`)**:
   - `VoskSpeech` runs `sounddevice.RawInputStream` + `vosk.KaldiRecognizer` on a daemon thread, pushing partial and final transcripts onto the asyncio event loop via `loop.call_soon_threadsafe`.
   - `parse()` in `backend/voice/parser.py` splits chained clauses (`then`, `and`, `,`) and matches card aliases (with `SequenceMatcher` fuzzy matching + ambiguity rejection) and arena zones in `<1ms`.
2. **Command Validation & Action Queue (`backend/core/engine.py`)**:
   - `Engine.submit()` handles control phrases (`cancel`, `clear`, `stop listening`), deduplicates repeated voice utterances within `1.5s`, and enqueues `Command` objects.
   - `Engine.run()` validates each command against the latest `GameState` (match active, connected, freshness `<2s`, card in hand, confidence thresholds, troop/building vs spell placement rules, and elixir cost).
   - Insufficient elixir enters a non-blocking waiting loop (`wait_timeout_s=8.0`) and revalidates before execution.
3. **Game Execution (`backend/mock/game.py` & `backend/controller/adb.py`)**:
   - `MockGame` simulates elixir regeneration (`2.8s` per elixir), card rotation, and configurable execution delay.
   - `RealGameController` maps normalized `[0..1]` arena coordinates to screen pixels and executes two-tap deployment (`slot_center` -> `map_position`) via async `adb`.
4. **Computer Vision (`backend/vision/engine.py`)**:
   - In `Dry Run` or `Live` mode, a background asyncio task captures PNG frames from ADB, runs `VisionEngine.analyze_with_debug()` in a worker thread (`asyncio.to_thread`), updates `RealGameController.latest_state`, and publishes annotated debug frames.

## Speech Engine Choice: Vosk vs Faster-Whisper

**Default: Vosk (`vosk-model-small-en-us-0.15`)**
- True streaming partial & final results on CPU (`<50ms` per audio chunk).
- Small footprint (~40 MB), zero GPU dependency, offline-first.
- `SpeechEngine` Protocol in `backend/voice/speech.py` allows swapping in `FasterWhisperSpeech` later if GPU batch transcription is desired.
