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

The review panel keeps tab 2 busy, so open a **third** tab (**⌘ + T**). As with every new tab, first activate the environment and go into the repo folder:

```bash
conda activate monai
cd Interactive-AI-Enabled-Prostate-MRI-Platform
python scripts/save_ai_seg.py ProstateX-0004
```

This runs `prostate_mri_anatomy` on the T2 axial series, converts the result to a DICOM SEG named `AI prostate_mri_anatomy v1` (central gland, peripheral zone) and uploads it to Orthanc. The original AI result is never overwritten. Use the same third tab for the commands in the steps below.

**2. View T2 + ADC + high-b side by side**

Open the study in OHIF's **Basic Viewer**. Then:

1. Layout → **1 × 3**.
2. Drag in `t2_tse_tra`, the series ending in `_ADC` and the series ending in `CALC_BVAL`.
3. **˅** menu → **Image Slice Sync**, so all three scroll to the same body position.
4. Double-click the AI SEG to show it on T2.

**3. Review and edit**

Open the study in **Segmentation** mode (the review panel has a direct link). To edit, use the brush, eraser and Add Segment tools, then **Export → DICOM SEG → Create new series**, named `Reviewed prostate_mri_anatomy v1 <initials>` (or `Manual <initials>` if drawn from scratch).

**4. Record the decision**

