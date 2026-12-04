# Koushik's Handover — Emulator, ADB & Game Controller

**Owned files:** `backend/controller/adb.py`, `data/calibration.json`, `data/arena_config.json`

## Shared handover for the Samsung demo

- Use the checkout on `feature/controller-koushik`. Keep the tracked calibration and arena defaults for the emulator. The Samsung calibration is in `data/calibration.local.json`. Its cropped reference frame is `assets/screenshots/match.png`, with local card templates under `assets/cards/`.
- The reference frame shows Arrows, Giant, Archers, and Minions in slots 1–4, with 10 elixir. Crop the same card-art area when adding new template examples. Keep the static battle HUD reference separate from card templates.
- The dashboard owns the selected phone's video session and restores it in Dry Run. Use the same ADB client and server when checking the physical device from another terminal or agent. If ADB reports different client and server versions, coordinate which agent is running hardware tests before restarting it.
- Gemini's detection overlay, template management and emulator address controls are compatible with the continuous preview. Held preview frames retain their original capture timestamps so a stalled phone feed cannot pass live input validation.
- The Samsung's Dry Run for “play giant middle” calculated slot 2 at `(538, 2113)` and the arena target at `(539, 1229)` on its 1080 × 2340 display. Validate new coordinates in Dry Run first. Enable Live only in the authorized Training Camp or friendly test environment.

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
