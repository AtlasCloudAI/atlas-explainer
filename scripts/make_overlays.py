"""Render Vox-style overlay assets with PIL (portable fonts, CJK-aware).

Torn-paper headline banners, narration subtitle PNGs, title & end cards.
All baked on top of the AI footage later by assemble.py — this is why no
readable text should ever be generated INSIDE the video itself.

CLI:  python3 make_overlays.py <project_dir>
API:  from make_overlays import build_overlays; build_overlays(project_dir)
"""
import json
import os
import random
import re
import sys

from PIL import Image, ImageDraw, ImageFont, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from atlas_api import font_path

BEIGE = (240, 230, 210, 255)
INK = (20, 20, 20, 255)
RED = (196, 57, 43, 255)
CJK = re.compile(r"[一-鿿　-〿＀-￯]")

_DISPLAY = font_path("display")
_BODY = font_path("body")
_CJK = font_path("cjk")


def _font(text, size, bold=True):
    path = _CJK if CJK.search(text) else (_DISPLAY if bold else _BODY)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def torn_banner(text, font_size=44, pad_x=34, pad_y=18, rot=None, seed=0):
    rnd = random.Random(seed)
    font = _font(text, font_size)
    bw = int(font.getlength(text)) + pad_x * 2
    bh = font_size + pad_y * 2
    jag = 9
    img = Image.new("RGBA", (bw + 40, bh + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x0, y0, step = 20, 20, 26
    pts = []
    for x in range(x0, x0 + bw + 1, step):
        pts.append((x, y0 + rnd.randint(0, jag)))
    for y in range(y0, y0 + bh + 1, step):
        pts.append((x0 + bw - rnd.randint(0, jag), y))
    for x in range(x0 + bw, x0 - 1, -step):
        pts.append((x, y0 + bh - rnd.randint(0, jag)))
    for y in range(y0 + bh, y0 - 1, -step):
        pts.append((x0 + rnd.randint(0, jag), y))
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).polygon([(px + 5, py + 6) for px, py in pts], fill=(0, 0, 0, 110))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(3)))
    d.polygon(pts, fill=BEIGE)
    d.text((x0 + pad_x, y0 + pad_y - font_size * 0.10), text, font=font, fill=INK)
    if rot is None:
        rot = rnd.uniform(-2.5, 2.5)
    return img.rotate(rot, expand=True, resample=Image.BICUBIC)


def _subtitle_png(text, path, W, font_size=34):
    max_w = int(W * 0.86)
    font = _font(text, font_size, bold=False)
    lines, cur = [], ""
    if CJK.search(text):
        for ch in text:
            if font.getlength(cur + ch) > max_w and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        lines.append(cur)
    else:
        for w_ in text.split():
            t = (cur + " " + w_).strip()
            if font.getlength(t) > max_w and cur:
                lines.append(cur)
                cur = w_
            else:
                cur = t
        lines.append(cur)
    lh = int(font_size * 1.38)
    img = Image.new("RGBA", (W, lh * len(lines) + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for k, line in enumerate(lines):
        x = (W - font.getlength(line)) / 2
        d.text((x, 8 + k * lh), line, font=font, fill=(255, 255, 255, 255),
               stroke_width=3, stroke_fill=(10, 10, 10, 230))
    img.save(path)


def _paper_bg(W, H, color=(239, 231, 216)):
    img = Image.new("RGB", (W, H), color)
    rnd = random.Random(7)
    px = img.load()
    for _ in range(W * H // 35):
        x, y = rnd.randrange(W), rnd.randrange(H)
        dv = rnd.randint(-9, 9)
        r, g, b = px[x, y]
        px[x, y] = (max(0, min(255, r + dv)), max(0, min(255, g + dv)), max(0, min(255, b + dv)))
    return img


def _fit(d, text, base, W, bold=True):
    size = base
    f = _font(text, size, bold)
    while f.getlength(text) > W * 0.92 and size > 16:
        size -= 2
        f = _font(text, size, bold)
    return f


def _title_card(cfg, W, H, path):
    img = _paper_bg(W, H).convert("RGBA")
    d = ImageDraw.Draw(img)
    lines = cfg.get("title_lines", ["UNTITLED"])
    base = 92 if max(len(l) for l in lines) <= 12 else 72
    y = int(H * 0.36)
    d.ellipse((W / 2 - 16, y - 46, W / 2 + 16, y - 14), fill=RED)
    for line in lines:
        f = _fit(d, line, base, W)
        d.text(((W - f.getlength(line)) / 2, y), line, font=f, fill=(24, 24, 24, 255))
        y += int(f.size * 1.2)
    sub = cfg.get("title_sub", "")
    if sub:
        f = _fit(d, sub, 26, W, bold=False)
        d.text(((W - f.getlength(sub)) / 2, y + 40), sub, font=f, fill=(90, 82, 66, 255))
    img.convert("RGB").save(path, quality=95)


def _end_card(cfg, W, H, path):
    img = Image.new("RGB", (W, H), (16, 24, 40)).convert("RGBA")
    d = ImageDraw.Draw(img)
    main = cfg.get("end_main", "MADE ON ATLAS CLOUD")
    f = _fit(d, main, 52 if W >= 1000 else 44, W)
    y = int(H * 0.42)
    d.text(((W - f.getlength(main)) / 2, y), main, font=f, fill=(255, 255, 255, 255))
    y += 92
    for r_ in cfg.get("end_rows", []):
        f = _fit(d, r_, 24, W, bold=False)
        d.text(((W - f.getlength(r_)) / 2, y), r_, font=f, fill=(168, 180, 200, 255))
        y += 42
    img.convert("RGB").save(path, quality=95)


def _chunks(text):
    limit = 18 if CJK.search(text) else 58
    if len(text) <= limit:
        return [text]
    if CJK.search(text):
        puncts = [m.start() for m in re.finditer(r"[，。；！？—,]", text[:-1])]
        best = min(puncts, key=lambda p: abs(p - len(text) // 2)) if puncts else len(text) // 2
        return [c for c in (text[:best + 1], text[best + 1:]) if c.strip()]
    words = text.split()
    mid = len(words) // 2
    best = mid
    for k in range(max(1, mid - 3), min(len(words) - 1, mid + 4)):
        if words[k - 1].endswith((".", ",", "—", ":", "?")):
            best = k
            break
    return [c for c in (" ".join(words[:best]), " ".join(words[best:])) if c.strip()]


def build_overlays(project_dir):
    cfg = json.load(open(os.path.join(project_dir, "scenes.json")))
    W, H = cfg.get("width", 1280), cfg.get("height", 720)
    out = os.path.join(project_dir, "out", "overlays")
    os.makedirs(out, exist_ok=True)
    banner_size = 44 if W >= 1000 else 38
    sub_size = 34 if W >= 1000 else 30
    for s in cfg["scenes"]:
        i = s["id"]
        torn_banner(s["headline"], font_size=banner_size, seed=100 + i).save(
            os.path.join(out, f"headline_{i}.png"))
        chunks = _chunks(s["narration"])
        for k, c in enumerate(chunks):
            _subtitle_png(c, os.path.join(out, f"sub_{i}_{k}.png"), W, font_size=sub_size)
        json.dump(chunks, open(os.path.join(out, f"sub_{i}.json"), "w"), ensure_ascii=False)
    _title_card(cfg, W, H, os.path.join(out, "title.jpg"))
    _end_card(cfg, W, H, os.path.join(out, "end.jpg"))
    print(f"overlays: {len(cfg['scenes'])} scenes + title + end", flush=True)


if __name__ == "__main__":
    build_overlays(sys.argv[1])
