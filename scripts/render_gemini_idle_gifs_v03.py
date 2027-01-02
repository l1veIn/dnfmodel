"""Refresh comparison GIF timing without rewriting prepared/native art."""
import json,sys
from pathlib import Path
from PIL import Image
R=Path(__file__).resolve().parents[1];sys.path.insert(0,str(R/'scripts'))
import compose_gemini_idle_v03 as c
jobs=c.read(c.DESIGN/'idle_jobs.json')['jobs']
for j in jobs:
    images={f:Image.open(c.OUT/'native_frames'/f'{f:04d}.png').convert('RGBA')for f in j['native_slots']}
    for kind in ['none','tonfa','boxglove']:c.gif_compare(j,images,kind)
c.save(c.OUT/'preview_timing.json',{'preview_fps':10,'preview_frame_duration_ms':100,
       'source':'scripts/workbench/static/app.js chooseUnit default',
       'combat_clip_authored_fps':8.3333,'buff_clip_authored_fps':None,
       'in_game_ani_timing_verified':False,'combat_native_cell_mapping':[0,1,2,3,0],
       'combat_loop_boundary_repeats_drawing0':True,
       'note':'Four separately painted keys mapped to five fixed engine slots; slots8 and4 share the resting key. The comparison timing is estimated review timing, not recovered game ANI.'})
print('Refreshed6 GIFs at10fps; no PNG/native changes.')
