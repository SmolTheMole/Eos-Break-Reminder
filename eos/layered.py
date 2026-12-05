"""A floating, see-through, click-through window that shows an RGBA image.

Used for cursor nudges, the posture arrow and corner toasts. On Windows it's a
native layered popup (UpdateLayeredWindow with per-pixel alpha): soft shadows,
smooth edges, mouse clicks pass straight through to whatever is underneath, and
it can never take focus. That makes it safe over games, calls and typing.

Elsewhere (development only) it falls back to a plain Tk window.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import tkinter as tk
from typing import Tuple

from PIL import Image, ImageTk

log = logging.getLogger(__name__)
IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    from ctypes import wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                    ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [("BlendOp", wt.BYTE), ("BlendFlags", wt.BYTE),
                    ("SourceConstantAlpha", wt.BYTE), ("AlphaFormat", wt.BYTE)]

    def _sig(fn, args, res):
        fn.argtypes, fn.restype = args, res

    _sig(user32.CreateWindowExW, [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID], wt.HWND)
    _sig(user32.DestroyWindow, [wt.HWND], wt.BOOL)
    _sig(user32.ShowWindow, [wt.HWND, ctypes.c_int], wt.BOOL)
    _sig(user32.SetWindowPos, [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               wt.UINT], wt.BOOL)
    _sig(user32.UpdateLayeredWindow, [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE),
                                      wt.HDC, ctypes.POINTER(wt.POINT), wt.DWORD, ctypes.POINTER(BLENDFUNCTION),
                                      wt.DWORD], wt.BOOL)
    _sig(user32.GetDC, [wt.HWND], wt.HDC)
    _sig(user32.ReleaseDC, [wt.HWND, wt.HDC], ctypes.c_int)
    _sig(gdi32.CreateCompatibleDC, [wt.HDC], wt.HDC)
    _sig(gdi32.DeleteDC, [wt.HDC], wt.BOOL)
    _sig(gdi32.CreateDIBSection, [wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT, ctypes.POINTER(ctypes.c_void_p),
                                  wt.HANDLE, wt.DWORD], wt.HBITMAP)
    _sig(gdi32.SelectObject, [wt.HDC, wt.HGDIOBJ], wt.HGDIOBJ)
    _sig(gdi32.DeleteObject, [wt.HGDIOBJ], wt.BOOL)
    _sig(kernel32.GetModuleHandleW, [wt.LPCWSTR], wt.HMODULE)

    WS_POPUP = 0x80000000
    EX_STYLE = (0x00080000      # WS_EX_LAYERED
                | 0x00000020    # WS_EX_TRANSPARENT: clicks go through
                | 0x00000008    # WS_EX_TOPMOST
                | 0x00000080    # WS_EX_TOOLWINDOW: not in Alt+Tab or the taskbar
                | 0x08000000)   # WS_EX_NOACTIVATE: never takes focus
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40


def premultiplied_bgra(img: Image.Image) -> bytes:
    """RGBA -> premultiplied BGRA bytes, the format UpdateLayeredWindow wants."""
    r, g, b, a = img.convert("RGBA").convert("RGBa").split()
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


class _Win32Layered:
    def __init__(self):
        self.hwnd = user32.CreateWindowExW(EX_STYLE, "STATIC", "Eos", WS_POPUP, 0, 0, 1, 1,
                                           None, None, kernel32.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise OSError(f"CreateWindowExW failed ({ctypes.get_last_error()})")
        self.memdc = None
        self.hbmp = None
        self.old = None
        self.bits = ctypes.c_void_p()
        self.size: Tuple[int, int] = (0, 0)
        self.visible = False

    def _ensure_dib(self, w: int, h: int) -> None:
        if (w, h) == self.size and self.memdc:
            return
        self._free_dib()
        screen = user32.GetDC(None)
        self.memdc = gdi32.CreateCompatibleDC(screen)
        user32.ReleaseDC(None, screen)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down rows
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB
        self.bits = ctypes.c_void_p()
        self.hbmp = gdi32.CreateDIBSection(self.memdc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not self.hbmp or not self.bits.value:
            raise OSError(f"CreateDIBSection failed ({ctypes.get_last_error()})")
        self.old = gdi32.SelectObject(self.memdc, self.hbmp)
        self.size = (w, h)

    def _free_dib(self) -> None:
        if self.memdc:
            if self.old:
                gdi32.SelectObject(self.memdc, self.old)
            if self.hbmp:
                gdi32.DeleteObject(self.hbmp)
            gdi32.DeleteDC(self.memdc)
        self.memdc = self.hbmp = self.old = None
        self.size = (0, 0)

    def show(self, img: Image.Image, x: int, y: int) -> None:
        w, h = img.size
        self._ensure_dib(w, h)
        data = premultiplied_bgra(img)
        ctypes.memmove(self.bits, data, len(data))
        dst, src, size = wt.POINT(int(x), int(y)), wt.POINT(0, 0), wt.SIZE(w, h)
        blend = BLENDFUNCTION(0, 0, 255, 1)  # AC_SRC_OVER, per-pixel alpha
        if not user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(dst), ctypes.byref(size), self.memdc,
                                          ctypes.byref(src), 0, ctypes.byref(blend), 2):  # ULW_ALPHA
            raise OSError(f"UpdateLayeredWindow failed ({ctypes.get_last_error()})")
        if not self.visible:
            user32.SetWindowPos(self.hwnd, wt.HWND(-1), 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
            self.visible = True

    def raise_top(self) -> None:
        if self.visible:
            user32.SetWindowPos(self.hwnd, wt.HWND(-1), 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def hide(self) -> None:
        if self.visible:
            user32.ShowWindow(self.hwnd, 0)
            self.visible = False

    def destroy(self) -> None:
        self.hide()
        self._free_dib()
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None


class _TkFallback:
    """Development stand-in: no real transparency, composited onto a dark backdrop."""

    def __init__(self, root: tk.Misc):
        self.top = tk.Toplevel(root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.label = tk.Label(self.top, bd=0, highlightthickness=0, bg="#3a3f46")
        self.label.pack()
        self.photo = None
        self.visible = False

    def show(self, img: Image.Image, x: int, y: int) -> None:
        base = Image.new("RGBA", img.size, (58, 63, 70, 255))
        base.alpha_composite(img.convert("RGBA"))
        self.photo = ImageTk.PhotoImage(base.convert("RGB"))
        self.label.configure(image=self.photo)
        self.top.geometry(f"{img.size[0]}x{img.size[1]}+{int(x)}+{int(y)}")
        if not self.visible:
            self.top.deiconify()
            self.visible = True

    def raise_top(self) -> None:
        pass

    def hide(self) -> None:
        if self.visible:
            self.top.withdraw()
            self.visible = False

    def destroy(self) -> None:
        try:
            self.top.destroy()
        except Exception:
            pass


class LayeredWindow:
    """show(img, x, y) draws/moves it; hide(); destroy(). Errors are logged, never raised."""

    def __init__(self, root: tk.Misc):
        self.impl = None
        self.failed = False
        try:
            self.impl = _Win32Layered() if IS_WINDOWS else _TkFallback(root)
        except Exception:
            log.exception("could not create a layered window")
            self.failed = True

    def show(self, img: Image.Image, x: int, y: int) -> bool:
        if self.impl is None:
            return False
        try:
            self.impl.show(img, x, y)
            return True
        except Exception:
            log.exception("layered window update failed")
            self.failed = True
            return False

    def raise_top(self) -> None:
        try:
            if self.impl:
                self.impl.raise_top()
        except Exception:
            pass

    def hide(self) -> None:
        try:
            if self.impl:
                self.impl.hide()
        except Exception:
            log.debug("hide failed", exc_info=True)

    def destroy(self) -> None:
        try:
            if self.impl:
                self.impl.destroy()
        except Exception:
            log.debug("destroy failed", exc_info=True)
        self.impl = None

    @property
    def visible(self) -> bool:
        return bool(self.impl and self.impl.visible)
