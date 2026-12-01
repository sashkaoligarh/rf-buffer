"""Prepare, inspect, or invoke ONE supported buff action; never a loop."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rfbuffer.action import dispatch, prepare
from rfbuffer.source import Source
from rfbuffer.buffs import BY_ID


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--character", default="JASTIP")
    parser.add_argument("--row", type=int, default=1)
    parser.add_argument("--slot", type=int, default=5)
    parser.add_argument("--buff", choices=tuple(BY_ID), default="speed")
    parser.add_argument("--spellbook", action="store_true", help="Resolve the owned ability without a hotbar binding")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--inspect", action="store_true", help="Load the separate action DLL but do not invoke the game method")
    modes.add_argument("--cast-once", action="store_true", help="Load action DLL and invoke one request; does NOT confirm a buff")
    args = parser.parse_args()
    source = Source(args.character, args.row, args.slot, "spellbook" if args.spellbook else "hotbar")
    try:
        request, report = prepare(source, args.target, args.buff)
        report["mode"] = "plan_only"
        if args.inspect or args.cast_once:
            result = dispatch(source.window, request, execute=args.cast_once)
            report.update(mode="single_action" if args.cast_once else "inspect_only", **result)
        text = json.dumps(report, ensure_ascii=False, indent=2)
        (ROOT / "out").mkdir(exist_ok=True)
        (ROOT / "out/action-result.json").write_text(text, encoding="utf-8")
        print(text)
        if args.inspect or args.cast_once:
            return 0 if (report["transport_returncode"] == 0 and report["callback_matches"]
                and report["foreground_unchanged"] and report["result"] in (
                    "validated_only", "invoked_unconfirmed", "already_buffed")) else 1
        return 0
    finally:
        source.close()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
