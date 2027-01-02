"""Ending illustrations of the trio, drawn through the 65535 image CLI (paid, ~$0.2 each).
One recorded request per name; a name that already has a result is never resubmitted.
Usage: gen_illustrations.py [name ...]   (no names = every missing one)
"""
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "output/release_video_v01/illustrations"
CLI = Path(r"C:\Users\A\Desktop\fatfish_game\.agents\skills\65535\scripts\s65535.py")
MODEL = "gpt-image-2.6-sunburst-native"
REFS = [ROOT / "output/Claude_Gunner_v02/parts/raw/claude_a_0.png",
        ROOT / "design/gpt_dragon_slayer_v03/three_view.webp",
        ROOT / "design/fatfish_whale_maid/three_view.webp"]

CAST = (
    "Three recurring characters, keep each design exactly as in its reference image. "
    "Image 1 is CLAUDE: a tall slim elegant young lady with very long straight orange hair, an orange flower hair ornament with a black ribbon, "
    "a cream-white blouse with a high ruffled collar and a short cape with an orange flower emblem, black corset skirt with orange lining; composed, polite, a little prim. "
    "Image 2 is the DRAGON GIRL: a tall calm young dragon woman with very long wavy white hair, pale curved horns, large white dragon wings, a white scaled tail, "
    "a white ruffled dress with knot ornaments, carrying a katana; confident, bold, competitive. "
    "Image 3 is the WHALE MAID: an adult woman with very long wavy deep-blue hair fading to light blue, whale-fin shaped ears, a navy and white maid dress with a white apron "
    "showing a small whale emblem, a blue bow, a whale tail; sleepy, easygoing, loves food. "
)
STYLE = (
    "Polished Japanese anime key visual illustration, clean line art, soft cel shading with warm light, lively and affectionate slice-of-life mood between three close friends, "
    "fantasy RPG world with medieval elf-forest town scenery. Wide 16:9 composition, full scene with background, all three characters fully visible and clearly separated, "
    "correct hands, no text, no letters, no logos, no watermark, no speech bubbles, no frame."
)
SCENES = {
    "end_picnic": "Scene: a sunny picnic under a huge tree outside a forest elf town. The whale maid kneels on the blanket pouring tea with a drowsy smile; "
                  "Claude sits upright holding a teacup with perfect manners while side-eyeing the dragon girl; the dragon girl grins and sneaks a strawberry cake off Claude's plate with her tail. "
                  "A small green goblin peeks enviously from a bush in the corner.",
    "end_victory": "Scene: right after a dungeon battle in a bright forest clearing, golden late-afternoon light. The dragon girl stands on top of a pile of dizzy knocked-out green goblins, "
                   "katana on her shoulder, flashing a proud V sign; Claude beside her brushes dust off her sleeve with a small satisfied smile, a huge ornate hand cannon still smoking at her side; "
                   "the whale maid has fallen asleep sitting against the goblin pile, hugging a small plush whale, a bubble at her nose.",
    "end_market": "Scene: a bustling fantasy town market street at dusk with lanterns. The whale maid happily eats grilled skewers with both hands, cheeks full; "
                  "the dragon girl carries a ridiculous tower of shopping boxes with her arms and tail, looking smug; Claude walks between them reading a very long shopping list with a worried, "
                  "careful expression, one finger raised as if counting. The three walk shoulder to shoulder toward the viewer.",
    "end_selfie": "Scene: night camp by a small campfire under a huge starry sky with a faint aurora, forest silhouettes. Close group shot like a selfie: the dragon girl in the middle hugging the other two "
                  "by the shoulders with a wide fanged grin; Claude on the left smiling gently, slightly flustered, making a small peace sign; the whale maid on the right laughing with eyes closed, "
                  "holding up a roasted fish on a stick. Warm firelight on their faces, upper bodies, heads close together; empty starry sky in the upper third of the picture.",
}


def main(names):
    OUT.mkdir(parents=True, exist_ok=True)
    journal_path = OUT / "journal.json"
    journal = json.loads(journal_path.read_text("utf-8")) if journal_path.exists() else {}
    for name in names or SCENES:
        if name in journal and journal[name].get("exit") == 0:
            print("skip", name)
            continue
        key = name if name not in journal else f"{name}_r{sum(k.startswith(name) for k in journal)}"
        prompt = CAST + SCENES[name] + " " + STYLE
        journal[key] = dict(model=MODEL, size="16:9", resolution="1k", refs=[str(r) for r in REFS], prompt=prompt, started=time.time())
        journal_path.write_text(json.dumps(journal, ensure_ascii=False, indent=1), "utf-8")
        command = [sys.executable, str(CLI), "image", "--model", MODEL, "--prompt", prompt, "--n", "1", "--size", "16:9", "--resolution", "1k",
                   "--background", "opaque", "--quality", "high", "--out", str(OUT), "--name", key, "--timeout", "900"]
        for ref in REFS:
            command += ["--image", str(ref)]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
        journal = json.loads(journal_path.read_text("utf-8"))
        journal[key].update(exit=result.returncode, finished=time.time(), tail=(result.stdout + result.stderr)[-300:] if result.returncode else "")
        journal_path.write_text(json.dumps(journal, ensure_ascii=False, indent=1), "utf-8")
        print(key, "exit", result.returncode, flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
