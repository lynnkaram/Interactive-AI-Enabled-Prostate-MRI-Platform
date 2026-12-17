"""
compare_expert.py - compare the AI prostate segmentation with the expert
(and with BAMF's AIMI model) for each patient, using the SEGs stored in Orthanc.

For each patient it prints, and saves to results/comparison.csv:
    - volumes (mL): AI gland, expert gland, AIMI gland
    - Dice scores (0 = no overlap, 1 = perfect):
        whole gland  AI vs expert, AIMI vs expert (reference)
        zones        AI vs expert peripheral zone, AI vs expert central gland

Definitions (written down because the label sets differ):
    AI gland        = AI central gland + AI peripheral zone
    expert          = the dataset's manual reference outlines (creator "Reader..."); our own
                      reviewed / manual series are ignored here
    expert gland    = expert whole-prostate SEG if present, else union of the expert zones
    expert PZ       = expert "Peripheral zone"
    expert central  = expert gland minus expert PZ (transition zone, urethra,
                      anterior stroma), the closest match to the AI's "central gland"

Usage (Orthanc must be running; MONAI Label is not needed):
    python compare_expert.py                       # the 4 default patients
    python compare_expert.py ProstateX-0004 ProstateX-0007
"""
import csv
import io
import os
import sys
import tempfile

import highdicom as hd
import numpy as np
import pydicom
import requests
import SimpleITK as sitk

ORTHANC = "http://localhost:8042"
AUTH = ("orthanc", "orthanc")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo folder (scripts/..)
OUT = os.path.join(ROOT, "results", "comparison.csv")
DEFAULT_PATIENTS = ["ProstateX-0004", "ProstateX-0007", "ProstateX-0009", "ProstateX-0012", "ProstateX-0196"]
AI_NAME = "AI prostate_mri_anatomy v1"
T2 = "t2_tse_tra"


# ---------- Orthanc ----------
def find_series(patient_id, query):
    r = requests.post(f"{ORTHANC}/tools/find", auth=AUTH, json={
        "Level": "Series", "Query": {"PatientID": patient_id, **query}, "Expand": True})
    r.raise_for_status()
    return r.json()


def get_file(instance_id):
    r = requests.get(f"{ORTHANC}/instances/{instance_id}/file", auth=AUTH)
    r.raise_for_status()
    return r.content


def reference_image(patient_id):
    """The T2 axial scan as a SimpleITK image (defines the grid we compare on)."""
    hits = find_series(patient_id, {"SeriesDescription": T2})
    if not hits:
        raise RuntimeError(f"no {T2} series")
    with tempfile.TemporaryDirectory() as tmp:
        for i, iid in enumerate(hits[0]["Instances"]):
            with open(os.path.join(tmp, f"{i:04d}.dcm"), "wb") as f:
                f.write(get_file(iid))
        reader = sitk.ImageSeriesReader()
        reader.SetFileNames(sitk.ImageSeriesReader.GetGDCMSeriesFileNames(tmp))
        return reader.Execute()


def load_segs(patient_id):
    """Sort the patient's SEGs into ai / expert_whole / expert_zones / aimi."""
    found = {}
    for s in find_series(patient_id, {"Modality": "SEG"}):
        ds = pydicom.dcmread(io.BytesIO(get_file(s["Instances"][0])))
        desc = str(ds.get("SeriesDescription", ""))
        creator = str(ds.get("ContentCreatorName", ""))
        labels = [str(x.SegmentLabel).lower() for x in ds.SegmentSequence]
        if desc == AI_NAME:
            kind = "ai"
        elif desc.lower().startswith(("reviewed", "manual", "test")):
            continue                           # our own radiologist reviews, not the reference
        elif "bamf" in creator.lower():
            kind = "aimi"
        elif "reader" in creator.lower() and any(x.SegmentAlgorithmType == "MANUAL" for x in ds.SegmentSequence):
            kind = "expert_zones" if any("peripheral" in l for l in labels) else "expert_whole"
        else:
            continue
        found.setdefault(kind, ds)            # first one of each kind
    return found