Every AI result needs a decision from the radiologist. Decisions are made in the review panel (http://127.0.0.1:8100) or, equivalently, on the command line. Either way, they are stored as **labels in Orthanc**, so they stay with the images and can be searched, and each one is also written to `results/review_log.csv` (patient, decision, reviewer, time, note).

**What the panel shows.** One row per patient that has an AI result, with:

- **Status**: `not reviewed`, `verified` or `needs-annotation`
- **AI decision**: `accepted`, `edited`, `rejected` or `-`
- **Dice gland / central**: agreement with the expert outline, where one exists (red when low)
- **Open in viewer**: opens the case in OHIF Segmentation mode
- **Corrected series**: a dropdown listing your corrected or hand-drawn copies for that patient
- **Note**: optional free text saved with the decision
- **Accept / Edit / Reject** buttons

Type your initials in the **Reviewer** box at the top first, so every decision records who made it.

**Before any decision**, a new AI result has no labels and its row shows `not reviewed`. Nothing is used for training yet.

**Accept: the AI outline is correct as it is.**

1. Click **Open in viewer** and check the outline on every slice.
2. If it is correct, click **Accept**.
3. The AI series gets the labels `ai-accepted` and `verified`, and the study is labelled `verified`.
4. The AI original is now the training label for this case.

**Edit: the AI outline is mostly right but needs fixing.**

1. Click **Open in viewer**. In OHIF Segmentation mode, load the `AI prostate_mri_anatomy v1` segmentation.
2. Correct it with the **brush** (add) and **eraser** (remove) tools, or **Add Segment** to draw a new region.
3. Save it as a new series: **Export → DICOM SEG → Create new series**, named `Reviewed prostate_mri_anatomy v1 <your initials>`. The name must start with `Reviewed`, otherwise the panel will not list it. The AI original is never overwritten.
4. Back in the panel, press **Refresh**. Your corrected copy now appears in that row's **Corrected series** dropdown.
5. Select it and click **Edit**.
6. The AI series gets `ai-edited`, your corrected copy gets `verified`, and the study is labelled `verified`.
7. Your corrected copy is now the training label; the AI original is kept for comparison.

If you click **Edit** without choosing a corrected series, the panel refuses with *"Edit needs the corrected series…"*. Nothing is changed; export the corrected copy first, then try again.

**Reject: the AI outline is unusable.**

Click **Reject**. The AI series gets `ai-rejected`. There are then two possibilities:

- **No replacement drawn yet** (the usual case): the study is labelled `needs-annotation`. It is not used for training, but it is kept, because the cases the AI gets wrong are the most valuable ones to annotate. Find all of them with `python scripts/review.py ALL queue`, or with the `needs-annotation` label in Orthanc.
- **Replacement drawn by hand**: draw the outline from scratch in OHIF (**Add Segment**), export it as a new series named `Manual <your initials>`, press **Refresh**, select it in the **Corrected series** dropdown, and click **Reject** again. Your manual outline gets `verified`, the study changes from `needs-annotation` to `verified`, and the manual outline becomes the training label.

**Changing your mind.** You can make a new decision on any case at any time, for example accepting a case you rejected earlier, or rejecting again once a manual outline exists. The new decision replaces the old one: the previous decision labels are removed first, so a case never carries two decisions. The log keeps the full history.

**Summary**

| Decision | AI series label | Radiologist's series | Study label | Used for training |
|---|---|---|---|---|
| Accept | `ai-accepted`, `verified` | none | `verified` | AI original |
| Edit | `ai-edited` | `verified` | `verified` | Corrected copy |
| Reject, nothing drawn | `ai-rejected` | none | `needs-annotation` | Nothing yet (queued) |
| Reject, redrawn by hand | `ai-rejected` | `verified` | `verified` | Manual outline |

Only series labelled `verified` are exported in step 6.

**Command-line equivalents.** These do exactly what the buttons do:

```bash
python scripts/review.py ProstateX-0004 status
python scripts/review.py ProstateX-0004 accept --reviewer LK
python scripts/review.py ProstateX-0007 edit --reviewed "Reviewed prostate_mri_anatomy v1 LK" --reviewer LK
python scripts/review.py ProstateX-0012 reject --reviewer LK --note "central gland outside prostate"
python scripts/review.py ProstateX-0012 reject --reviewed "Manual LK" --reviewer LK
python scripts/review.py ALL queue
```

`status` shows a case's current labels, the first `reject` queues the case for annotation, the second attaches a hand-drawn outline, and `ALL queue` lists every case waiting for annotation.

**5. Compare AI with expert outlines**

Run this in the third tab from step 1:

```bash
python scripts/compare_expert.py
```

This prints Dice and volumes for each patient and saves them to `results/comparison.csv`.

**6. Export curated annotations for training**

In the same tab:

```bash
python scripts/export_verified.py
```
This writes `exports/verified_<date-time>/` containing:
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
- No cancer-detection model or fine-tuning run is included yet; both are planned for future development.

With more time, these are the natural next steps: Accept/Edit/Reject buttons built into OHIF as an extension, matching the training-time preprocessing (centre cropping) to fix failures like ProstateX-0012, a lesion model on T2, ADC and high-b (e.g. the Prostate158 lesion model), and a fine-tuning run on the exported verified cases. Production use would also need proper authentication, HTTPS and a GPU inference server.

## Data and model credits

- **PROSTATEx**: Litjens G, Debats O, Barentsz J, Karssemeijer N, Huisman H. *ProstateX Challenge data*. The Cancer Imaging Archive, 2017. DOI: [10.7937/K9TCIA.2017.MURS5CL](https://doi.org/10.7937/K9TCIA.2017.MURS5CL). CC BY 3.0.
- **PROSTATEx-Seg-Zones** expert zone outlines (TCIA), and the AIMI prostate segmentations distributed through [NCI Imaging Data Commons](https://portal.imaging.datacommons.cancer.gov/).
- **Model**: `prostate_mri_anatomy` from the [MONAI Model Zoo](https://monai.io/model-zoo.html) (Adams and Bressem, trained on Prostate158).
- Built with [Orthanc](https://www.orthanc-server.com/), [OHIF](https://ohif.org/), [MONAI Label](https://github.com/Project-MONAI/MONAILabel) and [highdicom](https://github.com/ImagingDataCommons/highdicom).

## License

Code: MIT (see `LICENSE`). Data and models keep their own licenses.
