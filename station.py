"""Private Windows workstation. One process per role, no public listener."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["serve", "refresh"])
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8177)
    args = parser.parse_args()
    data = args.data.resolve()
    data.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parent
    os.chdir(root)
    if args.role == "refresh":
        # A single writer. Windows releases this lock even after a crash.
        import msvcrt
        with (data / "refresh.lock").open("a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            log = data / "refresh.log"
            if log.exists() and log.stat().st_size > 5_000_000:
                log.replace(data / "refresh.previous.log")
            with log.open("ab") as stream:
                stream.write(f"\n{datetime.now(timezone.utc).isoformat()}\n".encode())
                stream.flush()
                python = Path(sys.executable).with_name("python.exe")
                return subprocess.call([str(python), "-B", "-X", "utf8", "-u", "refresh_daily.py",
                                        "--quick-start", "--data-dir", str(data)], stdin=subprocess.DEVNULL,
                                       stdout=stream, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
    for key, name in {"DATA_FILE": "games", "EPIC_FILE": "epic_games", "FREE_FILE": "free_games",
                      "GAMEPASS_FILE": "gamepass", "GAMEPASS_PRICES_FILE": "gamepass_prices",
                      "STEAM_HISTORY_FILE": "steam_price_history", "DISCOVERY_FILE": "discovery",
                      "RELEASES_FILE": "releases"}.items():
        os.environ[key] = str(data / (name + ".json"))
    if sys.stderr is None:
        sys.stderr = sys.stdout = (data / "station.log").open("a", encoding="utf8", buffering=1)
    from waitress import serve
    from app import app
    serve(app, host="127.0.0.1", port=args.port, threads=6, max_request_body_size=65536)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
