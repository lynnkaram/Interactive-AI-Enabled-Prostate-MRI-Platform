# Review guide: accept, edit, reject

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

