"""grid.py <out.jpg> <columns> <image ...>: tile preview stills at 800 px wide each."""
import sys
from PIL import Image

out, columns, names = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
tiles = [Image.open(n).convert("RGB").resize((800, 450)) for n in names]
rows = -(-len(tiles) // columns)
sheet = Image.new("RGB", (columns * 800, rows * 450))
for n, tile in enumerate(tiles):
    sheet.paste(tile, ((n % columns) * 800, (n // columns) * 450))
sheet.save(out, quality=88)
