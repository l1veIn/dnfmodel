"""Offline isolated child. Apply a proposed timeline via the user's new-craft kit. Never adopts frames."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys


def read_only_except(out):
    def check(event, args):
        if event.startswith("socket.") and event in ("socket.connect", "socket.bind", "socket.getaddrinfo"):
            raise PermissionError("offline")
        if event == "open" and ((args[2] or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
            paths = args[:1]
        elif event == "os.rename":
            paths = args[:2]
        elif event in ("os.remove", "os.rmdir", "os.mkdir", "os.link", "os.symlink", "os.chmod", "os.utime"):
            paths = args[:1]
        else:
            return
        for path in paths:
            if isinstance(path, int):
                continue
            target = Path(os.fsdecode(path)).resolve()
            if event == "os.mkdir" and target.is_dir():
                continue
            if not target.is_relative_to(out):
                raise PermissionError(f"离线候选不能写入 {target}")
    sys.addaudithook(check)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def inspect(root, out):
    config = json.loads((out / "request.json").read_text("utf8"))
    item = json.loads(Path(config["proposal"]).read_text("utf8"))
    role_name, times = item["project"], config["times"]
    read_only_except(out)
    os.environ.update(XGY_ROLE=role_name, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
                      CUDA_VISIBLE_DEVICES="", NUMEXPR_NUM_THREADS="1")
    sys.path[:0] = [str(root / "引擎"), str(root / "引擎" / "打包")]
    import numpy as np
    import scipy.ndimage as nd
    from PIL import Image, ImageDraw
    import ctx
    import kitlink
    import land
    import landing

    loader = kitlink._load
    kitlink._load = lambda job, ident, extra, root: loader(job, ident, extra, out / "config")
    import front
    from common import overlay, pts

    task = Path(item["task"])
    m = json.loads(task.read_text("utf-8-sig"))
    if ctx.task(ctx.seg(item["stage"])) != m or ctx.NAME != m["role"] or sha(task) != item["task_sha"]:
        raise ValueError("当前工具包的任务不一致")
    if not all(0 < t < item["frames"]-1 for t in times):
        raise ValueError("三时点取样不能缺相邻帧")
    body = landing.role()
    body.retime = True
    land.retime = lambda *args: times
    ids, pieces, native, offset, _ = land.land(body, m, item["video"])
    if list(ids) != [x["slot"] for x in item["rows"]] or len(set(ids)) != len(ids):
        raise ValueError("格位顺序不符或有重复格")
    frames, _, _ = land.finish(body, m, ids, pieces, native, land.heads(body, ids, m))
    kinds = [overlay.default] + [k for k in overlay.weapons if k != overlay.default]
    seq = {i:(i, 0, 0) for i in ids}
    aliases = ctx.SEGS.get("沿用", ctx.JOB.get("沿用", {}))
    for i, (source, dx, dy) in aliases.items():
        if source in seq and int(i) not in seq:
            seq[int(i)] = (source, dx, dy)
    original = root / "工作区" / "原版" / ctx.JOB["职业"] / "frames"
    metrics, proofs = {}, {}
    for slot, (source, dx, dy) in sorted(seq.items()):
        nat = Image.open(original / f"{slot:04d}.png").convert("RGBA")
        raw = Image.fromarray(frames[source])
        figure = Image.new("RGBA", (500, 500))
        figure.paste(raw, (int(dx)-100, int(dy)-100))
        if np.count_nonzero(np.asarray(raw)[..., 3]) != np.count_nonzero(np.asarray(figure)[..., 3]):
            raise ValueError(f"格位 {slot} 超出原版画布")
        layer = front.front_image(slot, figure)
        grips = [[int(a),int(b)] for a,b in pts(slot)]
        stat = metrics[slot] = dict(source=source, alias_shift=[dx, dy], handles=grips, front=layer is not None,
                                    original=nat.getbbox(), body=figure.getbbox(), weapons={})
        old = np.asarray(nat)[...,3] > 0
        new = np.asarray(figure)[...,3] > 0
        holes = nd.binary_fill_holes(new) & ~new
        stat["closed_holes"] = int(holes.sum())
        stat["body_components"] = int(nd.label(new, np.ones((3,3)))[1])
        panel = []
        for kind in kinds:
            row = overlay.weapons[kind]
            names = [name for name, _ in front.back_layers(row)] + front.top_layers(row)
            weapon = np.zeros_like(old)
            for name in names:
                weapon |= np.asarray(overlay.weapon_layer(kind, name, slot))[..., 3] > 0
            labels, _ = nd.label(weapon, np.ones((3,3)))
            loose = []
            for index, (ys,xs) in enumerate(nd.find_objects(labels), 1):
                region = np.s_[max(ys.start-1,0):ys.stop+1, max(xs.start-1,0):xs.stop+1]
                part = labels[region] == index
                if part.sum() < 4:
                    continue
                contact = nd.binary_dilation(part, np.ones((3,3)))
                if (contact & old[region]).any() and not (contact & new[region]).any():
                    loose.append([xs.start,ys.start,xs.stop,ys.stop])
            def dist(mask, x, y):
                yy,xx = np.where(mask[max(0,y-13):y+14,max(0,x-13):x+14])
                return round(float(np.hypot(xx-min(13,x), yy-min(13,y)).min()),2) if len(xx) else None
            contacts = [dict(point=[x,y], original=dist(old&weapon,x,y), current=dist(new&weapon,x,y)) for x,y in grips]
            before = overlay.compose(nat,slot,"native",kind)
            plain = front.compose(figure,slot,kind,None)
            dressed = front.compose(figure,slot,kind,layer)
            def visible(img, base):
                return int((weapon & (np.asarray(img) != np.asarray(base)).any(axis=2)).sum())
            counts = [visible(before,nat), visible(plain,figure), visible(dressed,figure)]
            notes = []
            if loose:
                notes.append("原本相连的装备块出现间隙")
            if any(p["original"] is not None and (p["current"] is None or p["current"] > p["original"]+2)
                   for p in contacts):
                notes.append("复核握心与近远手")
            if max(counts[0],counts[2]) < 8:
                notes.append("核对原版空槽或近乎完全遮挡")
            if counts[2] < 0.75*counts[0] or counts[1]-counts[2] > 0.25*counts[1]:
                notes.append("成品可见装备减少，核对衣摆和手柄")
            if counts[2] > 1.35*counts[0]+4:
                notes.append("装备露出增加，核对后层与前景登记")
            stat["weapons"][kind] = dict(lost=loose, contact=contacts, visible=counts, inspect=notes)
            panel.append([before, figure, plain, dressed])
        # Keep all actual weapon pixels in view. Also render the true game size, not just zooms.
        boxes = [im.getbbox() for row in panel for im in row if im.getbbox()]
        box = (min(b[0] for b in boxes)-4, min(b[1] for b in boxes)-4,
               max(b[2] for b in boxes)+4, max(b[3] for b in boxes)+4)
        w,h = max(110,box[2]-box[0]), box[3]-box[1]
        width = max(4*w, 4*96*len(grips))
        canvas = Image.new("RGB", (width, (h+96*len(grips)+20)*len(panel)), "#282c31")
        draw = ImageDraw.Draw(canvas)
        for j, views in enumerate(panel):
            y = j * (h+96*len(grips)+20)
            for x, (im,title) in enumerate(zip(views,("DNF","BODY","NO FRONT","FRONT"))):
                patch = im.crop(box)
                canvas.paste(patch, (x*w,y+20),patch)
                draw.text((x*w+2,y+2), f"{slot}/{j+1} {title}",fill="white")
                for idx, (u,v) in enumerate(grips):
                    hand = im.crop((u-24,v-24,u+24,v+24)).resize((96,96), Image.Resampling.NEAREST)
                    canvas.paste(hand,(x*w,y+20+h+idx*96),hand)
        path = out / f"{slot:04d}.png"
        canvas.save(path, compress_level=2)
        proofs[path.name] = sha(path)
    record = dict(id=item["id"], revision=config["revision"], order=list(ids), times=times,
                  xy=[int(offset[1]), int(offset[0])], weapons=kinds, metrics=metrics, boards=proofs,
                  manual="叠装为工具包落格候选。触柄、脚底、造型、跨段及最终配色须复看。未写入工程。")
    (out / "gear.json").write_text(json.dumps(record,ensure_ascii=False,indent=2), "utf-8")


if __name__ == "__main__":
    inspect(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True))
