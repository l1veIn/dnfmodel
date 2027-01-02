"""Repack generated pose sheets into safe equal cells without clipping figures.

Keeps original built-in outputs; only translates isolated cells and uniformly
scales the entire sheet if a cell cannot fit. Does not synthesize missing pixels.
"""
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/gemini_fighter_v01'

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def foreground(image):
    a = np.asarray(image.convert('RGB'), dtype=np.int16)
    chroma = a.max(2) - a.min(2)
    mean = a.mean(2)
    return (chroma > 13) | (mean > 185) | (mean < 62)

def main():
    sheets = json.loads((ROOT/'design/gemini_fighter/pose_sheets.json').read_text('utf-8'))
    originals = OUT/'parts/original_builtin_sheets'
    originals.mkdir(parents=True, exist_ok=True)
    report = {}
    for name, spec in sheets.items():
        target = OUT/f'parts/raw/poses_{name}_v1_0.png'
        original = originals/target.name
        if not original.exists():
            shutil.copy2(target, original)
        im = Image.open(original).convert('RGB')
        w,h = im.size
        cols = spec['cols']
        rows = (len(spec['frames'])+cols-1)//cols
        mask = foreground(im)
        limits = [0]
        for row in range(1, rows):
            lo,hi = int((row-.32)*h/rows), int((row+.42)*h/rows)
            sums = mask[lo:hi].sum(1)
            empty = sums <= max(2, w*.001)
            bands = []
            start = None
            for j, value in enumerate(empty.tolist()+[False]):
                if value and start is None: start=j
                if not value and start is not None:
                    bands.append((j-start, start, j)); start=None
            if not bands:
                raise ValueError(f'{name}: rows overlap; cannot safely repack')
            length,start,end = max(bands)
            if length < 4:
                raise ValueError(f'{name}: no safe row gap')
            limits.append(lo+(start+end)//2)
        limits.append(h)
        cells=[]
        for k in range(len(spec['frames'])):
            col,row=k%cols,k//cols
            x0,x1=col*w//cols,(col+1)*w//cols
            y0,y1=limits[row],limits[row+1]
            region=mask[y0:y1,x0:x1]
            yy,xx=np.where(region)
            if not len(xx): raise ValueError(f'{name}: empty cell{k}')
            box=[x0+int(xx.min())-2,y0+int(yy.min())-2,x0+int(xx.max())+3,y0+int(yy.max())+3]
            box=[max(x0,box[0]),max(y0,box[1]),min(x1,box[2]),min(y1,box[3])]
            if region[:2].sum()>8 or region[-2:].sum()>8:
                raise ValueError(f'{name}: original cell{k} really clipped vertically')
            cells.append((box,im.crop(box)))
        cw,ch=w//cols,h//rows
        # One common scale keeps every pose's relative size intact.
        factor=min(1.,min((cw-24)/cell.width for _,cell in cells),min((ch-30)/cell.height for _,cell in cells))
        board=Image.new('RGB',(cw*cols,ch*rows),(128,128,128))
        records=[]
        for k,(box,cell) in enumerate(cells):
            if factor<1:
                cell=cell.resize((round(cell.width*factor),round(cell.height*factor)),Image.Resampling.LANCZOS)
            x=k%cols*cw+(cw-cell.width)//2
            y=k//cols*ch+ch-15-cell.height
            board.paste(cell,(x,y))
            records.append({'frame':spec['frames'][k],'source_bbox':box,'placed_bbox':[x,y,x+cell.width,y+cell.height]})
        board.save(target)
        report[name]={'original':str(original.relative_to(ROOT)),'original_sha256':sha(original),'output_sha256':sha(target),'source_size':[w,h],'output_size':list(board.size),'row_limits':limits,'uniform_scale':factor,'cells':records}
        print(name,'row limits',limits,'uniform scale',round(factor,4),flush=True)
    (OUT/'parts/sheet_normalization.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')

if __name__=='__main__':main()
