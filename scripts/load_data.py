"""
load_data.py - download the example PROSTATEx patients and upload them to Orthanc.

Downloads the five patients used in this project from NCI Imaging Data Commons
into data/ (inside the repo folder), then uploads every DICOM file to Orthanc.
Patients already in Orthanc are simply stored again (Orthanc ignores duplicates).

Usage (Orthanc must be running):
    python scripts/load_data.py
    python scripts/load_data.py ProstateX-0004 ProstateX-0196
"""
import os
import sys

import requests
from idc_index import IDCClient

ORTHANC = "http://localhost:8042"
AUTH = ("orthanc", "orthanc")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo folder (scripts/..)
DATA = os.path.join(ROOT, "data")
PATIENTS = ["ProstateX-0004", "ProstateX-0007", "ProstateX-0009", "ProstateX-0012", "ProstateX-0196"]


def main():
    patients = sys.argv[1:] or PATIENTS
    try:
        requests.get(f"{ORTHANC}/system", auth=AUTH, timeout=5).raise_for_status()
    except requests.RequestException:
        raise SystemExit("Orthanc is not reachable at http://localhost:8042 - start it first.")

    print(f"Downloading {len(patients)} patients from NCI Imaging Data Commons to {DATA} ...")
    os.makedirs(DATA, exist_ok=True)
    IDCClient().download_from_selection(patientId=patients, downloadDir=DATA)

    files = [os.path.join(d, f) for d, _, fs in os.walk(DATA) for f in fs if f.endswith(".dcm")]
    print(f"Uploading {len(files)} DICOM files to Orthanc ...")
    failed = 0
    for i, path in enumerate(files, 1):
        with open(path, "rb") as fh:
            r = requests.post(f"{ORTHANC}/instances", data=fh.read(), auth=AUTH,
                              headers={"Content-Type": "application/dicom"})
        failed += r.status_code != 200
        if i % 500 == 0 or i == len(files):
            print(f"   {i}/{len(files)}")
    print(f"Done. {len(files) - failed} files stored, {failed} failed.")


if __name__ == "__main__":
    main()
