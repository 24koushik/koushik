# Saaketh's handover — computer vision

Install the hardware requirements in the project's Python environment. The vision tools work locally on saved files. ADB is only needed to capture frames or test the live pipeline.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-hardware.txt
New-Item -ItemType Directory -Force assets/cards,assets/screenshots | Out-Null
```

## Capture and calibrate on the demo emulator

1. Start a match with the demo deck. Keep the emulator orientation, resolution, and UI scaling the same for calibration, registration, and live testing.
2. Take an original PNG from the ADB device. Add `-s SERIAL` after `adb` if several devices are connected. The commands below are for PowerShell. The capture runs through `cmd.exe` so PowerShell does not reinterpret the PNG bytes.
3. Copy the shared calibration to an ignored local file. In that copy, use normalized `[left, top, right, bottom]` coordinates. Divide horizontal pixel positions by screenshot width and vertical positions by height. Set `slots` in screen order around the four hand cards, and `elixir` tightly around the **ten-unit fill region**, excluding the elixir number and UI outside the bar. Verify the arena crop and check the annotated image.
4. Keep the shared `data/calibration.json` coordinated with the controller owner. The CLI flag tests the local file. The running application uses the shared calibration path, so agree on the emulator calibration before running live.

```powershell
cmd.exe /c 'adb exec-out screencap -p > assets\screenshots\match.png'
Copy-Item data\calibration.json data\calibration.local.json
.\.venv\Scripts\python.exe scripts\debug_vision.py assets\screenshots\match.png --calibration data\calibration.local.json --out assets\screenshots\calibration.png
```

## Register and reload templates

Label slots 1–4 from left to right. Use exact card names from `data/cards.json`. Start with clear, stationary cards with visible artwork and register the entire eight-card deck across several frames. Use a held-out set of screenshots for evaluation. Register another example only if it represents a variation the existing templates miss. Both tools accept `--template-root` to use a separate local bank.

```powershell
.\.venv\Scripts\python.exe scripts\register_card_template.py assets\screenshots\match.png --calibration data\calibration.local.json --label "1=Valkyrie" --label "2=Fireball"
```

Templates are stored as PNGs under `assets/cards/<CardName>/`. The filename defaults to the screenshot stem and slot. For one slot, use positional arguments such as `1 "Valkyrie"` and optionally `--name valk1.png`. Existing files are protected unless you pass `--force`. The engine loads templates at startup. After adding templates while the app is running, restart the app or call `reload_templates()` on its engine instance from Python.

## Evaluate on held-out emulator frames

```powershell
.\.venv\Scripts\python.exe scripts\debug_vision.py assets\screenshots\holdout.png --calibration data\calibration.local.json --out assets\screenshots\debug.png --report assets\screenshots\vision-report.json --runs 200
```

- Compare all four slot labels to the visible hand. Include darkened cards, card swaps, and card art absent from the template bank. The report includes candidate scores and rejection reasons. Scores measure similarity and separation between cards.
- Check the elixir readout against known values from 0 through 10, then replay frames in capture order to check spending and refill. Use the segment coverage, fit error, margin and suspected dim-fill flag to distinguish a poorly aligned crop from a weak HSV mask. A suspected fill below the calibrated brightness floor lowers confidence while leaving the calibrated count in place. Check zero elixir and menus separately. An all-dark, correctly shaped crop can look empty to the HSV detector, so the controller still needs to supply the correct match state.
- Verify the configured `elixir_hsv` range in OpenCV HSV units (H 0–179, S and V 0–255) on actual captures. Tune the card threshold only after comparing accepted and rejected scores on held-out frames.
- Review mean, P95, maximum, and frames at or above 30 ms. The offline benchmark excludes capture, decode, and file writes. Use dashboard `vision_ms` in emulator Dry Run to confirm the target on the demo machine with its real template bank and capture loop.

## Run synthetic tests and benchmark

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\smoke_test.py
$env:VISION_BENCHMARK = '1'
.\.venv\Scripts\python.exe -m pytest tests\test_vision_synthetic.py -k benchmark -s -q
Remove-Item Env:VISION_BENCHMARK
```

The benchmark generates geometric fixtures in memory and registers 24 temporary templates. It measures 500 frames per mode at 1080×1920 with all four slots active. Its timings and assertions describe synthetic inputs. Card accuracy, HSV calibration, and end-to-end latency require emulator testing.

## Team sign-off

- Koushik can verify the slot, elixir and arena overlays on the demo emulator, then exercise transitions into and out of a match in Dry Run. The capture loop currently passes an active-match hint for decoded frames. Check menu and stale-frame behavior before enabling live taps.
- Lakshith can run the held-out labels through the integrated branch and check the dashboard and voice pipeline with a card that is affordable, the same card just after spending, and a card absent from the current hand. Record slot recognition and elixir errors against the labels, along with the demo machine's vision mean, P95, maximum, and frames at or above 30 ms.
