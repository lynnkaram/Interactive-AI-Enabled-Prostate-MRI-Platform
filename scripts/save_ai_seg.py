"""
save_ai_seg.py - run a MONAI Label model on one patient's series and store the
result in Orthanc as a DICOM SEG, so OHIF can display it.

The AI output is kept unchanged as its own SEG series ("AI <model> v1"), so
radiologist edits can later be saved as a separate series.

Usage (Orthanc and the MONAI Label server must both be running):
    conda activate monai
    python scripts/save_ai_seg.py ProstateX-0004

Options:
    --series t2_tse_tra            series description to run on (default)
    --model prostate_mri_anatomy   MONAI Label model name (default)
"""
import argparse
import datetime
import io
import json
import os
import tempfile

import highdicom as hd
import numpy as np
import pydicom
import requests
import SimpleITK as sitk
from pydicom.sr.codedict import codes

ORTHANC = "http://localhost:8042"
AUTH = ("orthanc", "orthanc")
MONAI = "http://127.0.0.1:8000"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo folder (scripts/..)
OUT_DIR = os.path.join(ROOT, "results")

ANATOMY = hd.sr.CodedConcept("91723000", "SCT", "Anatomical Structure")
PROSTATE = hd.sr.CodedConcept("41216001", "SCT", "Prostate")


# ---------- Orthanc ----------
def find_series(patient_id, description):
    r = requests.post(f"{ORTHANC}/tools/find", auth=AUTH, json={
        "Level": "Series",
        "Query": {"PatientID": patient_id, "SeriesDescription": description},
        "Expand": True,
    })
    r.raise_for_status()
    hits = r.json()
    if not hits:
        raise SystemExit(f"No series '{description}' for {patient_id} in Orthanc.")
    s = hits[0]
    return s["MainDicomTags"]["SeriesInstanceUID"], s["Instances"]


def download_series(instance_ids, folder):
    for i, iid in enumerate(instance_ids):
        r = requests.get(f"{ORTHANC}/instances/{iid}/file", auth=AUTH)
        r.raise_for_status()
        with open(os.path.join(folder, f"{i:04d}.dcm"), "wb") as f:
            f.write(r.content)


def upload(dataset):
    buf = io.BytesIO()
    dataset.save_as(buf)
    r = requests.post(f"{ORTHANC}/instances", auth=AUTH, data=buf.getvalue())
    r.raise_for_status()


# ---------- MONAI Label ----------
def model_labels(model):
    """Return {label value: label name} as the model defines it."""
    info = requests.get(f"{MONAI}/info/").json()
    labels = info["models"][model]["labels"]
    if isinstance(labels, dict):
        if all(str(k).isdigit() for k in labels):      # {"1": "name"}
            out = {int(k): v for k, v in labels.items()}
        else:                                           # {"name": 1}
            out = {int(v): k for k, v in labels.items()}
    else:                                               # ["name", ...]
        out = {i + 1: name for i, name in enumerate(labels)}
    return {k: v for k, v in sorted(out.items()) if k > 0}


def run_model(model, series_uid, save_stem):
    r = requests.post(
        f"{MONAI}/infer/{model}",
        params={"image": series_uid, "output": "image"},
        # Keep the default float output: asking for uint8 here rounds the
        # rescaled labels (0.175 / 0.295 / 0.415) all down to 0.
        files={"params": (None, json.dumps({"result_extension": ".nii.gz"}))},
        timeout=900,
    )
    r.raise_for_status()
    # pick the file ending from the content, not from what we asked for
    ext = ".nrrd" if r.content[:4] == b"NRRD" else ".nii.gz"
    path = save_stem + ext
    with open(path, "wb") as f:
        f.write(r.content)
    return path


# ---------- mask handling ----------
def clean_labels(mask_img, n_labels):
    """Return a uint8 label image with values 0..n.

    The server's raw output can arrive as rescaled floats: label k is stored as
    a + b*k (e.g. 0.175 / 0.295 / 0.415). On some scans the resampling back to
    the original slices also blends neighbouring labels, adding exact half-steps
    (k = 0.5, 1.5 ...) along boundaries. We find the value levels, check they sit
    on an even grid, and map them back to whole labels. Half-steps (boundary
    voxels) go to the higher label. Anything else stops the script so nothing
    wrong is uploaded."""
    arr = sitk.GetArrayFromImage(mask_img)
    if np.issubdtype(arr.dtype, np.integer):
        if arr.max() == 0:
            raise SystemExit("The model returned an all-zero mask (check the server log).")
        out = arr.astype(np.uint8)
    else:
        a = arr.astype(np.float64)
        uniq = np.unique(a)
        group = np.concatenate([[0], np.cumsum(np.diff(uniq) > 1e-3)])   # new group at each real gap
        n_groups = int(group.max()) + 1
        centres = np.array([uniq[group == g].mean() for g in range(n_groups)])
        counts = np.bincount(group[np.searchsorted(uniq, a)].ravel(), minlength=n_groups)

        def stop(why):
            raise SystemExit(f"{why} Value levels {np.round(centres, 4).tolist()} "
                             f"(voxels {counts.tolist()}). Nothing was saved - send this message for checking.")

        if n_groups < 2:
            stop("The mask has only background.")
        if counts.argmax() != 0:
            stop("The lowest value is not the most common one, so it may not be background.")
        step = np.diff(centres).min()
        pos = (centres - centres[0]) / step
        if not np.allclose(pos, np.round(pos), atol=0.05):
            stop("The value levels are not evenly spaced.")
        pos = np.round(pos).astype(int)
        if pos.max() == n_labels:            # clean labels 0..n
            level_to_label = pos
        elif pos.max() == 2 * n_labels:      # labels plus half-step boundary values
            level_to_label = (pos + 1) // 2
            n_half = int(counts[pos % 2 == 1].sum())
            print(f"     note: {n_half} boundary voxels were blended between labels; "
                  "assigned to the higher label.")
        else:
            stop(f"Expected {n_labels + 1} labels (or {2 * n_labels + 1} with half-steps).")
        out = level_to_label[group[np.searchsorted(uniq, a)]].astype(np.uint8)
    img = sitk.GetImageFromArray(out)
    img.CopyInformation(mask_img)
    return img


