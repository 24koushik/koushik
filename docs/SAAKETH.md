# Saaketh's Handover — Computer Vision

**Owned files:** `backend/vision/engine.py`, `assets/cards/`, `scripts/register_card_template.py`, `scripts/debug_vision.py`

## 1. Obtaining Gameplay Screenshots
Ask Koushik for screenshots captured from the emulator (`assets/screenshots/match.png`), or run:
```powershell
adb exec-out screencap -p > assets\screenshots\match.png
```

## 2. Registering Card Templates
Once `data/calibration.json` has accurate `slots` bounding boxes, register each card in the deck:
```bat
python scripts\register_card_template.py assets\screenshots\match.png 1 "Valkyrie" --name valk1.png
python scripts\register_card_template.py assets\screenshots\match.png 2 "Fireball" --name fb1.png
```
Templates are saved as 48x48 PNGs under `assets/cards/<CardName>/`.

## 3. Testing Vision Offline (No Emulator Needed)
```bat
python scripts\debug_vision.py assets\screenshots\match.png --out debug.png
```
This prints the detected `GameState` JSON (4 hand cards, confidences, elixir) and saves `debug.png` with bounding boxes and labels.

## 4. Tuning Elixir & Card Thresholds
- In `data/calibration.json`:
  - `card_threshold` (default `0.88`): Minimum template match score.
  - `elixir_hsv` (default `[[125, 90, 90], [179, 255, 255]]`): HSV magenta/purple range for the elixir bar.
- Run `python -m pytest tests/test_vision_and_adb.py -v` to verify your changes.

## 5. Immediate Next Tasks
- Register templates for all 8 cards in the test deck from real emulator screenshots.
- Tune `elixir_hsv` on actual emulator screenshots and verify 0–10 elixir accuracy.
- Verify CV latency (`vision_ms` in dashboard) stays well under 30ms per frame.
