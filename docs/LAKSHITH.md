# Lakshith's Handover — Voice Recognition & NLP

**Owned files:** `backend/voice/speech.py`, `backend/voice/parser.py`, `backend/core/engine.py`, `data/cards.json`, `data/arena_config.json`

## 1. Testing the Command Parser (No Mic Needed)
Interactive CLI:
```bat
python scripts\test_parser_cli.py
```
Automated tests:
```bat
python -m pytest tests/test_parser.py -v
```

## 2. Running Local Speech Recognition (Vosk)
1. Install hardware dependencies: `setup.bat hardware`
2. Download `vosk-model-small-en-us-0.15` and extract it.
3. Set `VOSK_MODEL=C:\models\vosk-model-small-en-us-0.15`
4. Launch `start.bat` and click **Start listening** in the dashboard.

## 3. Adding Card Aliases & Tuning Recognition
- Edit `data/cards.json` to add phonetic aliases (e.g. `"valk"`, `"mini pekka"`, `"canon"`).
- Adjust `min_confidence` in `VoskSpeech` (`backend/voice/speech.py`) or fuzzy match thresholds (`0.83` score / `0.09` margin) in `backend/voice/parser.py`.

## 4. Multi-Command Processing
`parse()` splits clauses on `,`, `then`, `and then`, and `and`, returning an ordered `list[Command]`. `Engine.run()` revalidates `GameState` before each action.

## 5. Immediate Next Tasks
- Download and test `vosk-model-small-en-us-0.15` with your laptop mic.
- Expand `data/cards.json` to all 8 cards in Koushik's actualClash Royale deck + common misrecognitions.
- Test voice-to-mock-deployment latency on the dashboard.
