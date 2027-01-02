"""Record per-clip scale goals using the kit's cross-sheet area measurement."""
import json
import os
from pathlib import Path
import sys

import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
os.environ['PATCH_ID']='gemini_fighter'
sys.path.insert(0,str(ROOT/'.claude/skills/dnf-character-patch/scripts'))
from kit.config import P
from kit.source import native_world

def main():
    areas={}
    reports={}
    for clip in P.clips():
        report=json.loads((P.out/'clips'/clip['id']/'selection.json').read_text('utf-8'))
        reports[clip['id']]=report
        for row in report['frames']:
            slot=row['slot'];sheet=str(row['video_frame']).split(':')[0]
            new=np.array(Image.open(P.out/f'native_frames/{slot:04d}.png').getchannel('A'))>128
            old=np.array(native_world(slot).getchannel('A'))>128
            areas.setdefault(sheet,[]).append(float(new.sum()/old.sum()))
    middle=float(np.median([np.median(v) for v in areas.values()]))
    factors={k:float(np.sqrt(middle/np.median(v))) for k,v in areas.items()}
    goals={};records={}
    for clip in P.clips():
        report=reports[clip['id']]
        sheet=str(report['frames'][0]['video_frame']).split(':')[0]
        factor=factors[sheet]
        if abs(1/factor-1)<=.06:continue
        ratios=[]
        for row in report['frames']:
            im=Image.open(P.out/'clips'/clip['id']/f"hd/{row['slot']:04d}.png")
            b=im.getchannel('A').getbbox();old=native_world(row['slot']).getbbox()
            ratios.append((b[3]-b[1])*report['window'][2]*row['scale']/im.width/(old[3]-old[1]))
        ratio=float(np.median(ratios))
        goals[clip['id']]=round(ratio*factor,6)
        records[clip['id']]={'sheet':sheet,'uncorrected_ratio':ratio,'factor':factor,'target':goals[clip['id']]}
    (P.run/'clip_scales.json').write_text(json.dumps(goals,indent=2),'utf-8')
    (P.out/'parts/size_normalization.json').write_text(json.dumps(records,indent=2),'utf-8')
    print(json.dumps(records,indent=2))

if __name__=='__main__':main()
