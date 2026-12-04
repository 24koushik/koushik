import asyncio
import json
import queue
import threading
from pathlib import Path
from time import monotonic
from typing import Protocol


class SpeechEngine(Protocol):
    """Replaceable interface for local speech recognition engines."""

    def listen(self, model_path, device, on_event, on_error) -> None: ...
    def stop(self) -> None: ...
    def transcribe(self, audio: bytes, sample_rate: int = 16000) -> tuple[str, float | None]: ...


class VoskSpeech:
    """
    Default local speech engine using Vosk (Kaldi).
    Chosen over Faster-Whisper as default because it provides true streaming
    partial+final results on CPU with <50ms chunk latency and ~50MB small model.
    """

    def __init__(self, min_confidence: float = 0.7):
        self.min_confidence = min_confidence
        self.thread: threading.Thread | None = None
        self.shutdown = threading.Event()
        self._cached_model = None
        self._cached_model_path: str | None = None

    @property
    def listening(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and not self.shutdown.is_set())

    def _get_model(self, model_path: str):
        import vosk

        if self._cached_model is None or self._cached_model_path != str(model_path):
            self._cached_model = vosk.Model(str(model_path))
            self._cached_model_path = str(model_path)
        return self._cached_model

    def transcribe(self, audio: bytes, sample_rate: int = 16000, model_path: str | None = None) -> tuple[str, float | None]:
        """Transcribe a complete PCM-16 mono audio buffer."""
        import vosk

        if model_path:
            model = self._get_model(model_path)
        elif self._cached_model is not None:
            model = self._cached_model
        else:
            raise ValueError("Set VOSK_MODEL to an extracted Vosk model directory.")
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
        if not model_path or not Path(model_path, "am", "final.mdl").is_file():
            raise ValueError("Set VOSK_MODEL to an extracted Vosk model directory.")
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
                model = self._get_model(str(model_path))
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
