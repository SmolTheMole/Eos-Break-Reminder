"""The Eos mark: an orange orb with an up-chevron rising over two dawn lines, on a dark tile.

Drawn with Pillow at 4x and scaled down, so it stays crisp at 16 px (tray) and 256 px (exe, repo avatar).
Run `python -m eos.icon` to regenerate assets/eos.ico and assets/eos.png.
"""
from __future__ import annotations

from pathlib import Path
from typing import Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter

BASE = 1024
TILE_TOP, TILE_BOTTOM = (48, 47, 44), (30, 30, 28)
ON_ORB = (36, 23, 10)


def _lerp(a: Tuple[int, ...], b: Tuple[int, ...], t: float) -> Tuple[int, ...]:
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def _vgradient(size: int, top, bottom) -> Image.Image:
    col = Image.new("RGB", (1, size))
    col.putdata([_lerp(top, bottom, y / (size - 1)) for y in range(size)])
    return col.resize((size, size))


def _orb(d: int, light, deep) -> Image.Image:
    """Diagonal gradient disc with a soft highlight, d px wide."""
    g = Image.new("RGB", (d, d))
    px = []
    for y in range(d):
        for x in range(d):
            px.append(_lerp(light, deep, min(1.0, max(0.0, (x * 0.45 + y * 0.9) / (d * 1.2)))))
    g.putdata(px)
    mask = Image.new("L", (d, d), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, d - 1, d - 1], fill=255)
    out = g.convert("RGBA")
    out.putalpha(mask)
    return out


def render(size: int = 256, state: str = "normal", accent: Tuple[int, int, int] = (242, 184, 128)) -> Image.Image:
    """state: normal | paused (grey orb) | deferred (orange tile, dark orb: a break is waiting)
    | standing (green orb)."""
    S = BASE
    light = _lerp(accent, (255, 255, 255), 0.30)
    deep = _lerp(accent, (150, 70, 20), 0.30)
    tile_top, tile_bottom = TILE_TOP, TILE_BOTTOM
    line = accent
    chevron = ON_ORB
    if state == "paused":
        light, deep, line = (176, 173, 166), (120, 118, 112), (120, 118, 112)
    elif state == "standing":
        light, deep, line, chevron = (178, 224, 178), (92, 158, 112), (130, 194, 142), (14, 34, 20)
    elif state == "deferred":
        tile_top, tile_bottom = _lerp(accent, (255, 255, 255), 0.12), _lerp(accent, (150, 70, 20), 0.12)
        light, deep, line, chevron = (46, 40, 34), (30, 26, 22), (46, 40, 34), accent

    # tile
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    tile = _vgradient(S, tile_top, tile_bottom).convert("RGBA")
    tmask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(tmask).rounded_rectangle([24, 24, S - 25, S - 25], radius=230, fill=255)
    img.paste(tile, (0, 0), tmask)

    # glow behind the orb
    cx, cy, r = S // 2, 468, 262
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([cx - r - 70, cy - r - 70, cx + r + 70, cy + r + 70], fill=line + (110,))
    glow = glow.filter(ImageFilter.GaussianBlur(70))
    glow.putalpha(ImageChops.multiply(glow.getchannel("A"), tmask))
    img = Image.alpha_composite(img, glow)

    # orb with a soft drop shadow
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse([cx - r, cy - r + 26, cx + r, cy + r + 26], fill=(0, 0, 0, 120))
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(26)))
    orb = _orb(2 * r, light, deep)
    img.alpha_composite(orb, (cx - r, cy - r))

    # up-chevron
    d = ImageDraw.Draw(img)
    w, h, th = 118, 96, 66
    pts = [(cx - w, cy + h * 0.55), (cx, cy - h * 0.55), (cx + w, cy + h * 0.55)]
    d.line(pts, fill=chevron + (255,), width=th, joint="curve")
    for x, y in (pts[0], pts[2]):
        d.ellipse([x - th / 2, y - th / 2, x + th / 2, y + th / 2], fill=chevron + (255,))

    # dawn lines under the orb
    for y, half, alpha in ((832, 250, 235), (916, 130, 120)):
        d.rounded_rectangle([cx - half, y - 24, cx + half, y + 24], radius=24, fill=line + (alpha,))

    return img.resize((size, size), Image.LANCZOS)


def save_assets(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    big = render(512)
    big.save(folder / "eos.png")
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    render(256).save(folder / "eos.ico", format="ICO", sizes=[(s, s) for s in sizes])


if __name__ == "__main__":
    save_assets(Path(__file__).resolve().parent / "assets")
    print("wrote assets/eos.ico and assets/eos.png")
