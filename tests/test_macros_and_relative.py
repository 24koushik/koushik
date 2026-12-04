import pytest

from backend.models import Position
from backend.voice.macros import expand_macros
from backend.voice.parser import parse
from backend.voice.speech import FasterWhisperSpeech, VoskSpeech


def test_macro_expansion():
    expanded = expand_macros("Tank Push!")
    assert "Knight left bridge" in expanded
    cmds = parse("tank push")
    assert len(cmds) == 2
    assert cmds[0].card == "Knight"
    assert cmds[1].card == "Archers"


def test_relative_position_modifiers_and_clamping():
    anchor = Position(zone="middle", x=0.5, y=0.65)
    cmds = parse("Knight a little further left", last_position=anchor)
    assert len(cmds) == 1
    assert cmds[0].card == "Knight"
    assert cmds[0].position.x == pytest.approx(0.40)
    assert cmds[0].position.y == pytest.approx(0.65)

    # Clamping near boundary
    edge = Position(zone="left corner", x=0.05, y=0.95)
    clamped = parse("Archers a little further left, then Knight a bit lower", last_position=edge)
    assert clamped[0].position.x == 0.0
    assert clamped[1].position.y == 1.0

    # Relative without anchor fails clearly
    with pytest.raises(ValueError, match="previous position"):
        parse("Knight a little further left", last_position=None)


def test_ptt_and_faster_whisper_interface():
    speech = VoskSpeech()
    speech.set_ptt(True)
    assert speech.ptt_mode is True
    assert speech.ptt_active is True
    speech.set_ptt(False)
    assert speech.ptt_active is False

    fw = FasterWhisperSpeech()
    with pytest.raises(RuntimeError, match="faster-whisper"):
        fw.transcribe(b"\x00\x00" * 800)
