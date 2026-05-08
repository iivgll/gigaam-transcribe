"""Генерит иконку приложения (PNG + .icns)."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _find_font(size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        "/System/Library/Fonts/SFNS.ttf",
        "/System/Library/Fonts/SFNSDisplay.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    for p in candidates:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _rounded_mask(size: int, radius_ratio: float = 0.22) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    r = int(size * radius_ratio)
    d.rounded_rectangle((0, 0, size, size), radius=r, fill=255)
    return mask


def _gradient(size: int, top: tuple, bottom: tuple) -> Image.Image:
    img = Image.new("RGB", (size, size), top)
    for y in range(size):
        t = y / (size - 1)
        r = int(top[0] + (bottom[0] - top[0]) * t)
        g = int(top[1] + (bottom[1] - top[1]) * t)
        b = int(top[2] + (bottom[2] - top[2]) * t)
        ImageDraw.Draw(img).line([(0, y), (size, y)], fill=(r, g, b))
    return img


def make_png(size: int = 1024) -> Image.Image:
    bg = _gradient(size, (60, 100, 220), (130, 60, 200))
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(bg, (0, 0), _rounded_mask(size))

    d = ImageDraw.Draw(out)
    font = _find_font(int(size * 0.42))
    text = "GA"
    bbox = d.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pos = ((size - tw) // 2 - bbox[0], (size - th) // 2 - bbox[1] - int(size * 0.02))
    d.text(pos, text, fill=(255, 255, 255, 255), font=font)

    # маленький микрофон-точка снизу
    mic_r = int(size * 0.04)
    cx, cy = size // 2, int(size * 0.85)
    d.ellipse((cx - mic_r, cy - mic_r, cx + mic_r, cy + mic_r), fill=(255, 255, 255, 220))
    return out


def write_icns(out_icns: Path) -> None:
    src = make_png(1024)
    with tempfile.TemporaryDirectory() as td:
        iconset = Path(td) / "Icon.iconset"
        iconset.mkdir()
        for sz, name in [
            (16, "icon_16x16.png"), (32, "icon_16x16@2x.png"),
            (32, "icon_32x32.png"), (64, "icon_32x32@2x.png"),
            (128, "icon_128x128.png"), (256, "icon_128x128@2x.png"),
            (256, "icon_256x256.png"), (512, "icon_256x256@2x.png"),
            (512, "icon_512x512.png"), (1024, "icon_512x512@2x.png"),
        ]:
            src.resize((sz, sz), Image.LANCZOS).save(iconset / name)
        out_icns.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out_icns)], check=True)


def write_png(out_png: Path) -> None:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    make_png(512).save(out_png)


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    write_png(here / "icon.png")
    write_icns(here / "GigaAM.icns")
    print(f"✓ {here}/icon.png")
    print(f"✓ {here}/GigaAM.icns")
