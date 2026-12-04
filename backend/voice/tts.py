"""Offline background text-to-speech announcer for spoken action confirmations."""
from contextlib import suppress
import logging
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading


class SpokenConfirmation:
    """Run the offline speech synthesizer on a background worker."""

    def __init__(self):
        self.enabled = os.getenv("ENABLE_TTS") == "1"
        self.messages: queue.Queue[str | None] = queue.Queue(maxsize=8)
        if self.enabled:
            threading.Thread(target=self._run, daemon=True).start()

    def speak(self, message: str) -> None:
        """Queue a confirmation message for spoken output without blocking."""
        if self.enabled:
            with suppress(queue.Full):
                self.messages.put_nowait(message)

    def close(self) -> None:
        """Flush pending speech messages and stop the background worker thread."""
        self.enabled = False
        with suppress(queue.Empty):
            while True:
                self.messages.get_nowait()
        with suppress(queue.Full):
            self.messages.put_nowait(None)

    def _run(self) -> None:
        try:
            try:
                import pyttsx3

                voice = pyttsx3.init()
            except (ImportError, OSError, RuntimeError):
                if os.name != "nt":
                    raise
                voice = None

            while (message := self.messages.get()) is not None:
                if voice is None:
                    self._speak_windows(message)
                else:
                    voice.say(message)
                    voice.runAndWait()
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            self.enabled = False
            logging.getLogger(__name__).debug("Offline TTS unavailable: %s", error)

    @staticmethod
    def _speak_windows(message: str) -> None:
        ps_default = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        executable = str(ps_default) if ps_default.is_file() else shutil.which("powershell.exe")
        if not executable:
            raise OSError("Windows PowerShell executable unavailable.")
        subprocess.run(
            [
                executable, "-NoProfile", "-NonInteractive", "-Command",
                "Add-Type -AssemblyName System.Speech; "
                "$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "try { $voice.Speak($env:AUTOCLASH_TTS_MESSAGE) } finally { $voice.Dispose() }",
            ],
            env={**os.environ, "AUTOCLASH_TTS_MESSAGE": message},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=15,
        )
