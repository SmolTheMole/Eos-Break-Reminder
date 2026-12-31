"""Thin ctypes wrappers around the Win32 calls Eos needs.

Every function catches its own errors and returns a neutral value, so a single
failing API never takes the app down; failures are logged once at DEBUG level.
Off Windows they return harmless fakes, which lets the UI be developed elsewhere.
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

log = logging.getLogger(__name__)
IS_WINDOWS = sys.platform == "win32"
VK_ESCAPE = 0x1B


@dataclass
class Monitor:
    left: int
    top: int
    width: int
    height: int
    work_left: int
    work_top: int
    work_width: int
    work_height: int
    dpi: int = 96
    primary: bool = False
    name: str = ""

    @property
    def scale(self) -> float:
        return self.dpi / 96.0


@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    process: str
    title: str
    cls: str
    fullscreen: bool
    path: str = ""


_warned = set()


def _fail(name: str) -> None:
    if name not in _warned:
        _warned.add(name)
        log.debug("win32 call %s failed", name, exc_info=True)


# =============================================================================
if IS_WINDOWS:
    from ctypes import wintypes as wt
    import winreg

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32")
    powrprof = ctypes.WinDLL("powrprof")
    try:
        shcore = ctypes.WinDLL("shcore")
    except OSError:
        shcore = None
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
    except OSError:
        dwmapi = None

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT),
                    ("dwFlags", wt.DWORD), ("szDevice", wt.WCHAR * 32)]

    MONITORENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)
    WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def _sig(fn, argtypes, restype=wt.BOOL):
        fn.argtypes = argtypes
        fn.restype = restype

    _sig(user32.GetLastInputInfo, [ctypes.POINTER(LASTINPUTINFO)])
    _sig(kernel32.GetTickCount, [], wt.DWORD)
    _sig(user32.GetForegroundWindow, [], wt.HWND)
    _sig(user32.GetWindowThreadProcessId, [wt.HWND, ctypes.POINTER(wt.DWORD)], wt.DWORD)
    _sig(user32.GetWindowTextLengthW, [wt.HWND], ctypes.c_int)
    _sig(user32.GetWindowTextW, [wt.HWND, wt.LPWSTR, ctypes.c_int], ctypes.c_int)
    _sig(user32.GetClassNameW, [wt.HWND, wt.LPWSTR, ctypes.c_int], ctypes.c_int)
    _sig(user32.GetWindowRect, [wt.HWND, ctypes.POINTER(wt.RECT)])
    _sig(user32.MonitorFromWindow, [wt.HWND, wt.DWORD], wt.HMONITOR)
    _sig(user32.GetMonitorInfoW, [wt.HMONITOR, ctypes.POINTER(MONITORINFOEXW)])
    _sig(user32.EnumDisplayMonitors, [wt.HDC, ctypes.POINTER(wt.RECT), MONITORENUMPROC, wt.LPARAM])
    _sig(user32.EnumWindows, [WNDENUMPROC, wt.LPARAM])
    _sig(user32.IsWindowVisible, [wt.HWND])
    _sig(user32.IsZoomed, [wt.HWND])
    _sig(user32.GetWindowLongW, [wt.HWND, ctypes.c_int], ctypes.c_long)
    _sig(user32.SetWindowLongW, [wt.HWND, ctypes.c_int, ctypes.c_long], ctypes.c_long)
    _sig(user32.SetWindowPos, [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT])
    _sig(user32.GetParent, [wt.HWND], wt.HWND)
    _sig(user32.SetForegroundWindow, [wt.HWND])
    _sig(user32.BringWindowToTop, [wt.HWND])
    _sig(user32.AttachThreadInput, [wt.DWORD, wt.DWORD, wt.BOOL])
    _sig(user32.keybd_event, [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_void_p], None)
    _sig(user32.GetAsyncKeyState, [ctypes.c_int], ctypes.c_short)
    _sig(user32.GetCursorPos, [ctypes.POINTER(wt.POINT)])
    _sig(user32.GetSystemMetrics, [ctypes.c_int], ctypes.c_int)
    _sig(user32.OpenInputDesktop, [wt.DWORD, wt.BOOL, wt.DWORD], wt.HANDLE)
    _sig(user32.GetUserObjectInformationW, [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD,
                                            ctypes.POINTER(wt.DWORD)])
    _sig(user32.CloseDesktop, [wt.HANDLE])
    _sig(user32.MessageBoxW, [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.UINT], ctypes.c_int)
    _sig(kernel32.GetCurrentThreadId, [], wt.DWORD)
    _sig(kernel32.OpenProcess, [wt.DWORD, wt.BOOL, wt.DWORD], wt.HANDLE)
    _sig(kernel32.QueryFullProcessImageNameW, [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)])
    _sig(kernel32.CloseHandle, [wt.HANDLE])
    _sig(kernel32.CreateMutexW, [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR], wt.HANDLE)
    _sig(shell32.SHQueryUserNotificationState, [ctypes.POINTER(ctypes.c_int)], ctypes.c_long)
    _sig(powrprof.CallNtPowerInformation, [ctypes.c_int, ctypes.c_void_p, wt.ULONG, ctypes.c_void_p, wt.ULONG],
         ctypes.c_long)
    _sig(user32.RegisterHotKey, [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT])
    _sig(user32.UnregisterHotKey, [wt.HWND, ctypes.c_int])
    _sig(user32.GetMessageW, [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT], ctypes.c_int)
    _sig(user32.PeekMessageW, [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT])
    _sig(user32.PostThreadMessageW, [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM])
    if shcore is not None:
        _sig(shcore.GetDpiForMonitor, [wt.HMONITOR, ctypes.c_int, ctypes.POINTER(wt.UINT),
                                       ctypes.POINTER(wt.UINT)], ctypes.c_long)
    if dwmapi is not None:
        _sig(dwmapi.DwmSetWindowAttribute, [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD], ctypes.c_long)

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CAPTION = 0x00C00000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000008, 0x00000080, 0x08000000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def _signed32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


# ----------------------------------------------------------------- process setup
def set_app_id(app_id: str = "Eos.BreakReminder") -> None:
    """Make the taskbar group and show this app's icon instead of pythonw.exe's. Fails safe."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(app_id))
    except (AttributeError, OSError):
        pass


