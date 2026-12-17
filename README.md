# Interactive AI Enabled Prostate MRI Platform: human-in-the-loop prototype

A small, locally run version of a hospital AI workflow for prostate MRI:

1. **Store** scans in a PACS (Orthanc).
2. **View** T2, ADC and high-b DWI side by side in a radiology viewer (OHIF).
3. **Run AI** prostate zone segmentation (MONAI Label, `prostate_mri_anatomy`) and save the result as DICOM SEG.
4. **Review**: the radiologist accepts, edits or rejects each AI result; decisions are stored in the PACS.
5. **Export** every radiologist-verified segmentation, with its scan, as a training dataset (nnU-Net / MONAI layout).

Built on public, de-identified PROSTATEx data. **Research prototype only, not for clinical use.**

## Architecture

<img width="900" height="827" alt="architecture" src="https://github.com/user-attachments/assets/771f7784-4418-42a6-b9a4-33b0f7a43ad8" />

Read top to bottom. Every step reads from or writes to Orthanc, which holds all scans, segmentations and review labels.

1. **Load data**: download PROSTATEx from NCI Imaging Data Commons and upload it to Orthanc.
2. **Run AI**: `save_ai_seg.py` asks MONAI Label to run `prostate_mri_anatomy` on the T2 scan.
3. **Save AI result**: the output is stored in Orthanc as a DICOM SEG (`AI prostate_mri_anatomy v1`).
4. **Read and edit**: the radiologist views T2, ADC and high-b in OHIF, corrects the outline and saves a corrected copy.
5. **Decide**: accept, edit or reject in the review panel; the decision is stored as labels in Orthanc.
6. **Evaluate**: `compare_expert.py` compares the AI with expert outlines (Dice, volumes).
7. **Export**: `export_verified.py` exports every verified segmentation with its scan as a training dataset.
8. **Retrain** (planned): fine-tune on the export; the new model version is served again from step 2.

| Piece | What it does here |
|---|---|
| **Orthanc** (Docker) | Stores all DICOM: scans, AI segmentations, edited copies, review labels |
| **OHIF** | Viewer: multiparametric display, segmentation editing, export of edits back to Orthanc |
| **MONAI Label** | Serves the pretrained model and the OHIF viewer |
| **`scripts/`** | Glue: run and save AI, record review decisions, compare with experts, export training data |

## Requirements

