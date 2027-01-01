import base64, io, sys
from pathlib import Path
from PIL import Image, ImageDraw
root = Path(sys.argv[1])
for f in root.glob("walk-*.json"):
    print(f"=====FILE {f.name}"); d = base64.b64encode(f.read_bytes()).decode()
    print("\n".join(d[i:i+4000] for i in range(0, len(d), 4000))); print("=====END")
for size, cols, w, per in (("pc", 3, 620, 9), ("phone", 6, 300, 12), ("pc-*", 5, 480, 15), ("phone-*", 10, 230, 20)):
    shots = sorted(root.glob(size + "/*.jpg"), key=lambda p: p.stat().st_mtime)
    for n in range(0, len(shots), per):
        ims = [(p.stem if "*" not in size else p.parent.name + " " + p.stem, Image.open(p)) for p in shots[n:n+per]]
        h = max(int(i.height * w / i.width) for _, i in ims) + 22
        rows = -(-len(ims) // cols); sheet = Image.new("RGB", (cols * (w + 8), rows * (h + 8)), "#333")
        for k, (name, im) in enumerate(ims):
            x, y = (k % cols) * (w + 8), (k // cols) * (h + 8)
            sheet.paste(im.resize((w, int(im.height * w / im.width))), (x, y + 20)); ImageDraw.Draw(sheet).text((x + 4, y + 4), name, fill="#fff")
        b = io.BytesIO(); sheet.save(b, "WEBP", quality=60); d = base64.b64encode(b.getvalue()).decode()
        print(f"=====FILE {size.replace("-*", "-designs")}-{n//per:02}.webp"); print("\n".join(d[i:i+4000] for i in range(0, len(d), 4000))); print("=====END")
