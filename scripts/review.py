"""
review.py - record a radiologist's decision on an AI segmentation.

The decision is stored as labels on the SEG series in Orthanc (searchable),
and one line per decision is appended to results/review_log.csv
(who, when, why).

Labels:
    ai-accepted + verified   AI result approved as is
    ai-edited                AI result corrected; the corrected series gets "verified"
    ai-rejected              AI result unusable; if a radiologist draws the case
                             from scratch, that manual series gets "verified"
    verified                 = approved by a radiologist, usable for training

The whole study also gets one label, visible and filterable in Orthanc's web page:
    verified           this study contains a verified segmentation
    needs-annotation   AI rejected and nothing verified yet

Rejected cases with no verified series form the "needs manual annotation" queue:
    python review.py ALL queue

Usage (Orthanc must be running):
    python review.py ProstateX-0004 status
    python review.py ProstateX-0004 accept
    python review.py ProstateX-0004 edit --reviewed "TEST reviewed v1"
    python review.py ProstateX-0004 reject --note "misses the apex"
    python review.py ProstateX-0004 reject --reviewed "Manual v1"   (after drawing it by hand)
    python review.py ALL queue        (rejected cases still waiting for a manual outline)

Options:
    --ai "AI prostate_mri_anatomy v1"   name of the AI SEG series (default)
    --reviewer NAME                     defaults to your Mac user name
    --note TEXT                         free-text reason, saved in the log
"""
import argparse
import csv
import datetime
import getpass
import os

import requests

ORTHANC = "http://localhost:8042"
AUTH = ("orthanc", "orthanc")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo folder (scripts/..)
LOG = os.path.join(ROOT, "results", "review_log.csv")
DECISION_LABELS = ["ai-accepted", "ai-edited", "ai-rejected"]


def seg_series(patient_id):
    """All SEG series for a patient: list of (orthanc id, description, uid, labels)."""
    r = requests.post(f"{ORTHANC}/tools/find", auth=AUTH, json={
        "Level": "Series",
        "Query": {"PatientID": patient_id, "Modality": "SEG"},
        "Expand": True,
    })
    r.raise_for_status()
    out = []
    for s in r.json():
        tags = s["MainDicomTags"]
        labels = requests.get(f"{ORTHANC}/series/{s['ID']}/labels", auth=AUTH).json()
        out.append((s["ID"], tags.get("SeriesDescription", ""), tags.get("SeriesInstanceUID", ""), labels))
    return out


def pick(series, description):
    hits = [s for s in series if s[1] == description]
    if not hits:
        names = ", ".join(f"'{s[1]}'" for s in series)
        raise SystemExit(f"No SEG series called '{description}'. Found: {names}")
    if len(hits) > 1:
        print(f"Note: {len(hits)} series called '{description}'; using the first.")
    return hits[0]


def set_label(orthanc_id, label):
    requests.put(f"{ORTHANC}/series/{orthanc_id}/labels/{label}", auth=AUTH).raise_for_status()


def remove_label(orthanc_id, label):
    requests.delete(f"{ORTHANC}/series/{orthanc_id}/labels/{label}", auth=AUTH)


def set_study_label(series_orthanc_id, label):
    study = requests.get(f"{ORTHANC}/series/{series_orthanc_id}/study", auth=AUTH).json()["ID"]
    for old in ["verified", "needs-annotation"]:
        requests.delete(f"{ORTHANC}/studies/{study}/labels/{old}", auth=AUTH)
    requests.put(f"{ORTHANC}/studies/{study}/labels/{label}", auth=AUTH).raise_for_status()


def log(row):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    new = not os.path.exists(LOG)
    with open(LOG, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["timestamp", "patient", "decision", "ai_series", "ai_series_uid",
                        "reviewed_series", "reviewed_series_uid", "reviewer", "note"])
        w.writerow(row)


def show(patient_id):
    print(f"SEG series for {patient_id}:")
    for _, desc, _, labels in seg_series(patient_id):
        print(f"   {desc:40s} labels: {', '.join(labels) or '-'}")


def show_queue():
    """Patients with a rejected AI result and no verified segmentation yet."""
    r = requests.post(f"{ORTHANC}/tools/find", auth=AUTH, json={
        "Level": "Series", "Query": {"Modality": "SEG"}, "Labels": ["ai-rejected"],
        "LabelsConstraint": "All", "Expand": True})
    r.raise_for_status()
    patients = sorted({requests.get(f"{ORTHANC}/series/{s['ID']}/patient", auth=AUTH).json()
                       ["MainDicomTags"]["PatientID"] for s in r.json()})
    waiting = [pid for pid in patients
               if not any("verified" in labels for *_, labels in seg_series(pid))]
    print("Needs manual annotation:", ", ".join(waiting) or "none")


def decide(patient_id, action, reviewed=None, reviewer=None, note="", ai="AI prostate_mri_anatomy v1"):
    """Record accept / edit / reject for one patient. Used by the command line and the review panel."""
    reviewer = reviewer or getpass.getuser()
    # check everything first, so a bad request never wipes an earlier decision
    if action not in ("accept", "edit", "reject"):
        raise SystemExit(f"Unknown action '{action}'.")
    if action == "edit" and not reviewed:
        raise SystemExit("For 'edit', give the corrected series name.")
    series = seg_series(patient_id)
    ai_id, ai_desc, ai_uid, _ = pick(series, ai)
    if reviewed:
        pick(series, reviewed)                      # fails here if the name is wrong
    for lab in DECISION_LABELS + ["verified"]:      # a new decision replaces the old one
        remove_label(ai_id, lab)
    for sid, desc, _, labels in series:             # ...including "verified" on our own earlier reviews
        if "verified" in labels and desc.lower().startswith(("reviewed", "manual", "test")):
            remove_label(sid, "verified")

    rev_desc = rev_uid = ""
    if action == "accept":
        set_label(ai_id, "ai-accepted")
        set_label(ai_id, "verified")
    elif action == "reject":
        set_label(ai_id, "ai-rejected")
        if reviewed:                                    # manual outline drawn from scratch
            rev_id, rev_desc, rev_uid, _ = pick(series, reviewed)
            set_label(rev_id, "verified")
    elif action == "edit":
        if not reviewed:
            raise SystemExit("For 'edit', give the corrected series name.")
        rev_id, rev_desc, rev_uid, _ = pick(series, reviewed)
        set_label(ai_id, "ai-edited")
        set_label(rev_id, "verified")
    else:
        raise SystemExit(f"Unknown action '{action}'.")

    waiting = action == "reject" and not reviewed
    set_study_label(ai_id, "needs-annotation" if waiting else "verified")

    log([datetime.datetime.now().isoformat(timespec="seconds"), patient_id, action,
         ai_desc, ai_uid, rev_desc, rev_uid, reviewer, note])
    return f"Recorded '{action}' for {patient_id} (reviewer: {reviewer})."


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("patient_id")
    p.add_argument("action", choices=["status", "accept", "edit", "reject", "queue"])
    p.add_argument("--ai", default="AI prostate_mri_anatomy v1")
    p.add_argument("--reviewed", help="name of the corrected / manual SEG series (needed for 'edit', optional for 'reject')")
    p.add_argument("--reviewer", default=getpass.getuser())
    p.add_argument("--note", default="")
    a = p.parse_args()

    if a.action == "status":
        show(a.patient_id)
        return
    if a.action == "queue":
        show_queue()
        return

    print(decide(a.patient_id, a.action, a.reviewed, a.reviewer, a.note, a.ai))
    show(a.patient_id)


if __name__ == "__main__":
    main()
