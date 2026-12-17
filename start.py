"""
start.py - start the whole platform with one command and open it in the browser.

Starts Orthanc (Docker), the MONAI Label server (AI + OHIF viewer) and the review
panel, waits until each one answers, then opens Orthanc, OHIF and the review panel
in your browser. Press Ctrl + C to stop everything.

Usage, from the repo folder with the environment active:
    conda activate monai
    python start.py

Server output is written to logs/ (useful if something does not start).
"""
import os
import shutil
import signal
import subprocess
import sys
import time
import webbrowser

import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
LOGS = os.path.join(ROOT, "logs")
AUTH = ("orthanc", "orthanc")
APP = os.path.expanduser("~/monai_apps/monaibundle")

ORTHANC_URL = "http://localhost:8042"
OHIF_URL = "http://127.0.0.1:8000/ohif/"
PANEL_URL = "http://127.0.0.1:8100"


def wait_for(name, url, timeout, auth=None, proc=None):
    """Poll url until it answers, the process dies, or the timeout runs out."""
    print(f"   waiting for {name} ...", end="", flush=True)
    start = time.time()
    while time.time() - start < timeout:
        if proc is not None and proc.poll() is not None:
            print(" failed")
            raise SystemExit(f"{name} stopped while starting - see {LOGS}/")
        try:
            if requests.get(url, auth=auth, timeout=3).status_code < 500:
                print(" ready")
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    print(" timed out")
    raise SystemExit(f"{name} did not start within {timeout} s - see {LOGS}/")


def start_orthanc():
    if shutil.which("docker") is None:
        raise SystemExit("Docker not found. Install Docker Desktop and run install.sh first.")
    names = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"],
                           capture_output=True, text=True)
    if names.returncode != 0:
        raise SystemExit("Docker is not running (open Docker Desktop). On Linux you may need sudo "
                         "or to be in the docker group.\n" + names.stderr.strip())
    cmd = ["docker", "start", "orthanc"] if "orthanc" in names.stdout.split() else ["docker", "compose", "up", "-d"]
    subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True)


def launch(name, cmd, env=None):
    log = open(os.path.join(LOGS, f"{name}.log"), "w")
    return subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)


def main():
    os.makedirs(LOGS, exist_ok=True)
    monailabel = shutil.which("monailabel")
    if monailabel is None:
        raise SystemExit("MONAI Label not found. Activate the environment first: conda activate monai")
    if not os.path.isdir(APP):
        raise SystemExit(f"MONAI Label app not found at {APP}. Run install.sh first.")

    procs = []

    def stop(*_):
        print("\nStopping ...")
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
        subprocess.run(["docker", "stop", "orthanc"], capture_output=True)
        print("Everything stopped. Your data is kept in Orthanc's storage.")
        sys.exit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    print("1/3 Orthanc (PACS)")
    start_orthanc()
    wait_for("Orthanc", f"{ORTHANC_URL}/system", 60, auth=AUTH)

    print("2/3 MONAI Label (AI server + OHIF viewer); the first start downloads the model")
    env = dict(os.environ, MONAI_LABEL_DICOMWEB_USERNAME=AUTH[0], MONAI_LABEL_DICOMWEB_PASSWORD=AUTH[1])
    procs.append(launch("monailabel", [monailabel, "start_server", "--app", APP,
                                       "--studies", f"{ORTHANC_URL}/dicom-web",
                                       "--conf", "models", "prostate_mri_anatomy"], env))
    wait_for("MONAI Label", "http://127.0.0.1:8000/info/", 900, proc=procs[-1])

    print("3/3 Review panel")
    procs.append(launch("review_panel", [sys.executable, os.path.join("scripts", "review_panel.py")]))
    wait_for("review panel", PANEL_URL, 60, proc=procs[-1])

    for url in (ORTHANC_URL, OHIF_URL, PANEL_URL):
        webbrowser.open_new_tab(url)

    print(f"""
Platform running:
   Orthanc (scans, labels)  {ORTHANC_URL}   user/password: orthanc / orthanc
   OHIF viewer              {OHIF_URL}
   Review panel             {PANEL_URL}

Next: in a second terminal, run the AI on all patients with   python run_ai.py
Leave this window open. Press Ctrl + C to stop everything.""")
    while True:
        for p in procs:
            if p.poll() is not None:
                print(f"\nA server stopped unexpectedly - see {LOGS}/")
                stop()
        time.sleep(2)


if __name__ == "__main__":
    main()
