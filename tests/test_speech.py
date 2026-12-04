import pytest

from backend.voice.speech import VoskSpeech, _vosk_result, build_domain_grammar, find_vosk_model


def test_domain_grammar_and_unk_filtering():
    grammar = build_domain_grammar()
    assert "valkyrie" in grammar
    assert "left bridge" in grammar
    assert "[unk]" in grammar

    text, conf = _vosk_result({
        "text": "[unk] valkyrie [unk] middle",
        "result": [
            {"word": "[unk]", "conf": 0.2},
            {"word": "valkyrie", "conf": 0.9},
            {"word": "[unk]", "conf": 0.1},
            {"word": "middle", "conf": 0.8},
        ],
    })
    assert text == "valkyrie middle"
    assert conf == pytest.approx(0.85)


def test_find_vosk_model_returns_none_when_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("VOSK_MODEL", raising=False)
    monkeypatch.setattr("backend.voice.speech.MODELS_DIR", tmp_path)
    assert find_vosk_model() is None


def test_find_vosk_model_discovers_valid_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("VOSK_MODEL", raising=False)
    model_dir = tmp_path / "vosk-model-small-en-us-0.15"
    (model_dir / "am").mkdir(parents=True)
    (model_dir / "am" / "final.mdl").write_bytes(b"stub")
    monkeypatch.setattr("backend.voice.speech.MODELS_DIR", tmp_path)

    assert find_vosk_model() == str(model_dir)


def test_vosk_speech_raises_clear_error_without_model(tmp_path, monkeypatch):
    monkeypatch.delenv("VOSK_MODEL", raising=False)
    monkeypatch.setattr("backend.voice.speech.MODELS_DIR", tmp_path)
    speech = VoskSpeech()
    assert speech.listening is False
    with pytest.raises(ValueError, match="No Vosk model found"):
        speech.transcribe(b"\x00\x00" * 1600)