- macOS, Linux or Windows; tested on a MacBook Air M4 (CPU only, 16 GB+ RAM recommended)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- [Miniconda](https://docs.conda.io/en/latest/miniconda.html) (or any Python 3.11)
- About 5 GB disk (models about 1 GB, 5 patients about 200 MB)

## Install (one time)

Run these one block at a time. 

**1. Download the code and start Orthanc.** Orthanc's page is then at http://localhost:8042 (user and password: `orthanc` / `orthanc`).

```bash
git clone https://github.com/lynnkaram/Interactive-AI-Enabled-Prostate-MRI-Platform.git
cd Interactive-AI-Enabled-Prostate-MRI-Platform
docker compose up -d
```

**2. Create the Python environment.**

```bash
conda create -n monai -c conda-forge --override-channels python=3.11 -y
conda activate monai
pip install -r requirements.txt
```

**3. Download the MONAI Label app.** The model itself downloads the first time the server starts.

```bash
monailabel apps --download --name monaibundle --output ~/monai_apps
```

### Data

To start, try five PROSTATEx patients with expert zone outlines (PROSTATEx-Seg-Zones); ProstateX-0196 also has clinically significant cancer:

```bash
python -c 'from idc_index import IDCClient; IDCClient().download_from_selection(patientId=["ProstateX-0004","ProstateX-0007","ProstateX-0009","ProstateX-0012","ProstateX-0196"], downloadDir="prostate_data")'
```

Then in Orthanc (http://localhost:8042): **Upload**, select the `prostate_data` folder, **Start the upload**. Errors on `.DS_Store` files are harmless.

## Run

Order matters: Orthanc first, then MONAI Label. Every command below is run from inside the repo folder (`docker compose` looks for `docker-compose.yml` there). Orthanc only needs `docker compose up -d` the first time. After that, `docker start orthanc` works from any folder.

**Terminal tab 1: Orthanc and the AI server.**

```bash
cd Interactive-AI-Enabled-Prostate-MRI-Platform
docker compose up -d
conda activate monai
export MONAI_LABEL_DICOMWEB_USERNAME=orthanc
export MONAI_LABEL_DICOMWEB_PASSWORD=orthanc
monailabel start_server --app ~/monai_apps/monaibundle \
  --studies http://localhost:8042/dicom-web \
  --conf models prostate_mri_anatomy
```

Wait for `Uvicorn running on http://0.0.0.0:8000` and leave this tab open.

**Terminal tab 2: the review panel and the scripts.** Open a second tab (**⌘ + T** on a Mac). A new tab starts in your home folder and in the `base` environment, so activate the environment and go back into the repo folder first. Replace the folder name if you cloned it elsewhere.

```bash
conda activate monai
cd Interactive-AI-Enabled-Prostate-MRI-Platform
python scripts/review_panel.py
```

The review panel is then at http://127.0.0.1:8100. The workflow commands below are typed in a tab like this one, with `monai` active and inside the repo folder.

| Address | What |
|---|---|
| http://localhost:8042 | Orthanc: upload/browse studies, see labels |
| http://127.0.0.1:8000/ohif | OHIF viewer |
| http://127.0.0.1:8100 | Review panel |

Stop: `Ctrl + C` in each Terminal tab, then `docker compose stop` (from the repo folder).

## Workflow

**1. Run the AI and save it to the PACS**

```bash
python scripts/save_ai_seg.py ProstateX-0004
```

This runs `prostate_mri_anatomy` on the T2 axial series, converts the result to a DICOM SEG named `AI prostate_mri_anatomy v1` (central gland, peripheral zone) and uploads it to Orthanc. The original AI result is never overwritten.

**2. View T2 + ADC + high-b side by side**

Open the study in OHIF's **Basic Viewer**. Then:

1. Layout → **1 × 3**.
2. Drag in `t2_tse_tra`, the series ending in `_ADC` and the series ending in `CALC_BVAL`.
3. **˅** menu → **Image Slice Sync**, so all three scroll to the same body position.
4. Double-click the AI SEG to show it on T2.

**3. Review and edit**

Open the study in **Segmentation** mode (the review panel has a direct link). To edit, use the brush, eraser and Add Segment tools, then **Export → DICOM SEG → Create new series**, named `Reviewed prostate_mri_anatomy v1 <initials>` (or `Manual <initials>` if drawn from scratch).

**4. Record the decision** in the review panel (http://127.0.0.1:8100), or on the command line:

```bash
python scripts/review.py ProstateX-0004 accept
python scripts/review.py ProstateX-0007 edit   --reviewed "Reviewed prostate_mri_anatomy v1 LK"
python scripts/review.py ProstateX-0012 reject
python scripts/review.py ALL queue
```

To reject and attach a hand-drawn outline in one step, add `--reviewed "Manual LK"` to the reject command.

| Decision | AI series label | Radiologist's series | Used for training |
|---|---|---|---|
| Accept | `ai-accepted` + `verified` | none | AI original |
| Edit | `ai-edited` | `verified` | Corrected copy |
| Reject | `ai-rejected` | `verified` if redrawn | Manual outline; otherwise the study is queued as `needs-annotation` |

Labels are searchable in Orthanc, and every decision is also logged to `results/review_log.csv` (reviewer, time, note).

**5. Compare AI with expert outlines**

```bash
python scripts/compare_expert.py
```

Prints Dice and volumes for each patient and saves them to `results/comparison.csv`.

**6. Export curated annotations for training**

```bash
python scripts/export_verified.py
```

Writes `exports/verified_<date-time>/` containing:
- `imagesTr/`: T2 scans as NIfTI;
- `labelsTr/`: masks, with 0 = background, 1 = central gland, 2 = peripheral zone;
- `dataset.json`: in nnU-Net v2 format;
- `manifest.csv`: where each case came from (source series, decision, reviewer, volumes).

Rejected cases are excluded until an expert redraws them. Train/test splitting is deliberately a separate step.

## Repository layout

```
scripts/
  save_ai_seg.py       run the model, save DICOM SEG to Orthanc
  review.py            accept / edit / reject, stored as Orthanc labels + CSV log
  review_panel.py      web review panel (FastAPI) on top of review.py
  compare_expert.py    AI vs expert SEG: Dice and volumes
  export_verified.py   export verified annotations + scans as a training dataset
docker-compose.yml     Orthanc
requirements.txt       Python packages (tested versions)
```

`results/`, `exports/` and `demo/` are created locally and are not committed (patient-derived data).

## Known limitations

- The live AI overlay in OHIF's MONAI Label mode does not draw on this setup. AI results are therefore saved as DICOM SEG and reviewed in Segmentation mode.
- The model is T2-only and is shown on T2. Overlaying it on DWI would need a check that the diffusion scans are aligned with T2.
- `prostate_mri_anatomy` expects centre-cropped input. It fails on ProstateX-0012 (central gland placed outside the prostate), which the review workflow catches as a rejection.
- Accept/Edit/Reject live in a separate panel, not inside OHIF.
- The local demo uses a shared default password and plain HTTP.

## Data and model credits

- **PROSTATEx**: Litjens G, Debats O, Barentsz J, Karssemeijer N, Huisman H. *ProstateX Challenge data*. The Cancer Imaging Archive, 2017. DOI: [10.7937/K9TCIA.2017.MURS5CL](https://doi.org/10.7937/K9TCIA.2017.MURS5CL). CC BY 3.0.
- **PROSTATEx-Seg-Zones** expert zone outlines (TCIA), and the AIMI prostate segmentations distributed through [NCI Imaging Data Commons](https://portal.imaging.datacommons.cancer.gov/).
- **Model**: `prostate_mri_anatomy` from the [MONAI Model Zoo](https://monai.io/model-zoo.html) (Adams and Bressem, trained on Prostate158).
- Built with [Orthanc](https://www.orthanc-server.com/), [OHIF](https://ohif.org/), [MONAI Label](https://github.com/Project-MONAI/MONAILabel) and [highdicom](https://github.com/ImagingDataCommons/highdicom).

## License

Code: MIT (see `LICENSE`). Data and models keep their own licenses.
