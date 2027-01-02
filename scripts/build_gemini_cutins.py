"""Collect existing Gemini video jobs and build green-keyed female cutin overlays.

This module has no submission, installation, or game-launch operation. Rebuilds
are deterministic from the retained paid videos and official read-only metadata.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import av
import numpy as np
from PIL import Image, ImageDraw, ImageOps
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from dnf_resources import ImgArchive, read_npk, write_v2
from gunner_props_build import write_shared_npk
from hero_cutin_video import collect, playback_stream
from survey_gunner_effects import reader

OUT = ROOT / 'output/gemini_cutins_v01'
CONFIG = ROOT / 'design/gemini_fighter/cutin_videos.json'
OFFICIAL = Path('C:/WeGameApps/地下城与勇士：创新世纪/ImagePacks2/sprite_character_fighter_effect_cutin.NPK')
FAMILIES = {
    'nenmaster': ['fighter_nenmaster_neo'],
    'striker': ['fighter_striker_neo'],
    'streetfighter': ['fighter_streetfighter_neo'],
    'grappler': ['grappler_neo', '(18)grappler_neo', 'fighter_grappler_neo_lexy', 'fighter_grappler_neo_lucy'],
}


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def geometry(frame):
    if 'link' in frame:
        return {'link': frame['link']}
    return {
        'x': frame['x'], 'y': frame['y'],
        'canvas_width': frame.get('cw', frame.get('canvas_width')),
        'canvas_height': frame.get('ch', frame.get('canvas_height')),
    }


def size(frame):
    return frame.get('w', frame.get('width')), frame.get('h', frame.get('height'))


def green_key(image):
    """Key connected strong green, with edge-only despill, preserving purple.

    Opaque foreground pixels with G <= max(R,B)+12 are byte-preserved. Keying
    never rotates the hue or desaturates the opaque purple costume/hair.
    """
    rgb = np.asarray(image.convert('RGB')).astype(np.float32)
    r, g, b = rgb.transpose(2, 0, 1)
    dominance = g - np.maximum(r, b)
    candidate = dominance > 12
    seeds = np.zeros(candidate.shape, bool)
    seeds[0] = candidate[0]; seeds[-1] = candidate[-1]
    seeds[:, 0] |= candidate[:, 0]; seeds[:, -1] |= candidate[:, -1]
    connected = ndimage.binary_propagation(seeds, mask=candidate)
    # Tight enclosed holes between fingers/arms are the same pure key color.
    connected |= dominance > 25
    transition = np.clip((dominance - 12) / 175, 0, 1)
    transition = transition * transition * (3 - 2 * transition)
    alpha = np.where(connected, (1 - transition) * 255, 255)
    edge = connected & (alpha > 0) & (alpha < 255)
    # Interior colors stay untouched. Boundary green never survives as a fringe.
    rgb[..., 1][edge] = np.minimum(g[edge], np.maximum(r[edge], b[edge]))
    out = np.dstack((np.clip(rgb, 0, 255), alpha)).astype(np.uint8)
    out[out[..., 3] == 0, :3] = 0
    protected = ~connected
    assert np.array_equal(out[..., :3][protected], np.asarray(image.convert('RGB'))[protected])
    return Image.fromarray(out, 'RGBA'), {
        'opaque_interior_preserved': int(protected.sum()),
        'transparent': int((out[..., 3] == 0).sum()),
        'residual_strong_green_visible': int(((out[..., 1].astype(float) - out[..., [0, 2]].max(2)) > 25)[out[..., 3] > 20].sum()),
    }


def draw_contact(frames, picks, path):
    width, cell_h = 320, 200
    columns = 6
    sheet = Image.new('RGB', (width * columns, cell_h * ((len(frames) + columns - 1) // columns)), '#252b34')
    draw = ImageDraw.Draw(sheet)
    for k, (im, pick) in enumerate(zip(frames, picks)):
        thumb = ImageOps.contain(im, (width - 6, cell_h - 24), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (k % columns * width + (width - thumb.width)//2, k//columns * cell_h + 22), thumb)
        draw.text((k % columns * width + 5, k//columns * cell_h + 5), f'frame {k} source {pick}', fill='white')
    sheet.save(path, quality=94)


def build_family(cfg):
    key, work = cfg['id'], OUT / cfg['id']
    movie = work / 'video.mp4'
    receipt = json.loads((work / 'receipt.json').read_text('utf-8'))
    if receipt.get('status') != 'done':
        raise RuntimeError(f'{key} existing task has not completed; collect only')
    count = int(cfg['sample_frames'])
    # Decode real playback stream only; ignore attached cover and source audio.
    with av.open(str(movie)) as container:
        stream = playback_stream(container)
        fps = float(stream.average_rate)
        decoded = [frame.to_image().convert('RGB') for frame in container.decode(stream)]
    if not 2 <= len(decoded) <= 500:
        raise ValueError('Unexpected real video frame count')
    picks = [round(k*(len(decoded)-1)/(count-1)) for k in range(count)]
    folder = work / 'frames'; folder.mkdir(exist_ok=True)
    frames, metrics = [], []
    for k, index in enumerate(picks):
        im, metric = green_key(decoded[index])
        im = im.resize(tuple(cfg['canvas']), Image.Resampling.LANCZOS)
        arr = np.asarray(im).copy(); arr[arr[..., 3] == 0, :3] = 0
        im = Image.fromarray(arr, 'RGBA')
        destination = folder / f'frame_{k:04d}.png'; im.save(destination)
        frames.append(im)
        metrics.append({'frame': k, 'source': index, 'sha256': sha(destination),
                        'alpha_range': [int(arr[..., 3].min()), int(arr[..., 3].max())],
                        'bbox': im.getbbox(), **metric})
    # Full playback checks use all 73 video frames. Engineering PNGs are sampled
    # into the official IMG count; no animation is fabricated from static art.
    previews = []; motion = []; prior = None
    video_out = av.open(str(work / 'preview_native.mp4'), 'w')
    enc = video_out.add_stream('libx264', rate=round(fps)); enc.width=1068; enc.height=600
    enc.pix_fmt='yuv420p'; enc.options={'crf':'18','preset':'fast'}
    for index, source in enumerate(decoded):
        im, _ = green_key(source); im = im.resize(tuple(cfg['canvas']), Image.Resampling.LANCZOS)
        a = np.asarray(im)
        if prior is not None:
            motion.append({'source': index, 'changed_pixels': int(np.any(a != prior, axis=2).sum()),
                           'mean_rgba_delta': float(np.abs(a.astype(float)-prior).mean())})
        prior = a.copy()
        bg=Image.new('RGB',(1068,600),'#252b34'); bg.paste(im,(0,0),im)
        vf=av.VideoFrame.from_image(bg)
        for packet in enc.encode(vf): video_out.mux(packet)
        previews.append(ImageOps.contain(im,(640,360),Image.Resampling.LANCZOS))
    for packet in enc.encode(): video_out.mux(packet)
    video_out.close()
    previews[0].save(work/'preview.webp',save_all=True,append_images=previews[1:],lossless=True,
                     exact=True,duration=round(1000/fps),loop=0)
    draw_contact(frames,picks,work/'contact.jpg')
    manifest={'clip_id':key,'source_video':str(movie.relative_to(ROOT)), 'source_video_sha256':sha(movie),
              'source_real_frames':len(decoded),'source_fps':fps,'source_size':list(decoded[0].size),
              'source_audio_streams_ignored':True,'source_attached_cover_ignored':True,
              'canvas':cfg['canvas'],'frames':count,'source_indices':picks,'frame_metrics':metrics,
              'motion':motion,'cost_usd':receipt.get('cost_usd'),
              'green_key':'Connected green only; opaque non-green RGB preserved; boundary-only despill.',
              'timing':'Uniform continuous source sampling into official frame count; game ANI timing remains official.',
              'ingame_verified':False}
    assert all(m['residual_strong_green_visible']==0 for m in metrics)
    assert min(m['changed_pixels'] for m in motion)>1000, 'Unexpected duplicate/frozen consecutive source frames'
    save(folder/'manifest.json',manifest); save(work/'cut_manifest.json',manifest)
    return frames,manifest


def build():
    cfg=json.loads(CONFIG.read_text('utf-8'))
    source=OFFICIAL.read_bytes(); rows=read_npk(OFFICIAL)
    by_stem={Path(row['path']).stem:row for row in rows}
    result={}; records=[]; manifests={}
    img_folder=OUT/'img';img_folder.mkdir(exist_ok=True)
    for clip in cfg['clips']:
        family,manifest=build_family(clip); manifests[clip['id']]=manifest
        for stem in FAMILIES[clip['id']]:
            row=by_stem[stem]; blob=source[row['offset']:row['offset']+row['length']]
            old=reader(blob,row['version']); images=[]; meta=[]; crops=[]
            companion=stem.endswith(('_lexy','_lucy'))
            for k, frame in enumerate(old.frames):
                meta.append(geometry(frame))
                if 'link' in frame:
                    images.append(Image.new('RGBA',(1,1))); continue
                w,h=size(frame)
                original=old.image(k)
                if original is None or original.getbbox() is None:
                    images.append(Image.new('RGBA',(w,h)));continue
                index=0 if old.count==1 else round(k*(len(family)-1)/(old.count-1))
                page=family[index]
                if companion:
                    # The two supplemental wrestler portraits use their own
                    # small original frame slots, never an arbitrary main crop.
                    cutout=page.crop(page.getbbox())
                    fitted=ImageOps.contain(cutout,(w,h),Image.Resampling.LANCZOS)
                    im=Image.new('RGBA',(w,h));im.alpha_composite(fitted,((w-fitted.width)//2,h-fitted.height))
                else:
                    x,y=frame['x'],frame['y'];im=page.crop((x,y,x+w,y+h))
                    outside=np.asarray(page)[...,3].astype(np.int64).sum()-np.asarray(im)[...,3].astype(np.int64).sum()
                    total=max(1,np.asarray(page)[...,3].astype(np.int64).sum())
                    crops.append({'frame':k,'outside_original_rectangle_alpha_fraction':float(max(0,outside)/total)})
                # Respect an official completely transparent frame or uniform
                # opacity fade without imposing the old heroine's silhouette.
                official_max=int(np.asarray(original)[...,3].max())
                if official_max<255:
                    arr=np.asarray(im).copy();arr[...,3]=(arr[...,3].astype(float)*official_max/255).round().astype(np.uint8)
                    im=Image.fromarray(arr,'RGBA')
                images.append(im)
            new=write_v2(images,meta,preserve_links=True); check=ImgArchive(new)
            assert check.count==old.count
            for k,(oldf,newf) in enumerate(zip(old.frames,check.frames)):
                assert geometry(oldf)==geometry(newf),(stem,k,'geometry')
                if 'link' not in oldf:
                    assert size(oldf)==size(newf),(stem,k,'dimensions')
                    assert np.array_equal(np.asarray(images[k]),np.asarray(check.image(k))),(stem,k,'rgba')
            dest=img_folder/(stem.replace('(','').replace(')','')+'.img');dest.write_bytes(new)
            result[row['path']]=new
            records.append({'path':row['path'],'img':str(dest.relative_to(ROOT)),'sha256':sha(dest),
                            'frames':check.count,'original_img_sha256':hashlib.sha256(blob).hexdigest(),
                            'official_rectangles_offsets_links_preserved':True,'crops':crops,
                            'source_family':clip['id'],'supplemental_portrait':companion})
    # Production overlays must not appear as a complete character version in
    # the workbench's output/*/*.NPK discovery.
    package_folder=OUT/'package';package_folder.mkdir(exist_ok=True)
    npk=package_folder/'A_Gemini_FFighter_Cutins_v01.NPK';npk.write_bytes(write_shared_npk(sorted(result.items())))
    raw=npk.read_bytes(); roundtrip=read_npk(npk)
    assert len(roundtrip)==len(result)==7
    for row in roundtrip:
        assert raw[row['offset']:row['offset']+row['length']]==result[row['path']]
    report={'npk':str(npk.relative_to(ROOT)),'bytes':npk.stat().st_size,'sha256':sha(npk),
            'entries':records,'families':{k:{'frames':v['frames'],'real_source_frames':v['source_real_frames'],
                       'cost_usd':v['cost_usd'],'source_video_sha256':v['source_video_sha256']} for k,v in manifests.items()},
            'total_video_cost_usd':round(sum(v['cost_usd'] for v in manifests.values()),2),
            'all_7_img_readback_rgba_geometry_links_verified':True,'no_new_tasks_submitted':True,
            'ingame_verified':False,'installed':False}
    save(OUT/'manifest.json',report)
    save(ROOT/'design/gemini_fighter/cutin_overlays.json',{
        'overlay_npk':str(npk.relative_to(ROOT)),'sha256':report['sha256'],
        'entries':[{'path':r['path'],'img':r['img'],'sha256':r['sha256']} for r in records],
        'manifest':str((OUT/'manifest.json').relative_to(ROOT)), 'video_cost_usd':report['total_video_cost_usd'],
    })
    print(json.dumps({k:v for k,v in report.items() if k not in ('entries','families')},ensure_ascii=False,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['collect','build'])
    args=parser.parse_args()
    if args.command=='collect':
        for clip in json.loads(CONFIG.read_text('utf-8'))['clips']:
            print(json.dumps(collect(CONFIG,clip['id'],45),ensure_ascii=False),flush=True)
    else: build()


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');main()
