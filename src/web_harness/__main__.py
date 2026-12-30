"""The entry point. The guard runs before every tool call of an agent, so it is answered
here, without loading the rest of the command line."""

from __future__ import annotations

import sys


def main() -> int:
    argv = sys.argv[1:]
    if len(argv) == 2 and argv[0] == "guard":
        import gc

        from .guard import scope

        gc.disable()  # one short answer: nothing is worth collecting

        if argv[1] in scope.CLIS:
            try:
                return scope.main(argv[1])
            except Exception as exc:
                from .cli import crashed

                return crashed(exc)
    from .cli import main as cli_main

    return cli_main()


if __name__ == "__main__":
    raise SystemExit(main())
