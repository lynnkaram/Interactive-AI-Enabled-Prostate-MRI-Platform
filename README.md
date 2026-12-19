# Interactive AI-Enabled Prostate MRI Platform

A local prototype of a hospital AI workflow for prostate MRI: an AI model segments the prostate, a radiologist reviews and corrects the result in a web viewer, and verified results are exported as training data.

**Research prototype on public PROSTATEx data, not for clinical use.**

<img width="900" height="827" alt="architecture" src="https://github.com/user-attachments/assets/771f7784-4418-42a6-b9a4-33b0f7a43ad8" />

## Install

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (open and running) and [Miniconda](https://docs.conda.io/en/latest/miniconda.html). Tested on macOS (Apple M4, CPU only) and Linux.

```bash
git clone https://github.com/lynnkaram/Interactive-AI-Enabled-Prostate-MRI-Platform.git
cd Interactive-AI-Enabled-Prostate-MRI-Platform
bash install.sh
```

This installs everything, downloads five example PROSTATEx patients from NCI Imaging Data Commons and loads them into the PACS. It takes 10 to 20 minutes.

**Linux:** if Docker needs `sudo`, run `sudo usermod -aG docker $USER` once, then log out and back in.
**Windows:** not tested. Since the installer uses Bash, Windows users may try running it through Git Bash or [WSL2](https://learn.microsoft.com/windows/wsl/install) and following the Linux installation steps. Compatibility has not been verified; with WSL2, the browser tabs may not open automatically, so open the addresses that `start.py` prints.

## Run

```bash
conda activate monai
python start.py
```

Three browser tabs open automatically:

| Tab | Address | Use it to |
|---|---|---|
| **Review panel** | http://127.0.0.1:8100 | Accept, edit or reject each AI result |
| **OHIF viewer** | http://127.0.0.1:8000/ohif/ | Read and correct images |
| **Orthanc** (PACS) | http://localhost:8042 (user and password: `orthanc`) | Browse the downloaded studies, their segmentations and review labels |

Keep this terminal open; **Ctrl + C** stops everything. The first start downloads the AI model and takes a few minutes.

**Where things are saved** (all inside the repo folder, none of it is uploaded to GitHub):

| What | Where |
|---|---|
| Example scans downloaded from NCI Imaging Data Commons | `data/`, and stored in **Orthanc** |
| AI results, Dice table, review log | `results/` |
| Training data exported from verified cases | `exports/` |
| Server output, for troubleshooting | `logs/` |

## Use

Open a second terminal (**⌘ + T** on a Mac) and run `conda activate monai`, then `cd` into the repo folder.

In the steps below, **bold** marks what you click or see on screen, and `code` marks names you type or look for.

**1. Run the AI** on every patient (patients that already have a result are skipped):

```bash
python run_ai.py
```

**2. Read.** In the **Review panel**, click **Open in viewer**. For multiparametric reading, open the study in OHIF's **Basic Viewer**, choose the **1 × 3** layout, drag in the `t2_tse_tra`, `…_ADC` and `…CALC_BVAL` series, and turn on **˅ → Image Slice Sync**. Double-click `AI prostate_mri_anatomy v1` to show the AI outline on T2.

![Reading T2, ADC and high-b side by side with the AI outline](docs/mpmri.gif)

**3. Correct** (if needed). In OHIF's **Segmentation** mode, fix the AI outline with the **Brush** and **Eraser**. To save, click **⋯** next to the segmentation name, then **Download & Export → DICOM SEG** (under *Export*), and name the new series `Reviewed prostate_mri_anatomy v1 <your initials>`.

![Correcting the AI outline and saving it as a new series](docs/edit.gif)

To add a new annotation, for example a lesion the AI does not segment, click **Add Segment**, rename it, draw it with the **Brush**, and export it the same way, naming the series `Manual <your initials>`.

![Adding a new annotation](docs/annotate.gif)

**4. Decide** in the **Review panel**:

| Button | When | Result |
|---|---|---|
| **Accept** | The AI outline is correct | The AI outline becomes training data |
| **Edit** | You corrected it: press **Refresh**, then pick your series under **Corrected series** | Your corrected copy becomes training data |
| **Reject** | The AI outline is unusable | The case is queued for a manual outline |

The [review guide](docs/review_guide.md) explains each case in detail.

![Recording a decision in the review panel](docs/review.gif)

**5. Compare with expert outlines** (Dice and volumes, saved to `results/comparison.csv`):

```bash
python scripts/compare_expert.py
```

**6. Export verified cases as training data** (nnU-Net / MONAI layout, saved to `exports/`):

```bash
python scripts/export_verified.py
```

**Your own data:** in **Orthanc**, click **Upload** and add a study folder, then run `python run_ai.py`. If the T2 series has another name, add `--series "<name>"`.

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