def set_dpi_awareness() -> str:
    """Must run before any Tk window exists. Returns which mode was set."""
    if not IS_WINDOWS:
        return "n/a"
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes, fn.restype = [ctypes.c_void_p], wt.BOOL
        if fn(ctypes.c_void_p(-4)):  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
            return "per-monitor v2"
    except (AttributeError, OSError):
        pass
    try:
        if shcore is not None and shcore.SetProcessDpiAwareness(2) == 0:
            return "per-monitor"
    except (AttributeError, OSError):
        pass
    try:
        user32.SetProcessDPIAware()
        return "system"
    except (AttributeError, OSError):
        return "unaware"


_mutex = None


def acquire_single_instance(name: str = "Local\\Eos.SingleInstance", wait_s: float = 0) -> bool:
    """True if we are the only instance. With wait_s, retry (used after a self-restart)."""
    global _mutex
    if not IS_WINDOWS:
        return True
    deadline = time.time() + wait_s
    while True:
        h = kernel32.CreateMutexW(None, False, name)
        err = ctypes.get_last_error()
        if h and err != 183:  # 183 = ERROR_ALREADY_EXISTS
            _mutex = h  # keep the handle for the life of the process
            return True
        if h:
            kernel32.CloseHandle(h)
        if time.time() >= deadline:
            return False
        time.sleep(0.5)


def message_box(text: str, title: str = "Eos") -> None:
    if IS_WINDOWS:
        user32.MessageBoxW(None, text, title, 0x40 | 0x40000)  # info icon, topmost
    else:
        print(f"[{title}] {text}", file=sys.stderr)


