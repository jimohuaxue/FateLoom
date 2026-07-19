"""
FateLoom Windows desktop launcher.

This entry point is intended for PyInstaller builds. It starts the Flask app on
localhost and opens the bundled Vue frontend in the user's default browser.
Runtime data is written outside the executable directory.
"""

from __future__ import annotations

import os
import runpy
import secrets
import sys
import threading
import time
import urllib.request
import webbrowser


def _dispatch_bundled_script() -> bool:
    if len(sys.argv) < 2:
        return False

    script_arg = sys.argv[1]
    script_name = os.path.basename(script_arg)
    allowed = {
        "run_twitter_simulation.py",
        "run_reddit_simulation.py",
        "run_parallel_simulation.py",
        "action_logger.py",
    }
    if script_name not in allowed:
        return False

    resource_root = getattr(sys, "_MEIPASS", os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    bundled_script = os.path.join(resource_root, "backend", "scripts", script_name)
    if not os.path.exists(bundled_script):
        bundled_script = script_arg

    _prepare_environment()
    sys.argv = [bundled_script] + sys.argv[2:]
    runpy.run_path(bundled_script, run_name="__main__")
    return True


def _default_data_dir() -> str:
    if os.environ.get("FATELOOM_DATA_DIR"):
        return os.environ["FATELOOM_DATA_DIR"]
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
        return os.path.join(base, "FateLoom")
    return os.path.join(os.path.expanduser("~"), ".fateloom")


def _prepare_environment() -> tuple[str, int]:
    data_dir = os.path.abspath(_default_data_dir())
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(os.path.join(data_dir, "uploads"), exist_ok=True)
    os.makedirs(os.path.join(data_dir, "logs"), exist_ok=True)

    host = os.environ.setdefault("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.setdefault("FLASK_PORT", "5003"))
    origin = f"http://{host}:{port}"

    os.environ.setdefault("FATELOOM_DATA_DIR", data_dir)
    os.environ.setdefault("FATELOOM_LOG_DIR", os.path.join(data_dir, "logs"))
    os.environ.setdefault("FLASK_DEBUG", "false")
    os.environ.setdefault("FLASK_ENV", "production")
    os.environ.setdefault("CORS_ORIGINS", origin)
    os.environ.setdefault("SECRET_KEY", secrets.token_hex(32))
    os.environ.setdefault("TIMELINE_DATABASE_URL", "none")

    return host, port


def _open_when_ready(url: str) -> None:
    for _ in range(120):
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=1) as response:
                if response.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.5)


def main() -> None:
    if _dispatch_bundled_script():
        return

    host, port = _prepare_environment()

    from app import create_app

    app = create_app()
    url = f"http://{host}:{port}"
    threading.Thread(target=_open_when_ready, args=(url,), daemon=True).start()
    app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
