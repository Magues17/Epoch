"""Draw assets/epoch.ico (an hourglass on a dark round badge). Needs Pillow.

python scripts/make_icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.ellipse((8, 8, S - 8, S - 8), fill=(16, 24, 48, 255), outline=(200, 160, 60, 255), width=14)
gold, sand = (200, 160, 60, 255), (240, 200, 110, 255)
d.rectangle((72, 56, 184, 72), fill=gold)      # top bar
d.rectangle((72, 184, 184, 200), fill=gold)    # bottom bar
d.polygon([(84, 72), (172, 72), (134, 128), (172, 184), (84, 184), (122, 128)], outline=gold, width=8)
d.polygon([(100, 84), (156, 84), (128, 120)], fill=sand)   # sand on top
d.polygon([(128, 146), (162, 178), (94, 178)], fill=sand)  # sand below
out = Path(__file__).resolve().parent.parent / "assets" / "epoch.ico"
out.parent.mkdir(exist_ok=True)
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(out)