# ----------------------------------------------------------------- input / session
def idle_seconds() -> float:
    if not IS_WINDOWS:
        return 0.0
    try:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        # both are 32-bit millisecond tick counts; the mask handles wrap-around
        return ((kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0
    except Exception:
        _fail("idle_seconds")
        return 0.0


def is_session_locked() -> bool:
    """True when the input desktop isn't the normal one (lock screen, Ctrl+Alt+Del, UAC)."""
    if not IS_WINDOWS:
        return False
    try:
        hdesk = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
        if not hdesk:
            return True
        try:
            buf = ctypes.create_unicode_buffer(256)
            needed = wt.DWORD(0)
            if user32.GetUserObjectInformationW(hdesk, 2, buf, ctypes.sizeof(buf), ctypes.byref(needed)):
                return buf.value.lower() != "default"
            return False
        finally:
            user32.CloseDesktop(hdesk)
    except Exception:
        _fail("is_session_locked")
        return False


def key_down(vk: int) -> bool:
    if not IS_WINDOWS:
        return False
    try:
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)
    except Exception:
        _fail("key_down")
        return False


# Global hotkey: all but stop_hotkey_thread must run on the same thread, the one that waits (see hotkey.py).
_HOTKEY_ID = 1
WM_HOTKEY, WM_QUIT, MOD_NOREPEAT = 0x0312, 0x0012, 0x4000


def hotkey_thread_id() -> int:
    """This thread's id; also makes sure it has a message queue, so WM_QUIT can reach it."""
    msg = wt.MSG()
    user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
    return kernel32.GetCurrentThreadId()


def register_hotkey(mods: int, vk: int) -> bool:
    return bool(user32.RegisterHotKey(None, _HOTKEY_ID, mods | MOD_NOREPEAT, vk))


def wait_hotkey() -> bool:
    """Blocks until the hotkey is pressed (True) or the thread is told to stop (False)."""
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY:
            return True
    return False


def unregister_hotkey() -> None:
    user32.UnregisterHotKey(None, _HOTKEY_ID)


def stop_hotkey_thread(tid: int) -> None:
    if IS_WINDOWS and tid:
        user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)


def notification_state() -> int:
    """SHQueryUserNotificationState: 1 not present (locked/screensaver), 2 busy (full-screen app),
    3 Direct3D exclusive full screen, 4 presentation mode, 5 normal, 6 quiet time, 7 store app."""
    if not IS_WINDOWS:
        return 5
    try:
        v = ctypes.c_int(0)
        if shell32.SHQueryUserNotificationState(ctypes.byref(v)) == 0:
            return v.value
    except Exception:
        _fail("notification_state")
    return 0


def display_required() -> bool:
    """True when some app (video player, browser video, game, call) keeps the display awake."""
    if not IS_WINDOWS:
        return False
    try:
        state = wt.ULONG(0)
        status = powrprof.CallNtPowerInformation(16, None, 0, ctypes.byref(state), ctypes.sizeof(state))
        return status == 0 and bool(state.value & 0x00000002)  # SystemExecutionState / ES_DISPLAY_REQUIRED
    except Exception:
        _fail("display_required")
        return False


