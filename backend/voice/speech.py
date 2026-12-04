import asyncio
import json
import os
import queue
import threading
from pathlib import Path
from time import monotonic
from typing import Protocol

MODELS_DIR = Path(__file__).resolve().parents[2] / "assets" / "models"


def find_vosk_model(explicit_path: str | None = None) -> str | None:
    """Resolve Vosk model directory from explicit path, VOSK_MODEL env, or assets/models/."""
    candidates = [explicit_path, os.getenv("VOSK_MODEL")]
    if MODELS_DIR.is_dir():
        candidates.extend(str(p) for p in sorted(MODELS_DIR.iterdir()) if p.is_dir())
    for candidate in candidates:
        if candidate and Path(candidate, "am", "final.mdl").is_file():
            return str(candidate)
    return None


class SpeechEngine(Protocol):
    """Replaceable interface for local speech recognition engines."""

    def listen(self, model_path, device, on_event, on_error) -> None: ...
    def stop(self) -> None: ...
    def transcribe(self, audio: bytes, sample_rate: int = 16000) -> tuple[str, float | None]: ...


class VoskSpeech:
    """
    Default local speech engine using Vosk (Kaldi).
    Chosen over Faster-Whisper as default because it provides true streaming
    partial+final results on CPU with <50ms chunk latency and ~40MB small model.
    """

    def __init__(self, min_confidence: float | None = None):
        env_conf = os.getenv("VOICE_MIN_CONFIDENCE")
        self.min_confidence = (
            min_confidence
            if min_confidence is not None
            else (float(env_conf) if env_conf else 0.7)
        )
        self.thread: threading.Thread | None = None
        self.shutdown = threading.Event()
        self._cached_model = None
        self._cached_model_path: str | None = None

    @property
    def listening(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and not self.shutdown.is_set())

    def _get_model(self, model_path: str | None = None):
        import vosk

        resolved = find_vosk_model(model_path)
        if not resolved:
            raise ValueError(
                "No Vosk model found. Set VOSK_MODEL or run: python scripts/download_vosk_model.py"
            )
        if self._cached_model is None or self._cached_model_path != resolved:
            vosk.SetLogLevel(-1)
            self._cached_model = vosk.Model(resolved)
            self._cached_model_path = resolved
        return self._cached_model

    def transcribe(
        self, audio: bytes, sample_rate: int = 16000, model_path: str | None = None
    ) -> tuple[str, float | None]:
        """Transcribe a complete PCM-16 mono audio buffer."""
        import vosk

        model = self._get_model(model_path)
        recognizer = vosk.KaldiRecognizer(model, sample_rate)
        recognizer.SetWords(True)
        recognizer.AcceptWaveform(audio)
        result = json.loads(recognizer.FinalResult())
        text = result.get("text", "")
        words = result.get("result", [])
        confidence = sum(word["conf"] for word in words) / len(words) if words else None
        return text, confidence

    def listen(self, model_path, device, on_event, on_error) -> None:
        import sounddevice as sd
        import vosk

        if self.thread and self.thread.is_alive():
            raise ValueError("Microphone worker is already running or stopping.")
        model = self._get_model(model_path)
        if isinstance(device, str) and device.isdecimal():
            device = int(device)
        sample_rate = int(sd.query_devices(device, "input")["default_samplerate"])
        loop = asyncio.get_running_loop()
        audio_q: queue.Queue[bytes] = queue.Queue(maxsize=20)
        self.shutdown.clear()

        def callback(indata, frames, timing, status):
            try:
                audio_q.put_nowait(bytes(indata))
            except queue.Full:
                self.shutdown.set()
                loop.call_soon_threadsafe(on_error, "Microphone processing could not keep up.")

        def run():
            try:
                recognizer = vosk.KaldiRecognizer(model, sample_rate)
                recognizer.SetWords(True)
                previous = ""
                with sd.RawInputStream(
                    device=device,
                    samplerate=sample_rate,
                    blocksize=1600,
                    channels=1,
                    dtype="int16",
                    callback=callback,
                ):
                    while not self.shutdown.is_set():
                        try:
                            chunk = audio_q.get(timeout=0.2)
                        except queue.Empty:
                            continue
                        start = monotonic()
                        final = recognizer.AcceptWaveform(chunk)
                        result = json.loads(
                            recognizer.Result() if final else recognizer.PartialResult()
                        )
                        text = result.get("text" if final else "partial", "")
                        if not text or (not final and text == previous):
                            continue
                        previous = "" if final else text
                        words = result.get("result", [])
                        confidence = (
                            sum(word["conf"] for word in words) / len(words) if words else None
                        )
                        accepted = (
                            final
                            and confidence is not None
                            and confidence >= self.min_confidence
                        )
                        loop.call_soon_threadsafe(
                            on_event,
                            text,
                            final,
                            accepted,
                            confidence,
                            (monotonic() - start) * 1000,
                        )
            except Exception as error:
                loop.call_soon_threadsafe(on_error, str(error))

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.shutdown.set()
