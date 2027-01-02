"""Crop the painted arm for a focused bitmap edit, retaining one exact affine."""
from pathlib import Path
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parents[1];O=ROOT/'output/gemini_fighter_v03'
box=(800,740,940,880)
im=Image.open(O/'raw/combat_idle_four.png').convert('RGB').crop(box).resize((1536,1536),Image.Resampling.LANCZOS)
folder=O/'refs/combat_arm_closeup';folder.mkdir(parents=True,exist_ok=True)
im.save(folder/'target.png')
q=1254/2/165;s=.8167202572;tx=42.6655948553;ty=72.9316720257
def p(x,y):return ((627+q*((x-tx)/s-180)-box[0])*1536/140,(627+q*((y-ty)/s-235)-box[1])*1536/140)
f=p(244,301);w=p(240,304);d=ImageDraw.Draw(im)
d.line((f,w),fill=(0,245,255),width=10)
d.ellipse((f[0]-68,f[1]-60,f[0]+68,f[1]+60),outline=(255,0,235),width=10)
d.ellipse((w[0]-16,w[1]-16,w[0]+16,w[1]+16),fill=(0,245,255))
im.save(folder/'target_marked.png')
prompt='''Edit the cropped character arm in Image 1. This is a small precision hand repositioning. Image 2 is the exact same crop with the desired final fist center inside the magenta oval and wrist at the cyan dot. The old fist is visibly above and to the right of the magenta oval. Remove that old fist and redraw a SMALL COMPACT closed fist centered INSIDE the oval, lower and leftward. The new fist must be horizontal/diagonal and flatter on its top, rather than a tall round vertical bulge. Redraw the short wrist connection and cuff opening naturally to reach the cyan dot; keep the same elbow. Restore the dark bodice/hair background where the old fist used to protrude. Keep the rest of the picture and the entire arm's overall appearance unchanged, with the same lighting, linework, fabric, gold trim and skin color. Preserve chest, chin, shoulder, hair and the rest of sleeve. No guide marks, text, symbols or weapon. Output the identical square crop, with the same zoom and placement. Only the fist/wrist and immediate cuff should change.'''
(ROOT/'design/gemini_fighter/revision_v03/prompts/combat_arm_closeup3.txt').write_text(prompt,'utf-8')
print(folder)
