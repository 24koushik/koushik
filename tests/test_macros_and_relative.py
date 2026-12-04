import asyncio
import json
import sys
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.models import Position
from backend.voice.parser import parse
from backend.voice.speech import FasterWhisperSpeech, SpeechEngine
from backend.voice.tts import SpokenConfirmation


def test_default_macros_expand_in_order():
    commands = parse("Tank Push, then fireball cycle")
    assert [cmd.card for cmd in commands] == ["Knight", "Archers", "Fireball"]
    assert parse("Valk Defense")[0].position.zone == "defensive center"


@pytest.mark.parametrize(
    ("phrase", "x", "y"),
    [
        ("a little further left", 0, 0.99),
        ("more right", 0.12, 0.99),
        ("a bit higher", 0.02, 0.91),
        ("further back", 0.02, 1),
    ],
)
def test_relative_positions_clamp(phrase, x, y):
    previous = Position(zone="seed", x=0.02, y=0.99)
    command, = parse(f"Knight {phrase}", previous)
    assert (command.position.x, command.position.y) == pytest.approx((x, y))


def test_relative_requires_an_anchor():
    with pytest.raises(ValueError, match="absolute placement"):
        parse("Knight a bit lower")
    _, followup = parse("Valkyrie middle, then Knight a little further right")
    assert (followup.position.x, followup.position.y) == pytest.approx((0.60, 0.65))


def test_macro_api_and_relative_followup(tmp_path, monkeypatch):
    path = tmp_path / "macros.json"
    path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr("backend.voice.macros.MACROS_PATH", path)
    with TestClient(app) as client:
        assert client.post("/api/macros", json={"My Move": "Valkyrie middle"}).status_code == 200
        assert client.get("/api/macros").json() == {"my move": "Valkyrie middle"}
        assert client.post("/api/macros", json={"My Move": ""}).status_code == 422
        assert json.loads(path.read_text()) == {"my move": "Valkyrie middle"}
        assert client.post("/api/commands", json={"text": "my move"}).status_code == 200
        result = client.post("/api/commands", json={"text": "Knight a little further left"})
        assert result.status_code == 200
        position = result.json()["commands"][0]["position"]
        assert (position["x"], position["y"]) == pytest.approx((0.40, 0.65))


def test_ptt_gates_audio_and_calls_final_result_on_release(monkeypatch):
    from backend.voice.speech import VoskSpeech

    started = threading.Event()
    received = []
    callbacks = {}

    class Stream:
        def __init__(self, **options):
            callbacks.update(options)

        def __enter__(self):
            started.set()
            return self

        def __exit__(self, *_):
            pass

    class Recognizer:
        def SetWords(self, enabled):
            assert enabled

        def AcceptWaveform(self, chunk):
            received.append(chunk)
            return True

        def Result(self):
            return '{"text":"Knight","result":[{"conf":0.9}]}'

        def FinalResult(self):
            return '{"text":"middle","result":[{"conf":0.9}]}'

        def Reset(self):
            pass

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(
        query_devices=lambda *_: {"default_samplerate": 16000}, RawInputStream=Stream,
    ))
    monkeypatch.setitem(sys.modules, "vosk", SimpleNamespace(KaldiRecognizer=lambda *_: Recognizer()))
    monkeypatch.setattr(VoskSpeech, "_get_model", lambda *_: object())

    async def exercise():
        speech = VoskSpeech()
        events = asyncio.Queue()
        speech.listen(None, None, lambda *event: events.put_nowait(event), pytest.fail, mode="ptt")
        try:
            assert await asyncio.to_thread(started.wait, 1)
            callback = callbacks["callback"]
            callback(b"before", 0, None, None)
            speech.set_push_to_talk(True)
            callback(b"during", 0, None, None)
            await asyncio.sleep(0.02)
            assert events.empty()
            speech.set_push_to_talk(False)
            callback(b"after", 0, None, None)
            speech.set_push_to_talk(False)
            event = await asyncio.wait_for(events.get(), 1)
            assert event[:4] == ("Knight middle", True, True, 0.9)
            assert received == [b"during"]
            assert events.empty()
        finally:
            speech.stop()
            await asyncio.to_thread(speech.thread.join, 1)
            assert not speech.thread.is_alive()

    asyncio.run(exercise())


def test_faster_whisper_speech_interface(monkeypatch):
    pytest.importorskip("numpy")
    models = []

    class Model:
        def __init__(self, path, **options):
            models.append((path, options))

        def transcribe(self, audio, **options):
            assert len(audio) == 4
            return iter([SimpleNamespace(text=" Knight middle", start=0, end=1, avg_logprob=-0.1)]), None

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Model))
    monkeypatch.setenv("FASTER_WHISPER_MODEL", "test-model")
    speech: SpeechEngine = FasterWhisperSpeech()
    assert callable(speech.listen)
    assert not models
    text, confidence = speech.transcribe(b"\x01\x00" * 2, sample_rate=8000)
    assert text == "Knight middle"
    assert confidence == pytest.approx(0.9048, abs=0.0001)
    speech.transcribe(b"\x01\x00" * 4)
    assert len(models) == 1 and models[0][1]["local_files_only"]
    speech.stop()


def test_tts_is_opt_in_and_uses_worker(monkeypatch):
    played = threading.Event()
    messages = []
    engine = SimpleNamespace(say=messages.append, runAndWait=played.set)
    monkeypatch.setitem(sys.modules, "pyttsx3", SimpleNamespace(init=lambda: engine))
    monkeypatch.delenv("ENABLE_TTS", raising=False)
    disabled = SpokenConfirmation()
    disabled.speak("Ignored")
    assert messages == []
    disabled.close()
    monkeypatch.setenv("ENABLE_TTS", "1")
    enabled = SpokenConfirmation()
    try:
        enabled.speak("Knight deployed")
        assert played.wait(1)
        assert messages == ["Knight deployed"]
    finally:
        enabled.close()


def test_ptt_endpoint_and_speech_backend_selection(monkeypatch):
    calls = []
    monkeypatch.setenv("SPEECH_ENGINE", "faster-whisper")
    monkeypatch.setenv("FASTER_WHISPER_MODEL", "test-model")
    monkeypatch.setattr(
        FasterWhisperSpeech, "listen",
        lambda self, model, device, on_event, on_error, *, mode: calls.append((model, device, mode)),
    )
    with TestClient(app) as client:
        endpoint = "/api/listening/push-to-talk"
        assert client.post(endpoint, json={"active": True}).status_code == 409
        assert client.post(endpoint, json={"active": "true"}).status_code == 422
        assert client.post("/api/listening/start", json={"device": 1, "mode": "ptt"}).status_code == 200
        assert isinstance(app.state.voice, FasterWhisperSpeech)
        assert calls == [("test-model", 1, "ptt")]
        monkeypatch.setattr(app.state.voice, "set_push_to_talk", calls.append)
        assert client.post(endpoint, json={"active": True}).json() == {"active": True}
        assert client.post(endpoint, json={"active": False}).json() == {"active": False}
        assert calls[-2:] == [True, False]


def test_engine_announces_deployment_and_low_elixir():
    from backend.core.engine import Engine
    from backend.mock.game import MockGame

    async def exercise():
        game = MockGame()
        engine = Engine(game, wait_for_elixir=False)
        messages = []
        engine.announce = messages.append
        engine.submit("Valkyrie middle")
        await engine.worker
        game.elixir = 0
        engine.submit("Knight middle")
        await engine.worker
        assert messages == ["Valkyrie deployed", "Not enough elixir"]

    asyncio.run(exercise())
