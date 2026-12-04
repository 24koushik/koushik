import logging
import os
import queue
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
        if self.enabled:
            try:
                self.messages.put_nowait(message)
            except queue.Full:
                pass

    def close(self) -> None:
        self.enabled = False
        try:
            while True:
                self.messages.get_nowait()
        except queue.Empty:
            pass
        self.messages.put_nowait(None)

    def _run(self) -> None:
        try:
            try:
                import pyttsx3

                voice = pyttsx3.init()
            except Exception:
                if os.name != "nt":
                    raise
                voice = None

            while (message := self.messages.get()) is not None:
                if voice is None:
                    self._speak_windows(message)
                else:
                    voice.say(message)
                    voice.runAndWait()
        except Exception as error:
            self.enabled = False
            logging.getLogger(__name__).debug("Offline TTS unavailable: %s", error)

    @staticmethod
    def _speak_windows(message: str) -> None:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "Add-Type -AssemblyName System.Speech; "
             "$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
             "try { $voice.Speak($env:AUTOCLASH_TTS_MESSAGE) } finally { $voice.Dispose() }"],
            env={**os.environ, "AUTOCLASH_TTS_MESSAGE": message},
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=15,
        )
