"""Theme (colours, the bundled Inter font) and anti-aliased Pillow drawing helpers.

Two kinds of surface use this:
  * Tk windows (break screen, settings): text is real Tk text in Inter, which is
    loaded privately for this process at startup (no install, no admin);
    shapes are Pillow images composited onto the exact background they cover.
  * Layered windows (cursor nudges, posture arrow, toasts): the whole frame is
    an RGBA Pillow image with true per-pixel transparency, so text is drawn
    with Pillow from the same Inter files.
"""
from __future__ import annotations

import logging
import math
import sys
import tkinter.font as tkfont
from pathlib import Path
from typing import Dict, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFont

log = logging.getLogger(__name__)

ASSETS = Path(__file__).resolve().parent / "assets"
FONT_FILES = {
    "light": "Inter-Light.ttf",
    "regular": "Inter-Regular.ttf",
    "medium": "Inter-Medium.ttf",
    "semibold": "Inter-SemiBold.ttf",
}
# Windows (GDI) sees each static weight as its own family.
TK_FAMILIES = {
    "light": ["Inter Light", "Segoe UI Light", "Segoe UI", "DejaVu Sans"],
    "regular": ["Inter", "Segoe UI", "DejaVu Sans"],
    "medium": ["Inter Medium", "Segoe UI Semibold", "Segoe UI", "DejaVu Sans"],
    "semibold": ["Inter SemiBold", "Segoe UI Semibold", "Segoe UI", "DejaVu Sans"],
}

# ------------------------------------------------------------------ colours
THEME: Dict[str, object] = {"accent": (242, 184, 128)}   # Frosted, orange accent (#f2b880)
ON_ACCENT = "#24170a"            # text on an accent fill

TEXT = "#f4f6f8"
TEXT_DIM = "#b4bec8"
TEXT_MUTED = "#9aa6b2"
TEXT_FAINT = "#8a96a2"

# Nudges and toasts: dark glass
GLASS = (22, 27, 34, 240)
GLASS_BORDER = (255, 255, 255, 36)

# Settings window: Claude-like muted greys
GREY = {
    "window": "#262624",
    "sidebar": "#1f1e1d",
    "line": "#33322f",
    "card": "#2e2e2b",
    "card_border": "#3a3935",
    "control": "#3a3935",
    "control_hover": "#45443f",
    "track": "#4a4944",
    "nav_hover": "#2b2a27",
    "text": "#f5f4ef",
    "text2": "#c3c0b6",
    "text3": "#9b988e",
}

SS = 3  # supersampling factor for anti-aliasing


def accent() -> Tuple[int, int, int]:
    return THEME["accent"]  # type: ignore[return-value]


def accent_hex() -> str:
    r, g, b = accent()
    return f"#{r:02x}{g:02x}{b:02x}"


def set_accent(hex_color: str) -> None:
    try:
        h = hex_color.strip().lstrip("#")
        THEME["accent"] = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except (ValueError, IndexError):
        log.warning("bad accent colour %r, keeping %s", hex_color, accent_hex())