# --------------------------------------------------------------------- windows
def _window_text(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def process_path(pid: int) -> str:
    """Full path of a process, or only its name if Windows won't open it (some protected games)."""
    if not IS_WINDOWS or not pid:
        return ""
    try:
        h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return _name_from_list(pid)
        try:
            size = wt.DWORD(1024)
            buf = ctypes.create_unicode_buffer(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value
        finally:
            kernel32.CloseHandle(h)
    except Exception:
        _fail("process_path")
    return _name_from_list(pid)


def _name_from_list(pid: int) -> str:
    """The name from the system's process list, which needs no access to the process itself."""
    try:
        import psutil
        return psutil.Process(pid).name()
    except Exception:
        return ""


def process_name(pid: int) -> str:
    return os.path.basename(process_path(pid))


def _monitor_rect_for(hwnd):
    mi = MONITORINFOEXW()
    mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
    hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    if not hmon or not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    return mi.rcMonitor


def is_fullscreen(hwnd, cls: str = "") -> bool:
    """Window covers its whole monitor and isn't just a normal maximised window."""
    if cls in SHELL_CLASSES:
        return False
    r = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return False
    m = _monitor_rect_for(hwnd)
    if m is None:
        return False
    covers = r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
    if not covers:
        return False
    style = user32.GetWindowLongW(hwnd, GWL_STYLE) & 0xFFFFFFFF
    if (style & WS_CAPTION) == WS_CAPTION and user32.IsZoomed(hwnd):
        return False  # ordinary maximised window (e.g. with an auto-hiding taskbar)
    return True


def foreground_info() -> Optional[WindowInfo]:
    if not IS_WINDOWS:
        return None
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        cls = _class_name(hwnd)
        path = process_path(pid.value)
        return WindowInfo(hwnd=hwnd, pid=pid.value, process=os.path.basename(path), path=path,
                          title=_window_text(hwnd), cls=cls, fullscreen=is_fullscreen(hwnd, cls))
    except Exception:
        _fail("foreground_info")
        return None


def visible_window_titles() -> List[str]:
    if not IS_WINDOWS:
        return []
    titles: List[str] = []
    try:
        def cb(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                t = _window_text(hwnd)
                if t:
                    titles.append(t)
            return True
        proc = WNDENUMPROC(cb)
        user32.EnumWindows(proc, 0)
    except Exception:
        _fail("visible_window_titles")
    return titles


# ---------------------------------------------------------- microphone / camera
_CAM_BASE = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"


def _pretty_app(key_name: str) -> str:
    if "#" in key_name:  # NonPackaged: C:#Program Files#...#Zoom.exe
        return key_name.rsplit("#", 1)[-1]
    return key_name.split("_", 1)[0]  # packaged: MSTeams_8wekyb3d8bbwe -> MSTeams


def _users_under(path: str) -> List[str]:
    out = []
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
    except OSError:
        return out
    with key:
        i = 0
        while True:
            try:
                name = winreg.EnumKey(key, i)
            except OSError:
                break
            i += 1
            if name == "NonPackaged":
                continue
            try:
                with winreg.OpenKey(key, name) as sub:
                    start = winreg.QueryValueEx(sub, "LastUsedTimeStart")[0]
                    stop = winreg.QueryValueEx(sub, "LastUsedTimeStop")[0]
                if start and stop == 0:  # started and not yet stopped = in use now
                    out.append(_pretty_app(name))
            except OSError:
                continue
    return out


def mic_camera_users() -> List[Tuple[str, str]]:
    """Apps currently using the microphone or webcam, from Windows' privacy tracking.
    Returns [(app, "microphone"|"camera"), ...]."""
    if not IS_WINDOWS:
        return []
    found = []
    try:
        for cap, label in (("microphone", "microphone"), ("webcam", "camera")):
            for path in (f"{_CAM_BASE}\\{cap}", f"{_CAM_BASE}\\{cap}\\NonPackaged"):
                for app in _users_under(path):
                    found.append((app, label))
    except Exception:
        _fail("mic_camera_users")
    return found


# -------------------------------------------------------------------- monitors
def _monitor_dpi(hmon) -> int:
    if shcore is None:
        return 96
    try:
        x, y = wt.UINT(96), wt.UINT(96)
        if shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(x), ctypes.byref(y)) == 0:
            return int(x.value) or 96
    except Exception:
        _fail("GetDpiForMonitor")
    return 96


def monitors() -> List[Monitor]:
    if not IS_WINDOWS:
        return [Monitor(0, 0, 1920, 1080, 0, 0, 1920, 1040, 96, True, "fake")]
    result: List[Monitor] = []
    try:
        def cb(hmon, _hdc, _rect, _lparam):
            mi = MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r, w = mi.rcMonitor, mi.rcWork
                result.append(Monitor(r.left, r.top, r.right - r.left, r.bottom - r.top,
                                      w.left, w.top, w.right - w.left, w.bottom - w.top,
                                      _monitor_dpi(hmon), bool(mi.dwFlags & 1), mi.szDevice))
            return True
        proc = MONITORENUMPROC(cb)
        user32.EnumDisplayMonitors(None, None, proc, 0)
    except Exception:
        _fail("monitors")
    result.sort(key=lambda m: (not m.primary, m.left, m.top))
    if not result:
        w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        result = [Monitor(0, 0, w, h, 0, 0, w, h, 96, True, "fallback")]
    return result


_mon_cache: Tuple[float, List[Monitor]] = (-1e9, [])


def cursor_pos() -> Optional[Tuple[int, int]]:
    """Pointer position in physical pixels, or None off Windows / on failure."""
    if not IS_WINDOWS:
        return None
    try:
        pt = wt.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            return pt.x, pt.y
    except Exception:
        _fail("cursor_pos")
    return None


def monitor_at(x: int, y: int) -> Monitor:
    """The monitor containing a point (nearest one if it's off-screen). Cached for 2 s."""
    global _mon_cache
    now = time.monotonic()
    if now - _mon_cache[0] > 2.0:
        _mon_cache = (now, monitors())
    mons = _mon_cache[1]
    for m in mons:
        if m.left <= x < m.left + m.width and m.top <= y < m.top + m.height:
            return m

    def dist(m):
        cx = min(max(x, m.left), m.left + m.width - 1)
        cy = min(max(y, m.top), m.top + m.height - 1)
        return (cx - x) ** 2 + (cy - y) ** 2
    return min(mons, key=dist)


def virtual_origin() -> Tuple[int, int]:
    if not IS_WINDOWS:
        return 0, 0
    return user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)  # SM_X/YVIRTUALSCREEN


# ------------------------------------------------------------- window helpers
def hwnd_of(toplevel) -> int:
    """Native handle of a Tk toplevel's outer frame."""
    try:
        return int(toplevel.wm_frame(), 16)
    except Exception:
        if IS_WINDOWS:
            return user32.GetParent(toplevel.winfo_id()) or toplevel.winfo_id()
        return 0


def make_no_activate(hwnd: int) -> None:
    """Topmost tool window that never takes focus (for toasts over games)."""
    if not IS_WINDOWS or not hwnd:
        return
    try:
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              _signed32(ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST))
        user32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    except Exception:
        _fail("make_no_activate")


