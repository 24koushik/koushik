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
    Supports continuous streaming and optional Push-to-Talk (PTT) gating.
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
        self.ptt_mode = False
        self.ptt_active = False
        self._ptt_finalize = threading.Event()
        self._cached_model = None
        self._cached_model_path: str | None = None

    @property
    def listening(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and not self.shutdown.is_set())

    def set_ptt(self, active: bool) -> None:
        """Enable push-to-talk gating and finalize utterance on release."""
        self.ptt_mode = True
        if self.ptt_active and not active:
            self._ptt_finalize.set()
        self.ptt_active = active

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
        self._ptt_finalize.clear()

        def callback(indata, frames, timing, status):
            if self.ptt_mode and not self.ptt_active:
                return
            try:
                audio_q.put_nowait(bytes(indata))
            except queue.Full:
                self.shutdown.set()
                loop.call_soon_threadsafe(on_error, "Microphone processing could not keep up.")

        def emit_result(result: dict, final: bool, latency_ms: float, previous: str) -> str:
            text = result.get("text" if final else "partial", "")
            if not text or (not final and text == previous):
                return previous
            words = result.get("result", [])
            confidence = sum(word["conf"] for word in words) / len(words) if words else None
            accepted = final and confidence is not None and confidence >= self.min_confidence
            loop.call_soon_threadsafe(on_event, text, final, accepted, confidence, latency_ms)
            return "" if final else text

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
                        if self._ptt_finalize.is_set():
                            self._ptt_finalize.clear()
                            t0 = monotonic()
                            res = json.loads(recognizer.FinalResult())
                            previous = emit_result(res, True, (monotonic() - t0) * 1000, previous)
                            continue
                        try:
                            chunk = audio_q.get(timeout=0.15)
                        except queue.Empty:
                            continue
                        start = monotonic()
                        final = recognizer.AcceptWaveform(chunk)
                        result = json.loads(
                            recognizer.Result() if final else recognizer.PartialResult()
                        )
                        previous = emit_result(result, final, (monotonic() - start) * 1000, previous)
            except Exception as error:
                loop.call_soon_threadsafe(on_error, str(error))

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.shutdown.set()


class FasterWhisperSpeech:
    """Optional Faster-Whisper backend conforming to the SpeechEngine Protocol."""

    def __init__(self, model_size: str = "tiny.en", device: str = "cpu", compute_type: str = "int8"):
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.listening = False
        self._model = None

    def _ensure_model(self):
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper is not installed. Install it or use the default VoskSpeech engine."
            ) from exc
        if self._model is None:
            self._model = WhisperModel(
                self.model_size, device=self.device, compute_type=self.compute_type
            )
        return self._model

    def transcribe(self, audio: bytes, sample_rate: int = 16000) -> tuple[str, float | None]:
        import numpy as np

        model = self._ensure_model()
        pcm = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _ = model.transcribe(pcm, language="en", beam_size=1)
        text = " ".join(seg.text.strip() for seg in segments).strip()
        return text, (0.9 if text else None)

    def listen(self, model_path, device, on_event, on_error) -> None:
        self._ensure_model()
        raise NotImplementedError(
            "Streaming microphone loop for FasterWhisperSpeech is optional; use transcribe() or VoskSpeech."
        )

    def stop(self) -> None:
        self.listening = False


def create_speech_engine() -> SpeechEngine:
    """Instantiate the configured SpeechEngine (default: VoskSpeech)."""
    kind = os.getenv("SPEECH_ENGINE", "vosk").strip().lower()
    if kind == "faster-whisper":
        return FasterWhisperSpeech()
    return VoskSpeech()
