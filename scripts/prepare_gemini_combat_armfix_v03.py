"""Annotate the same painted sheet with independently checked wrist targets."""
from pathlib import Path
import json
from PIL import Image, ImageDraw
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/gemini_fighter_v03'
im=Image.open(OUT/'raw/combat_idle_four.png').convert('RGB')
cal=json.loads((ROOT/'design/gemini_fighter/revision_v03/calibration.json').read_text('utf-8'))
print(json.dumps(cal))
# Inverse shared anatomy calibration from independently measured face and soles.
s=.8167202572;tx=42.6655948553;ty=72.9316720257
q=im.width/2/165
def pt(x,y):return (im.width/2+q*((x-tx)/s-180),im.height/2+q*((y-ty)/s-235))
draw=ImageDraw.Draw(im)
p=pt(244,301);w=pt(240,304)
draw.line((p,w),fill=(0,245,255),width=2)
draw.ellipse((p[0]-7,p[1]-7,p[0]+7,p[1]+7),outline=(255,0,235),width=2)
draw.ellipse((w[0]-3,w[1]-3,w[0]+3,w[1]+3),fill=(0,245,255))
dest=OUT/'refs/combat_idle_four/local_arm_target.png';dest.parent.mkdir(parents=True,exist_ok=True);im.save(dest)
prompt='''Edit Image 1 with a very small local correction to ONLY the image-left clenched fist, wrist and immediate cuff on the BOTTOM-RIGHT figure. Image 2 is the EXACT same painting with the corrected destination marked directly on that figure: magenta ring = compact fist center, cyan dot = wrist center. The corrected fist is slightly lower and to the left; its upper knuckle silhouette must be lowered rather than a raised vertical round skin cap. The wrist runs diagonally up/right into the compact clenched fist, naturally connected to its existing sleeve. Keep a small compact closed fist, no tall protruding skin and no extra hand. Do not change the other arm.

Preserve the other THREE figures completely. On the bottom-right figure preserve face, chin, hair, ears, shoulders, torso, elbow, costume, legs, feet, pose, size and placement exactly. Only paint the small left hand/lower wrist/cuff area necessary to join the marked position. Keep the existing 2x2 square sheet, same gray background, identical spacing and scale. Do not add weapons, guide marks or text. This is a precision production correction, not a fresh character redraw.'''
p=ROOT/'design/gemini_fighter/revision_v03/prompts/combat_armfix2.txt';p.write_text(prompt,'utf-8')
print(dest)
