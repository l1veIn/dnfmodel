"""Prepare controlled A/B/C pose-reference trials; does not submit image calls."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/gemini_neutral_pilot'

COMMON='''Use case: stylized-concept. Production art for a small 2D action game, not a concept redesign.
Image1 is the COMPLETE Gemini character/costume authority. Image2 is ONLY an exact pose-and-coordinate reference grid, not an appearance reference. Repaint its eight figures as the SAME adult Gemini in the same exact locations and scale within the exact same four-column, two-row 16:9 grid. Keep each cell's original blank space; do not enlarge/center figures to fill cells. The cells use ONE COMMON world origin and zoom.

Copy the underlying BODY skeleton, face/eye center, neck, shoulders, pelvis, wrists, palms, knees, ankles and boot contact points exactly from Image2. The source's hair, equipment, skin color, dark facial accessory and clothing are not Gemini's design. Match BODY HEIGHT and limb lengths, ignoring hair, ears, tail and costume silhouette area. Her cat ears/ahoge may extend above the anatomical skull and her long hair/tail may extend behind it; do not shrink the human body to fit these additions. All figures are the same adult body proportions and same head size.

The magenta rings in Image2 are exact fist/palm centers; the tiny cyan dots are exact wrists. Draw the bare hand centered on EACH magenta ring, joined to an anatomically sound forearm through the cyan wrist. The dot/ring/line are measurement guides only and must NOT appear in the final art. Both hand endpoints are mandatory where BOTH are visible; do not move fists toward the head or torso for composition. A single marked visible hand means the other hand is genuinely hidden by the pose: preserve that occlusion rather than inventing a hand. Do not use the weapon's center of mass as a hand position. All weapons remain separate game layers: draw NO weapon.

Read cells left-to-right, top row then bottom row; source game frames are [0,4,9,13,17,19,53,66].
Cell1: relaxed standing three-quarter right; image-left arm lowered, other hand at waist at its mark. Keep both boots planted at their exact positions.
Cell2: combat stance, legs spread; one fist near chest and the forward fist further right at its exact mark. Do not narrow the stance.
Cell3: walking right in a long stride, arms swinging to their exact marked endpoints; torso and head upright and small.
Cell4: the next walking half-cycle as shown, one hand visible; preserve torso height, do not crouch and do not invent the obscured hand.
Cell5: running toward RIGHT, torso leans forward exactly as source, forward/rear fists at their marks, long leg stride at original boot positions. Keep the same adult body length as standing; source head is FORWARD, not lower/shorter to fit the hair.
Cell6: running follow-through, one visible hand, rear foot lifted; preserve source chest-to-hip length and same head size as cell5, no body shortening.
Cell7: standing jab to RIGHT: one bare fist must reach the far-right marked point, the other stays near chest. Do not turn this into a guard stance or shorten the outstretched arm.
Cell8: high forward martial kick, one boot high to image right; exact source torso angle, supporting boot location and both fist marks. Do not lower the kick or hide fists in sleeves.

Preserve Gemini's exact design: adult slim athletic figure; periwinkle-violet LONG wavy hair with pink-lavender ends, cat ears, double curled side buns, ahoge, gold-edged iridescent four-point star hairclip, pink and amber eyes; navy high collar sleeveless cropped bodice, pale star inset; detached WIDE navy bell sleeves with large pale frilled cuffs and gold trim; short asymmetric navy-white ruffled skirt with gold trim, long split violet/navy coat tails with star charms, thick fluffy violet cat tail attached BEHIND pelvis, star thigh garter, white folded calf boots, navy toes and iridescent soles. Preserve all large shapes and avoid changing costume elements between poses. Only tiny chain/frill/star interiors may simplify. The wide sleeve ends behind the bare fist so the wrist and hand remain clear. Hair trails behind motion, stays off arms and hands, and has no original fighter braid or ponytail. Tail is behind body.

Clean cel shading, solid flat colors, crisp dark-violet linework readable at 120 game pixels tall, neither painterly nor chibi. Match the appearance master palette. Keep complete hair, tail, sleeves, hands and boots inside each cell without crossing boundaries. Generous safe margins. Background PERFECTLY FLAT RGB128,128,128 everywhere, with no texture, floor, shadow, text, labels, guide dots, grid lines or effects. Exactly8 figures in4 equal columns and2 equal rows, 16:9 canvas.
'''

def main():
    (OUT/'prompts').mkdir(parents=True,exist_ok=True)
    (OUT/'raw').mkdir(parents=True,exist_ok=True)
    jobs=[]
    for variant,source in [('A','original'),('B','hairless'),('C','neutral')]:
        prompt=OUT/f'prompts/{variant}_basic.txt';prompt.write_text(COMMON,'utf-8')
        jobs.append({'variant':variant,'name':f'{variant}_basic','reference':str(OUT/f'refs/{source}_basic_anchors.png'),'master':str(ROOT/'output/gemini_fighter_v01/parts/raw/gemini_master_0.png'),'prompt':str(prompt),'output':str(OUT/f'raw/{variant}_basic.png'),'frames':[0,4,9,13,17,19,53,66]})
    (OUT/'jobs.json').write_text(json.dumps(jobs,ensure_ascii=False,indent=2),'utf-8')
    print(OUT/'jobs.json')

if __name__=='__main__':main()
