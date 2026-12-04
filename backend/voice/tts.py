import asyncio
import os
import subprocess
import sys


class LocalTTS:
    """Optional non-blocking offline TTS confirmation using Windows SAPI."""

    def __init__(self, enabled: bool | None = None):
        if enabled is None:
            enabled = os.getenv("ENABLE_TTS", "0") == "1"
        self.enabled = enabled

    async def speak(self, text: str) -> None:
        if not self.enabled or not text.strip():
            return
        if sys.platform != "win32":
            return
        safe_text = text.replace("'", " ").replace('"', " ")[:120]
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Speak('{safe_text}')"
        )
        await asyncio.to_thread(
            subprocess.run,
            ["powershell", "-NoProfile", "-Command", script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=4,
            check=False,
        )