# ---------- SEG -> masks on the T2 grid ----------
def segment_masks(ds, ref):
    """{segment label (lower case): mask on the ref grid as a bool array (slice, row, col)}."""
    seg = hd.seg.Segmentation.from_dataset(ds)
    out = {}
    for item in ds.SegmentSequence:
        n = int(item.SegmentNumber)
        vol = seg.get_volume(segment_numbers=[n], combine_segments=False)
        arr = np.asarray(vol.array)
        arr = arr[..., 0] if arr.ndim == 4 else arr
        A = np.asarray(vol.affine, dtype=float)
        axes = [A[:3, 2], A[:3, 1], A[:3, 0]]          # SimpleITK x = column, y = row, z = slice
        spacing = [float(np.linalg.norm(v)) or 1.0 for v in axes]
        direction = np.stack([v / s for v, s in zip(axes, spacing)], axis=1)
        img = sitk.GetImageFromArray((arr > 0).astype(np.uint8))
        img.SetSpacing(spacing)
        img.SetOrigin(A[:3, 3].tolist())
        img.SetDirection(direction.ravel().tolist())
        on_ref = sitk.Resample(img, ref, sitk.Transform(), sitk.sitkNearestNeighbor, 0, sitk.sitkUInt8)
        out[str(item.SegmentLabel).lower()] = sitk.GetArrayFromImage(on_ref) > 0
    return out


def pick(masks, word):
    hits = [m for k, m in masks.items() if word in k]
    return np.logical_or.reduce(hits) if hits else None


def dice(a, b):
    if a is None or b is None:
        return None
    total = a.sum() + b.sum()
    return round(float(2 * np.logical_and(a, b).sum() / total), 3) if total else None


# ---------- per patient ----------
def compare(patient_id):
    ref = reference_image(patient_id)
    ml = float(np.prod(ref.GetSpacing())) / 1000.0
    segs = load_segs(patient_id)
    if "ai" not in segs:
        raise RuntimeError(f"no '{AI_NAME}' series - run save_ai_seg.py first")

    ai = segment_masks(segs["ai"], ref)
    ai_cg, ai_pz = pick(ai, "central"), pick(ai, "peripheral")
    ai_gland = np.logical_or.reduce([m for m in ai.values()])

    zones = segment_masks(segs["expert_zones"], ref) if "expert_zones" in segs else {}
    whole = segment_masks(segs["expert_whole"], ref) if "expert_whole" in segs else {}
    ex_gland = (np.logical_or.reduce(list(whole.values())) if whole
                else np.logical_or.reduce(list(zones.values())) if zones else None)
    ex_pz = pick(zones, "peripheral")
    ex_cg = np.logical_and(ex_gland, ~ex_pz) if ex_gland is not None and ex_pz is not None else None

    aimi = segment_masks(segs["aimi"], ref) if "aimi" in segs else {}
    aimi_gland = np.logical_or.reduce(list(aimi.values())) if aimi else None

    vol = lambda m: round(float(m.sum()) * ml, 1) if m is not None else None
    return {
        "patient": patient_id,
        "ai_gland_ml": vol(ai_gland),
        "expert_gland_ml": vol(ex_gland),
        "aimi_gland_ml": vol(aimi_gland),
        "dice_gland_ai": dice(ai_gland, ex_gland),
        "dice_gland_aimi": dice(aimi_gland, ex_gland),
        "dice_pz_ai": dice(ai_pz, ex_pz),
        "dice_central_ai": dice(ai_cg, ex_cg),
        "expert_source": "whole-gland SEG" if whole else ("zones" if zones else "none"),
    }


def main():
    patients = sys.argv[1:] or DEFAULT_PATIENTS
    rows = []
    for pid in patients:
        print(f"Comparing {pid} ...")
        try:
            rows.append(compare(pid))
        except Exception as e:                     # keep going with the other patients
            print(f"   skipped: {e}")
    if not rows:
        return
    cols = list(rows[0].keys())
    head = ["patient", "AI mL", "expert mL", "AIMI mL", "Dice AI", "Dice AIMI", "Dice PZ", "Dice central"]
    print("\n" + "  ".join(f"{h:>14}" for h in head))
    for r in rows:
        vals = [r[c] for c in cols[:-1]]
        print("  ".join(f"{('-' if v is None else v)!s:>14}" for v in vals))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"\nSaved {OUT}")
    print("Dice: 1 = perfect overlap; about 0.85-0.9 is typical for whole-gland models.")


if __name__ == "__main__":
    main()
