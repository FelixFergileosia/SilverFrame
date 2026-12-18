import argparse
import json
import shutil
import sys
import urllib.request
from pathlib import Path

from . import SERVICE_VERSION
from .config import Config


def _doctor(config: Config, smoke: bool) -> int:
    from .doctor import run_checks
    from .doctor import smoke as run_smoke

    report = run_checks(config)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{config.port}/health", timeout=2) as response:
            health = json.loads(response.read().decode("utf-8"))
        report["checks"].append({"name": "daemon", "status": "ok",
                                 "detail": f"version {health.get('version', '?')} on port {config.port}"})
    except OSError:
        report["checks"].append({"name": "daemon", "status": "warn", "detail": f"nothing answers on port {config.port}",
                                 "fix": "explainer-media serve"})
    if smoke:
        report["smoke"] = run_smoke(config)
        report["ok"] = report["ok"] and report["smoke"]["ok"]
    for row in report["checks"]:
        mark = {"ok": "ok  ", "warn": "warn", "fail": "FAIL"}[row["status"]]
        print(f"[{mark}] {row['name']}: {row['detail']}")
        if row.get("fix"):
            print(f"       fix: {row['fix']}")
    for row in report.get("smoke", {}).get("steps", []):
        print(f"[{'ok  ' if row['state'] == 'succeeded' else 'FAIL'}] smoke {row['step']}: {row['state']} in {row['secs']} s"
              + (f" ({row['error']})" if row.get("error") else ""))
    return 0 if report["ok"] else 1


def _example(dest: Path) -> int:
    from .doctor import EXAMPLE

    if dest.exists() and any(dest.iterdir()):
        print(f"{dest} is not empty; choose a new folder", file=sys.stderr)
        return 1
    shutil.copytree(EXAMPLE, dest, dirs_exist_ok=True)
    print(f"example film written to {dest.resolve()}")
    print("next: draft_timing, then stills/check_layout, narrate, and render with this folder as work_dir")
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="explainer-media", description="Local daemon for explainer narration, stills, layout checks, and render.")
    parser.add_argument("--config", type=Path, help="config.toml to read instead of the default location")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="run the daemon on 127.0.0.1 (default command)")
    sub.add_parser("start", help="start the daemon in the background unless it already answers, then exit")
    sub.add_parser("connect", help="MCP over stdio for clients: start the daemon when needed and relay to it")
    doctor = sub.add_parser("doctor", help="check edge-tts, ffmpeg, Chromium, fonts, and the data folder")
    doctor.add_argument("--smoke", action="store_true", help="also render the bundled example end to end (no TTS)")
    example = sub.add_parser("example", help="copy a minimal working film folder")
    example.add_argument("dest", type=Path)
    attempts = sub.add_parser("import-attempts", help="import an attempts.tsv log into failure_report")
    attempts.add_argument("path", type=Path)
    attempts.add_argument("voice", nargs="?", default="")
    sub.add_parser("version", help="print the version")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if args.command == "version":
        print(SERVICE_VERSION)
        return
    config = Config.load(args.config)
    if args.command in ("start", "connect"):
        from . import launcher

        raise SystemExit(getattr(launcher, args.command)(config, args.config))
    if args.command == "doctor":
        raise SystemExit(_doctor(config, args.smoke))
    if args.command == "example":
        raise SystemExit(_example(args.dest))
    if args.command == "import-attempts":
        from .service import Service

        service = Service(config)
        print(service.store.import_attempts_tsv(args.path, voice=args.voice))
        return
    from .server import serve

    serve(config)


if __name__ == "__main__":
    main()
