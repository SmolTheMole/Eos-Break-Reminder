"""Entry point:  python -m eos [--test] [--debug] [--diag] [--break-now]"""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

from . import __version__, winapi


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="eos", description="Break reminder that gets you out of the chair.")
    p.add_argument("--test", action="store_true",
                   help="fast cycle (1 min work, 10 s break) with separate settings in %%APPDATA%%\\Eos\\test")
    p.add_argument("--debug", action="store_true", help="verbose logging (also printed to this console)")
    p.add_argument("--diag", action="store_true",
                   help="print what Eos detects (idle, lock, game, call) every 2 s; no reminders")
    p.add_argument("--make-shortcut", nargs="?", const="all", choices=["all", "start"], metavar="WHERE",
                   help="create an Eos shortcut with the icon in the Start menu (and on the desktop unless WHERE is 'start')")
    p.add_argument("--break-now", action="store_true", help="show a break right after starting")
    p.add_argument("--pretend-version", default=__version__, metavar="X.Y",
                   help="look for updates as if this were version X.Y (to test updating)")
    p.add_argument("--relaunched", type=int, default=0, help=argparse.SUPPRESS)
    return p.parse_args(argv)


def setup_logging(path, debug: bool) -> None:
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stderr is not None:  # None under pythonw
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
    for noisy in ("PIL", "pystray"):
        logging.getLogger(noisy).setLevel(logging.INFO)
    sys.excepthook = lambda *exc: logging.critical("uncaught exception", exc_info=exc)
    threading.excepthook = lambda a: logging.critical("uncaught exception in thread %s", a.thread,
                                                      exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def run_diag(cfg) -> None:
    from .detect import Detector
    det = Detector(cfg)
    print(f"Eos {__version__} diagnostics (Ctrl+C to stop)")
    print("Monitors:")
    for m in winapi.monitors():
        print(f"  {m.name}: {m.width}x{m.height} at ({m.left},{m.top}) dpi={m.dpi}"
              f"{' primary' if m.primary else ''}  work area {m.work_width}x{m.work_height}")
    print(f"Virtual screen origin: {winapi.virtual_origin()}")
    print("Switch between apps, start a game or a call, lock the PC... and watch the last column.\n")
    try:
        while True:
            ctx = det.detect()
            d = ctx.details
            print(f"{time.strftime('%H:%M:%S')} idle={winapi.idle_seconds():5.0f}s "
                  f"locked={winapi.is_session_locked()!s:5} quns={d.get('quns')} "
                  f"awake={d.get('display_required')!s:5} | fg={d.get('fg_process') or '-'} "
                  f"fs={d.get('fg_fullscreen')!s:5} | mic/cam={d.get('mic_cam') or '-'} "
                  f"=> {ctx.describe()}", flush=True)
            time.sleep(2)
    except KeyboardInterrupt:
        pass


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.make_shortcut:
        from . import shortcut
        return shortcut.create(["start"] if args.make_shortcut == "start" else ["start", "desktop"])
    dpi_mode = winapi.set_dpi_awareness()  # before any window exists
    winapi.set_app_id()

    from .config import Config, Paths
    paths = Paths.create(test=args.test)
    setup_logging(paths.log, debug=args.debug)
    if not args.test and not args.diag:
        from . import migrate
        migrate.migrate_data(paths.root)
        migrate.remove_old_autostart()
    cfg = Config.load(paths.settings, test=args.test)
    if cfg.debug_logging:
        logging.getLogger().setLevel(logging.DEBUG)
    log = logging.getLogger("eos")
    log.info("Eos %s starting (python %s, DPI %s, data %s)%s", __version__, sys.version.split()[0],
             dpi_mode, paths.root, f" [relaunch #{args.relaunched}]" if args.relaunched else "")

    if args.diag:
        run_diag(cfg)
        return 0

    if not winapi.acquire_single_instance(wait_s=15 if args.relaunched else 0):
        log.warning("another instance is running; exiting")
        winapi.message_box("Eos is already running.\n\nLook for its icon in the tray "
                           "(the ^ next to the clock). Quit it there before starting another copy.")
        return 1

    from . import autostart
    relaunch = None
    if args.relaunched < 3:  # give up after 3 automatic restarts in a row
        relaunch = autostart.launch_args(console=sys.stderr is not None) + (["--test"] if args.test else []) \
            + (["--debug"] if args.debug else []) + ["--relaunched", str(args.relaunched + 1)]

    from .ui_common import load_private_fonts, set_accent
    load_private_fonts()           # Inter, for this process only (before any Tk window)
    set_accent(cfg.accent_color)

    try:
        from .app import App
        App(cfg, paths, test_mode=args.test, relaunch_cmd=relaunch,
            version=args.pretend_version).run(break_now=args.break_now)
    except ImportError as exc:
        log.exception("missing package")
        winapi.message_box(f"A required package is missing: {exc}\n\n"
                           "Run:  python -m pip install -r requirements.txt")
        return 2
    except Exception:
        log.exception("fatal error")
        winapi.message_box(f"Eos stopped because of an error.\nDetails: {paths.log}")
        return 3
    log.info("Eos exited normally")
    return 0


if __name__ == "__main__":
    sys.exit(main())
