"""Claude gunner summons / heavy weapons as props, read from the PVF anis with the
project patch NPK layered over the official sprites (all read-only).
  summons.py            -> every group below into output/release_video_v01/props/c_<group>/
  summons.py <group>... -> just those
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import maps as M

GROUPS = {
    "factory": "passiveobject/character/gunner/animation/sparrowfactory/",
    "sparrow": "monster/gunner/robot/sparrow/",
    "rx78": "monster/gunner/robot/rx78_ani/",
    "ez8": "monster/gunner/robot/ez8_ani/",
    "exs": "monster/gunner/robot/exs_ani/",
    "tempester": "monster/gunner/robot/tempesteratani/",
    "g1": "passiveobject/character/gunner/animation/g1/",
    "g2": "passiveobject/character/gunner/animation/g2/",
    "g3": "passiveobject/character/gunner/animation/g3/",
    "g0": "passiveobject/character/gunner/animation/g0/",
    "gatling": "character/gunner/effect/animation/subweapon/gatling/",
    "steyr": "character/gunner/effect/animation/subweapon/steyrheavyrifle/",
    "laser": "character/gunner/effect/animation/subweapon/laserrifleeffect/",
    "laserobj": "passiveobject/character/gunner/animation/laserrifle/",
    "fm31": "character/gunner/effect/animation/subweapon/fm31/",
    "stinger": "character/gunner/effect/animation/subweapon/stinger/",
    "stingerobj": "passiveobject/character/gunner/animation/stinger/",
    "extruder": "character/gunner/effect/animation/extruder/",
    "extruderobj": "passiveobject/character/gunner/animation/extruder/",
    "uranium": "passiveobject/character/gunner/animation/uraniumbomb/",
    "mecabolt": "character/gunner/effect/animation/atmechboltmx/",
}


def main(names):
    listing = subprocess.run(["node", str(M.READER), "list", r"\.ani$"], capture_output=True, text=True, encoding="utf-8").stdout.split("\n")
    packages = M.WB._project_npks("claude", "gunner_at")
    print("patch:", [p.name for p in packages])
    for name in names or GROUPS:
        prefix = GROUPS[name]
        paths = sorted(p for p in listing if p.startswith(prefix) and "/" not in p[len(prefix):])
        if not paths:
            print(name, "no anis under", prefix)
            continue
        entries = [(p[len(prefix):-4], p) for p in paths]
        data = M.render_prop("c_" + name, entries, note=prefix, packages=packages)
        if data:
            print("   patched IMGs:", len(data["patched"]), [p.rsplit("/", 1)[-1] for p in data["patched"]][:12])


if __name__ == "__main__":
    main(sys.argv[1:])
