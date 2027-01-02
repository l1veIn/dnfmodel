"""Render source-pose knockdown drawings using the unchanged common matrix."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import render_gemini_revision_v02 as render
render.OUT=ROOT/'output/gemini_fighter_v03'
render.DESIGN=ROOT/'design/gemini_fighter/revision_v03'
job=json.loads((render.DESIGN/'hit_down_pose_redraw_job.json').read_text('utf-8'))
job.update(replace_frames=[],candidate_label='v03_down_staged')
record=render.render(job,False)
print(json.dumps({k:record[k]for k in ['job','raw_sha256','calibration','applied']}))
