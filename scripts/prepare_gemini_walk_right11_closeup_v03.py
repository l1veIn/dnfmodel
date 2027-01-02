"""One right-forearm crop for tool11. Prepare references only, no generation."""
from pathlib import Path
import hashlib,json,sys
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import prepare_gemini_neutral_refs as source
import render_gemini_pilot as weapon
OUT=ROOT/'output/gemini_fighter_v03/walk_closeup_reports/right11_refs'
CROP=(252,306,280,334)
SIZE=(1536,1536)
SCALE=1536/28

def rel(p):return p.relative_to(ROOT).as_posix()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def point(p):return [(p[0]-CROP[0])*SCALE,(p[1]-CROP[1])*SCALE]
def export(im,path):
    tile=Image.new('RGBA',(28,28),(128,128,128,255))
    tile.alpha_composite(im.crop(CROP))
    tile.convert('RGB').resize(SIZE,Image.Resampling.NEAREST).save(path)
    return {'path':rel(path),'sha256':sha(path)}

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    native=ROOT/'output/gemini_fighter_v02/native_frames/0011.png'
    target=export(Image.open(native).convert('RGBA'),OUT/'target.png')
    page=Image.open(OUT/'target.png').convert('RGB')
    pen=ImageDraw.Draw(page)
    p,w=point((263,323)),point((261,318))
    pen.line((tuple(w),tuple(p)),fill=(0,235,255),width=6)
    pen.ellipse((p[0]-40,p[1]-40,p[0]+40,p[1]+40),outline=(255,0,255),width=9)
    pen.ellipse((w[0]-20,w[1]-20,w[0]+20,w[1]+20),fill=(0,235,255))
    marked=OUT/'target_marked.png';page.save(marked)
    neutral=source.neutral(11)[0]
    for layer in weapon.WEAPON_ROWS['tonfa']['layers']:
        neutral.alpha_composite(weapon.weapon_world('tonfa',layer,11))
    direction=export(neutral,OUT/'source_neutral_tonfa.png')
    prompt=f'''Edit Image 1: a SINGLE right forearm/cuff/hand closeup of Gemini, tool11. There is ONLY ONE hand in this edit. Image 2 is the SAME crop with exact original targets: magenta ring is the PALM/FIST center, cyan dot is the WRIST. Image 3 shows the exact original gray arm and real tonfa for forearm direction and grip perspective only; do not draw the weapon.

MOVE THE ENTIRE EXISTING RIGHT FIST AND WRIST LEFT by 5 native pixels, approximately 274 pixels in this 1536x1536 image, and UP by about 1 to 2 native pixels (55 to110 image pixels). The current fist center is approximately image({point((268,324))[0]:.1f},{point((268,324))[1]:.1f}). Its final closed-fist center must be image({p[0]:.1f},{p[1]:.1f}), original world(263,323). Its final wrist must be image({w[0]:.1f},{w[1]:.1f}), original world(261,318). The magenta ring is the center of the SMALL CLOSED BARE FIST, never the cuff opening. Keep its source wrist-to-fist down-right direction.

Actually relocate this fist; do not leave it at its old rightward position. Redraw the connected lower forearm and sleeve cuff opening so that the wrist is continuous with the existing sleeve/elbow. Close the fingers naturally into one compact fist with one thumb. Erase/replace the old fist and incorrect cuff pixels locally with the proper adjacent Gemini sleeve/garment/background. Never leave a second hand, old fingers, floating skin, extra wrist, or an old cuff opening after the move.

Preserve the surrounding Gemini torso, exposed midriff, bodice, skirt, trim, actual thigh/leg pixels, hair and background. Same crop, position, scale and 1536x1536 canvas; no body redraw or recentering. No weapon, glove, guide rings/dots/lines, text, effects or shadows. Output a clean edit of Image 1 on RGB128 gray. The reference markings must NOT appear in the result.
'''
    pp=OUT/'prompt.txt';pp.write_text(prompt,'utf-8')
    job={'id':'walk_right11_closeup','frames':[11],'native_slots':[11],'reference_size':list(SIZE),'crop':list(CROP),
         'cols':1,'rows':1,'uniform_scale':SCALE,'reference_order':['target','target_marked','source_neutral_tonfa'],
         'reference_edit_target':target['path'],'reference_marked_target':rel(marked),'reference_wrist_direction':direction['path'],
         'prompt':rel(pp),'expected_visible_hand_count':1,'source_landmarks':[{'frame':11,'hands':[{'id':'image_right','fist_or_palm_center':[263,323],'wrist_center':[261,318]}]}],
         'native_input':{'path':rel(native),'sha256':sha(native)},'paid_calls':0,'native_writes':False}
    (OUT/'job.json').write_text(json.dumps(job,ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps({'job':rel(OUT/'job.json'),'crop':list(CROP),'paid_calls':0}))

if __name__=='__main__':main()
