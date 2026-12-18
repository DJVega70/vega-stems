import multiprocessing
import sys


def main():
    multiprocessing.freeze_support()
    if "--cli" in sys.argv:
        args = [a for a in sys.argv[1:] if a != "--cli"]
        from .cli import run_cli

        # windowed builds have no console streams; send CLI output to a log next to --json if needed
        import io
        if sys.stdout is None:
            sys.stdout = io.StringIO()
        if sys.stderr is None:
            sys.stderr = io.StringIO()
        sys.exit(run_cli(args))
    from .app import run_gui

    sys.exit(run_gui(sys.argv))


if __name__ == "__main__":
    main()
