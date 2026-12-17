"""
export_verified.py - export every radiologist-verified segmentation, with the
scan it was drawn on, as a training dataset (nnU-Net / MONAI layout).

What counts: SEG series labelled "verified" in Orthanc (accepted AI results,
corrected copies, manual outlines). Rejected AI results are never exported.

Output (exports/verified_<date-time>/ inside the repo folder):
    imagesTr/<patient>_0000.nii.gz   T2 scan
    labelsTr/<patient>.nii.gz        0 = background, 1 = central gland, 2 = peripheral zone
    dataset.json                     label names, case count, nnU-Net v2 format
    manifest.csv                     provenance: which series, decision, reviewer, volumes

Usage (Orthanc must be running):
    python export_verified.py

Splitting into train/test is deliberately NOT done here - that belongs to a
separate data-preparation step.
"""
import argparse
import csv
import datetime
import io
import json
import os
import sys
import tempfile

import numpy as np
import pydicom
import requests
import SimpleITK as sitk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compare_expert import segment_masks  # noqa: E402  (same folder)

ORTHANC = "http://localhost:8042"
AUTH = ("orthanc", "orthanc")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo folder (scripts/..)
OUT_ROOT = os.path.join(ROOT, "exports")
LOG = os.path.join(ROOT, "results", "review_log.csv")
LABELS = {"background": 0, "central gland": 1, "peripheral zone": 2}


# ---------- Orthanc ----------
def find(query, labels=None):
    body = {"Level": "Series", "Query": query, "Expand": True}
    if labels:
        body.update({"Labels": labels, "LabelsConstraint": "All"})
    r = requests.post(f"{ORTHANC}/tools/find", auth=AUTH, json=body)
    r.raise_for_status()
    return r.json()


def get_file(instance_id):
    r = requests.get(f"{ORTHANC}/instances/{instance_id}/file", auth=AUTH)
    r.raise_for_status()
    return r.content


def load_series_image(instance_ids):
    with tempfile.TemporaryDirectory() as tmp:
        for i, iid in enumerate(instance_ids):
            with open(os.path.join(tmp, f"{i:04d}.dcm"), "wb") as f:
                f.write(get_file(iid))
        reader = sitk.ImageSeriesReader()
        reader.SetFileNames(sitk.ImageSeriesReader.GetGDCMSeriesFileNames(tmp))
        return reader.Execute()


# ---------- segment names -> training labels ----------
def label_for(segment_name):
    """Map a segment name to 1 (central gland) or 2 (peripheral zone); None = not part of this task."""
    n = segment_name.lower()
    if "peripheral" in n:
        return 2
    if any(w in n for w in ("central", "transition", "anterior fibromuscular", "urethra")):
        return 1
    return None


def to_labelmap(seg_ds, ref):
    masks = segment_masks(seg_ds, ref)              # {segment name: bool array on the scan grid}
    out = np.zeros(sitk.GetArrayFromImage(ref).shape, np.uint8)
    skipped = []
    for name, m in sorted(masks.items(), key=lambda kv: label_for(kv[0]) or 0):
        lab = label_for(name)
        if lab is None:
            skipped.append(name)
            continue
        out[m] = lab                                 # peripheral zone written last wins overlaps
    img = sitk.GetImageFromArray(out)
    img.CopyInformation(ref)
    return img, skipped


def decisions():
    """Latest review decision per patient from review_log.csv."""
    if not os.path.exists(LOG):
        return {}
    with open(LOG) as f:
        return {r["patient"]: r for r in csv.DictReader(f)}


# ---------- main ----------
def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()

    verified = find({"Modality": "SEG"}, labels=["verified"])
    if not verified:
        raise SystemExit("No SEG series labelled 'verified' in Orthanc - review some cases first.")

    out = os.path.join(OUT_ROOT, "verified_" + datetime.datetime.now().strftime("%Y%m%d-%H%M"))
    for sub in ("imagesTr", "labelsTr"):
        os.makedirs(os.path.join(out, sub), exist_ok=True)

    log = decisions()
    rows, seen = [], set()
    for s in verified:
        seg_ds = pydicom.dcmread(io.BytesIO(get_file(s["Instances"][0])))
        pid = str(seg_ds.PatientID)
        if pid in seen:
            print(f"   {pid}: more than one verified SEG, keeping the first")
            continue
        seen.add(pid)
        src_uid = seg_ds.ReferencedSeriesSequence[0].SeriesInstanceUID
        src = find({"SeriesInstanceUID": src_uid})
        if not src:
            print(f"   {pid}: source scan {src_uid} not in Orthanc, skipped")
            continue
        print(f"Exporting {pid}  ({seg_ds.get('SeriesDescription', '')})")
        image = load_series_image(src[0]["Instances"])
        labels, skipped = to_labelmap(seg_ds, image)
        if skipped:
            print(f"   ignored segments not used for this task: {skipped}")

        sitk.WriteImage(image, os.path.join(out, "imagesTr", f"{pid}_0000.nii.gz"))
        sitk.WriteImage(labels, os.path.join(out, "labelsTr", f"{pid}.nii.gz"))

        arr = sitk.GetArrayFromImage(labels)
        ml = float(np.prod(image.GetSpacing())) / 1000.0
        d = log.get(pid, {})
        rows.append({
            "patient": pid,
            "seg_series": seg_ds.get("SeriesDescription", ""), "seg_series_uid": seg_ds.SeriesInstanceUID,
            "image_series": src[0]["MainDicomTags"].get("SeriesDescription", ""), "image_series_uid": src_uid,
            "decision": d.get("decision", ""), "reviewer": d.get("reviewer", ""), "reviewed_at": d.get("timestamp", ""),
            "central_gland_ml": round(float((arr == 1).sum()) * ml, 1),
            "peripheral_zone_ml": round(float((arr == 2).sum()) * ml, 1),
            "ignored_segments": "; ".join(skipped),
        })

    with open(os.path.join(out, "manifest.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(out, "dataset.json"), "w") as f:
        json.dump({
            "name": "prostate_zones_verified",
            "description": "Radiologist-verified prostate zone segmentations exported from Orthanc",
            "channel_names": {"0": "T2"},
            "labels": LABELS,
            "numTraining": len(rows),
            "file_ending": ".nii.gz",
            "source": "PROSTATEx (TCIA / NCI IDC), CC BY 3.0",
        }, f, indent=2)

    print(f"\nExported {len(rows)} cases to {out}")
    for r in rows:
        print(f"   {r['patient']:16s} {r['decision'] or '-':7s} "
              f"CG {r['central_gland_ml']} mL, PZ {r['peripheral_zone_ml']} mL  <- {r['seg_series']}")


if __name__ == "__main__":
    main()
