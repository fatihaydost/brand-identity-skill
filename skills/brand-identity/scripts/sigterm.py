#!/usr/bin/env python3
"""SIGTERM for the command-line tools (stdlib only; loaded by brand.py, so it stays light).

POSIX: the handler records the signal in SEEN and raises SystemExit(143), so `finally` blocks (the render session's
close) and atexit run; Python's default would end the process at once. A second SIGTERM only records itself (it must
not cut the clean-up the first one began); the command stops at the next check() or at its end. SIGKILL is the
escalation for a command that does not stop.

Python runs a signal handler between two bytecodes of the main thread. When that point is inside a callback whose
exceptions Python only prints ("Exception ignored in ..."): a weakref callback such as importlib's module-lock
cleanup, a __del__, a gc callback, the SystemExit is swallowed and the command would go on and exit 0. So:
  run(main)  the entry of every tool: installs the handler, runs main() and ends with 143 when a SIGTERM was seen,
             whatever main() returned or raised;
  check()    a checkpoint (between sets of a build, between batches of a drawing): SystemExit(143) once a SIGTERM was
             seen, so a swallowed one stops the command there rather than at its end.
In process (tests, another tool's main()) nothing is installed: SEEN stays empty and check() does nothing.
"""
import os

EXIT = 143  # the exit code of a command stopped by SIGTERM (128 + 15)
SEEN = []  # the signals seen by the handler (SIGTERM), in order


def install():
    """POSIX: SIGTERM records itself in SEEN; the first one raises SystemExit(143), later ones only record (the first
    one's `finally` blocks are running). For a script's entry only (run)."""
    if os.name != "posix":
        return
    import signal

    def _exit(signum, _frame):
        SEEN.append(signum)
        if len(SEEN) == 1:  # a later SIGTERM (the group's, then a parent's) must not cut the clean-up the first began
            raise SystemExit(EXIT)
    signal.signal(signal.SIGTERM, _exit)


def check():
    """SystemExit(143) when a SIGTERM was seen (its own SystemExit may have been swallowed)."""
    if SEEN:
        raise SystemExit(EXIT)


def run(main):
    """install(), then main(). Returns main()'s exit code, or 143 when a SIGTERM was seen; a SystemExit from main()
    goes on unless a SIGTERM was seen. Usage: sys.exit(sigterm.run(main))."""
    install()
    try:
        code = main()
    except SystemExit:
        if SEEN:
            return EXIT
        raise
    return EXIT if SEEN else code
