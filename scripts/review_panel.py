"""
review_panel.py - a small web page for radiologist review decisions, kept open
next to OHIF. Each case shows its review state, the AI-vs-expert Dice (if
compare_expert.py has been run), an "Open in viewer" link, and
Accept / Edit / Reject buttons. Underneath it calls review.decide(), the same
code as review.py, so labels and the log are identical.

Run (Orthanc must be running; uses the 'monai' environment, nothing new to install):
    conda activate monai
    python scripts/review_panel.py
Then open http://127.0.0.1:8100
"""
import csv
import os
import sys

import requests
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import review  # noqa: E402  (same folder)

ORTHANC, AUTH = review.ORTHANC, review.AUTH
OHIF = "http://127.0.0.1:8000/ohif/segmentation?StudyInstanceUIDs="
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo folder (scripts/..)
COMPARISON = os.path.join(ROOT, "results", "comparison.csv")
AI_NAME = "AI prostate_mri_anatomy v1"

app = FastAPI()


def dice_table():
    if not os.path.exists(COMPARISON):
        return {}
    with open(COMPARISON) as f:
        return {r["patient"]: r for r in csv.DictReader(f)}


@app.get("/api/cases")
def cases():
    r = requests.post(f"{ORTHANC}/tools/find", auth=AUTH,
                      json={"Level": "Study", "Query": {}, "Expand": True})
    r.raise_for_status()
    dice = dice_table()
    out = []
    for st in r.json():
        pid = st.get("PatientMainDicomTags", {}).get("PatientID", "")
        segs = review.seg_series(pid)
        ai = [s for s in segs if s[1] == AI_NAME]
        if not ai:
            continue                                # only cases the AI has been run on
        ai_labels = ai[0][3]
        decision = next((l.replace("ai-", "") for l in ai_labels if l.startswith("ai-")), "")
        candidates = [s[1] for s in segs if s[1].lower().startswith(("reviewed", "manual", "test"))]
        verified = [s[1] for s in segs if "verified" in s[3]]
        d = dice.get(pid, {})
        out.append({
            "patient": pid,
            "study_uid": st["MainDicomTags"].get("StudyInstanceUID", ""),
            "study_labels": st.get("Labels", []),
            "decision": decision,
            "verified": verified,
            "candidates": candidates,
            "dice_gland": d.get("dice_gland_ai", ""),
            "dice_central": d.get("dice_central_ai", ""),
        })
    return sorted(out, key=lambda c: c["patient"])


class Decision(BaseModel):
    patient: str
    action: str
    reviewed: str | None = None
    note: str = ""
    reviewer: str = ""


@app.post("/api/decide")
def decide(d: Decision):
    try:
        msg = review.decide(d.patient, d.action, d.reviewed or None, d.reviewer or None, d.note)
        return {"ok": True, "message": msg}
    except SystemExit as e:                         # review.py reports problems this way
        return JSONResponse({"ok": False, "message": str(e)}, status_code=400)
    except requests.RequestException as e:
        return JSONResponse({"ok": False, "message": f"Orthanc error: {e}"}, status_code=502)


@app.get("/", response_class=HTMLResponse)
def page():
    return PAGE.replace("__OHIF__", OHIF)


PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Review panel</title>
<style>
 body{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:24px;color:#1c2330;background:#f6f7f9}
 h1{font-size:20px;margin:0 0 4px} .sub{color:#667;margin:0 0 16px;font-size:13px}
 .bar{display:flex;gap:12px;align-items:center;margin-bottom:14px;font-size:14px}
 input,select{font:inherit;padding:5px 7px;border:1px solid #c8ccd4;border-radius:6px}
 table{border-collapse:collapse;width:100%;background:#fff;border-radius:8px;overflow:hidden;font-size:14px}
 th,td{padding:10px 12px;border-bottom:1px solid #eceef2;text-align:left;vertical-align:middle}
 th{background:#eef1f5;font-weight:600;font-size:13px}
 .chip{display:inline-block;padding:2px 8px;border-radius:10px;font-size:12px;margin-right:4px}
 .verified{background:#d8f3e3;color:#1d6b3f} .needs-annotation{background:#fde2cf;color:#9a4b12}
 .none{background:#eceef2;color:#667}
 button{font:inherit;padding:5px 10px;border-radius:6px;border:1px solid transparent;cursor:pointer;margin-right:4px}
 .acc{background:#1d6b3f;color:#fff} .edt{background:#2a5db0;color:#fff} .rej{background:#b23b3b;color:#fff}
 .low{color:#b23b3b;font-weight:600} a{color:#2a5db0}
 #msg{min-height:20px;font-size:13px;margin-top:10px} .row-note{width:180px}
</style></head><body>
<h1>Review panel: prostate_mri_anatomy</h1>
<p class="sub">Decide on each AI segmentation. Accept = correct as is. Edit = you corrected it in OHIF and exported a "Reviewed ..." series. Reject = unusable (optionally pick a "Manual ..." series you drew from scratch).</p>
<div class="bar">Reviewer <input id="reviewer" placeholder="your initials" size="8">
 Show <select id="filter"><option value="all">all cases</option><option value="todo">not reviewed</option>
 <option value="needs-annotation">needs annotation</option><option value="verified">verified</option></select>
 <button onclick="load()">Refresh</button></div>
<table><thead><tr><th>Patient</th><th>Status</th><th>AI decision</th><th>Dice gland / central</th>
<th>Viewer</th><th>Corrected series</th><th>Note</th><th>Decision</th></tr></thead><tbody id="rows"></tbody></table>
<div id="msg"></div>
<script>
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let data=[];
async function load(){
  const r=await fetch('/api/cases'); data=await r.json(); draw();
}
function draw(){
  const f=document.getElementById('filter').value;
  const rows=data.filter(c=>f==='all'||(f==='todo'?!c.decision:c.study_labels.includes(f)));
  document.getElementById('rows').innerHTML=rows.map((c,i)=>{
    const status=c.study_labels.filter(l=>l==='verified'||l==='needs-annotation');
    const chips=status.length?status.map(l=>`<span class="chip ${l}">${esc(l)}</span>`).join(''):'<span class="chip none">not reviewed</span>';
    const dg=c.dice_gland, dc=c.dice_central;
    const dice=dg===''?'-':`<span class="${parseFloat(dg)<0.8?'low':''}">${esc(dg)}</span> / <span class="${parseFloat(dc)<0.8?'low':''}">${esc(dc)}</span>`;
    const opts=['<option value="">-</option>'].concat(c.candidates.map(n=>`<option>${esc(n)}</option>`)).join('');
    return `<tr><td><b>${esc(c.patient)}</b></td><td>${chips}</td><td>${esc(c.decision||'-')}</td><td>${dice}</td>
      <td><a href="__OHIF__${encodeURIComponent(c.study_uid)}" target="_blank">Open in viewer</a></td>
      <td><select id="rev-${i}" data-p="${esc(c.patient)}">${opts}</select></td>
      <td><input class="row-note" id="note-${i}" placeholder="optional"></td>
      <td><button class="acc" onclick="decide(${i},'accept')">Accept</button>
          <button class="edt" onclick="decide(${i},'edit')">Edit</button>
          <button class="rej" onclick="decide(${i},'reject')">Reject</button></td></tr>`;}).join('')
    || '<tr><td colspan="8">No cases match.</td></tr>';
  window._rows=rows;
}
async function decide(i,action){
  const c=window._rows[i], reviewed=document.getElementById('rev-'+i).value, note=document.getElementById('note-'+i).value;
  if(action==='edit'&&!reviewed){show('Edit needs the corrected series: export it from OHIF, press Refresh, then pick it.',true);return;}
  if(!confirm(`${action.toUpperCase()} the AI result for ${c.patient}?`))return;
  const r=await fetch('/api/decide',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({patient:c.patient,action,reviewed,note,reviewer:document.getElementById('reviewer').value})});
  const j=await r.json(); show(j.message,!j.ok); load();
}
function show(t,bad){const m=document.getElementById('msg');m.textContent=t;m.style.color=bad?'#b23b3b':'#1d6b3f';}
document.getElementById('filter').onchange=draw; load();
</script></body></html>"""


if __name__ == "__main__":
    print("Review panel: http://127.0.0.1:8100  (Ctrl + C to stop)")
    uvicorn.run(app, host="127.0.0.1", port=8100, log_level="warning")
