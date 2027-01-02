"""Composite a genuinely repainted hand/cuff crop without moving any pixels."""
from pathlib import Path
import json,hashlib
from PIL import Image,ImageDraw
import numpy as np
ROOT=Path(__file__).resolve().parents[1];O=ROOT/'output/gemini_fighter_v03'
base=Image.open(O/'raw/combat_idle_four.png').convert('RGB')
edit=Image.open(O/'raw/combat_arm_closeup3.png').convert('RGB').resize((140,140),Image.Resampling.LANCZOS)
layer=base.copy();layer.paste(edit,(800,740))
mask=Image.new('L',base.size)
# One manually selected immediate lower-arm/fist/cuff area. The cropped edit
# supplies every replacement pixel; this does not translate/deform a hand.
ImageDraw.Draw(mask).polygon([(845,779),(868,770),(891,772),(912,782),(912,807),(898,822),(889,840),(870,850),(852,840),(844,817)],fill=255)
out=Image.composite(layer,base,mask)
dest=O/'raw/combat_idle_four_armfix3_composed.png';out.save(dest)
a,b,m=np.array(base),np.array(out),np.array(mask)>0
assert np.array_equal(a[~m],b[~m])
report={'source':'raw/combat_idle_four.png','edit':'raw/combat_arm_closeup3.png','output':str(dest.relative_to(ROOT)),
        'source_crop':[800,740,940,880],'method':'Exact inverse of the reference crop; hand/cuff-only selection; no local deformation or motion.',
        'unchanged_outside_edit_mask':True,'changed_pixels':int(np.any(a!=b,2).sum()),'sha256':hashlib.sha256(dest.read_bytes()).hexdigest()}
(O/'combat_armfix3_composition.json').write_text(json.dumps(report,indent=2)+'\n','utf-8')
print(json.dumps(report))
