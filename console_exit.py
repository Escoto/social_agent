import os
import sys
from collections.abc import Callable


def _pause_before_exit() -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return

    print("\nPress any key to exit...", end="", flush=True)
    try:
        if os.name == "nt":
            import msvcrt

            if msvcrt.getwch() in ("\x00", "\xe0"):
                msvcrt.getwch()
        else:
            import termios
            import tty

            terminal = sys.stdin.fileno()
            settings = termios.tcgetattr(terminal)
            try:
                tty.setcbreak(terminal)
                sys.stdin.read(1)
            finally:
                termios.tcsetattr(terminal, termios.TCSADRAIN, settings)
    except KeyboardInterrupt:
        pass
    finally:
        print()


def run_with_exit_pause(action: Callable[[], None]) -> None:
    exit_code = 0
    try:
        action()
    except RuntimeError as exc:
        print(exc, file=sys.stderr, flush=True)
        exit_code = 1
    _pause_before_exit()
    if exit_code:
        raise SystemExit(exit_code)
