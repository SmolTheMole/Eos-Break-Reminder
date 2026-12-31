<p align="center"><img src="eos/assets/eos.png" width="128" alt="Eos icon"></p>

# Eos

A break reminder for Windows that gets you out of the chair on a schedule you set (35 minutes by default).

* A calm, blurred **full-screen break** on every monitor, with rotating prompts you can edit.
* **Never in the way:** it won't cover a game, a call or a screen share. You get a small corner nudge instead,
  and the real break follows when the game or call ends. When you open an app it hasn't seen, Eos asks once
  whether it's a game.
* **Cursor nudges:** a countdown that follows your pointer before each break, and a "20 min since you stood"
  note after long stretches of sitting. Shake the mouse to send one away with a little poof.
* **Posture reminder:** every 15 minutes a glowing orb rises on screen as a cue to sit tall.
* **Standing desk?** Press Ctrl+Alt+S (or use the tray, or **I'll stand** on the break screen) when you stand up to work. Eos stops counting that as
  sitting, keeps the posture reminders going, and nudges you to change position after 45 minutes.
* **Smart about real breaks:** if you leave your desk, lock the PC or it goes to sleep, that counts and the timer restarts.
* **Can't trap you:** press Esc 3 times quickly to close any break, and a break always closes itself.

Everything is optional and adjustable in a settings window. Settings apply immediately, no restart.

## What it looks like

**Break screen.** A calm, blurred screen on every monitor, with a countdown ring and a prompt you can edit.
Snooze it (up to twice), choose **I'll stand** to keep working on your feet, or hold the Skip button for 3 seconds; press Esc 3 times quickly to close it at any time.

<p align="center"><img src="docs/break-screen.png" width="760" alt="The Eos break screen: a countdown ring, a prompt and Snooze and Hold to skip buttons over a blurred desktop"></p>

**Settings.** Everything is adjustable and applies as soon as you save, with no restart.

<p align="center">
  <img src="docs/settings-timer.png" width="400" alt="Eos settings, Timer page">
  <img src="docs/settings-nudges.png" width="400" alt="Eos settings, Cursor nudges page">
</p>

**Cursor nudges.** A countdown follows your pointer before each break (turning solid orange for the last
5 seconds), and a "since you stood" note appears after long stretches of sitting. Shake the mouse to send
either one away.

<p align="center"><img src="docs/cursor-nudges.png" width="760" alt="Three cursor nudges: a countdown, a 'since you stood' note and the final-seconds warning"></p>

**Posture reminder.** A glowing orb rises on screen as a cue to sit tall, then fades away.

<p align="center"><img src="docs/posture.gif" width="200" alt="The posture reminder: an orange orb rises and shrinks away"></p>

<sub>The cursor nudge and posture images are rendered by Eos's own drawing code on a sample desktop; the break screen and settings are screenshots.</sub>

> **Note:** Eos has been built and used on one Windows PC. The scheduling logic is unit-tested,
> but many Windows-specific parts (multi-monitor with mixed DPI, exclusive full-screen games, call detection
> for less common apps, the PyInstaller build) have had little testing elsewhere. Bug reports are welcome:
> please attach `eos.log` (see [Files](#8-files)).

*Eos is the Greek goddess of the dawn, the one who makes the sun rise.*

**Download:** get `Eos-Setup.exe` from the [Releases](../../releases/latest) page and run it. No Python and no admin
rights needed. (Windows SmartScreen may warn that the app is from an unknown publisher: click "More info", then
"Run anyway".)

**Updates:** Eos looks for a new version once a day and asks before installing it. Click **Update** and it downloads,
installs and restarts by itself; your settings are kept. You can check by hand, or switch the daily check off, in
Settings → General. To uninstall, use Windows' own **Installed apps** list.

Coming from the zip version (1.2 or older)? Run the setup once, then delete the old folder.

Prefer to run from source? Follow the steps below.

---

## 1. Check your Python version

Open **Terminal** (or Command Prompt) and run:

```
py --version
```

(or `python --version`). You need **3.10 or newer**. If `py` isn't found, install Python from
python.org and tick "Add python.exe to PATH".

## 2. Install the packages (no admin needed)

In the terminal, go to the folder containing `run_eos.pyw` and run:

```
cd path\to\eos
py -m pip install -r requirements.txt
```

If pip complains about permissions, add `--user`.

## 3. Try it (about 3 minutes)

All commands are run **from the Eos folder**.

**a) Detection check, no reminders:**

```
py -m eos --diag
```

Prints one line every 2 s: idle time, lock state, foreground app, full-screen flag, microphone/camera users
and the verdict (`normal`, `game: ...`, `call: ...`). Leave the mouse alone, start a game, join a call, press
Win+L, play a video, and watch what it reports. Ctrl+C stops it.

**b) Fast full cycle:**

```
py -m eos --test --debug
```

Test mode uses its own settings (`%APPDATA%\Eos\test\`): 1 min work, 10 s heads-up, 10 s break, a sitting
nudge after 15 s, the posture arrow every 24 s and 2 min of standing time. Add `--break-now` to get a break straight away.

To try the nudges on demand: Settings → Cursor nudges → **Try a nudge** (then shake the mouse), and
Settings → Posture → **Play it now**. Settings → Standing → **Try the nudge** shows the end-of-standing one.

## 4. Use it normally

Double-click **`run_eos.pyw`** (no console window), or run `pyw run_eos.pyw`.
The icon appears in the tray (click the `^` next to the clock and drag it out to keep it visible).

* **Tray menu:** status, today's summary, Break now, Standing mode, Pause (30 min / 1 h / until 04:00 tomorrow), Resume,
  Gaming mode (Soft nudge / Off), Settings, Open data folder, Quit.
* **Left-click** the icon to open Settings. **Save** applies changes immediately.

**Standing mode, for a standing desk.** Eos can't see whether you're standing, so you tell it: press
**Ctrl+Alt+S** or pick **Standing mode** in the tray menu, and do the same when you sit down. When a break comes up,
**I'll stand** on the break screen switches it on too. While it's on:

* the tray icon is green, the sitting timer is off and no break screen appears;
* posture reminders carry on, and the time note says "20 min standing";
* after 45 minutes you get "switch position or walk", standing mode ends and a full sitting timer starts, so a
  forgotten switch can't silence Eos. Still standing? Press the hotkey again;
* stepping away for 3 minutes, locking the PC or sleep ends it too and counts as a natural break;
* switching it off within a minute counts as a mis-press: your sitting time carries on as if nothing happened
  (and a break you left with **I'll stand** comes back).

Change the length and the hotkey in Settings → Standing. On some keyboard layouts AltGr counts as Ctrl+Alt, so
if AltGr+S types a letter you need (ș, ś, ß), pick another hotkey.

**Start menu and desktop shortcut with the icon:**

```
py -m eos --make-shortcut
```

This adds an "Eos" shortcut to the Start menu and the desktop (use `--make-shortcut start` for the Start menu
only). Right-click it in the Start menu to pin it to Start or the taskbar.

## 5. Start with Windows

Settings → General → **Start Eos when I sign in to Windows** → Save.
This writes a per-user `Run` registry entry that runs `pythonw.exe run_eos.pyw` (no admin, no console).
If you move the folder, start Eos once by hand and it updates the path. If it still doesn't start, check
**Task Manager → Startup apps**: Windows ignores entries that are disabled there.

## 6. Safety: it can't trap you

* **Pressing Esc 3 times quickly** closes any break screen (logged as skipped).
* The break screen **closes itself** at break length + 60 s, no matter what.
* If anything goes wrong while drawing it, it's destroyed and you get a toast instead.
* A **watchdog thread** restarts Eos if the UI ever freezes (at most 3 times in a row). Windows removes a
  dead process's windows instantly, so no overlay can survive a crash. If a break screen ever hangs, holding Esc for
  6 seconds does the same.
* If a **call starts during a break** (the mic or camera switches on), the break steps aside.
* Cursor nudges, the posture arrow and toasts are click-through and never take focus, so they're safe while you type.
* The "Is it a game?" question has buttons, so it can be clicked, but it never takes the keyboard either.

## 7. How it decides

| Situation | What happens |
|---|---|
| Normal use, 35 min of sitting | 30 s countdown next to the cursor + chime, then the break screen |
| Gaming (full-screen/borderless window, or listed .exe) | corner nudge + chime only, repeated every 10 min; break screen once you've been out of the game for 10 s |
| An app Eos hasn't seen is in front for 8 s | "Is it a game?" near the top right for 20 s. Yes adds its .exe to the game list; No is remembered; no answer three times counts as No. Windows' own tools and common apps are left out |
| True exclusive full screen | chime only (a window could minimise the game) |
| Call (mic/camera in use, call window title, listed process) | corner nudge (or silent, if "Pause" is chosen) |
| Away from mouse and keyboard ≥ 3 min, PC locked, or asleep | counts as a natural break; full timer restarts when you're back |
| Break due and you're away ≥ break length | counts as the break |
| Back from a 1-2 min absence just before a break | break moves to 2 min after you're back |
| Video playing without input | **not** counted as a break (the app keeps the screen awake) |
| In a call without typing | **not** counted as a break |
| 20 min of sitting (then every 10) | "20 min since you stood" next to the cursor for 12 s |
| Every 15 min of normal use, sitting or standing | posture arrow rises in the middle of the screen you're on |
| Standing mode, 45 min | "45 min standing: switch position or walk" for 20 s + chime (corner nudge in a game or call), then the sitting timer starts |

Prompts: edit them in Settings → Break screen. Use `Title | smaller line`.

## 8. Files

Everything lives in `%APPDATA%\Eos\` (Settings → General → Open data folder):

* `settings.json`: all settings. Hand-editable; bad values fall back to defaults and are logged.
  A few advanced values are only here: `short_away_seconds`, `return_grace_seconds`, `away_window_seconds`,
  `sit_nudge_seconds` (how long a sitting nudge stays) and `accent_color` (default `#f2b880`).
* `eos.log`: what happened and why (rotates at 1 MB). Turn on **Detailed debug log** for a status line every 10 s.
* `breaks.csv`: optional (Settings → General). Columns: `timestamp, event, duration_s, sat_for_s, detail`.
  Events: `break_taken`, `break_skipped`, `break_snoozed`, `idle_reset` (natural break), `soft_nudge`,
  `break_interrupted`, `stand_start`, `stand_end` (its duration is the time you stood), `stand_cancelled` (mis-press).
* `state.json`: remembers a pause across restarts, and the names of apps you said aren't games.

The app itself is in `%LOCALAPPDATA%\Programs\Eos`. Uninstalling leaves your settings folder in place; delete it by
hand if you want it gone.

Eos goes online for one thing only: asking GitHub for the latest version number, and downloading the update if you
click **Update**. It sends nothing about you or what you do. Switch the daily check off and it stays offline.

## 9. Build the .exe yourself (optional)

**On your PC:** double-click `build_exe.bat` (or run it from the folder). It installs PyInstaller and builds
`dist\Eos\Eos.exe`. Keep the whole `dist\Eos` folder together; move it somewhere permanent
(e.g. `%LOCALAPPDATA%\Programs\Eos`), run the exe, then switch on "Start with Windows" in its settings.
The command it runs, if you'd rather do it by hand:

```
py -m pip install pyinstaller
py -m PyInstaller --noconfirm --windowed --name Eos --icon eos/assets/eos.ico --collect-all customtkinter --hidden-import pystray._win32 --add-data "eos/assets;eos/assets" run_eos.pyw
```

**The installer:** with [Inno Setup 6](https://jrsoftware.org/isinfo.php) installed, run
`ISCC /DAppVersion=1.3.0 installer\eos.iss` after building the exe. It writes `dist\Eos-Setup.exe`.

**On GitHub:** `.github/workflows/build-exe.yml` builds the exe and the installer on a Windows machine whenever a
release is published, and attaches `Eos-Setup.exe` to it. You can also run it by hand from the repo's **Actions** tab
(the installer then appears under the run's artifacts).

**Publishing a new version:** change `__version__` in `eos/__init__.py`, then publish a release with the matching tag
(`1.4.0` → `v1.4`). The build stops if they don't match. Everyone's Eos offers the update within a day; pre-releases
are never offered.

Unsigned executables built with PyInstaller are sometimes flagged by Windows SmartScreen or antivirus tools.
The folder build (the default here) is flagged less often than `--onefile`, which also starts a few seconds slower.

## 10. For developers

To try the update button without waiting for a new release, start the installed app with
`Eos.exe --pretend-version 1.0`: it then offers you the latest release.

```
py -m unittest discover -s tests -v     # scheduler tests with simulated time (no Windows needed)
```

```
run_eos.pyw            launcher (no console)
build_exe.bat          builds dist\Eos\Eos.exe on Windows
installer/eos.iss      the installer (Inno Setup)
.github/workflows/     builds the exe and installer on GitHub when a release is published
eos/
  __main__.py          CLI flags, logging, single instance, startup
  app.py               controller: ticks once a second, runs toasts / break screen / tray
  core.py              the decision logic as a pure state machine (unit-tested)
  detect.py            game / call detection
  hotkey.py            the global hotkey for standing mode
  newapps.py           decides when to ask about an app Eos hasn't seen
  prompt.py            the small question cards ("Is it a game?", "Eos 1.4 is available")
  updates.py           finds, verifies and starts updates
  winapi.py            all Win32 calls (ctypes), each fails safe
  overlay.py           full-screen break screen
  nudges.py            cursor nudges, shake detection, poof
  posture.py           posture arrow animation
  layered.py           see-through, click-through windows (Win32 UpdateLayeredWindow)
  toast.py             corner notification
  tray.py              tray icon and menu
  settings_ui.py       settings window (customtkinter)
  config.py            settings defaults, validation, JSON
  stats.py             daily summary + CSV
  sound.py             synthesised chimes
  autostart.py         registry Run key
  shortcut.py          creates the Start menu / desktop shortcut
  icon.py              draws the app icon (python -m eos.icon rewrites assets/eos.ico and eos.png)
  migrate.py           one-time import of settings from the app's earlier name
  watchdog.py          restarts the app if the UI thread hangs
  ui_common.py         theme: colours, Inter font, drawing helpers
  assets/fonts/        Inter (SIL Open Font License, see Inter-OFL-LICENSE.txt)
tests/test_core.py
```

## License

Released under the [MIT License](LICENSE).
The bundled Inter font is © The Inter Project Authors and is licensed under the SIL Open Font License 1.1
(`eos/assets/fonts/Inter-OFL-LICENSE.txt`).
