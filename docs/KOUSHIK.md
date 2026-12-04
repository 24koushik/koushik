# Koushik's Handover — Emulator, ADB & Game Controller

**Owned files:** `backend/controller/adb.py`, `data/calibration.json`, `data/arena_config.json`

## 1. Connecting the Emulator to ADB
1. Enable **ADB Debugging** in your Android emulator (BlueStacks / LDPlayer / MEmu / Nox).
2. Ensure `adb.exe` (Android platform-tools) is in your Windows `PATH`.
3. Verify connectivity in PowerShell:
   ```powershell
   adb devices
   ```
   (If needed for BlueStacks/LDPlayer: `adb connect 127.0.0.1:5555`)

## 2. Verifying Connectivity & Safe Dry-Run Testing
1. Launch `start.bat` and open `http://127.0.0.1:8000`.
2. Under **Emulator & ADB Controller**, click **Refresh**, select your device, choose **Dry Run**, and click **Connect**.
3. Submit a command like `"Valkyrie middle"`. Dry Run calculates exact pixel coordinates and logs `"Dry Run: would tap slot ..."` without touching the game.

## 3. Calibrating Arena & Hand Slots
- Capture a screenshot of an active match:
  ```powershell
  adb exec-out screencap -p > assets\screenshots\match.png
  ```
- Measure normalized `[left, top, right, bottom]` coordinates (`0.0` to `1.0`) for `arena`, `slots` (4 cards), and `elixir` in `data/calibration.json` (or `POST /api/calibration`).
- Test your calibration visually with `python scripts\debug_vision.py assets\screenshots\match.png`.

## 4. Enabling Live Input (Training Camp / Friendly Battle Only)
Set `ALLOW_LIVE_INPUT=1` in your terminal before running `start.bat`, then select **Live** mode in the dashboard.

## 5. Immediate Next Tasks
- Verify `adb devices` and `adb exec-out screencap -p` latency on your emulator.
- Capture a Training Camp screenshot into `assets/screenshots/` for Saaketh and calibrate `data/calibration.json`.
- Test Dry Run coordinate mapping before enabling Live input.