def round_corners(hwnd: int) -> None:
    """Windows 11 rounded corners; silently does nothing on Windows 10."""
    if not IS_WINDOWS or dwmapi is None or not hwnd:
        return
    try:
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        _fail("round_corners")


def foreground_hwnd() -> int:
    if not IS_WINDOWS:
        return 0
    try:
        return user32.GetForegroundWindow() or 0
    except Exception:
        return 0


def force_foreground(hwnd: int) -> bool:
    """Bring our break screen to the front so typing can't leak into the app underneath."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        fg = user32.GetForegroundWindow()
        if fg == hwnd:
            return True
        cur = kernel32.GetCurrentThreadId()
        fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(fg_thread and fg_thread != cur and user32.AttachThreadInput(cur, fg_thread, True))
        try:
            user32.BringWindowToTop(hwnd)
            ok = user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur, fg_thread, False)
        if not ok or user32.GetForegroundWindow() != hwnd:
            # Last resort: a synthetic Alt tap lifts Windows' foreground lock.
            user32.keybd_event(0x12, 0, 0, None)
            user32.keybd_event(0x12, 0, 2, None)
            ok = user32.SetForegroundWindow(hwnd)
        return bool(ok)
    except Exception:
        _fail("force_foreground")
        return False


def set_caption_colors(hwnd: int, bg_hex: str, text_hex: str) -> None:
    """Dark title bar everywhere; exact caption colours on Windows 11."""
    if not IS_WINDOWS or dwmapi is None or not hwnd:
        return

    def colorref(h: str) -> int:
        r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
        return r | (g << 8) | (b << 16)
    try:
        for attr, value in ((20, 1), (35, colorref(bg_hex)), (36, colorref(text_hex))):
            v = ctypes.c_int(value)
            dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:
        _fail("set_caption_colors")
