"""Command-line entry point for TACR M6 qualification."""

from harness import cli

if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run qualification with Python assertions enabled")
    cli()
