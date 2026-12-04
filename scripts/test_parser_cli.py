"""CLI utility for testing the command parser without a microphone."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.voice.parser import CONTROL, normalize, parse


def main():
    print("AutoClashRoyale Parser CLI (type 'quit' to exit)")
    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text or text.lower() in {"quit", "exit"}:
            break
        ctrl = CONTROL.get(normalize(text))
        if ctrl:
            print(f"  [CONTROL] -> {ctrl}")
            continue
        try:
            cmds = parse(text)
            for idx, cmd in enumerate(cmds, 1):
                print(
                    f"  [{idx}] {cmd.card} @ {cmd.position.zone} "
                    f"({cmd.position.x}, {cmd.position.y}) conf={cmd.confidence}"
                )
        except ValueError as err:
            print(f"  [ERROR] {err}")


if __name__ == "__main__":
    main()
