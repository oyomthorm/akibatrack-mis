#!/usr/bin/env python
import argparse
import os
import shutil
import subprocess
import sys
import time
import urllib.request

_CREATE_NEW_CONSOLE = 0x00000010
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(SCRIPT_DIR))
os.chdir(REPO_ROOT)

# --- Hard-wired ports ---
# This script owns the ports for the whole dev stack. Change here and
# everywhere the stack touches a port follows in lockstep:
#   - wait_for_flask polls FLASK_PORT
#   - rewrite_config writes host_url with FLASK_PORT into config.dart
#   - kill_port(FLASK_PORT) clears stale listeners
#   - flask run gets an explicit --port=FLASK_PORT
FLASK_PORT = 7000
FLUTTER_WEB_PORT = 8080
DEFAULT_FLASK_WAIT_SECONDS = 60

VENV_PYTHON = sys.executable
VENV_FLASK = os.path.join(REPO_ROOT, ".venv", "Scripts", "flask.exe")

_dotenv = os.path.join(REPO_ROOT, ".env")
if os.path.exists(_dotenv):
    with open(_dotenv, encoding="utf-8", newline=None) as f:
        for raw in f:
            s = raw.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, _, v = s.partition("=")
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                v = v[1:-1]
            if k and k not in os.environ:
                os.environ[k] = v

# Force FLASK_RUN_PORT to the hard-wired value. If .env or the parent
# shell has a stale FLASK_RUN_PORT=5000, the flask CLI would otherwise
# bind there and the health check on Flutter's expected port would fail.
# The explicit --port flag on the flask run command (in main()) also wins
# over env, but setting the env var here means anything that shells into
# Flask later (debugger subprocess, reloader child) inherits the same
# port.
os.environ["FLASK_RUN_PORT"] = str(FLASK_PORT)


def kill_port(port, label):
    ps_cmd = f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique"
    try:
        output = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd], text=True, stderr=subprocess.DEVNULL
        ).strip()
        if not output:
            return
        for pid in [p for p in output.split() if p.isdigit()]:
            subprocess.run(
                ["taskkill", "/F", "/PID", pid],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print(f"       Cleared stale {label} (PID {pid}) on port {port}")
    except subprocess.CalledProcessError:
        pass


def rewrite_config(host_url):
    import re

    cfg = os.path.join(REPO_ROOT, "sacco_mobile", "lib", "config.dart")
    if not os.path.exists(cfg):
        return False
    with open(cfg, encoding="utf-8", newline=None) as f:
        t = f.read()
    new_t = re.sub(
        r'static const String baseUrl = "[^"]*";',
        f'static const String baseUrl = "{host_url}";',
        t,
        count=1,
    )
    if new_t != t:
        with open(cfg, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_t)
        print(f"       baseUrl -> {host_url}")
    return True


def wait_for_flask(timeout=DEFAULT_FLASK_WAIT_SECONDS):
    url = f"http://127.0.0.1:{FLASK_PORT}/health/live"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + timeout
    attempts = 0
    last_err = None
    while time.time() < deadline:
        attempts += 1
        try:
            with opener.open(url, timeout=2) as r:
                if r.status == 200:
                    print(f"       Flask ready after {attempts} attempt(s)")
                    return True
        except Exception as e:
            last_err = e
        time.sleep(1)
    print(f"       FAIL: {attempts} attempts, last error: {last_err!r}")
    return False


def spawn_tab(title, command, working_dir):
    wt = shutil.which("wt.exe")
    if wt:
        try:
            subprocess.run(
                [
                    wt,
                    "-w",
                    "0",
                    "new-tab",
                    "--title",
                    title,
                    "--suppressApplicationTitle",
                    "-d",
                    working_dir,
                    "cmd.exe",
                    "/k",
                    command,
                ],
                check=False,
            )
            return None
        except Exception:
            pass

    return subprocess.Popen(f'cmd.exe /k "{command}"', creationflags=_CREATE_NEW_CONSOLE)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--emulator", action="store_true")
    p.add_argument("--no-flutter", action="store_true")
    p.add_argument("--no-watcher", action="store_true")
    p.add_argument("--no-flask", action="store_true")
    args = p.parse_args()

    host_url = (
        f"http://10.0.2.2:{FLASK_PORT}" if args.emulator else f"http://localhost:{FLASK_PORT}"
    )
    mode = "emulator" if args.emulator else "Chrome"

    if not args.no_flask:
        kill_port(FLASK_PORT, "Flask")
    if not args.no_flutter and not args.emulator:
        kill_port(FLUTTER_WEB_PORT, "Flutter")

    print("=" * 66)
    print(f"  SACCO dev stack - {mode} (Flask :{FLASK_PORT}, Flutter :{FLUTTER_WEB_PORT})")
    print("=" * 66)
    print()

    if not args.no_flutter:
        print("[1/5] config.dart")
        rewrite_config(host_url)

    if not args.no_flask:
        print(f"[2/5] Flask: spawning tab on :{FLASK_PORT}...")
        spawn_tab("SACCO Flask", f'"{VENV_FLASK}" run --port={FLASK_PORT}', REPO_ROOT)
        print(f"       waiting for /health/live on :{FLASK_PORT}...")
        if not wait_for_flask():
            print(f"       FAIL: Flask not ready in {DEFAULT_FLASK_WAIT_SECONDS}s.")
            sys.exit(1)
        print("       Flask ready")

    if not args.no_flutter:
        print("[3/5] Flutter: spawning tab...")
        mobile_dir = os.path.join(REPO_ROOT, "sacco_mobile")
        cmd = (
            "flutter run -d emulator-5554"
            if args.emulator
            else f"flutter run -d chrome --web-port={FLUTTER_WEB_PORT}"
        )
        spawn_tab("SACCO Flutter", cmd, mobile_dir)
        print("       Flutter tab opened")

    if not args.no_watcher:
        print("[4/5] Watcher: spawning tab...")
        # Start the watcher from MAX(id) - 20 so recent OTPs are visible
        # on startup, not just ones created after this tab spawns.
        try:
            from sqlalchemy import text as _text

            from app import create_app as _create_app
            from app.core.tenancy.context import set_platform_admin as _set_pa
            from app.extensions import db as _db

            _app = _create_app()
            with _app.app_context():
                _set_pa(True)
                _max = (
                    _db.session.execute(
                        _text("SELECT COALESCE(MAX(id), 0) FROM sms_outbox")
                    ).scalar()
                    or 0
                )
            _from_id = max(0, _max - 20)
        except Exception as _e:
            print(f"       [warn] could not compute MAX(id): {_e}. Using --all")
            _from_id = 0
        spawn_tab(
            "SACCO OTP Watcher",
            f'"{VENV_PYTHON}" ops\\scripts\\watch_otp.py --from-id {_from_id}',
            REPO_ROOT,
        )
        print(f"       Watcher tab opened (from-id {_from_id})")
    print()
    print("[5/5] Ready.")
    print("  Check the new tabs in this window.")
    print("  Ctrl+C here to kill the stack.")
    print("-" * 66)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nShutting down...")
        if not args.no_flask:
            kill_port(FLASK_PORT, "Flask")
        if not args.no_flutter and not args.emulator:
            kill_port(FLUTTER_WEB_PORT, "Flutter")
        print("Done.")


if __name__ == "__main__":
    main()
