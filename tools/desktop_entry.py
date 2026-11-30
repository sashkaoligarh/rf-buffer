"""Frozen GUI and worker entry points. Workers never import Qt."""
import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        from rfbuffer.__main__ import main
        from pathlib import Path
        import traceback
        args = sys.argv[2:]
        # PyInstaller's windowed bootloader leaves stderr unset. Retain startup
        # and shutdown diagnostics in the same writable worker directory.
        output = Path(args[args.index("--output") + 1]) if "--output" in args else Path.cwd()
        output.mkdir(parents=True, exist_ok=True)
        with (output / "worker-error.log").open("w", encoding="utf-8") as errors:
            sys.stderr = errors
            try:
                code = main(args)
            except Exception:
                traceback.print_exc()
                code = 1
            raise SystemExit(code)
    from rfbuffer.desktop import main
    raise SystemExit(main())