def build_seg(dicom_files, mask_img, labels, model, series_number=900):
    """Put the mask on the exact grid of the DICOM series and build a DICOM SEG."""
    reader = sitk.ImageSeriesReader()
    reader.SetFileNames(dicom_files)
    ref = reader.Execute()
    on_grid = sitk.Resample(mask_img, ref, sitk.Transform(), sitk.sitkNearestNeighbor, 0, sitk.sitkUInt8)
    pixels = sitk.GetArrayFromImage(on_grid)          # (slices, rows, cols), same order as dicom_files

    present = sorted(int(v) for v in np.unique(pixels) if v > 0)
    if not present:
        raise SystemExit("The AI mask is empty - nothing to save.")
    # SEG segment numbers must run 1, 2, 3 ... with no gaps
    renumber = {old: new for new, old in enumerate(present, start=1)}
    seg_pixels = np.zeros_like(pixels)
    for old, new in renumber.items():
        seg_pixels[pixels == old] = new

    algorithm = hd.AlgorithmIdentificationSequence(
        name=model, version="MONAI Label", family=codes.cid7162.ArtificialIntelligence)
    descriptions = [
        hd.seg.SegmentDescription(
            segment_number=new,
            segment_label=str(labels.get(old, f"label {old}")),
            segmented_property_category=ANATOMY,
            segmented_property_type=PROSTATE,
            algorithm_type=hd.seg.SegmentAlgorithmTypeValues.AUTOMATIC,
            algorithm_identification=algorithm,
        )
        for old, new in renumber.items()
    ]

    sources = [pydicom.dcmread(f) for f in dicom_files]
    seg = hd.seg.Segmentation(
        source_images=sources,
        pixel_array=seg_pixels,
        segmentation_type=hd.seg.SegmentationTypeValues.BINARY,
        segment_descriptions=descriptions,
        series_instance_uid=hd.UID(),
        series_number=series_number,
        sop_instance_uid=hd.UID(),
        instance_number=1,
        manufacturer="MONAI Label",
        manufacturer_model_name=model,
        software_versions="0.8.8",
        device_serial_number="local",
        series_description=f"AI {model} v1",
    )

    voxel_ml = float(np.prod(ref.GetSpacing())) / 1000.0
    summary = {labels.get(old, f"label {old}"): round(int((pixels == old).sum()) * voxel_ml, 1)
               for old in present}
    return seg, summary


# ---------- main ----------
def process(patient_id, series="t2_tse_tra", model="prostate_mri_anatomy"):
    """Run one model on one patient's series and store the result in Orthanc as DICOM SEG."""
    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    stem = os.path.join(OUT_DIR, f"{patient_id}_{model}_{stamp}")

    print(f"1/5 Finding {series} for {patient_id} in Orthanc")
    series_uid, instance_ids = find_series(patient_id, series)

    print("2/5 Reading the model's labels from MONAI Label")
    labels = model_labels(model)
    print("    ", labels)

    print("3/5 Running the model (about 30 s on CPU)")
    mask_path = run_model(model, series_uid, stem + "_raw")
    mask = clean_labels(sitk.ReadImage(mask_path), len(labels))

    print("4/5 Building the DICOM SEG")
    with tempfile.TemporaryDirectory() as tmp:
        download_series(instance_ids, tmp)
        files = sitk.ImageSeriesReader.GetGDCMSeriesFileNames(tmp)
        seg, summary = build_seg(files, mask, labels, model)
    seg.save_as(stem + "_SEG.dcm")

    print("5/5 Uploading to Orthanc")
    upload(seg)

    print("\nDone. Volumes (mL):", summary)
    print("Saved:", mask_path, "and", stem + "_SEG.dcm")
    print("Reload the OHIF page; the new series is 'AI", model, "v1'.")
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("patient_id")
    p.add_argument("--series", default="t2_tse_tra")
    p.add_argument("--model", default="prostate_mri_anatomy")
    a = p.parse_args()
    process(a.patient_id, a.series, a.model)


if __name__ == "__main__":
    main()
