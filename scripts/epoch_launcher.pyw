"""Desktop launcher for Epoch (run with pythonw, so no console window).

If the Epoch page is already running on 127.0.0.1:8501, open the browser to it.
Otherwise start it in the background (no window, output to data/app.log),
wait until it answers, then open the browser.
"""
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

PORT = 8501
URL = f"http://127.0.0.1:{PORT}"
REPO = Path(__file__).resolve().parent.parent


def running():
    try:
        with urllib.request.urlopen(URL + "/_stcore/health", timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def start():
    # python.exe next to this pythonw.exe; CREATE_NO_WINDOW keeps its console hidden
    exe = Path(sys.executable)
    python = exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe
    log_dir = REPO / "data"
    log_dir.mkdir(exist_ok=True)
    log = open(log_dir / "app.log", "ab")
    subprocess.Popen(
        [str(python), "-m", "streamlit", "run", str(REPO / "epoch" / "app.py"),
         "--server.address", "127.0.0.1", "--server.port", str(PORT),
         "--server.headless", "true", "--browser.gatherUsageStats", "false"],
        cwd=REPO, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )


def main():
    if not running():
        start()
        deadline = time.time() + 60
        while not running() and time.time() < deadline:
            time.sleep(0.5)
    webbrowser.open(URL)


if __name__ == "__main__":
    main()
