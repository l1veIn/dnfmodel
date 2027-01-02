"""Read-only probe. Keep local equipment pixel locations for fitting the hand silhouette."""
import sys,json,os
from pathlib import Path
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parents[1]/'.claude/skills/dnf-character-patch/scripts'))
os.environ['PATCH_ID']=here.name
from kit.source import weapon_archive,place
from kit.config import P
import numpy as np
spec=json.loads((here/'workbench/character_preview.json').read_text('utf8'))
masks={}
for w in spec['weapons']:
    parts=[weapon_archive(w['kind'],l) for l in [*w['layers'],w['middle_layer']]]
    for n,item in json.loads((P.out/'guide-patch.json').read_text('utf8'))['review_frames'].items():
        if 'grip' not in item: continue
        gx,gy=item['grip']
        pix=np.zeros((49,49),dtype=bool)
        for part in parts:
            a=np.array(place(part,int(n)).getchannel('A').crop((gx-24,gy-24,gx+25,gy+25)))
            pix |= a>50
        masks.setdefault(n,[]).append(np.flatnonzero(pix).tolist())
(P.out/'contacts.json').write_text(json.dumps(masks),'utf8')


