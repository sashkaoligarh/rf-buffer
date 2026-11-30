"""Launch Windows pythonw with an absolute UNC-safe working directory."""
import json
from datetime import UTC, datetime
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    if sys.platform != "win32":
        raise RuntimeError("Use Windows Python")
    output = ROOT / "out"
    output.mkdir(exist_ok=True)
    with (output / "launcher-error.log").open("ab") as errors:
        child = subprocess.Popen(
            [str(Path(sys.executable).with_name("pythonw.exe")), "-m", "rfbuffer", "--cast", *sys.argv[1:]],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=errors, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    try:
        code = child.wait(timeout=1)
    except subprocess.TimeoutExpired:
        report = {"pid": child.pid, "started_at": datetime.now(UTC).isoformat()}
        (output / "worker.json").write_text(json.dumps(report), encoding="utf-8")
        print("Баффер запущен в фоне. Остановка: stop_buffer.cmd")
        return 0
    if code:
        print("Не удалось запустить баффер. Возможно, монитор уже работает; см. out/launcher-error.log.")
    return code


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
