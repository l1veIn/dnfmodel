"""Gemini buff: fixed portrait, genuine eye edits, root-pinned motion and star rails.

All writes stay in this new project's design/output trees. No game writes.
Run: python scripts/build_gemini_buff.py [--encode] [--verify-only]
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import shutil

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from buff_portrait import ROOT, digest, write_mov
from build_buff_alive import render as render_character, smooth

OUT = ROOT / 'output/gemini_buff_v01'
DESIGN = ROOT / 'design/gemini_fighter'
CONFIG = DESIGN / 'buff_v01.json'
SIZE = (470, 668)
COUNT, FPS = 19, 15
RAW = Path('C:/Users/A/.codex/generated_images/01a1d053-2160-7420-af48-a32a4c9513ec')
INPUTS = {
    'source_generated.png': RAW / 'exec-ee1af5c4-9439-4392-8339-69d9d8168b70.png',
    'source_initial_generated.png': RAW / 'exec-7864f820-376c-4c33-9027-7317e25986d6.png',
    'blink_closed_generated.png': RAW / 'exec-6b47ce4e-608d-4259-9c57-1d5d98949ae1.png',
    'blink_half_generated.png': RAW / 'exec-1403ac83-f0ad-4c28-bd07-ce878a2e01a8.png',
}
GOOGLE = [(66, 133, 244), (234, 67, 53), (251, 188, 5), (52, 168, 83)]


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def configuration():
    return dict(
        title='Gemini · buff v01 · 四色星光中央展开', profession='fighter',
        output='output/gemini_buff_v01/preview', source='output/gemini_buff_v01/source.png',
        reference='design/gemini_fighter/references/gemini_turnaround.png',
        frames=COUNT, width=470, height=668, fps=FPS,
        framing=dict(fit='contain', zoom=1.0, focus=[.5, .5], target=[.5, .5]),
        max_displacement_px=2.4, protected_falloff_px=10, canvas_pin_px=8,
        protected=[
            dict(name='head_face_ears_roots', polygon=[[275,0],[775,0],[775,250],[686,445],[608,465],[440,460],[328,409],[274,294]]),
            dict(name='raised_hand', polygon=[[275,388],[424,374],[483,424],[437,502],[364,544],[280,574],[251,540]]),
            dict(name='bodice_torso_and_stars', polygon=[[356,431],[620,426],[699,589],[657,719],[634,842],[363,883],[318,654]]),
            dict(name='waist_skirt_root', polygon=[[322,818],[665,829],[724,1047],[512,1160],[300,1122],[237,1003]]),
            dict(name='open_hand', polygon=[[742,1015],[844,1026],[937,1188],[908,1260],[798,1224],[735,1110]]),
        ],
        local_motion=[
            dict(name='hair_left_free', polygon=[[36,464],[275,435],[335,521],[282,710],[222,1007],[20,1114],[0,728]], feather_source=25, root_ramp=dict(axis='y',start=431,end=690), amplitude_px=[1.8,.32],phase=.1,length_lag=.65),
            dict(name='hair_right_free', polygon=[[722,342],[832,407],[1009,605],[1024,1054],[910,1110],[855,870],[779,649],[690,478]], feather_source=27, root_ramp=dict(axis='y',start=340,end=650), amplitude_px=[-2.0,.38],phase=1.0,length_lag=.8),
            dict(name='left_sleeve_frill', polygon=[[169,617],[292,602],[311,763],[264,964],[186,976],[156,836]], feather_source=20, root_ramp=dict(axis='y',start=610,end=850), amplitude_px=[-.55,.65],phase=1.8,length_lag=.3),
            dict(name='right_cuff_edge', polygon=[[692,882],[812,895],[881,1008],[801,1120],[702,1106],[646,1004]], feather_source=18, root_ramp=dict(axis='y',start=877,end=1040), amplitude_px=[.6,.55],phase=2.0,length_lag=.35),
            dict(name='tail_tip', polygon=[[507,1195],[645,1189],[677,1434],[558,1536],[438,1536],[417,1441]], feather_source=30, root_ramp=dict(axis='y',start=1170,end=1380), amplitude_px=[1.6,.3],phase=1.3,length_lag=.6),
            dict(name='coat_left_tip', polygon=[[98,1008],[252,1007],[224,1222],[189,1448],[132,1488],[65,1279]], feather_source=22, root_ramp=dict(axis='y',start=1000,end=1320), amplitude_px=[-.7,.45],phase=2.2,length_lag=.4),
            dict(name='coat_right_tip', polygon=[[740,1222],[804,1241],[891,1452],[833,1507],[740,1432],[689,1302]], feather_source=21, root_ramp=dict(axis='y',start=1220,end=1420), amplitude_px=[.7,.4],phase=.4,length_lag=.5),
        ],
        blink=dict(
            sequence=['open']*8+['half','closed','half']+['open']*8,
            eyes=[
                dict(name='viewer_left',polygon=[[423,334],[450,325],[486,328],[516,347],[511,375],[471,381],[437,368]],feather_source=2.0),
                dict(name='viewer_right',polygon=[[543,307],[566,294],[603,290],[634,300],[640,324],[620,349],[577,352],[549,336]],feather_source=2.0),
            ],
            states={k:dict(path=f'output/gemini_buff_v01/blink_{k}_generated.png',alignment=dict(offset=[0,0])) for k in ('half','closed')},
        ),
        reveal_half_widths=[2,26,62,105,145,165]+[165]*13,
        targets=[f'Cutscene_buf/04_fighter_F_buf_{part}.bk2' for part in ('grap','nen','street','strik')],
        license_note='用户提供 Gemini 民间二创参考，作者及授权未核实。Google/Gemini 图形元素仅供个人自用，不发布、不商用。',
        generation=dict(tool='built-in image_gen', image_calls=4, external_image_api_usd=0,
                        blink='Real generated open/half/closed artwork; only two eye RGB ROIs are used, original alpha retained.',
                        character='Fixed camera and face, local root-pinned hair/sleeve/tail deformation.',
                        effects='Code-native four-point stars, Google four-color particles and symmetric rails. No generated frame interpolation.'),
    )


def alpha_gain(image, gain):
    a=np.asarray(image).copy()
    a[...,3]=np.rint(a[...,3].astype(float)*np.clip(gain,0,1)).astype(np.uint8)
    a[a[...,3]==0,:3]=0
    return Image.fromarray(a,'RGBA')


def star(layer, center, radius, colour, alpha=255, inner=.27):
    cx,cy=center
    pts=[]
    for j in range(8):
        angle=-math.pi/2+j*math.pi/4
        r=radius if j%2==0 else radius*inner
        pts.append((cx+math.cos(angle)*r,cy+math.sin(angle)*r))
    ImageDraw.Draw(layer).polygon(pts,fill=tuple(colour)+(round(alpha),))


def effect_layers(cfg,k,protected):
    w,h=SIZE; yy,xx=np.mgrid[:h,:w].astype(float)
    half=cfg['reveal_half_widths'][k]; center=235
    reveal=smooth((half-np.abs(xx-center)+2)/4)
    vertical=smooth(yy/20)*smooth((h-1-yy)/35)
    # A quiet transparent violet plane; the opaque character remains separate.
    panel_alpha=48*reveal*vertical*(.82+.18*np.sin(yy*.015+k*.15))
    panel=np.zeros((h,w,4),np.uint8)
    panel[...,:3]=[49,30,105];panel[...,3]=np.rint(panel_alpha).astype(np.uint8)
    bg=Image.fromarray(panel,'RGBA');fg=Image.new('RGBA',SIZE)
    glow=Image.new('RGBA',SIZE);lines=Image.new('RGBA',SIZE)
    pen=ImageDraw.Draw(lines)
    for side,x in enumerate((center-half,center+half)):
        for y in range(h):
            # Material stays at a screen position; only its brightness flows upward.
            travel=(y-k*23+side*83)%300/300
            a,b=GOOGLE[int(travel*4)%4],GOOGLE[(int(travel*4)+1)%4]
            t=(travel*4)%1
            rgb=tuple(round(u*(1-t)+v*t) for u,v in zip(a,b))
            alpha=255 if 20<=y<h-35 else round(vertical[y,0]*255)
            pen.line((x,y,x+1,y),fill=rgb+(alpha,),width=2)
    glow.alpha_composite(lines.filter(ImageFilter.GaussianBlur(7)))
    glow=alpha_gain(glow,1.0);glow.alpha_composite(lines)
    bg.alpha_composite(glow)
    # Separate stars are constrained to the reveal and never contaminate the face.
    for j in range(16):
        x=77+(j*73)%316
        y=34+(j*127-k*(7+j%3))%585
        twinkle=.32+.68*max(0,math.sin(k*.33+j*1.9))
        star(fg,(x,y),3.4+(j%3),GOOGLE[j%4],100*twinkle)
    emblem=Image.new('RGBA',SIZE)
    star(emblem,(357,89),23,(159,126,255),230)
    star(emblem,(357,89),18,(238,229,255),245)
    # Four asymmetric rays echo Gemini's gradient symbol while keeping it legible.
    d=ImageDraw.Draw(emblem)
    for pts,c in [([(357,68),(357,89),(362,84)],GOOGLE[0]), ([(378,89),(357,89),(362,94)],GOOGLE[1]), ([(357,110),(357,89),(352,94)],GOOGLE[2]), ([(336,89),(357,89),(352,84)],GOOGLE[3])]:
        d.polygon(pts,fill=c+(220,))
    fg.alpha_composite(alpha_gain(emblem,np.clip((k-3)/3,0,1)))
    gain=reveal*vertical
    gain[protected]=0
    fg=alpha_gain(fg,gain)
    return bg,fg,reveal*vertical


def mp4_preview(frames,path):
    with av.open(str(path),'w') as output:
        stream=output.add_stream('libx264',rate=FPS)
        stream.width,stream.height=SIZE;stream.pix_fmt='yuv420p'
        stream.options={'crf':'17','preset':'fast'}
        for k,im in enumerate(frames):
            bg=Image.new('RGBA',SIZE,(20,18,34,255));bg.alpha_composite(im)
            frame=av.VideoFrame.from_image(bg.convert('RGB'));frame.pts=k;frame.time_base=Fraction(1,FPS)
            for packet in stream.encode(frame):output.mux(packet)
        for packet in stream.encode():output.mux(packet)
    with av.open(str(path)) as c:
        decoded=list(c.decode(video=0))
        if len(decoded)!=COUNT or decoded[0].width!=470 or decoded[0].height!=668:raise ValueError('MP4 preview mismatch')
    return dict(frames=COUNT,size=list(SIZE),fps=FPS,background='#141222',codec='h264')


def build():
    cfg=configuration();folder=OUT/'preview'
    if (folder/'manifest.json').exists():
        raise FileExistsError('Prepared buff exists; use --verify-only to preserve provenance')
    OUT.mkdir(parents=True,exist_ok=True)
    for name,source in INPUTS.items():
        target=OUT/name
        if not target.exists():shutil.copy2(source,target)
    # The native tool returns interior alpha 253/254. Normalize only those fully
    # covered interiors, preserving every antialiased silhouette pixel.
    original=Image.open(OUT/'source_generated.png').convert('RGBA')
    raw=np.asarray(original).copy();raw[raw[...,3]>=250,3]=255;raw[raw[...,3]==0,:3]=0
    original=Image.fromarray(raw,'RGBA');original.save(OUT/'source.png')
    save_json(CONFIG,cfg)
    sources,metrics,report,fields,protected,eyes,transforms,base=render_character(cfg,original)
    folder.mkdir(parents=True,exist_ok=True)
    for sub in ('frames','layers/character','layers/background','layers/foreground','motion_masks'):(folder/sub).mkdir(parents=True,exist_ok=True)
    frames=[];fx_metrics=[]
    for k,character in enumerate(sources):
        background,foreground,reveal=effect_layers(cfg,k,protected)
        actor=alpha_gain(character,reveal)
        final=background.copy();final.alpha_composite(actor);final.alpha_composite(foreground)
        a=np.asarray(final)
        if a[...,3].min()!=0 or a[...,3].max()!=255:raise ValueError(f'Frame {k} alpha lacks transparent/opaque content')
        for sub,im in [('frames',final),('layers/character',character),('layers/background',background),('layers/foreground',foreground)]:im.save(folder/sub/f'frame_{k:04d}.png')
        frames.append(final)
        fx_metrics.append(dict(frame=k,blink=cfg['blink']['sequence'][k],reveal_half_width=cfg['reveal_half_widths'][k],
                               rail_x=[235-cfg['reveal_half_widths'][k],235+cfg['reveal_half_widths'][k]],
                               character_transform=dict(x=0,y=0,scale=1),foreground_protected_alpha_max=int(np.asarray(foreground)[protected,3].max()),
                               alpha_range=[int(a[...,3].min()),int(a[...,3].max())],local_character=metrics[k]))
    durations=[round((k+1)*1000/FPS)-round(k*1000/FPS) for k in range(COUNT)]
    frames[0].save(folder/'preview.webp',save_all=True,append_images=frames[1:],duration=durations,lossless=True,exact=True,loop=0)
    sheet=Image.new('RGBA',(470*4,668*5));contact=Image.new('RGB',(188*4,285*5),'#141222');pen=ImageDraw.Draw(contact)
    for k,im in enumerate(frames):
        sheet.alpha_composite(im,(k%4*470,k//4*668));small=im.resize((188,267),Image.Resampling.LANCZOS);xy=(k%4*188,k//4*285+18)
        contact.paste(small,xy,small);pen.text((xy[0]+4,xy[1]-14),f'{k+1} {cfg["blink"]["sequence"][k]}',fill='white')
    sheet.save(folder/'sheet.png');contact.save(folder/'contact.jpg',quality=95)
    shutil.copy2(OUT/'source.png',folder/'source.png');base.save(folder/'static_base.png')
    for field in fields:Image.fromarray(np.rint(field['weight']*255).astype(np.uint8)).save(folder/'motion_masks'/f'{field["config"]["name"]}.png')
    Image.fromarray(protected.astype(np.uint8)*255).save(folder/'motion_masks/protected.png')
    for name,m in eyes.items():Image.fromarray(np.rint(m*255).astype(np.uint8)).save(folder/'motion_masks'/f'eye_{name}.png')
    np.savez_compressed(folder/'local_displacement.npz',xy=np.stack(transforms))
    mov=write_mov(frames,folder/'portrait_rgba.mov',FPS);mp4=mp4_preview(frames,folder/'preview_native.mp4')
    by_target={f'{x["folder"]}/{x["file"]}':x for x in json.loads((ROOT/'kb/curated/buff_videos.json').read_text('utf-8'))['files']}
    targets=[]
    for name in cfg['targets']:
        item=by_target[name]
        if item['profession']!='fighter':raise ValueError('Wrong profession in target')
        targets.append(dict(relative_to_video_character=name,official_sha256=item['sha256']))
    report.update(face_and_roots_fixed_before_reveal=True,foreground_protected_max_alpha=0,
                  full_reveal_from_frame=5, single_play=True,seamless_loop_claimed=False,
                  mov_roundtrip=mov,mp4_preview=mp4)
    save_json(folder/'motion_validation.json',report)
    save_json(folder/'motion_parameters.json',dict(local_motion=cfg['local_motion'],protected=cfg['protected'],blink=cfg['blink'],frame_metrics=fx_metrics))
    manifest=dict(title=cfg['title'],frames=COUNT,size=list(SIZE),fps=FPS,duration_seconds=COUNT/FPS,
                  preview_duration_ms=sum(durations),source_reference=cfg['reference'],source_raw_sha256=digest(OUT/'source_generated.png'),
                  source_illustration='source.png',source_size=list(original.size),generation=cfg['generation'],
                  sheet_sha256=digest(folder/'sheet.png'),sheet_size=list(sheet.size),
                  frame_sha256=[digest(folder/'frames'/f'frame_{k:04d}.png') for k in range(COUNT)],
                  frame_metrics=fx_metrics,mov_roundtrip=mov,targets=targets,status='prepared_for_review_not_bink_encoded',
                  installed=False,ingame_verified=False,license_note=cfg['license_note'],warnings=[],
                  composition=dict(mode='fixed_portrait_symmetric_reveal',portrait_transform=dict(x=0,y=0,scale=1),
                                   central_band_edges=[70,400],intentional_horizontal_band_crop=True),
                  local_motion=dict(parameters='motion_parameters.json',masks='motion_masks',displacement='local_displacement.npz',validation='motion_validation.json'),
                  provenance=dict(config_sha256=digest(CONFIG),builder_sha256=digest(Path(__file__)),
                                  character_renderer_sha256=digest(ROOT/'scripts/build_buff_alive.py'),
                                  source_sha256={name:digest(OUT/name) for name in INPUTS}),
                  bink_encoding=dict(format='Bink1',fps_override=15,alpha='include straight alpha',audio=False,source='frames/frame_0000.png'))
    save_json(folder/'manifest.json',manifest)
    save_json(DESIGN/'workbench/buff.json',dict(assets=[dict(id='portrait',name='Gemini buff · 四色星光中央展开',version='v01',
              purpose='固定脸与根部、真实眨眼与衣发微动、Gemini四角星及Google四色光轨；待审核，未安装',
              manifest='output/gemini_buff_v01/preview/manifest.json',encoding_report='output/gemini_buff_v01/preview/encoding_report.json')]))
    save_json(OUT/'generation_record.json',dict(tool='built-in image_gen',image_calls=4,external_image_api_usd=0,
                 inputs={name:dict(saved=name,sha256=digest(OUT/name)) for name in INPUTS},prompts='design/gemini_fighter/buff_v01_prompts.txt'))
    return dict(output=str(folder.relative_to(ROOT)),frames=COUNT,source_protected_max_rgba_difference=report['protected_max_rgba_difference'],encoding='pending',game_writes=False)


def encode(verify_only=False):
    from encode_buff import encode as encode_native
    result=encode_native(CONFIG,verify_only=verify_only)
    folder=OUT/'preview';bink=folder/'portrait.bik'
    package=OUT/'package/Video/Character/Cutscene_buf';package.mkdir(parents=True,exist_ok=True)
    cfg=json.loads(CONFIG.read_text('utf-8'));copies=[]
    for relative in cfg['targets']:
        target=package/Path(relative).name
        if not target.exists():shutil.copy2(bink,target)
        if digest(target)!=digest(bink):raise ValueError('Package Bink copy differs')
        copies.append(dict(relative_to_game='Video/Character/'+relative,sha256=digest(target),bytes=target.stat().st_size))
    save_json(OUT/'package/package_manifest.json',dict(title=cfg['title'],status='review_candidate_not_installed',
              source='output/gemini_buff_v01/preview/portrait.bik',source_sha256=digest(bink),files=copies,
              codec='Bink1 with alpha; .bk2 names match target filenames',game_writes=False,ingame_verified=False))
    (OUT/'package/README.txt').write_text('Gemini 女格斗家 buff v01 待审核包\n\n本包未安装、未实机验证。四份文件均为真正编码、回读通过的 Bink1 alpha 流，按游戏目标名称使用 .bk2 扩展名。\n审核通过并退出游戏后才能另行备份与替换 Video/Character/Cutscene_buf 中四个同名文件。卸载须恢复对应官方备份，不可直接删除官方视频。\nGoogle/Gemini 民间二创及标识仅供自用。\n','utf-8')
    save_json(OUT/'completion.json',dict(status='encoded_review_candidate',frames=COUNT,size=list(SIZE),fps=FPS,
              alpha=True,encoded_verified=True,installed=False,ingame_verified=False,game_writes=False,
              encoding_report='output/gemini_buff_v01/preview/encoding_report.json',package_files=copies))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--encode',action='store_true');parser.add_argument('--verify-only',action='store_true');args=parser.parse_args()
    if args.verify_only:result=encode(True)
    else:
        result=build()
        if args.encode:result['native_encoding']=encode()
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
