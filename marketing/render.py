"""Render on-brand social assets from a JSON spec: images, LinkedIn carousel PDFs, short videos.

    python -m marketing.render spec.json --out marketing_out/2026-12-21

spec.json:
{
  "assets": [
    {"name": "li_morning", "type": "card", "format": "portrait",
     "kicker": "Working capital", "stat": "Rs 22 lakh / yr", "headline": "What Rs 1 crore of idle stock costs",
     "body": "11.5% interest + 4.5% space + 2.5% insurance + 3.5% scrap = 22% a year.",
     "footer": "Illustrative formula, not a client result"},
    {"name": "li_carousel", "type": "carousel", "format": "portrait", "slides": [{...card fields...}, ...]},
    {"name": "reel", "type": "video", "format": "story", "seconds_per_slide": 3, "slides": [{...}, ...]}
  ]
}

Cards: PNG. Carousels: one PNG per slide plus a PDF for a LinkedIn document post.
Videos: silent 1080x1920 H.264 MP4 (add trending audio in the app). Formats come from brand.json.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
BRAND: dict[str, Any] = json.loads((HERE / "brand.json").read_text(encoding="utf-8"))
C = BRAND["colors"]


def _font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    for path in BRAND["fonts"][kind]:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines: list[str] = []
    for para in str(text).split("\n"):
        words, line = para.split(), ""
        for word in words:
            trial = f"{line} {word}".strip()
            if draw.textlength(trial, font=font) <= width or not line:
                line = trial
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def _fit(draw: ImageDraw.ImageDraw, text: str, kind: str, width: int, max_h: int, big: int, small: int):
    """Largest font size (big -> small) whose wrapped text fits width x max_h."""
    for size in range(big, small - 1, -4):
        font = _font(kind, size)
        lines = _wrap(draw, text, font, width)
        if len(lines) * int(size * 1.18) <= max_h:
            return font, lines, size
    font = _font(kind, small)
    return font, _wrap(draw, text, font, width), small


def render_card(slide: dict[str, Any], fmt: str, page: str = "") -> Image.Image:
    w, h = BRAND["formats"][fmt]
    img = Image.new("RGB", (w, h), C["navy"])
    d = ImageDraw.Draw(img)
    pad = int(w * 0.08)
    inner = w - 2 * pad
    scale = w / 1080

    d.rectangle([0, 0, w, int(10 * scale)], fill=C["amber"])
    mark = _font("bold", int(30 * scale))
    d.text((pad, int(60 * scale)), " ".join(BRAND["wordmark"]), font=mark, fill=C["amber"])
    if page:
        pf = _font("regular", int(28 * scale))
        d.text((w - pad - d.textlength(page, font=pf), int(62 * scale)), page, font=pf, fill=C["slate_dim"])

    y = int(150 * scale) if h > w * 0.7 else int(120 * scale)
    footer_h = int(120 * scale)
    if slide.get("kicker"):
        kf = _font("semibold", int(30 * scale))
        d.text((pad, y), str(slide["kicker"]).upper(), font=kf, fill=C["slate"])
        y += int(60 * scale)
    if slide.get("stat"):
        sf, slines, ssize = _fit(d, str(slide["stat"]), "bold", inner, int(h * 0.22), int(150 * scale), int(64 * scale))
        for ln in slines:
            d.text((pad, y), ln, font=sf, fill=C["amber"])
            y += int(ssize * 1.12)
        y += int(20 * scale)
    remaining = h - y - footer_h - int(40 * scale)
    if slide.get("headline"):
        share = 0.55 if slide.get("body") else 0.9
        hf, hlines, hsize = _fit(d, str(slide["headline"]), "bold", inner, int(remaining * share),
                                 int(84 * scale), int(44 * scale))
        for ln in hlines:
            d.text((pad, y), ln, font=hf, fill=C["slate_white"])
            y += int(hsize * 1.18)
        y += int(24 * scale)
    if slide.get("body"):
        bf, blines, bsize = _fit(d, str(slide["body"]), "regular", inner, h - y - footer_h - int(30 * scale),
                                 int(40 * scale), int(26 * scale))
        for ln in blines:
            d.text((pad, y), ln, font=bf, fill=C["slate"])
            y += int(bsize * 1.3)

    fy = h - footer_h
    d.line([pad, fy, w - pad, fy], fill=C["amber"], width=max(2, int(3 * scale)))
    ff = _font("semibold", int(28 * scale))
    d.text((pad, fy + int(28 * scale)), str(slide.get("cta") or BRAND["default_cta"]), font=ff, fill=C["slate_white"])
    if slide.get("footer"):
        nf = _font("regular", int(22 * scale))
        d.text((pad, fy + int(70 * scale)), str(slide["footer"]), font=nf, fill=C["slate_dim"])
    return img


def render_video(slides: list[dict[str, Any]], fmt: str, out: Path, seconds: float = 3.0) -> Path:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is not installed: run `apt-get install -y ffmpeg` or skip video assets")
    fade = 0.4
    with tempfile.TemporaryDirectory() as tmp:
        clips = []
        for i, slide in enumerate(slides):
            png = Path(tmp) / f"s{i}.png"
            render_card(slide, fmt, page="").save(png)
            clip = Path(tmp) / f"c{i}.mp4"
            vf = f"fade=t=in:st=0:d={fade},fade=t=out:st={seconds - fade}:d={fade},format=yuv420p"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-t", str(seconds), "-i", str(png),
                            "-vf", vf, "-r", "30", "-c:v", "libx264", "-an", str(clip)], check=True)
            clips.append(clip)
        listing = Path(tmp) / "list.txt"
        listing.write_text("".join(f"file '{c}'\n" for c in clips), encoding="utf-8")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                        "-c", "copy", "-movflags", "+faststart", str(out)], check=True)
    return out


def render(spec: dict[str, Any], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    for asset in spec["assets"]:
        name, kind, fmt = asset["name"], asset.get("type", "card"), asset.get("format", "square")
        if kind == "card":
            path = out_dir / f"{name}.png"
            render_card(asset, fmt).save(path)
            made.append(path)
        elif kind == "carousel":
            slides = asset["slides"]
            images = [render_card(s, fmt, page=f"{i + 1}/{len(slides)}") for i, s in enumerate(slides)]
            for i, im in enumerate(images, start=1):
                p = out_dir / f"{name}_{i:02d}.png"
                im.save(p)
                made.append(p)
            pdf = out_dir / f"{name}.pdf"
            images[0].save(pdf, save_all=True, append_images=images[1:], resolution=150)
            made.append(pdf)
        elif kind == "video":
            made.append(render_video(asset["slides"], fmt, out_dir / f"{name}.mp4", float(asset.get("seconds_per_slide", 3))))
        else:
            raise ValueError(f"unknown asset type: {kind}")
    return made


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render Operationalyst social assets")
    ap.add_argument("spec", type=Path)
    ap.add_argument("--out", type=Path, default=Path("marketing_out"))
    args = ap.parse_args(argv)
    for path in render(json.loads(args.spec.read_text(encoding="utf-8")), args.out):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
