"""Render actual four-drawing v03 idle sheets without procedural micro-motion.

Only the shared sheet transform, explicit uniform anatomy calibration, color
processing and native sampling are performed. Current v02 assets stay intact.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import render_gemini_revision_v02 as renderer

OUT=ROOT/'output/gemini_fighter_v03'
DESIGN=ROOT/'design/gemini_fighter/revision_v03'
renderer.OUT=OUT
renderer.DESIGN=DESIGN


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('job',nargs='?')
    args=parser.parse_args()
    jobs=json.loads((DESIGN/'idle_jobs.json').read_text('utf-8'))['jobs']
    records=[]
    for job in jobs:
        if args.job and job['id']!=args.job: continue
        job['candidate_label']='v03_staged'
        if job['id']=='combat_idle_four' and (OUT/'raw/combat_idle_four_armfix3_composed.png').exists():
            job['raw_path']=str(OUT/'raw/combat_idle_four_armfix3_composed.png')
        # Buff's lowest-left ahoge is complete but touches its mathematical
        # tile's first rows. Recover those same raw pixels with a larger TOP
        # enclosure; keep the exact affine and do not shift/fit the figure.
        # The previous row ends >40raw px away; never extend the bottom into
        # the next row or manufacture pixels beyond the source image.
        if job['id']=='buff_cast_four': job['cell_top_padding_raw_px']=16
        job['replace_frames']=[]  # no native publication before visual/hand checks
        record=renderer.render(job,False)
        record['four_independent_generated_drawings']=True
        record['procedural_micro_used']=False
        record['native_cell_mapping']=job['native_cell_mapping']
        record['native_slots']=job['native_slots']
        renderer.save(OUT/'render_reports'/f"{job['id']}.json",record)
        records.append({'job':job['id'],'raw_sha256':record['raw_sha256'],'calibration':record['calibration']})
    print(json.dumps(records,ensure_ascii=False))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');main()
