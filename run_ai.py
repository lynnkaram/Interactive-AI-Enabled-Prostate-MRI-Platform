"""
run_ai.py - run an AI model on every patient in Orthanc with one command.

Patients that already have a result from this model are skipped, so it is safe
to run again (for example after uploading new patients).

Usage, with the platform running (python start.py) and the environment active:
    python run_ai.py                       anatomy model on all patients
    python run_ai.py --model anatomy       same, explicitly
    python run_ai.py --model lesion        a lesion model, once one is added to MONAI Label
    python run_ai.py --patients ProstateX-0004 ProstateX-0007
    python run_ai.py --series "T2 AXIAL"   for your own data, if the T2 series has another name
    python run_ai.py --list                show which models MONAI Label is serving
"""
import argparse
import os
import sys

import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))
from save_ai_seg import AUTH, MONAI, ORTHANC, process  # noqa: E402

# Short names users can type, mapped to the model names MONAI Label serves.
ALIASES = {"anatomy": "prostate_mri_anatomy", "lesion": "prostate_mri_lesion"}


def served_models():
    try:
        return sorted(requests.get(f"{MONAI}/info/", timeout=10).json()["models"])
    except requests.RequestException:
        raise SystemExit("MONAI Label is not reachable - start the platform first: python start.py")


def patients_in_orthanc():
    ids = requests.get(f"{ORTHANC}/patients", auth=AUTH, params={"expand": ""}).json()
    return sorted(p["MainDicomTags"]["PatientID"] for p in ids)


def has_result(patient_id, model):
    r = requests.post(f"{ORTHANC}/tools/find", auth=AUTH, json={
        "Level": "Series", "Query": {"PatientID": patient_id, "SeriesDescription": f"AI {model} v1"}})
    return bool(r.json())


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default="anatomy", help="anatomy, lesion, or a model name from --list")
    p.add_argument("--patients", nargs="*", help="only these patients (default: all in Orthanc)")
    p.add_argument("--series", default="t2_tse_tra", help="series description of the T2 scan to run on")
    p.add_argument("--list", action="store_true", help="show the models MONAI Label is serving")
    a = p.parse_args()

    models = served_models()
    if a.list:
        print("Models served by MONAI Label:", ", ".join(models))
        return
    model = ALIASES.get(a.model, a.model)
    if model not in models:
        raise SystemExit(f"Model '{a.model}' is not loaded in MONAI Label. Available: {', '.join(models)}")

    patients = a.patients or patients_in_orthanc()
    done, skipped, failed = [], [], []
    for pid in patients:
        if has_result(pid, model):
            skipped.append(pid)
            continue
        print(f"\n=== {pid} ===")
        try:
            process(pid, series=a.series, model=model)
            done.append(pid)
        except SystemExit as e:
            print(f"   skipped: {e}")
            failed.append(pid)

    print(f"\n{model}: {len(done)} new, {len(skipped)} already done, {len(failed)} failed.")
    if failed:
        print("Failed:", ", ".join(failed))
    if done:
        print("Reload OHIF and the review panel to see the new results.")


if __name__ == "__main__":
    main()