def mix(c1: str, c2: str, t: float) -> str:
    """Blend two #rrggbb colours: t=0 -> c1, t=1 -> c2 (Tk has no alpha)."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def rgba(rgb: Tuple[int, int, int], a: int) -> Tuple[int, int, int, int]:
    return (rgb[0], rgb[1], rgb[2], a)


# -------------------------------------------------------------------- fonts
def apply_window_icon(win, delay_ms: int = 0) -> None:
    """Give a Tk window the Eos icon (Windows title bar and taskbar). Never raises.

    customtkinter sets its own icon ~200 ms after a window opens, so pass delay_ms=300 for CTk windows."""
    ico = ASSETS / "eos.ico"
    if sys.platform != "win32" or not ico.exists():
        return

    def _do():
        try:
            win.iconbitmap(str(ico))
        except Exception:
            pass

    if delay_ms:
        try:
            win.after(delay_ms, _do)
        except Exception:
            pass
    else:
        _do()


def load_private_fonts() -> int:
    """Make Inter available to Tk for this process only. Call before creating Tk."""
    if sys.platform != "win32":
        return 0
    import ctypes
    loaded = 0
    try:
        gdi32 = ctypes.WinDLL("gdi32")
        fn = gdi32.AddFontResourceExW
        fn.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
        fn.restype = ctypes.c_int
        for name in FONT_FILES.values():
            path = ASSETS / "fonts" / name
            if path.exists() and fn(str(path), 0x10, None) > 0:  # FR_PRIVATE
                loaded += 1
    except Exception:
        log.exception("could not load the bundled fonts; falling back to Segoe UI")
    log.info("bundled fonts loaded: %d/%d", loaded, len(FONT_FILES))
    return loaded


_family_cache: dict = {}


def _pick(root, candidates) -> str:
    key = tuple(candidates)
    if key not in _family_cache:
        available = set(tkfont.families(root))
        _family_cache[key] = next((c for c in candidates if c in available), candidates[-1])
    return _family_cache[key]


def tk_family(root, kind: str) -> str:
    return _pick(root, TK_FAMILIES.get(kind, TK_FAMILIES["regular"]))


def font(root, kind: str, px: float) -> tuple:
    """Tk font tuple. kind: light | regular | medium | semibold. Negative size = pixels."""
    size = -max(8, int(round(px)))
    fam = tk_family(root, kind)
    if kind in ("semibold", "medium") and not any(w in fam for w in ("SemiBold", "Semibold", "Medium")):
        return (fam, size, "bold")
    return (fam, size)


_pil_cache: dict = {}


def pil_font(kind: str, px: float) -> ImageFont.ImageFont:
    key = (kind, int(round(px)))
    if key not in _pil_cache:
        path = ASSETS / "fonts" / FONT_FILES.get(kind, FONT_FILES["regular"])
        try:
            _pil_cache[key] = ImageFont.truetype(str(path), key[1])
        except OSError:
            log.warning("font %s missing; using Pillow's default", path)
            _pil_cache[key] = ImageFont.load_default(key[1])
    return _pil_cache[key]


# ------------------------------------------------------------ Pillow shapes
def rounded_layer(size, radius, fill, outline=None, width=0) -> Image.Image:
    """Anti-aliased rounded rectangle on a transparent RGBA layer."""
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    big = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle([0, 0, w * SS - 1, h * SS - 1], radius=radius * SS, fill=fill,
                        outline=outline, width=int(width * SS) if outline else 0)
    return big.resize((w, h), Image.LANCZOS)


def composite(base: Image.Image, layer: Image.Image, xy=(0, 0)) -> Image.Image:
    out = base.convert("RGBA")
    out.alpha_composite(layer, dest=(int(xy[0]), int(xy[1])))
    return out.convert("RGB")


class PillRenderer:
    """Renders a pill button (optionally with a left-to-right progress fill) over a background patch."""

    def __init__(self, patch: Image.Image, radius: float, outline_w: float):
        self.patch = patch
        self.radius = radius
        self.outline_w = outline_w
        self._prog_layer = None

    def render(self, fill, outline, progress: float = 0.0, prog_fill=None) -> Image.Image:
        w, h = self.patch.size
        layer = rounded_layer((w, h), self.radius, fill, outline, self.outline_w)
        if progress > 0 and prog_fill:
            if self._prog_layer is None:
                self._prog_layer = rounded_layer((w, h), self.radius, prog_fill)
            cut = Image.new("L", (w, h), 0)
            ImageDraw.Draw(cut).rectangle([0, 0, int(w * min(1.0, progress)), h], fill=255)
            prog = self._prog_layer.copy()
            prog.putalpha(ImageChops.multiply(prog.getchannel("A"), cut))
            layer = Image.alpha_composite(layer, prog)
        return composite(self.patch, layer)


def ring_layer(d_px: int, remaining: float, width: float, color, track=(255, 255, 255, 34)) -> Image.Image:
    """Transparent RGBA countdown ring: faint full track plus an arc for the remaining fraction."""
    big = Image.new("RGBA", (d_px * SS, d_px * SS), (0, 0, 0, 0))
    dr = ImageDraw.Draw(big)
    w = max(1, int(width * SS))
    pad = w // 2 + SS
    box = [pad, pad, d_px * SS - pad, d_px * SS - pad]
    dr.ellipse(box, outline=track, width=w)
    remaining = max(0.0, min(1.0, remaining))
    if remaining > 0.001:
        start, end = -90.0, -90.0 + 360.0 * remaining
        dr.arc(box, start=start, end=end, fill=color, width=w)
        r = (box[2] - box[0]) / 2 - w / 2 + 0.5
        c = d_px * SS / 2
        for ang in (start, end):  # round caps
            x = c + r * math.cos(math.radians(ang))
            y = c + r * math.sin(math.radians(ang))
            dr.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=color)
    return big.resize((d_px, d_px), Image.LANCZOS)


def ring(patch: Image.Image, remaining: float, width: float) -> Image.Image:
    """Countdown ring composited onto an opaque background patch (for Tk)."""
    layer = ring_layer(patch.size[0], remaining, width, rgba(accent(), 255), track=(255, 255, 255, 33))
    return composite(patch, layer)


def fmt_clock(seconds: float) -> str:
    s = max(0, int(seconds + 0.999))
    return f"{s // 60}:{s % 60:02d}"


def fmt_short(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    if seconds % 60 == 0:
        return f"{seconds // 60} min"
    return fmt_clock(seconds)
