"""
ROK Gem Notifier - gem march timers for Rise of Kingdoms
------------------------------------------------------
Reads the Troops list on your screen and keeps one timer per march.

Setup inside the app:
  1. Settings > Marches: pick how many marches you have (1 ... 7).
  2. Open the Troops list and press F8 (or click Scan).
     Commanders are READ FROM THE SCREEN and filled into the march slots;
     after the first scan the count is locked (Reset unlocks it).
  3. Known gatherers are tracked. Any other commander is recognised by name
     (the whole ROK commander list is built in) and shown as "Not a gatherer".

Per scan:
   "Marching to Gather 00:xx:xx" -> countdown + target (e.g. Level 3 Gem Mine)
                                    at zero the row flips to "Scan now" (silent):
                                    scan again to start the gathering timer
   "Gathering 00:xx:xx"          -> gather countdown + "Gathering Level 3 Gem Mine"
                                    (the mine it was last seen marching to)
   "Returning 00:xx:xx"          -> going home: countdown, then the row goes idle
Overlay rows start with a dot: filled green = gathering, hollow yellow =
marching, red cross = returning, red slashed circle = gather done (NOW).
Coordinates on screen are not read.
If only some rows are visible: scan, scroll, scan again.
If a new commander shows up and every slot is taken (e.g. a fighting march was
swapped for a gatherer), it takes over an idle slot that wasn't in the scan.

Scan area: Set -> drag a box around the Troops list; scans then read only that
part of the screen (faster, fewer misreads). Full undoes it.

Restart: timers are saved in march_state.json and picked up again on start.
Ones that ran out while the app was closed end normally (gems counted, no alert).
Settings (lead, sound, Smart Gather, scan area, overlay on/off, collapsed sections)
are saved in march_settings.json.

Window: sidebar (march list, gem totals, hotkeys), header buttons (clear, move
overlay, overlay on/off, tray, Scan), cards for Marches / Gather Times / Settings
(the arrow folds a card), and the Log at the bottom. Hover the (i) icons for help.
Icons use Windows' built-in Segoe Fluent Icons font; logo files are in assets/.

Tray: the tray button hides the window and keeps everything running (the overlay stays
visible if it is on). Tray icon menu: Show / Overlay / Exit. The window's X
button closes the app.

Alerts: two Windows notifications per march: one at LEAD seconds before the
gather timer ends and one at half of that (e.g. 30s -> 30s and 15s). "(est.)"
means the timer came from a saved gather time. Sound On adds a short beep
(Windows hides notifications while a full-screen game runs; the beep still plays).

Gems: when a gather finishes, Gem Mine level x counts x*10 gems (L1=10 ... L4=40),
once per gather. A march seen on a new march before its timer ended is counted
only if under 3 minutes were left (or 70% of a saved-time estimate had passed);
otherwise it was recalled. No timer, no gems. Total (kept
forever) and Today (resets at local midnight) show in the sidebar and are saved in
march_gems.json (+ march_gems.log).

Gather Times: for every detected commander type how long each Gem Mine level
(L1-L4) takes to clear, as MM:SS, then press the lock button.
Locked times are saved to march_times.json and re-loaded (and locked) the
next time that commander is detected. When a march ARRIVES at a Gem Mine, the
saved time for that level starts automatically and the row switches to
GATHERING, so no extra scan is needed. A later scan always overwrites it with
the real in-game timer. Unlock a commander to edit and re-lock to save.

Smart Gather (On by default): when a scan shows a march gathering and the
tracker knows when it arrived (a scan saw it marching), time since arrival +
time left = how long that commander takes for that Gem Mine level. The last 5
are kept per commander and level in march_smart.json; their median is used.
While Smart Gather is On the card is called "Smart Gather Times" and shows the
learned times in teal (read-only); a level not learned yet shows and uses your own
time in grey. Off: your own times come back, editable. Your own times are kept.

Updates: on start the exe asks GitHub (UPDATE_REPO) for the latest release. If it
is newer than APP_VERSION a banner offers "Update now": the new exe is downloaded,
checked against its .sha256 file, swapped in (the old one is renamed to .old and
deleted on the next start) and the app restarts. Data files are not touched.
Publishing: raise APP_VERSION, build, then make a GitHub release tagged vX.Y.Z with
ROK-Gem-Notifier.exe and its .sha256 attached:
         add the version to CHANGELOG, then  python source/release.py X.Y.Z

Donators: sidebar "Top Donators" opens a leaderboard page (Back returns). The list
         is donors.json in the GitHub repository (DONORS_URL), downloaded when the
         page opens and saved to data/donors.json for offline use:
         {"currency": "$", "updated": "2026-11-05",
          "donors": [{"name": "Someone", "amount": 10, "message": "optional"}]}

Bugs:    errors are written to data/error.log. "Generate Bug Report" (sidebar) zips
         error.log, settings, timers, the last failed scan and system_info.txt onto
         the Desktop for sending.

Hotkeys:  F8 = scan    F9 = unlock/lock overlay for dragging    F10 = clear timers
          (change them in Settings > Hotkeys; saved in march_settings.json)

Setup (Windows):
  1. Install Tesseract OCR: https://github.com/UB-Mannheim/tesseract/wiki
  2. pip install mss pytesseract pillow opencv-python keyboard plyer pystray

Files:   the app keeps everything it saves (gems, times, settings, logs) in a
         "data" folder next to the exe; files from older versions are moved in.

Run:     python rok_gem_notifier.py
Options: --marches 5 --lead 30 --region L T W H
         --test-image shot.png   (OCR test, no window)
"""
import argparse
import difflib
import json
import os
import queue
import re
import statistics
import sys
import threading
import time
import tkinter as tk
import unicodedata
from tkinter import font as tkfont

import cv2
import numpy as np
import pytesseract

APP_VERSION = "1.0.13"
UPDATE_REPO = "Tim1501/rok-gem-notifier"     # GitHub repository new versions are published in
UPDATE_ASSET = "ROK-Gem-Notifier.exe"     # release file name (+ ".sha256" checksum file)
HOTKEY_ACTIONS = (("scan", "Scan"), ("move", "Move"), ("clear", "Clear"))
DEFAULT_KEYS = {"scan": "f8", "move": "f9", "clear": "f10"}
MODIFIERS = {"ctrl", "shift", "alt", "windows", "left ctrl", "right ctrl", "left shift",
             "right shift", "left alt", "right alt", "alt gr", "left windows", "right windows"}
DONATE_URL = "https://paypal.me/DeepTak646"
DISCORD_NAME = "ChanaMasala"
DONORS_URL = "https://raw.githubusercontent.com/Tim1501/rok-gem-notifier/main/donors.json"
DONORS_FILE = "donors.json"               # last list downloaded, for offline use

# Newest first. Shown in the sidebar under "What's new"; release.py uses the
# entry of the version it publishes as the GitHub release notes.
CHANGELOG = [
    ("1.0.14", "2026-12-01", [
        "New minimise, maximise and close buttons in the app's own style",
        "Compact new layout: tabs in the title bar, tiles and a right-hand column",
        "Right column on every tab: next resend, up next, gems and the log",
        "Donate, bug report and Discord moved to Settings > Help & support",
        "\"by ChanaMasala\" and the version moved to the bottom of the right column",
        "Gems farmed box on top of the Marches page, bigger Log",
        "Today's gathers by mine level, and today compared with yesterday",
        "Brand box with rotating tips on the Marches page",
        "Gems farmed and vs yesterday in one box",
        "Overlay: header with today's gems and next resend, progress line per march",
    ]),
    ("1.0.13", "2026-11-27", [
        "Log keeps a history with times: scroll back, or Clear it",
        "Sidebar: bold menu, trophy for Top Donators, icons lined up",
        "Marches, Gather Times and Top Donators: compact one-line rows",
        "Every ROK commander is recognised: others show by name as Not a gatherer",
        "A march led by a fighter is no longer taken for its secondary gatherer",
        "Gather Times: gems per hour, Best commander and how many gathers each time is from",
    ]),
    ("1.0.12", "2026-11-27", [
        "New layout: every menu item is its own page",
        "Marches: compact list, summary and filter tabs",
        "What's New is now a full page",
        "Settings grouped into Marches & scanning, Alerts and Hotkeys",
        "Bigger, easier to read Log",
    ]),
    ("1.0.11", "2026-11-27", [
        "Custom title bar: name, Scan and buttons in one bar at the top",
        "More room for the timers (old header removed)",
        "New Hide to tray icon",
    ]),
    ("1.0.10", "2026-11-17", [
        "App name now shows: ROK Gem Notifier - by ChanaMasala",
    ]),
    ("1.0.9", "2026-11-14", [
        "New look: warm dark theme with purple accents",
        "New fonts: Inter and Space Grotesk",
        "Live bar at the top: gems, next resend and clock",
        "Dark title bar and highlighted menu item",
        "Log in a computer-style font (Space Mono)",
        "Scanning now corrects a gather timer that is off by 5 seconds or more",
    ]),
    ("1.0.8", "2026-11-05", [
        "New GitHub address: github.com/Tim1501/rok-gem-notifier",
    ]),
    ("1.0.7", "2026-11-05", [
        "New name: ROK Gem Notifier, with a new icon",
        "App name shown in red at the top",
    ]),
    ("1.0.6", "2026-11-05", [
        "Overlay: red slashed circle when a gather is done (NOW)",
        "Top Donators: thank-you note on separate lines",
    ]),
    ("1.0.5", "2026-11-05", [
        "Top Donators: crowns for the top 3 and a new thank-you note",
        "Overlay: red cross when a gather is done (NOW)",
        "Clearer message when the donators list can't load",
    ]),
    ("1.0.4", "2026-11-05", [
        "Hotkeys work again (v1.0.3 wrongly asked for administrator)",
        "Fixed gems being counted for gathers that never finished",
        "Mine level is no longer lost once a march starts gathering",
        "Smart Gather On shows Smart Gather Times (learned, read-only)",
        "New Returning status; coordinates are no longer read",
        "Overlay: rounded corners and status dots",
        "Top Donators board in the menu",
        "Generate Bug Report button and error log",
    ]),
    ("1.0.3", "2026-11-05", [
        "Change the Scan, Move and Clear hotkeys in Settings > Hotkeys",
        "What's new only shows lines that fit completely",
    ]),
    ("1.0.2", "2026-11-05", [
        "Donate button in the sidebar - any support is appreciated",
        "Found a bug? Contact @ChanaMasala on Discord (click the name to copy it)",
    ]),
    ("1.0.1", "2026-11-05", [
        "Tidier folder: your saved files now live in a 'data' folder",
        "Only works with the game set to English for now",
    ]),
    ("1.0.0", "2026-11-05", [
        "First public release",
        "F8 reads the Troops list and keeps a timer for every march",
        "Alerts before each gather ends, with optional beep",
        "Smart Gather learns gather times from your scans",
        "Gem counter, overlay, tray and scan area",
        "Updates itself when a new version is out",
    ]),
]

# full name -> short name (shown on the mini overlay)
GATHERERS = {
    "Seondeok": "Seondeok",
    "Ishida Mitsunari": "Ishida",
    "Cleopatra VII": "Cleopatra",
    "Pepin III": "Pepin",
    "Joan of Arc": "Joan",
    "Casimir III": "Casimir",
    "Matilda of Flanders": "Matilda",
    "Queen Tamar of Georgia": "Tamar",
    "Wak Chanil Ajaw": "Chanil",
    "Yahya ibn Khalid": "Khalid",
}
# Every other commander in the game, so a march led by one of them is shown by its name
# ("Not a gatherer") and is never mistaken for its secondary commander. Only the primary
# commander (before the "/") is read. "Name|other spelling|..." - the first is shown.
OTHER_COMMANDERS = (
    # legendary
    "Alexander the Great", "Alexander Nevsky", "Alp Arslan", "Amanitore", "Artemisia I",
    "Archimedes", "Attila", "Afonso I|Afonso", "Achilles", "Ashurbanipal", "Babur", "Bai Qi",
    "Bertrand du Guesclin", "Boudica Prime", "Belisarius Prime", "Vercingetorix", "William I",
    "Hannibal Barca|Hannibal", "Hector", "Henry V", "Hermann Prime", "Gilgamesh",
    "Gonzalo de Córdoba", "Gorgo", "Guan Yu", "Gajah Mada", "John Hunyadi", "Dido",
    "Elizabeth I", "Joan of Arc Prime", "Zenobia", "Ivan the Terrible|Ivan IV",
    "Ivar the Boneless|Ivar", "Imhotep", "Heraclius", "Gang Gam-chan", "Charlemagne",
    "Charles Martel", "Cyrus the Great", "Constantine I", "Lapu-Lapu", "Leonidas I|Leonidas",
    "Yi Seong-gye", "Yi Sun-sin", "Liu Che", "Lü Bu|Lu Bu", "Margaret I", "Maria Theresa",
    "Matthias Corvinus", "Mehmed II", "Minamoto no Yoshitsune", "Moctezuma I",
    "Mulan|Hua Mulan", "Nebuchadnezzar II", "Pakal II|Pakal the Great", "Pyrrhus",
    "Ragnar Lodbrok", "Ragnar Lodbrok Prime", "Ramesses II", "Richard I|Richard the Lionheart",
    "Saladin", "Sargon the Great", "Siyaj K'ak'", "Stephen the Great|Stephen III", "Subutai",
    "Suleiman I", "Sun Tzu Prime", "Scipio Aemilianus", "Xiang Yu", "Takeda Shingen",
    "Tariq ibn Ziyad", "Tokugawa Ieyasu", "Tomyris", "Trajan", "Thutmose III", "Wu Zetian",
    "William Marshal", "William Wallace", "Philip II", "Flavius Aetius",
    "Frederick I|Frederick Barbarossa", "Hayam Wuruk", "Harald Sigurdsson", "Huo Qubing",
    "Honda Tadakatsu", "Cao Cao", "Qin Shi Huang", "Chandragupta Maurya", "Zhuge Liang",
    "Genghis Khan", "Choe Yeong", "Cheok Jun-gyeong", "Shajar al-Durr", "Shapur I",
    "Edward of Woodstock", "Eleanor of Aquitaine", "El Cid", "Aethelflaed|Æthelflæd",
    "Julius Caesar", "Jadwiga", "Jan Žižka", "Arthur Pendragon",
    # epic
    "Baibars", "Belisarius", "Boudica", "Björn Ironside", "Hermann", "Diaochan",
    "Catherine de' Medici", "Kira", "Kusunoki Masashige", "Lohar", "Narses", "Osman I",
    "Pelagius", "Pericles", "Sun Tzu", "Scipio Africanus", "Eulji Mundeok",
    # elite / advanced
    "Gaius Marius", "Constance", "Lancelot", "Tomoe Gozen", "Šárka", "Dragon Lancer",
    "Markswoman", "City Keeper", "Centurion",
)
# other spellings of the gatherers above
GATHERER_ALIASES = {"Queen Seondeok": "Seondeok", "Tamar of Georgia": "Queen Tamar of Georgia",
                    "Pepin the Short": "Pepin III", "Joan": "Joan of Arc"}
MAX_MARCHES = 7
TIME_RE = re.compile(r"(\d{1,2})\s*:\s*(\d{2})\s*:\s*(\d{2})")
TARGET_RE = re.compile(r"l[vy][l1iI|]\.?\s*(\d)\s*([A-Za-z]+(?:\s+[A-Za-z]+)?)", re.I)
NAME_RE = re.compile(r"[A-Za-z]{3,}.*[/|\\].*[A-Za-z]{3,}")
STATE_FILE = "march_state.json"
SLOTS_FILE = "march_slots.json"
TIMES_FILE = "march_times.json"
TIMES_LOG = "march_times.log"
LEVELS = (1, 2, 3, 4)
GEMS_FILE = "march_gems.json"
GEMS_LOG = "march_gems.log"
GEM_VALUE = {1: 10, 2: 20, 3: 30, 4: 40}
GEM_RED = "#e0605a"
GEMS = {"total": 0, "day": "", "daily": 0}
SETTINGS_FILE = "march_settings.json"


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def load_gems():
    try:
        with open(GEMS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        GEMS["total"] = int(d.get("total", 0))
        GEMS["day"] = str(d.get("day", ""))
        GEMS["daily"] = int(d.get("daily", 0))
    except Exception:
        pass
    roll_day()


def save_gems(note=None):
    try:
        with open(GEMS_FILE, "w", encoding="utf-8") as f:
            json.dump(GEMS, f, indent=2)
        if note:
            with open(GEMS_LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {note}  "
                        f"(today {GEMS['daily']}, total {GEMS['total']})\n")
    except Exception:
        pass


_GEM_HIST = {"key": None, "day": None, "data": None}
GEM_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}) \S+\s+\+(\d+) .*?\bL(\d) Gem Mine")


def gem_history():
    """Gems per day and today's finished gathers by level, read from the gem log
    (re-read only when the log changes). {"days": {date: gems}, "levels": {L: [count, gems]}}"""
    today = time.strftime("%Y-%m-%d")
    try:
        st = os.stat(GEMS_LOG)
        key = (st.st_mtime, st.st_size)
    except OSError:
        key = None
    if key == _GEM_HIST["key"] and today == _GEM_HIST["day"] and _GEM_HIST["data"]:
        return _GEM_HIST["data"]
    days, levels = {}, {L: [0, 0] for L in LEVELS}
    if key:
        try:
            with open(GEMS_LOG, encoding="utf-8", errors="ignore") as f:
                for ln in f:
                    m = GEM_LINE.match(ln)
                    if not m:
                        continue
                    d, n, L = m.group(1), int(m.group(2)), int(m.group(3))
                    days[d] = days.get(d, 0) + n
                    if d == today and L in levels:
                        levels[L][0] += 1
                        levels[L][1] += n
        except OSError:
            pass
    data = {"days": days, "levels": levels}
    _GEM_HIST.update(key=key, day=today, data=data)
    return data


def roll_day():
    """Daily counter resets at local midnight."""
    today = time.strftime("%Y-%m-%d")
    if GEMS["day"] != today:
        GEMS["day"], GEMS["daily"] = today, 0
        save_gems()


def add_gems(n, note):
    roll_day()
    GEMS["total"] += n
    GEMS["daily"] += n
    save_gems(f"+{n} {note}")
GATHER_TIMES = {}   # commander -> {"locked": bool, "times": {level: seconds}}


def parse_mmss(text):
    """'25:30' -> 1530 seconds; None if empty/invalid."""
    m = re.fullmatch(r"\s*(\d{1,3})\s*:\s*([0-5]\d)\s*", text or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def fmt_mmss(secs):
    return f"{int(secs) // 60:02d}:{int(secs) % 60:02d}"


def load_times():
    try:
        with open(TIMES_FILE, encoding="utf-8") as f:
            data = json.load(f).get("commanders", {})
        for name, d in data.items():
            times = {}
            for k, v in d.get("times", {}).items():
                secs = parse_mmss(v)
                if secs and k[:1] == "L" and k[1:].isdigit():
                    times[int(k[1:])] = secs
            GATHER_TIMES[name] = {"locked": bool(d.get("locked")), "times": times}
    except Exception:
        pass


def save_times(note=None):
    try:
        out = {n: {"locked": d["locked"],
                   "times": {f"L{k}": fmt_mmss(v) for k, v in sorted(d["times"].items())}}
               for n, d in GATHER_TIMES.items()}
        with open(TIMES_FILE, "w", encoding="utf-8") as f:
            json.dump({"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "commanders": out}, f, indent=2)
        if note:
            with open(TIMES_LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {note}\n")
    except Exception:
        pass


SMART_FILE = "march_smart.json"
SMART_KEEP = 5      # measurements kept per commander and level
SMART = {}          # commander -> {level: [measured seconds, newest last]}


def load_smart():
    try:
        with open(SMART_FILE, encoding="utf-8") as f:
            data = json.load(f).get("commanders", {})
        for name, lv in data.items():
            SMART[name] = {int(k[1:]): [int(v) for v in vals][-SMART_KEEP:]
                           for k, vals in lv.items() if k[:1] == "L" and k[1:].isdigit()}
    except Exception:
        pass


def save_smart():
    try:
        with open(SMART_FILE, "w", encoding="utf-8") as f:
            json.dump({"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "commanders": {n: {f"L{k}": v for k, v in sorted(lv.items())}
                                      for n, lv in SMART.items()}}, f, indent=2)
    except Exception:
        pass


def learn_time(key, level, secs):
    """Store one measured gather time; returns how many are kept for that level."""
    vals = SMART.setdefault(key, {}).setdefault(level, [])
    vals.append(round(secs))
    del vals[:-SMART_KEEP]
    save_smart()
    return len(vals)


def smart_secs(key, level):
    """Learned gather time: the median, so one half-empty mine doesn't skew it."""
    vals = SMART.get(key, {}).get(level)
    return round(statistics.median(vals)) if vals else None


def gem_level(label):
    """'Level 3 Gem Mine' -> 3 (only Gem Mines L1-L4 have saved times)."""
    m = re.search(r"Level\s+(\d)\s+Gem", label or "")
    return int(m.group(1)) if m and int(m.group(1)) in LEVELS else None

# ---------------------------------------------------------------- theme
# warm near-black "stone" palette, purple as the accent colour
BG, SIDEBAR, CARD, GROUP = "#14110f", "#181513", "#1e1b19", "#262220"
FIELD, FIELD_HI, BORDER = "#2e2a28", "#3a3634", "#302c2a"
EDGE = "#3d3936"           # thin outline of buttons and fields
TOPBAR = "#0f0d0c"         # live strip along the top of the window
TITLEBAR = "#1c1917"       # the app's own title bar (custom window chrome)
CLOSE_HOVER = "#c42b1c"    # Windows' red for the close button
OFFWHITE = "#ece7e2"       # sidebar menu text
NEWS_YELLOW = "#f0d27a"    # What's New in the sidebar
TROPHY_RED = "#ff6b6b"     # Top Donators in the sidebar
GEM_DIM = "#c4615b"        # gem counts: a quieter gem red
PANEL, INPUT_BG, LINE = CARD, FIELD, BORDER          # older names, still used by the overlay
TEXT, MUTED, WHITE = "#a6a09b", "#79716b", "#fafaf9"
GRAY = MUTED
ACCENT, ACCENT_HI = "#a970ff", "#b98aff"
ON_ACCENT = "#12051f"      # text on accent-coloured buttons
ACCENT_SOFT, ACCENT_LINE = "#211a2a", "#45325f"    # banner fill / outline
ACCENT_SOFT_HI = "#2b2138"                          # hover of soft accent buttons
DONATE, DONATE_HI, DONATE_LINE = "#2a1816", "#3a201d", "#5e2f2b"   # Donate buttons stay red
DISCORD = "#5865f2"        # Discord's own blue
TEAL, RED, GREEN = "#3cc4b0", "#ef5a5e", "#4ccf7e"
BLUE = "#4aa8ff"           # returning marches
ORANGE, GOLD = "#f0a03c", "#e9c24f"
FLASH, FLASH_UPD = "#3a1b19", "#35301c"
SEL_OFF = "#44403c"
PINK = "#ff6b8b"
TITLE_RED = ACCENT         # "Notifier" in the app name

# Segoe Fluent Icons / Segoe MDL2 Assets glyphs (built into Windows 10/11)
IC = {"scan": "", "settings": "", "info": "", "sound": "",
      "timer": "", "clock": "", "trash": "", "move": "",
      "tray": "", "overlay": "", "area": "", "full": "",
      "lock": "", "unlock": "", "down": "", "up": "",
      "walk": "", "reset": "", "smart": "", "log": "",
      "warn": "", "sync": "", "people": "", "minus": "",
      "unknown": "", "return": "\ue7a7", "heart": "", "keyboard": "", "bug": "\uebe8", "star": "\ue735", "back": "\ue72b",
      "news": "\ue789", "w_min": "\ue921", "w_max": "\ue922", "w_restore": "\ue923", "w_close": "\ue8bb"}


# ================================================================ core
lock = threading.RLock()


class Slot:
    def __init__(self):
        self.clear_identity()

    def clear_identity(self):
        self.key = None          # canonical commander name, or "ng:<name>" if not a gatherer
        self.full = ""           # full display name
        self.short = ""          # short overlay name
        self.raw = ""            # name as read (for non-gatherers)
        self.norm = ""
        self.gatherer = False
        self.target = None       # current marching target label
        self.last_target = None  # last mine it was marching to
        self.done = None         # when this arrival's gather was counted (gems)
        self.seen = 0            # last time a scan showed this commander
        self.reset()

    def reset(self):
        self.status = "idle"     # idle | walking | update | gathering | ready
        self.start = None
        self.walk_due = None
        self.gather_due = None
        self.level = None        # gem mine level being marched to
        self.est = False         # gather timer came from the saved time, not a scan
        self.alert2 = False      # second (half-lead) notification sent
        self.counted = False     # gems for this gather already counted
        self.arrived = None      # when it reached the mine (from a scanned march timer)


slots = [Slot() for _ in range(MAX_MARCHES)]


def normalize(text):
    return re.sub(r"[^a-z]", "", text.lower())


# ---------------------------------------------------------------- OCR
def grab(region=None):
    import mss
    with mss.mss() as sct:
        if region:
            box = {"left": region[0], "top": region[1],
                   "width": region[2], "height": region[3]}
        else:
            box = sct.monitors[1]
        return np.array(sct.grab(box))[:, :, :3]


def ocr_lines(variant):
    d = pytesseract.image_to_data(variant, config="--psm 6",
                                  output_type=pytesseract.Output.DICT)
    lines = {}
    for i, w in enumerate(d["text"]):
        w = w.strip()
        if not w or float(d["conf"][i]) < 0:
            continue
        key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        e = lines.setdefault(key, {"w": [], "y": []})
        e["w"].append(w)
        e["y"].append(d["top"][i] + d["height"][i] / 2)
    out = [(sum(e["y"]) / len(e["y"]), " ".join(e["w"])) for e in lines.values()]
    return sorted(out)


def fold(text):
    """'Jan Žižka' -> 'Jan Zizka' (OCR reads plain letters)."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


_LOOKALIKE = str.maketrans({"l": "i", "1": "i", "|": "i", "!": "i", "0": "o", "5": "s"})


def skeleton(text):
    """Letters only, with the letters OCR mixes up made the same ('Casimir lll' = 'Casimir III')."""
    return normalize(fold(text or "").lower().translate(_LOOKALIKE))


def _commander_keys():
    """(letters-only spelling, shown name, prepared matcher) for every commander."""
    out = []
    names = [(g, g) for g in GATHERERS] + list(GATHERER_ALIASES.items())
    for entry in OTHER_COMMANDERS:
        parts = entry.split("|")
        names += [(v, parts[0]) for v in parts]
    for spelling, shown in names:
        key = skeleton(spelling)
        if len(key) >= 4:
            sm = difflib.SequenceMatcher(None)
            sm.set_seq2(key)                  # analysed once; each text only sets seq1
            out.append((key, shown, sm))
    return out


_CMD = _commander_keys()
_CMD_CACHE = {}
NOT_A_NAME = ("unit", "gather", "march", "return", "lv", "level", "mine", "troop",
              "power", "load")


def best_commander(text):
    """The commander whose name is in this text (OCR mistakes allowed), or None.
    If two names are in it, the first one (the primary commander) wins."""
    t = skeleton(text)
    if len(t) < 4:
        return None
    if t in _CMD_CACHE:
        return _CMD_CACHE[t]
    hits = []
    for key, shown, sm in _CMD:
        n = len(key)
        need = 0.9 if n <= 5 else 0.84 if n <= 8 else 0.8      # short names must match closely
        best_r, best_i = 0.0, 0
        if len(t) >= n:
            for i in range(len(t) - n + 1):
                sm.set_seq1(t[i:i + n])
                if sm.quick_ratio() < need:
                    continue
                r = sm.ratio()
                if r > best_r:
                    best_r, best_i = r, i
        else:                                  # read short: dropped letters or cut-off name
            sm.set_seq1(t)
            best_r = sm.ratio()
            if len(t) >= 10:
                best_r = max(best_r, difflib.SequenceMatcher(None, key[:len(t)], t).ratio() * 0.9)
        if best_r >= need:
            hits.append((best_i, -best_r, -n, shown))
    name = None
    if hits:
        top = -min(h[1] for h in hits)
        name = min(h for h in hits if -h[1] >= top - 0.1)[3]
    if len(_CMD_CACHE) > 2000:
        _CMD_CACHE.clear()
    _CMD_CACHE[t] = name
    return name


def name_part(text):
    """The primary-commander part of a line ('Sun Tzu / Joan of Arc' -> 'Sun Tzu'),
    or None when the line is clearly not a commander line."""
    low = text.lower()
    if sum(ch.isalpha() for ch in low) < 4 or TIME_RE.search(low) or \
            any(w in low for w in NOT_A_NAME):
        return None
    return re.split(r"[/|\\]", text)[0]


def cluster_commander(c):
    """Most common commander read in this cluster (any commander), or None."""
    seen = {}
    for _, t in c["texts"]:
        head = name_part(t)
        name = best_commander(head) if head else None
        if name:
            seen[name] = seen.get(name, 0) + 1
    return max(seen, key=lambda k: (seen[k], len(k))) if seen else None


def cluster_listed(c):
    """A known gatherer leading this cluster's march, or None (a march led by another
    commander is not taken for its secondary gatherer)."""
    name = cluster_commander(c)
    return name if name in GATHERERS else None


def cluster_units(c):
    for _, t in c["texts"]:
        low = t.lower()
        if "unit" in low and re.search(r"\d[\d,\.]{2,}", low):
            return True
    return False


def cluster_name_text(c):
    """Raw commander name for a 'A / B' line (primary commander)."""
    best = None
    for _, t in c["texts"]:
        if NAME_RE.search(t):
            if best is None or ("/" in t and "/" not in best):
                best = t
    if not best:
        return None
    head = re.split(r"[/|\\]", best)[0]
    words = re.findall(r"[A-Za-z][A-Za-z'\-]{2,}", head)
    return " ".join(words[-3:]) if words else None


def cluster_timer(c):
    best = None
    for pi, t in c["texts"]:
        m = TIME_RE.search(t)
        if not m:
            continue
        h, mi, sec = map(int, m.groups())
        if mi >= 60 or sec >= 60:
            continue
        total, low = h * 3600 + mi * 60 + sec, t.lower()
        if re.search(r"retur|\bretu", low):
            kind, exact = "returning", "returning" in low
            if total > 3 * 3600:
                continue
        elif re.search(r"marc|\bto\s+gat", low):
            kind, exact = "walking", "marching" in low
            if total > 3 * 3600:
                continue
        elif "gather" in low:
            kind, exact = "gathering", "gathering" in low
            if total > 30 * 3600:
                continue
        else:
            continue
        score = (2 if exact else 1, -pi)
        if best is None or score > best[0]:
            best = (score, kind, total)
    return (best[1], best[2]) if best else None


def target_label(level, name):
    n = name.strip().lower()
    if "gem" in n:
        res = "Gem Mine"
    elif "gold" in n:
        res = "Gold Mine"
    elif "crop" in n:
        res = "Cropland"
    elif "lumb" in n:
        res = "Lumber Camp"
    elif "quar" in n:
        res = "Quarry"
    else:
        res = name.title().replace("Deposit", "Mine")
    return f"Level {level} {res}"


def cluster_target(c):
    for _, t in c["texts"]:
        m = TARGET_RE.search(t)
        if m:
            return target_label(m.group(1), m.group(2))
    return None


def build_clusters(passes):
    items = sorted((y, pi, t) for pi, lines in enumerate(passes) for y, t in lines)
    clusters = []
    for y, pi, t in items:
        if clusters and y - clusters[-1]["y0"] <= 24:
            clusters[-1]["ys"].append(y)
            clusters[-1]["texts"].append((pi, t))
        else:
            clusters.append({"y0": y, "ys": [y], "texts": [(pi, t)]})
    for c in clusters:
        c["y"] = sum(c["ys"]) / len(c["ys"]) / 2     # original pixels
    return clusters


def find_rows(clusters):
    """Group the screen into march rows. Returns (rows, orphan_timer_count)."""
    unit_ys = [c["y"] for c in clusters if cluster_units(c)]
    pitch = statistics.median(b - a for a, b in zip(unit_ys, unit_ys[1:])) \
        if len(unit_ys) >= 2 else 200
    reach = 0.6 * pitch

    names = {}
    for i, c in enumerate(clusters):
        key = cluster_listed(c)
        if key:
            names[i] = {"key": key, "raw": key}
    for i, c in enumerate(clusters):
        if not cluster_units(c):
            continue
        for j in range(i - 1, -1, -1):
            if c["y"] - clusters[j]["y"] > reach:
                break
            known = cluster_commander(clusters[j])
            raw = known or cluster_name_text(clusters[j])
            if raw:
                if j not in names:
                    names[j] = {"key": known if known in GATHERERS else None, "raw": raw}
                break

    order = sorted(names)
    rows, orphans = [], 0
    if order:
        first_y = clusters[order[0]]["y"] - 5
        orphans += sum(1 for c in clusters if c["y"] < first_y and cluster_timer(c))
    for k, i in enumerate(order):
        y0 = clusters[i]["y"] - 5
        y1 = clusters[order[k + 1]]["y"] - 5 if k + 1 < len(order) else 1e9
        inside = [c for j, c in enumerate(clusters) if j != i and y0 <= c["y"] < y1]
        timers = [(c, cluster_timer(c)) for c in inside if cluster_timer(c)]
        orphans += max(0, len(timers) - 1)
        kind = secs = None
        if timers:
            kind, secs = timers[0][1]
        target = next((cluster_target(c) for c in inside if cluster_target(c)), None)
        rows.append({"y": clusters[i]["y"], "key": names[i]["key"], "raw": names[i]["raw"],
                     "kind": kind, "secs": secs, "target": target})
    return rows, orphans


def read_screen(img_bgr, debug=None):
    """OCR the Troops list. Returns (rows, orphan_timer_count)."""
    big = cv2.resize(img_bgr, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(big, cv2.COLOR_BGR2GRAY)
    variants = []
    for thr in (215, 185):
        _, mask = cv2.threshold(gray, thr, 255, cv2.THRESH_BINARY)
        variants.append((f"white{thr}", cv2.bitwise_not(mask)))
    variants.append(("gray", gray))
    passes = []
    for label, v in variants:
        lines = ocr_lines(v)
        passes.append(lines)
        if debug is not None:
            debug.append(f"=== pass {label} ===")
            debug += [f"{int(y / 2):5d}  {t}" for y, t in lines]
    return find_rows(build_clusters(passes))


# ---------------------------------------------------------------- tracker
def fmt(s):
    s = max(0, int(s))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def short(secs):
    s = max(0, int(secs))
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def match_slot(act, r):
    """The slot already holding this row's commander, or None."""
    if r["key"]:
        return next((s for s in act if s.key == r["key"]), None)
    norm = normalize(r["raw"])
    if len(norm) < 3:
        return None
    return next((s for s in act if s.key and not s.gatherer and
                 difflib.SequenceMatcher(None, s.norm, norm).ratio() >= 0.8), None)


def fill_slot(s, r):
    s.clear_identity()
    if r["key"]:
        s.key, s.full, s.short, s.gatherer = r["key"], r["key"], GATHERERS[r["key"]], True
    else:
        s.key, s.full, s.short, s.gatherer = "ng:" + normalize(r["raw"]), r["raw"], "", False
        s.raw, s.norm = r["raw"], normalize(r["raw"])


def assign_slot(act, r, seen):
    """Give a new commander a free slot. With none free, the commander was swapped
    into a march: take over an idle slot that is not in this scan (non-gatherer
    slots first, then the one seen least recently). A non-gatherer only replaces
    a non-gatherer. Returns (slot, replaced name) or (None, None)."""
    if not r["key"] and len(normalize(r["raw"])) < 3:
        return None, None
    s = next((s for s in act if s.key is None), None)
    if s:
        fill_slot(s, r)
        return s, None
    idle = [s for s in act if s not in seen and s.status == "idle"
            and (r["key"] or not s.gatherer)]
    if not idle:
        return None, None
    s = min(idle, key=lambda s: (s.gatherer, s.seen))
    old = s.full if s.gatherer else s.raw
    fill_slot(s, r)
    return s, old


def expected_secs(s):
    """Roughly how long this commander's gather at this level takes (for sanity checks)."""
    lvl = gem_level(s.last_target) or s.level
    saved = GATHER_TIMES.get(s.key, {}).get("times", {}).get(lvl)
    return smart_secs(s.key, lvl) or saved or 1200


def count_gather(s, now):
    """Count the gems of the gather this slot just finished, once per gather.
    s.done is when this arrival's gather was counted: if a saved time ran out
    before the real timer, the real end is not counted a second time.
    Returns a RESULT line, or None."""
    s.counted = True
    if s.done is not None:
        return None
    s.done = now
    lvl = gem_level(s.last_target) or s.level
    if lvl in GEM_VALUE:
        add_gems(GEM_VALUE[lvl], f"{s.full} L{lvl} Gem Mine")
        return f"GEMS: {s.full} finished a Level {lvl} Gem Mine, +{GEM_VALUE[lvl]}"
    if s.last_target:
        return None   # not a gem mine
    return f"!GEMS NOT COUNTED: {s.full} finished but the mine level is unknown"


def finish_gather(s, now):
    """A scan shows the march on a new march before the tracker saw its gather end.
    Count that gather only if it was really (nearly) done: under 3 minutes left,
    or at least 70% of a saved-time estimate passed. Otherwise it was recalled
    (or never gathered), so nothing is counted."""
    if s.counted or s.status not in ("gathering", "ready") or not s.gather_due:
        return None
    left = s.gather_due - now
    mostly = s.est and s.start and now - s.start >= 0.7 * (s.gather_due - s.start)
    if left > 180 and not mostly:
        return None
    return count_gather(s, now)


def apply_rows(rows, n, smart=False, lead=30):
    now = time.time()
    info = {"gathering": [], "walking": [], "nongather": 0, "noslot": [], "notimer": [],
            "new": False, "gems": [], "swapped": [], "smart": [], "returning": []}
    with lock:
        act = slots[:n]
        found = [match_slot(act, r) for r in rows]
        seen = {s for s in found if s}
        for r, s in zip(rows, found):
            s = s or match_slot(act, r)
            if s is None:
                s, old = assign_slot(act, r, seen)
                if s is None:
                    info["noslot"].append(r["key"] or r["raw"] or "?")
                    continue
                info["new"] = True
                seen.add(s)
                if old:
                    info["swapped"].append(f"March {act.index(s) + 1} {old} -> "
                                           f"{s.full if s.gatherer else s.raw}")
            s.seen = now
            if not s.gatherer:
                info["nongather"] += 1
                continue
            kind, secs = r["kind"], r["secs"]
            if kind is None:
                info["notimer"].append(s.short)
                continue
            label = r["target"]
            if kind == "returning":           # going home: the gather it left is over
                nd = now + secs
                info["returning"].append(f"{s.short} ({fmt(secs)})")
                if s.status == "returning" and s.walk_due and abs(s.walk_due - nd) < 20:
                    continue
                note = finish_gather(s, now)
                if note:
                    info["gems"].append(note)
                s.reset()
                s.done, s.target = None, None
                s.status, s.start, s.walk_due = "returning", now, nd
                continue
            if kind == "walking":
                nd = now + secs
                info["walking"].append(f"{s.short} ({fmt(secs)})")
                same = s.status in ("walking", "update") and s.walk_due and abs(s.walk_due - nd) < 20
                if not same:              # a new march: it left the mine it was at
                    note = finish_gather(s, now)
                    if note:
                        info["gems"].append(note)
                if label:
                    s.last_target = label
                elif s.status != "walking":
                    s.last_target = None
                s.target = label or s.target
                if same:
                    s.level = gem_level(s.target) or s.level
                    continue
                s.reset()
                s.done = None
                s.status, s.start, s.walk_due = "walking", now, nd
                s.level = gem_level(s.target)
            else:
                if smart:                          # Smart Gather: time since arrival + time left
                    arr = s.arrived or (s.walk_due if s.status == "walking" and s.walk_due
                                        and s.walk_due <= now + 30 else None)
                    lvl = s.level or gem_level(s.last_target)
                    total = now - arr + secs if arr else 0
                    if lvl in LEVELS and arr and now - arr < 3 * 3600 and 60 <= total <= 6 * 3600:
                        k = learn_time(s.key, lvl, total)
                        info["smart"].append(f"{s.short} L{lvl} measured {fmt_mmss(total)}, "
                                             f"using {fmt_mmss(smart_secs(s.key, lvl))} "
                                             f"({k} gather{'s' if k > 1 else ''})")
                s.arrived = None                   # one measurement per arrival
                info["gathering"].append(s.short)
                gd = now + secs
                if s.status in ("gathering", "ready") and s.gather_due \
                        and abs(s.gather_due - gd) < 20:
                    s.est = False       # same gather
                    if abs(s.gather_due - gd) < 5:
                        continue        # close enough: keep the timer as it is
                    s.gather_due = gd   # off by 5 s or more: take the time from the screen
                    if s.status == "ready" and not s.counted and now < gd - lead:
                        s.status, s.alert2 = "gathering", False   # alert again at the new time
                    continue
                if s.done is not None and gd - s.done > max(600, 0.5 * expected_secs(s)):
                    s.done = None       # ends long after the counted one: a new gather
                s.reset()               # real timer overwrites any estimate
                s.status, s.start, s.gather_due = "gathering", now, gd
    return info


def sub_parts(s):
    """Second line of a row as (before, mine, after); only `mine` can be coloured."""
    if s.key is None:
        return ("", "", "")
    if not s.gatherer:
        return ("Not a gatherer - no timer", "", "")
    if s.status == "walking":
        if s.target:
            return ("Marching to ", s.target, "")
        return ("Marching - target not detected", "", "")
    if s.status == "returning":
        return ("Returning to the city", "", "")
    if s.status in ("gathering", "ready"):
        post = "  - saved time" if s.est else ""
        if s.last_target:
            return ("Gathering at ", s.last_target, post)
        return ("Mine level not read - scan while it is marching to see it" + post, "", "")
    if s.status == "update":
        if s.target:
            return ("Arrived at ", s.target, " - scan to start the timer")
        return ("Arrived - scan to update", "", "")
    return ("", "", "")


def sub_text(s):
    return "".join(sub_parts(s))


def mine_color(mine):
    """Level 3 / 4 gem mines are shown in a soft gem red, everything else grey."""
    return GEM_RED if gem_level(mine) in (3, 4) else TEXT


def beep():
    """Short two-tone beep (plays even when Windows hides notifications during a game)."""
    try:
        import winsound
        for hz in (880, 1320):
            winsound.Beep(hz, 120)
    except Exception:
        pass


def notify(msg, sound=False):
    """Windows notification, plus a short beep when SOUND is on."""
    if sound:
        beep()
    try:
        from plyer import notification
        notification.notify(title="ROK Gem Notifier", message=msg, timeout=8)
        return
    except Exception:
        pass
    try:
        import subprocess
        safe = msg.replace("'", "")
        ps = ("Add-Type -AssemblyName System.Windows.Forms;"
              "Add-Type -AssemblyName System.Drawing;"
              "$n = New-Object System.Windows.Forms.NotifyIcon;"
              "$n.Icon = [System.Drawing.SystemIcons]::Information;"
              "$n.BalloonTipTitle = 'ROK Gem Notifier';"
              f"$n.BalloonTipText = '{safe}';"
              "$n.Visible = $true; $n.ShowBalloonTip(8000);"
              "Start-Sleep -Seconds 9; $n.Dispose()")
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden",
                          "-Command", ps], creationflags=0x08000000)
    except Exception:
        pass


# ================================================================ overlay
class Overlay:
    """Tiny always-on-top timer window (gatherers only, short names).

    LOCKED (default): fully click-through, clicks go to the game underneath.
    UNLOCKED (F9 / move button): you can drag it; position is remembered.
    """
    POS_FILE = "overlay_pos.json"
    ALPHA = 0.88
    KEY = "#010203"          # window colour Windows makes see-through: the rounded corners

    def __init__(self, app):
        self.app = app
        self.win = None
        self.locked = True
        self.rows = []
        self.shown = []
        self.vis = None
        self.drag = (0, 0)

    def visible(self):
        return self.win is not None

    def toggle(self):
        if self.win:
            self.win.destroy()
            self.win, self.rows, self.vis = None, [], None
        else:
            self.show()

    W = 214                  # content width of both boxes (header and marches)
    COLS = {"idle": MUTED, "walking": ORANGE, "returning": BLUE, "update": GOLD,
            "gathering": GREEN, "ready": RED}

    def show(self):
        a = self.app
        w = self.win = tk.Toplevel(a.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.attributes("-alpha", self.ALPHA)
        try:
            w.configure(bg=self.KEY)
            w.attributes("-transparentcolor", self.KEY)
        except tk.TclError:
            w.configure(bg=BG)              # no see-through colour: square corners
        holder = tk.Frame(w, bg=w["bg"])
        holder.pack()
        W = self.W

        # header box: gems today and the next gather to end, on one line
        self.hbox = Box(holder, CARD, radius=9, pad=(10, 5), outline=BORDER, shrink=True)
        self.hbox.pack(anchor="w", pady=(0, 4))
        hd = tk.Frame(self.hbox.body, bg=CARD, width=W, height=18)
        hd.pack()
        hd.pack_propagate(False)
        tk.Label(hd, text="\u25c6", fg=GEM_RED, bg=CARD, font=font(7)).pack(side="left", padx=(0, 4))
        self.h_gems = tk.Label(hd, text="0", fg=WHITE, bg=CARD, font=font(9, "head"))
        self.h_gems.pack(side="left")
        tk.Label(hd, text="today", fg=MUTED, bg=CARD, font=font(7)).pack(side="left", padx=(4, 0),
                                                                          pady=(2, 0))
        self.h_time = tk.Label(hd, text="", fg=WHITE, bg=CARD, font=(F["log"], 8, "bold"))
        self.h_time.pack(side="right")
        self.h_next = tk.Label(hd, text="", fg=TEXT, bg=CARD, font=font(8, "med"))
        self.h_next.pack(side="right", padx=(0, 6))

        # marches box: dot, name, timer, and a thin progress line per march
        self.box = Box(holder, CARD, radius=9, pad=(10, 6), outline=BORDER, shrink=True)
        self.box.pack(anchor="w")
        self.frame = self.box.body
        self.hint = tk.Label(self.frame, text=f"DRAG ME  -  {key_label(a.keys['move'])} LOCKS",
                             fg=ORANGE, bg=CARD, font=font(7, "semi"))
        self.rows, self.bars, self.row_bg = [], [], []
        for _ in range(MAX_MARCHES):
            row = tk.Frame(self.frame, bg=CARD)
            top = tk.Frame(row, bg=CARD, width=W, height=17)
            top.pack()
            top.pack_propagate(False)
            ic = tk.Label(top, bg=CARD, bd=0, image=a.status_img("idle", 10))
            n = tk.Label(top, bg=CARD, fg=WHITE, font=font(9, "semi"), anchor="w")
            t = tk.Label(top, bg=CARD, fg=WHITE, font=(F["log"], 8, "bold"), anchor="e")
            ic.pack(side="left", padx=(0, 7))
            n.pack(side="left")
            t.pack(side="right")
            bar = Bar(row, W, 3)
            bar.pack(pady=(1, 3))
            self.rows.append((row, ic, n, t))
            self.bars.append(bar)
            self.row_bg.append(CARD)
        widgets = [w, holder, self.hbox, self.hbox.body, hd, self.box, self.frame, self.hint] + \
            list(hd.winfo_children()) + self.bars + \
            [x for r in self.rows for x in r] + [c for r in self.rows for c in r[0].winfo_children()]
        for wd in widgets:
            wd.bind("<ButtonPress-1>", self._press)
            wd.bind("<B1-Motion>", self._motion)
            wd.bind("<ButtonRelease-1>", self._release)
        self.vis = None
        with lock:
            self._layout()
        w.update_idletasks()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        x, y = sw - w.winfo_reqwidth() - 24, 24
        try:
            with open(self.POS_FILE) as f:
                pos = json.load(f)
            x = min(max(0, int(pos["x"])), sw - 40)
            y = min(max(0, int(pos["y"])), sh - 40)
        except Exception:
            pass
        w.geometry(f"+{x}+{y}")
        w.update_idletasks()
        self.set_locked(self.locked)
        with lock:
            self.refresh(time.time(), a.tick_n)

    def _layout(self):
        """Show only the gatherer rows (at least one row so the window isn't empty)."""
        vis = [i for i, s in enumerate(slots[:self.app.n]) if s.gatherer]
        if vis == self.vis and self.win:
            return
        self.vis = vis
        self.shown = vis or [0]
        self.hint.pack_forget()
        for r in self.rows:
            r[0].pack_forget()
        if not self.locked:
            self.hint.pack(anchor="w", pady=(0, 3))
        for i in self.shown:
            self.rows[i][0].pack(fill="x")

    def set_locked(self, locked):
        self.locked = locked
        if not self.win:
            return
        line = BORDER if locked else ORANGE
        self.box.set_outline(line)
        self.hbox.set_outline(line)
        self.vis = None
        with lock:
            self._layout()
        self._click_through(locked)

    def _click_through(self, on):
        """Windows only: make the window ignore the mouse and never steal focus."""
        if os.name != "nt":
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            hwnd = u.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            st = u.GetWindowLongW(hwnd, -20)
            st |= 0x00080000 | 0x00000080 | 0x08000000   # layered, toolwindow, noactivate
            st = (st | 0x00000020) if on else (st & ~0x00000020)  # transparent to mouse
            u.SetWindowLongW(hwnd, -20, st)
        except Exception:
            pass

    def set_alpha(self, a):
        if self.win:
            self.win.attributes("-alpha", a)

    def _press(self, e):
        if not self.locked:
            self.drag = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def _motion(self, e):
        if not self.locked:
            self.win.geometry(f"+{e.x_root - self.drag[0]}+{e.y_root - self.drag[1]}")

    def _release(self, e):
        if not self.locked:
            try:
                with open(self.POS_FILE, "w") as f:
                    json.dump({"x": self.win.winfo_x(), "y": self.win.winfo_y()}, f)
            except Exception:
                pass

    def refresh(self, now, tick_n):
        if not self.win:
            return
        self._layout()
        a = self.app
        # header
        self.h_gems.configure(text=f"{GEMS['daily']:,}")
        soon = [s for s in slots[:a.n] if s.gatherer and s.gather_due
                and s.status in ("gathering", "ready")]
        if soon:
            s = min(soon, key=lambda s: s.gather_due)
            left = s.gather_due - now
            self.h_next.configure(text=f"next {s.short}", fg=TEXT)
            self.h_time.configure(text=short(left) if left > 0 else "NOW",
                                  fg=RED if s.status == "ready" else WHITE)
        else:
            self.h_next.configure(text="no gathers", fg=MUTED)
            self.h_time.configure(text="")
        if not self.vis:
            row, ic, n, t = self.rows[0]
            ic.configure(image=a.status_img("empty", 10))
            n.configure(fg=MUTED, text="Scan to see your marches")
            t.configure(text="")
            self.bars[0].set(0, None)
            return
        blink = tick_n % 4 < 2
        for i in self.vis:
            s = slots[i]
            row, ic, n, t = self.rows[i]
            bg = (FLASH if s.status == "ready" and blink else
                  FLASH_UPD if s.status == "update" and blink else CARD)
            if bg != self.row_bg[i]:
                recolor(row, self.row_bg[i], bg)
                self.row_bg[i] = bg
            col = self.COLS.get(s.status, MUTED)
            done = s.status == "ready" and s.gather_due and s.gather_due <= now   # shows NOW
            ic.configure(image=a.status_img("done" if done else s.status, 10))
            n.configure(fg=WHITE if s.status != "idle" else MUTED, text=s.short[:12])
            frac = None
            if s.status in ("walking", "returning") and s.walk_due:
                left = s.walk_due - now
                t.configure(text=short(left), fg=col)
                frac = left / max(1.0, s.walk_due - (s.start or now))
            elif s.status == "update":
                t.configure(text="SCAN", fg=GOLD)
            elif s.gather_due:
                left = s.gather_due - now
                t.configure(text=short(left) if left > 0 else "NOW",
                            fg=RED if s.status == "ready" else WHITE)
                frac = left / max(1.0, s.gather_due - (s.start or now))
            else:
                t.configure(text="--:--", fg=MUTED)
            self.bars[i].set(frac or 0, col if frac is not None else None)


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def http_get(url, timeout=15):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "ROK-Gem-Notifier",
                                               "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def latest_release():
    """The newest GitHub release if it is newer than this copy, else None."""
    with http_get(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest") as r:
        d = json.load(r)
    tag = d.get("tag_name", "")
    if version_tuple(tag) <= version_tuple(APP_VERSION):
        return None
    urls = {a["name"]: a["browser_download_url"] for a in d.get("assets", [])}
    if UPDATE_ASSET not in urls or UPDATE_ASSET + ".sha256" not in urls:
        return None
    return {"version": tag.lstrip("vV"), "notes": (d.get("body") or "").strip(),
            "exe": urls[UPDATE_ASSET], "sha": urls[UPDATE_ASSET + ".sha256"]}


ERROR_LOG = "error.log"


def log_error(where, exc=None):
    """Append an error with its traceback to error.log in the data folder (kept small)."""
    import traceback
    try:
        tb = traceback.format_exc() if exc is None else \
            "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        try:
            if os.path.getsize(ERROR_LOG) > 300_000:
                with open(ERROR_LOG, encoding="utf-8", errors="replace") as f:
                    keep = f.read()[-150_000:]
                with open(ERROR_LOG, "w", encoding="utf-8") as f:
                    f.write(keep)
        except OSError:
            pass
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  v{APP_VERSION}  [{where}]\n{tb.rstrip()}\n\n")
    except Exception:
        pass


def install_error_log():
    """Errors that would otherwise vanish (crashes, background threads) go to error.log."""
    sys.excepthook = lambda typ, exc, tb: log_error("crash", exc)
    threading.excepthook = lambda a: log_error(f"thread {getattr(a.thread, 'name', '')}", a.exc_value)


def desktop_dir():
    """The user's Desktop (also when OneDrive moved it), or None."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    d = os.path.join(os.path.expanduser("~"), "Desktop")
    return d if os.path.isdir(d) else None


def parse_donors(data):
    """donors.json -> (currency, updated, [(name, amount, message)] highest first).
    Anything malformed is skipped."""
    cur = str(data.get("currency") or "$")[:4]
    out = []
    for d in data.get("donors") or []:
        try:
            name = str(d["name"]).strip()[:40]
            amount = float(d.get("amount") or 0)
        except Exception:
            continue
        if name:
            out.append((name, amount, str(d.get("message") or "").strip()[:90]))
    out.sort(key=lambda x: -x[1])
    return cur, str(data.get("updated") or "")[:20], out


def fmt_money(cur, amount):
    return f"{cur}{amount:,.0f}" if amount == int(amount) else f"{cur}{amount:,.2f}"


def fetch_donors():
    """Download the list from GitHub (saved for offline use); fall back to the saved one.
    Returns (data or None, online, why it failed: "missing" / "offline" / None).
    A failed download is written to error.log with the exact reason."""
    try:
        with http_get(DONORS_URL, 10) as r:
            data = json.load(r)
        try:
            with open(DONORS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass
        return data, True, None
    except Exception as e:
        log_error("donators list", e)
        why = "missing" if getattr(e, "code", None) == 404 else "offline"
        try:
            with open(DONORS_FILE, encoding="utf-8") as f:
                return json.load(f), False, why
        except Exception:
            return None, False, why


def key_label(key):
    """'ctrl+shift+f8' -> 'Ctrl+Shift+F8' (how a hotkey is shown)."""
    return "+".join(p.upper() if len(p) == 1 or re.fullmatch(r"f\d+", p) else p.title()
                    for p in (key or "").split("+"))


def asset(name):
    """Bundled file (assets folder next to the script, or inside the exe)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


def make_icon_image(size=256):
    """The app icon (white cube on a dark rounded square) as a PIL image."""
    from PIL import Image
    try:
        return Image.open(asset("app_icon.png")).convert("RGBA").resize((size, size), Image.LANCZOS)
    except Exception:
        return Image.new("RGBA", (size, size), (22, 24, 29, 255))


# ================================================================ GUI widgets
F = {}          # font families, filled in by init_fonts()
_FONTS = {}
_IMG = {}


def load_font_files():
    """Make the bundled Inter / Space Grotesk fonts usable by this app only (nothing is
    installed in Windows). Has to run before the first Tk font is made."""
    if os.name != "nt":
        return
    try:
        import ctypes
        folder = asset("fonts")
        for name in os.listdir(folder):
            if name.lower().endswith(".ttf"):
                ctypes.windll.gdi32.AddFontResourceExW(os.path.join(folder, name), 0x10, 0)
    except Exception as e:
        log_error("fonts", e)


def init_fonts():
    load_font_files()
    fams = set(tkfont.families())
    pick = lambda *names: next((n for n in names if n in fams), names[-1])
    F["ui"] = pick("Inter", "Segoe UI", "Helvetica")
    F["med"] = pick("Inter Medium", "Segoe UI Semibold", "Helvetica")
    F["semi"] = pick("Inter SemiBold", "Segoe UI Semibold", "Helvetica")
    F["head"] = pick("Space Grotesk", "Segoe UI Semibold", "Helvetica")   # titles, timers
    F["icon"] = pick("Segoe Fluent Icons", "Segoe MDL2 Assets", "")
    F["mono"] = pick("Consolas", "Cascadia Mono", "Courier New", "Courier")
    F["log"] = pick("Space Mono", "Consolas", "Courier New", "Courier")    # the Log box


def font(size=10, kind="ui"):
    return (F[kind], size, "bold") if kind == "head" else (F[kind], size)


def icon_font(size=11):
    return (F["icon"], size)


def glyph(name):
    """Icon character, or nothing when Windows' icon font isn't there."""
    return IC[name] if F["icon"] else ""


def measure(ft, text):
    f = _FONTS.get(ft)
    if f is None:
        f = _FONTS[ft] = tkfont.Font(font=ft)
    return f.measure(text)


def rr(w, h, r, fill, outline=None):
    """Anti-aliased rounded rectangle as a PhotoImage (cached). Callers keep a
    reference, so clearing the cache never blanks a widget."""
    w, h = max(1, int(w)), max(1, int(h))
    key = (w, h, r, fill, outline)
    im = _IMG.get(key)
    if im is None:
        from PIL import Image, ImageDraw, ImageTk
        if len(_IMG) > 800:
            _IMG.clear()
        k = 3
        big = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
        ImageDraw.Draw(big).rounded_rectangle(
            [0, 0, w * k - 1, h * k - 1], radius=max(0, min(r, w // 2, h // 2)) * k,
            fill=fill, outline=outline, width=k if outline else 0)
        im = _IMG[key] = ImageTk.PhotoImage(big.resize((w, h), Image.LANCZOS))
    return im


def dark_titlebar(win, color):
    """Windows 11: dark title bar in the app's own colour instead of the white default."""
    if os.name != "nt":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
        on = ctypes.c_int(1)
        dwm(hwnd, 20, ctypes.byref(on), 4)                    # dark mode (Windows 10 2004+)
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        cap = ctypes.c_int(r | g << 8 | b << 16)
        dwm(hwnd, 35, ctypes.byref(cap), 4)                   # caption colour (Windows 11)
        dwm(hwnd, 34, ctypes.byref(cap), 4)                   # border colour (Windows 11)
    except Exception:
        pass


_CHROME = {}    # keeps the window-procedure callback alive


def custom_chrome(win):
    """Hide the Windows title bar but keep a real window: taskbar button, Alt+Tab,
    snapping, minimise/maximise, resize edges, shadow and round corners all stay.
    The app draws its own title bar instead. Returns the window handle, or None
    (then the normal Windows title bar is kept)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes as wt
        u = ctypes.windll.user32
        LRESULT = ctypes.c_ssize_t
        PROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        u.CallWindowProcW.restype = LRESULT
        u.CallWindowProcW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u.SetWindowLongPtrW.restype = ctypes.c_void_p
        u.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_void_p]
        u.MonitorFromWindow.restype = ctypes.c_void_p
        u.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT),
                        ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]

        win.update_idletasks()
        hwnd = u.GetParent(win.winfo_id())
        st = {}

        def proc(h, msg, wp, lp):
            try:
                if msg == 0x0083 and wp:          # WM_NCCALCSIZE: no caption, keep the side/bottom resize edges
                    r = wt.RECT.from_address(lp)
                    top = r.top
                    res = u.CallWindowProcW(st["old"], h, msg, wp, lp)
                    r.top = top
                    if u.IsZoomed(h):              # maximised: don't hide the top under the screen edge
                        mi = MONITORINFO()
                        mi.cbSize = ctypes.sizeof(MONITORINFO)
                        if u.GetMonitorInfoW(ctypes.c_void_p(u.MonitorFromWindow(h, 2)),
                                             ctypes.byref(mi)):
                            r.top = max(top, mi.rcWork.top)
                    return res
                if msg == 0x0086:                  # WM_NCACTIVATE: don't paint a caption
                    return u.CallWindowProcW(st["old"], h, msg, wp, -1)
            except Exception:
                pass
            return u.CallWindowProcW(st["old"], h, msg, wp, lp)

        cb = PROC(proc)
        st["old"] = u.SetWindowLongPtrW(hwnd, -4, ctypes.cast(cb, ctypes.c_void_p))   # GWLP_WNDPROC
        if not st["old"]:
            return None
        _CHROME[hwnd] = (cb, st)
        u.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)    # NOSIZE|NOMOVE|NOZORDER|FRAMECHANGED
        return hwnd
    except Exception as e:
        log_error("window chrome", e)
        return None


def win_drag(hwnd, where=2):
    """Let Windows move (where=2, title bar) or resize (12 = top edge) the window,
    exactly as if its own title bar / border had been grabbed (snapping included).
    Posted, not sent: Windows' drag loop must start after this Tk click handler has
    returned - starting it from inside the handler crashes Python (nested Tk callbacks)."""
    try:
        import ctypes
        ctypes.windll.user32.ReleaseCapture()
        ctypes.windll.user32.PostMessageW(hwnd, 0x00A1, where, 0)   # WM_NCLBUTTONDOWN
    except Exception:
        pass


def mix(c1, c2, t):
    """Colour c1 laid over c2 at strength t (0..1), as #rrggbb."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(y + (x - y) * t) for x, y in zip(a, b))


def recolor(w, old, new):
    """Swap one background colour for another in a widget tree (row flashing)."""
    try:
        if w.cget("bg") == old:
            w.configure(bg=new)
    except tk.TclError:
        pass
    for c in w.winfo_children():
        recolor(c, old, new)


class Tip:
    """Small hover tooltip; text can be a string or a function returning one."""

    def __init__(self, w, text, parts=()):
        """parts: child widgets that belong to w and share this one tooltip."""
        self.w, self.text, self.win, self.job = w, text, None, None
        for x in (w, *parts):
            x.bind("<Enter>", self._enter, add="+")
            x.bind("<Leave>", self._leave, add="+")
            x.bind("<ButtonPress>", self._hide, add="+")

    def _enter(self, e):
        if not self.job and not self.win:
            self.job = self.w.after(400, self._show)

    def _inside(self):
        """Is the mouse still over w (or one of its children)?"""
        try:
            x = self.w.winfo_containing(*self.w.winfo_pointerxy())
        except Exception:
            return False
        while x is not None:
            if x is self.w:
                return True
            x = x.master
        return False

    def _leave(self, e=None):
        if not self._inside():          # moving onto a child of w is not leaving
            self._hide()

    def _hide(self, e=None):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None
        if self.win:
            self.win.destroy()
            self.win = None

    def _show(self):
        self.job = None
        text = self.text() if callable(self.text) else self.text
        if not text or not self.w.winfo_viewable():
            return
        t = self.win = tk.Toplevel(self.w)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        tk.Label(t, text=text, bg=FIELD_HI, fg=WHITE, font=font(9), padx=9, pady=5,
                 justify="left", wraplength=320).pack()
        t.geometry(f"+{self.w.winfo_rootx()}+{self.w.winfo_rooty() + self.w.winfo_height() + 6}")


def make_wicon(kind, size, color):
    """Window button icon in the app's style: thin rounded strokes.
    kind: min, max, restore or close."""
    from PIL import Image, ImageDraw
    k = 8
    S = size * k
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = max(2, round(S * 0.11))                 # stroke width
    a, b = S * 0.10, S * 0.90                  # icon box
    if kind == "min":
        y = S * 0.5
        d.rounded_rectangle([a, y - w / 2, b, y + w / 2], radius=w / 2, fill=color)
    elif kind == "max":
        d.rounded_rectangle([a, a, b, b], radius=S * 0.18, outline=color, width=w)
    elif kind == "restore":
        o = S * 0.2                           # back window, peeking out top-right
        d.rounded_rectangle([a + o, a, b, b - o], radius=S * 0.14, outline=color, width=w)
        im2 = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(im2).rounded_rectangle([a, a + o, b - o, b], radius=S * 0.14,
                                              outline=color, width=w)
        mask = Image.new("L", (S, S), 0)          # cut the back window where the front one sits
        ImageDraw.Draw(mask).rounded_rectangle([a - w, a + o - w, b - o + w, b + w],
                                               radius=S * 0.16, fill=255)
        im.paste((0, 0, 0, 0), (0, 0), mask)
        im.alpha_composite(im2)
    elif kind == "close":
        for p1, p2 in (((a, a), (b, b)), ((a, b), (b, a))):
            d.line([p1, p2], fill=color, width=w)
            for x, y in (p1, p2):                 # round ends
                d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=color)
    return im.resize((size, size), Image.LANCZOS)


def make_trophy(size, color):
    """Small trophy cup (Top Donators menu icon)."""
    from PIL import Image, ImageDraw
    k = 8
    S = size * k
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = max(2, int(S * 0.09))
    d.arc([S * .02, S * .14, S * .36, S * .50], 90, 270, fill=color, width=w)      # handles
    d.arc([S * .64, S * .14, S * .98, S * .50], 270, 90, fill=color, width=w)
    d.chord([S * .18, S * -.20, S * .82, S * .62], 0, 180, fill=color)             # cup
    d.rectangle([S * .18, S * .06, S * .82, S * .21], fill=color)
    d.rectangle([S * .45, S * .58, S * .55, S * .78], fill=color)                  # stem
    d.rounded_rectangle([S * .26, S * .78, S * .74, S * .94], radius=int(S * .04), fill=color)
    return im.resize((size, size), Image.LANCZOS)


def make_dot(look, size):
    """Overlay status mark: filled green dot = gathering, hollow yellow ring =
    marching, red cross = returning, red slashed circle = gather done ("NOW"); nothing else."""
    from PIL import Image, ImageDraw
    k = 8
    S = size * k
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    m, w = S * 0.14, int(S * 0.16)
    if look in ("gathering", "ready"):
        d.ellipse([m, m, S - m, S - m], fill=GREEN)
    elif look == "walking":
        d.ellipse([m, m, S - m, S - m], outline=GOLD, width=w)
    elif look == "done":                    # red "no entry" sign: ring + slash
        d.ellipse([m, m, S - m, S - m], outline=RED, width=w)
        a, b = S * 0.70, S * 0.30
        d.line([(a, m + w * 0.6), (b, S - m - w * 0.6)], fill=RED, width=w)
    elif look == "returning":
        for a, b in (((m, m), (S - m, S - m)), ((m, S - m), (S - m, m))):
            d.line([a, b], fill=RED, width=w)
            for x, y in (a, b):
                d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=RED)
    return im.resize((size, size), Image.LANCZOS)


class Box(tk.Canvas):
    """Rounded card. Put children in .body; the height follows the content."""

    def __init__(self, parent, fill, radius=12, pad=(16, 14), outline=None, shrink=False,
                 stretch=False, fill_y=False):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, bd=0, width=10, height=1)
        self.fill, self.radius, self.outline, self.shrink = fill, radius, outline, shrink
        self.stretch = stretch          # fill the height it is given (the Log card)
        self.fill_y = fill_y            # asks for its content's height, but draws as tall as it gets
        self.px, self.py = pad
        self.body = tk.Frame(self, bg=fill)
        self._win = self.create_window(self.px, self.py, window=self.body, anchor="nw")
        self._size = None
        self.body.bind("<Configure>", self._fit, add="+")
        self.bind("<Configure>", self._fit, add="+")

    def _fit(self, e=None):
        if self.stretch:                     # as tall as the space it gets, body fills it
            w, h = self.winfo_width(), self.winfo_height()
            if w > 2 * self.px and h > 2 * self.py:
                self.itemconfigure(self._win, width=w - 2 * self.px, height=h - 2 * self.py)
            if w > 1 and h > 1 and (w, h, self.fill, self.outline) != self._size:
                self._size = (w, h, self.fill, self.outline)
                self._img = rr(w, h, self.radius, self.fill, self.outline)
                self.delete("bg")
                self.create_image(0, 0, image=self._img, anchor="nw", tags="bg")
                self.tag_lower("bg")
            return
        h = self.body.winfo_reqheight() + 2 * self.py
        if self.shrink:                     # as wide as the content (overlay)
            w = self.body.winfo_reqwidth() + 2 * self.px
            if int(float(self.cget("width"))) != w:
                self.configure(width=w)
        else:
            w = self.winfo_width()
            if w > 2 * self.px:
                self.itemconfigure(self._win, width=w - 2 * self.px)
        if int(float(self.cget("height"))) != h:
            self.configure(height=h)
        if self.fill_y:
            h = max(h, self.winfo_height())
        if w > 1 and (w, h, self.fill, self.outline) != self._size:
            self._size = (w, h, self.fill, self.outline)
            self._img = rr(w, h, self.radius, self.fill, self.outline)
            self.delete("bg")
            self.create_image(0, 0, image=self._img, anchor="nw", tags="bg")
            self.tag_lower("bg")

    def set_fill(self, fill):
        if fill != self.fill:
            old, self.fill = self.fill, fill
            recolor(self.body, old, fill)
            self._fit()

    def set_outline(self, outline):
        if outline != self.outline:
            self.outline = outline
            self._fit()


class Pill(tk.Canvas):
    """Rounded button / chip with an optional icon. Without cmd it is just a label."""

    def __init__(self, parent, text="", icon="", cmd=None, fill=FIELD, fg=WHITE, hover=None,
                 h=34, padx=14, size=10, width=None, radius=None, icon_fg=None, anchor="center",
                 tip=None, outline=None, kind="semi", img=None, iconbox=None, img_hover=None):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, bd=0, height=h,
                         cursor="hand2" if cmd else "")
        self.text, self.icon, self.cmd = text, icon, cmd
        self.fill, self.fg, self.hover, self.icon_fg = fill, fg, hover, icon_fg
        self.h, self.padx, self.size, self.fixed_w, self.anchor = h, padx, size, width, anchor
        self.radius = 6 if radius is None else radius
        self.outline, self.kind = outline, kind
        self.img, self.iconbox = img, iconbox     # picture icon / fixed icon column (menus)
        self.img_hover = img_hover                # picture shown while the mouse is over it
        self._over = False
        if cmd:
            self.bind("<Enter>", lambda e: self._hov(True))
            self.bind("<Leave>", lambda e: self._hov(False))
            self.bind("<ButtonRelease-1>", self._click)
        if tip:
            Tip(self, tip)
        self.draw()

    def _hov(self, on):
        self._over = on
        self.draw()

    def _click(self, e):
        if 0 <= e.x < self.winfo_width() and 0 <= e.y < self.h and self.cmd:
            self.cmd()

    def set(self, **kw):
        changed = False
        for k, v in kw.items():
            if getattr(self, k) != v:
                setattr(self, k, v)
                changed = True
        if changed:
            self.draw()

    def draw(self):
        ft, ift = font(self.size, self.kind), icon_font(self.size + 1)
        tw = measure(ft, self.text) if self.text else 0
        has_icon = bool(self.icon or self.img)
        iw = (self.img.width() if self.img else measure(ift, self.icon)) if has_icon else 0
        if has_icon and self.iconbox:
            iw = self.iconbox                     # same column for every icon: texts line up
        gap = (10 if self.iconbox else 8) if has_icon and self.text else 0
        w = self.fixed_w or tw + iw + gap + 2 * self.padx
        if int(float(self.cget("width"))) != w:
            self.configure(width=w)
        fill = self.hover if self._over and self.hover else self.fill
        on_red = self.fill == ACCENT and self.fg == WHITE      # dark text on gem red, like the site
        fg = ON_ACCENT if on_red else self.fg
        ifg = ON_ACCENT if on_red else self.icon_fg or self.fg
        self.delete("all")
        line = self.outline or (EDGE if self.fill == FIELD else None)
        self._img = rr(w, self.h, self.radius, fill, line)
        self.create_image(0, 0, image=self._img, anchor="nw")
        x = self.padx if self.anchor == "w" else (w - tw - iw - gap) / 2
        if self.img:
            pic = self.img_hover if self._over and self.img_hover else self.img
            self.create_image(x + iw / 2, self.h / 2, image=pic, anchor="center")
            x += iw + gap
        elif self.icon and self.iconbox:
            self.create_text(x + iw / 2, self.h / 2, text=self.icon, font=ift, anchor="center",
                             fill=ifg)
            x += iw + gap
        elif self.icon:
            self.create_text(x, self.h / 2 + 1, text=self.icon, font=ift, anchor="w",
                             fill=ifg)
            x += iw + gap
        if self.text:
            self.create_text(x, self.h / 2, text=self.text, font=ft, anchor="w", fill=fg)


class Seg(tk.Canvas):
    """Segmented switch: a rounded track with one highlighted option (Off | On, 15s | 30s ...)."""

    def __init__(self, parent, options, value, cmd, seg_w=None, h=32, size=9, colors=None, tip=None):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, bd=0, height=h,
                         cursor="hand2")
        self.opts, self.value, self.cmd, self.h, self.size = options, value, cmd, h, size
        self.colors = colors or {}
        self.enabled = True
        self.sw = seg_w or max(measure(font(size, "semi"), lbl) for _, lbl in options) + 26
        self.w = self.sw * len(options) + 6
        self.configure(width=self.w)
        self.bind("<ButtonRelease-1>", self._click)
        if tip:
            Tip(self, tip)
        self.draw()

    def draw(self):
        self.delete("all")
        self._imgs = [rr(self.w, self.h, 7, FIELD, EDGE)]
        self.create_image(0, 0, image=self._imgs[0], anchor="nw")
        ft = font(self.size, "semi")
        for i, (v, lbl) in enumerate(self.opts):
            x, sel = 3 + i * self.sw, v == self.value
            if sel:
                im = rr(self.sw, self.h - 6, 5,
                        self.colors.get(v, ACCENT) if self.enabled else SEL_OFF)
                self._imgs.append(im)
                self.create_image(x, 3, image=im, anchor="nw")
            self.create_text(x + self.sw / 2, self.h / 2, text=lbl, font=ft,
                             fill=(ON_ACCENT if self.colors.get(v, ACCENT) == ACCENT else WHITE)
                             if sel and self.enabled else WHITE if sel else
                             TEXT if self.enabled else MUTED)

    def _click(self, e):
        i = int((e.x - 3) // self.sw)
        if self.enabled and 0 <= i < len(self.opts) and 0 <= e.y <= self.h:
            self.cmd(self.opts[i][0])

    def set(self, value=None, enabled=None):
        nv = self.value if value is None else value
        ne = self.enabled if enabled is None else enabled
        if (nv, ne) != (self.value, self.enabled):
            self.value, self.enabled = nv, ne
            self.configure(cursor="hand2" if ne else "")
            self.draw()


class Bar(tk.Canvas):
    """Thin rounded progress bar."""

    def __init__(self, parent, w=150, h=6):
        super().__init__(parent, bg=parent["bg"], width=w, height=h, highlightthickness=0, bd=0)
        self.w, self.h, self.state = w, h, None

    def set(self, frac, color):
        fw = round(self.w * min(1.0, max(0.0, frac))) if color else 0
        if (fw, color) == self.state:
            return
        self.state = (fw, color)
        self.delete("all")
        self._imgs = [rr(self.w, self.h, 3, FIELD)]
        self.create_image(0, 0, image=self._imgs[0], anchor="nw")
        if fw:
            self._imgs.append(rr(max(fw, self.h), self.h, 3, color))
            self.create_image(0, 0, image=self._imgs[1], anchor="nw")


class Scroll(tk.Frame):
    """Vertical scroll area with a slim rounded scrollbar; content goes in .body."""

    def __init__(self, parent, bg):
        super().__init__(parent, bg=bg)
        self.cv = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, yscrollincrement=24)
        self.bar = tk.Canvas(self, bg=bg, width=6, highlightthickness=0, bd=0)
        self.bar.pack(side="right", fill="y", padx=(8, 0))
        self.cv.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.cv, bg=bg)
        self._win = self.cv.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self._region())
        self.cv.bind("<Configure>", self._resize)
        self.cv.configure(yscrollcommand=self._thumb)
        self.bar.bind("<ButtonPress-1>", self._drag)
        self.bar.bind("<B1-Motion>", self._drag)

    RADIUS = 10     # same as the cards

    def _resize(self, e):
        self.cv.itemconfigure(self._win, width=e.width)
        self._region()
        self._round(e.width, e.height)

    def _round(self, w, h):
        """Clip the visible area to a rounded rectangle (a Windows window region), so
        cards scrolled half out of view are cut with round corners, not hard edges."""
        if os.name != "nt" or w < 2 or h < 2:
            return
        try:
            import ctypes
            d = 2 * self.RADIUS
            rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, d, d)
            ctypes.windll.user32.SetWindowRgn(self.cv.winfo_id(), rgn, True)   # Windows owns rgn now
        except Exception:
            pass

    def _region(self):
        self.cv.configure(scrollregion=(0, 0, self.cv.winfo_width(), self.body.winfo_reqheight()))
        if self.body.winfo_reqheight() <= self.cv.winfo_height():
            self.cv.yview_moveto(0)

    def _thumb(self, lo, hi):
        lo, hi = float(lo), float(hi)
        h = self.bar.winfo_height()
        self.bar.delete("all")
        if hi - lo < 0.999 and h > 10:
            th = max(30, (hi - lo) * h)
            y = lo * (h - th) / max(0.001, 1 - (hi - lo))
            self._bimg = rr(6, th, 3, FIELD_HI)
            self.bar.create_image(0, y, image=self._bimg, anchor="nw")

    def _drag(self, e):
        self.cv.yview_moveto(max(0.0, e.y / max(1, self.bar.winfo_height()) - 0.05))

    def wheel(self, e):
        if self.body.winfo_reqheight() > self.cv.winfo_height():
            self.cv.yview_scroll(int(-e.delta / 120) * 2, "units")

    def scroll_to(self, w):
        self.update_idletasks()
        total = max(1, self.body.winfo_reqheight())
        self.cv.yview_moveto((w.winfo_rooty() - self.body.winfo_rooty()) / total)


COLORS = {"own": WHITE, "smart": TEAL, "fallback": TEXT}


class TimeEntry(tk.Entry):
    """MM:SS box that shows a grey 'MM:SS' hint while empty."""
    PH = "MM:SS"

    def __init__(self, parent, font):
        super().__init__(parent, width=6, bg=FIELD, fg=WHITE, insertbackground=WHITE,
                         relief="flat", bd=0, font=font, justify="center", highlightthickness=0,
                         disabledbackground=FIELD, disabledforeground=GRAY)
        self.ph = False
        self.kind = "own"        # "own" (your time), "smart" (learned) or "fallback" (own, Smart view)
        self._hint()
        self.bind("<FocusIn>", self._in)
        self.bind("<FocusOut>", self._out)
        self.bind("<KeyRelease>", self._typed)

    def _typed(self, e):
        self.mark_ok()

    def _hint(self):
        self.delete(0, "end")
        self.insert(0, self.PH)
        self.configure(fg=GRAY)
        self.ph = True
        self.kind = "own"

    def _in(self, e):
        if self.ph:
            self.delete(0, "end")
            self.configure(fg=WHITE)
            self.ph = False

    def _out(self, e):
        if not self.get().strip():
            self._hint()

    def value(self):
        return "" if self.ph else self.get().strip()

    def set_value(self, text, kind="own"):
        st = str(self.cget("state"))
        self.configure(state="normal")
        if text:
            self.delete(0, "end")
            self.insert(0, text)
            self.configure(fg=COLORS[kind])
            self.ph, self.kind = False, kind
        else:
            self._hint()
        self.set_locked(st == "disabled")

    def set_locked(self, locked):
        # locked own times are green; learned ones teal; own times shown in Smart view grey
        self.configure(state="disabled" if locked else "normal",
                       disabledforeground=GRAY if self.ph else
                       {"own": GREEN, "smart": TEAL, "fallback": TEXT}[self.kind])

    def mark_bad(self):
        self.master.itemconfigure("bg", image=self.master.bad)

    def mark_ok(self):
        self.master.itemconfigure("bg", image=self.master.ok)


class Field(tk.Canvas):
    """Rounded box around a TimeEntry (turns red when the time is invalid)."""

    def __init__(self, parent, w=70, h=34, size=11):
        super().__init__(parent, bg=parent["bg"], width=w, height=h, highlightthickness=0, bd=0)
        self.ok, self.bad = rr(w, h, 6, FIELD, outline=EDGE), rr(w, h, 6, FIELD, outline=RED)
        self.create_image(0, 0, image=self.ok, anchor="nw", tags="bg")
        self.entry = TimeEntry(self, font(size, "semi"))
        self.create_window(w // 2, h // 2, window=self.entry, width=w - 12, height=h - 8)


# march row look per status: (icon, colour, chip text)
# Top Donators crowns: (body, band, gems) for ranks 1-3 - diamond, gold, silver
CROWNS = {1: ("#8fe3ff", "#4fb8e0", "#ffffff"), 2: ("#f4c84a", "#d19a1c", "#fff3c4"),
          3: ("#d3d9e1", "#9aa3ae", "#ffffff")}

LOOK = {"idle": ("clock", MUTED, "Idle"), "walking": ("walk", ORANGE, "Marching"),
        "returning": ("return", BLUE, "Returning"),
        "update": ("sync", GOLD, "Scan now"), "gathering": ("timer", GREEN, "Gathering"),
        "ready": ("warn", RED, "Resend!"), "empty": ("unknown", MUTED, "Empty"),
        "skip": ("minus", MUTED, "Skipped")}


class App:
    def __init__(self, root, n, lead, region, hotkeys_ok, demo=False):
        self.root, self.region, self.hotkeys_ok = root, region, hotkeys_ok
        self.q = queue.Queue()
        self.scanning = False
        self.tick_n = 0
        self.n = max(1, min(MAX_MARCHES, n))
        self.setup_locked = False
        init_fonts()

        root.title("ROK Gem Notifier - by ChanaMasala")
        try:
            from PIL import ImageTk
            self._icon = ImageTk.PhotoImage(make_icon_image(64))
            root.iconphoto(True, self._icon)
        except Exception:
            pass
        root.configure(bg=BG)
        dark_titlebar(root, TITLEBAR)
        self.hwnd = None if demo == "native" else custom_chrome(root)
        root.geometry("1200x720")
        root.minsize(1100, 600)

        self.demo = demo
        cfg = {} if demo else load_settings()     # command-line options win over saved ones
        self.lead = tk.IntVar(value=lead if lead is not None else int(cfg.get("lead", 30)))
        self.sound_on = bool(cfg.get("sound", False))
        self.smart_on = bool(cfg.get("smart", True))
        self.collapsed = set(cfg.get("collapsed", [])) if isinstance(cfg.get("collapsed"), list) else set()
        saved = cfg.get("hotkeys") if isinstance(cfg.get("hotkeys"), dict) else {}
        self.keys = {a: str(saved.get(a) or d).lower() for a, d in DEFAULT_KEYS.items()}
        self.capturing = None
        self._hk = []                         # handles of the hotkeys this app bound
        if not demo:
            self.hotkeys_ok = self.register_hotkeys()
        if region is None and isinstance(cfg.get("region"), list) and len(cfg["region"]) == 4:
            self.region = [int(v) for v in cfg["region"]]
        self._sicons = {}
        self.overlay = Overlay(self)
        self.picker = None
        self._tvis = None
        self.tray = None
        self.update_rel, self.updating = None, False
        root.protocol("WM_DELETE_WINDOW", self.quit_app)
        root.report_callback_exception = lambda typ, exc, tb: self.ui_error("ui", exc)
        self._last_err = None
        if not demo:
            self.load_slots()
            load_times()
            load_smart()
            load_gems()
        self.build()
        self.refresh_setup()
        if demo:
            self.load_demo()
        else:
            self.load_state()
            if cfg.get("overlay"):
                self.toggle_overlay()
            threading.Thread(target=self.check_update, daemon=True).start()
            root.after(8000, self.remove_old_exe)
        self.tick()

    # ---------- small helpers
    def status_img(self, look, size):
        key = (look, size)
        if key not in self._sicons:
            from PIL import ImageTk
            self._sicons[key] = ImageTk.PhotoImage(make_dot(look, size))
        return self._sicons[key]

    def mono(self, size=9):
        """Overlay font (fixed width, so the timers don't jump)."""
        return (F["mono"], size, "bold")

    def label(self, parent, text="", fg=TEXT, size=10, kind="ui", **kw):
        return tk.Label(parent, text=text, fg=fg, bg=parent["bg"], font=font(size, kind), **kw)

    def icon(self, parent, name, fg=TEXT, size=12, **kw):
        return tk.Label(parent, text=glyph(name), fg=fg, bg=parent["bg"], font=icon_font(size), **kw)

    def info(self, parent, tip):
        lb = self.icon(parent, "info", fg=MUTED, size=10)
        Tip(lb, tip)
        return lb

    def logo(self, size, rounded=False):
        from PIL import Image, ImageTk
        try:
            im = make_icon_image(size) if rounded else \
                Image.open(asset("logo.png")).convert("RGBA").resize((size, size), Image.LANCZOS)
        except Exception:
            im = make_icon_image(size)
        return ImageTk.PhotoImage(im)

    # ---------- layout
    def build(self):
        self.build_titlebar(self.root)
        tk.Frame(self.root, bg=BORDER, height=1).pack(side="top", fill="x")
        side = tk.Frame(self.root, bg=BG, width=280)          # right column: next, up next, gems, log
        side.pack(side="right", fill="y")
        side.pack_propagate(False)
        tk.Frame(self.root, bg=BORDER, width=1).pack(side="right", fill="y")
        main = tk.Frame(self.root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        tk.Frame(main, bg=BG, height=14).pack(fill="x")
        self.build_update_bar(main)
        self.content = tk.Frame(main, bg=BG)
        self.content.pack(fill="both", expand=True, padx=(16, 6), pady=(0, 12))
        self.build_side(side)
        # one page per tab; only the page on screen is shown
        self.sec, self.pages, self.page = {}, {}, None
        for key in ("marches", "times", "settings", "news", "board"):
            self.pages[key] = Scroll(self.content, BG)
        self.scroll, self.board = self.pages["marches"], self.pages["board"]   # older names
        self.build_marches(self.pages["marches"].body)
        self.build_times(self.pages["times"].body)
        self.build_settings(self.pages["settings"].body)
        self.build_news(self.pages["news"].body)
        self.build_board(self.pages["board"].body)
        self.root.bind_all("<MouseWheel>", lambda e: self.pages[self.page].wheel(e))
        self.show_page("marches", fetch=False)

    def card(self, parent, title, pad=(14, 10), fill="x", expand=False, pady=(0, 10)):
        """Compact card with a small grey title (Rabbit style). Returns (body, header)."""
        box = Box(parent, CARD, radius=8, pad=pad, outline=BORDER, stretch=expand)
        box.pack(fill=fill, expand=expand, pady=pady)
        head = tk.Frame(box.body, bg=CARD)
        head.pack(fill="x")
        self.label(head, title, MUTED, 9).pack(side="left")
        return box.body, head

    def build_side(self, sd):
        """Right column, on every tab: next resend, up next, gems and the log."""
        col = tk.Frame(sd, bg=BG)
        col.pack(fill="both", expand=True, padx=12, pady=(14, 12))

        b, h = self.card(col, "Next resend")
        self.nx_when = self.label(h, "", MUTED, 8)
        self.nx_when.pack(side="right")
        self.nx_name = self.label(b, "-", WHITE, 14, "head", anchor="w")
        self.nx_name.pack(fill="x", pady=(4, 0))
        row = tk.Frame(b, bg=CARD)
        row.pack(fill="x")
        self.nx_time = self.label(row, "", WHITE, 12, "head")
        self.nx_time.pack(side="left")
        self.nx_mine = self.label(row, "", TEXT, 8)
        self.nx_mine.pack(side="left", padx=(8, 0), pady=(3, 0))
        self.nx_bar = tk.Canvas(b, bg=CARD, height=5, highlightthickness=0, bd=0)
        self.nx_bar.pack(fill="x", pady=(8, 0))
        self.nx_bar.bind("<Configure>", lambda e: self.paint_segments(force=True))
        self._seg = None
        Tip(self.nx_bar, "One block per march: green gathering, orange marching, blue returning, "
                         "red resend, yellow scan now, grey idle")

        b, h = self.card(col, "Up next")
        self.up_rows = []
        for _ in range(4):
            r = tk.Frame(b, bg=CARD)
            dot = self.label(r, "\u25cf", MUTED, 8)
            dot.pack(side="left")
            nm = self.label(r, "", WHITE, 9, anchor="w")
            nm.pack(side="left", padx=(6, 0))
            tm = self.label(r, "", TEXT, 9, "med")
            tm.pack(side="right")
            self.up_rows.append((r, dot, nm, tm))
        self.up_empty = self.label(b, "No timers yet - press Scan", MUTED, 9, anchor="w")
        self.up_empty.pack(fill="x", pady=(4, 0))

        foot = tk.Frame(col, bg=BG)                  # credit + version, at the very bottom
        foot.pack(side="bottom", fill="x", pady=(8, 0))
        Pill(foot, f"v{APP_VERSION}", "", h=24, size=8, padx=10, fill=FIELD, fg=MUTED,
             kind="med", outline=EDGE, tip="The version you are running").pack(side="right")
        Pill(foot, f"by {DISCORD_NAME}", "", self.copy_discord, h=24, size=8, padx=10, fill=FIELD,
             hover=FIELD_HI, fg=DISCORD, kind="med", width=186,
             tip="Found a bug or have an idea? Click to copy my Discord name").pack(side="left")
        self.build_log(col)

    def paint_side(self, now):
        """Right column: gems, the next gather to end, the next few timers, march blocks."""
        self.tb["total"].configure(text=f"{GEMS['total']:,}")
        self.tb["today"].configure(text=f"{GEMS['daily']:,}")
        t = time.localtime(now)
        mid = 86400 - (t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec)
        self.gem_reset.configure(text=f"resets {mid // 3600}h {mid % 3600 // 60:02d}m")
        self.paint_blocks()
        act = [s for s in slots[:self.n] if s.gatherer]
        soon = [s for s in act if s.gather_due and s.status in ("gathering", "ready")]
        if soon:
            s = min(soon, key=lambda s: s.gather_due)
            left = s.gather_due - now
            ready = s.status == "ready"
            self.nx_name.configure(text=s.full)
            self.nx_time.configure(text=fmt(left) if left > 0 else "NOW", fg=RED if ready else WHITE)
            self.nx_mine.configure(text=s.last_target or "")
            self.nx_when.configure(text="resend now!" if ready else "gathering",
                                   fg=RED if ready else GREEN)
        else:
            self.nx_name.configure(text="Nothing gathering")
            self.nx_time.configure(text="", fg=WHITE)
            self.nx_mine.configure(text="")
            self.nx_when.configure(text="", fg=MUTED)
        due = []
        for s in act:
            if s.status in ("walking", "returning") and s.walk_due:
                due.append((s.walk_due, s))
            elif s.status in ("gathering", "ready") and s.gather_due:
                due.append((s.gather_due, s))
        due.sort(key=lambda d: d[0])
        cols = {"walking": ORANGE, "returning": BLUE, "gathering": GREEN, "ready": RED}
        for k, (r, dot, nm, tm) in enumerate(self.up_rows):
            if k < len(due):
                when, s = due[k]
                left = when - now
                dot.configure(fg=cols.get(s.status, MUTED))
                nm.configure(text=s.short or s.full)
                tm.configure(text=short(left) if left > 0 else "now")
                if not r.winfo_manager():
                    r.pack(fill="x", pady=(3, 0), before=self.up_empty)
            elif r.winfo_manager():
                r.pack_forget()
        if due:
            self.up_empty.pack_forget()
        elif not self.up_empty.winfo_manager():
            self.up_empty.pack(fill="x", pady=(4, 0))
        self.paint_segments()

    def next_tip(self):
        """Brand box: show the next tip, and the one after it in 20 seconds."""
        k = lambda a: key_label(self.keys[a])
        tips = (f"Tip: open the Troops list in the game and press {k('scan')} to scan.",
                "Tip: scan while a march is marching, so its mine level is read.",
                "Tip: Smart Gather learns each commander's time from your scans.",
                f"Tip: {k('move')} unlocks the overlay so you can drag it.",
                "Tip: set a scan area in Settings for faster, cleaner scans.",
                "Tip: the Best chip on Gather Times shows your fastest gatherer.",
                f"Tip: {k('clear')} clears every timer if things get mixed up.")
        self.tip_lbl.configure(text=tips[self.tip_i % len(tips)])
        self.tip_i += 1
        self.root.after(20000, self.next_tip)

    def paint_blocks(self):
        """Gathers finished today by level, and today against yesterday."""
        h = gem_history()
        total = 0
        for L, (n, g) in self.gt.items():
            cnt, gems = h["levels"][L]
            total += cnt
            n.configure(text=str(cnt), fg=WHITE if cnt else MUTED)
            g.configure(text=f"+{gems:,}" if gems else "-")
        self.gt_count.configure(text=f"{total} gather{'s' if total != 1 else ''}")
        today = GEMS["daily"]
        yday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
        y = h["days"].get(yday, 0)
        diff = today - y
        if y:
            pct = diff * 100 / y
            self.vy_pct.configure(text=f"{pct:+.0f}%", fg=GREEN if diff >= 0 else RED)
        else:
            self.vy_pct.configure(text="new" if today else "", fg=GREEN if today else MUTED)
        self.vy_diff.configure(text=f"{diff:+,} vs yesterday ({y:,})",
                               fg=GREEN if diff > 0 else RED if diff < 0 else TEXT)
        days = h["days"]
        avg = round(sum(days.values()) / len(days)) if days else 0
        self.vy_avg.configure(text=f"avg {avg:,} a day ({len(days)} day{'s' if len(days) != 1 else ''})")

    def paint_segments(self, force=False):
        """One small block per march in its status colour (like Rabbit's march blocks)."""
        cols = {"walking": ORANGE, "returning": BLUE, "gathering": GREEN, "ready": RED,
                "update": GOLD}
        state = tuple(cols.get(s.status, FIELD_HI) if s.gatherer else FIELD
                      for s in slots[:self.n])
        w = self.nx_bar.winfo_width()
        if (state, w) == self._seg and not force or w < 10:
            return
        self._seg = (state, w)
        c = self.nx_bar
        c.delete("all")
        gap, n = 4, max(1, len(state))
        bw = (w - gap * (n - 1)) / n
        self._segimg = []
        for i, col in enumerate(state):
            im = rr(max(2, int(bw)), 5, 2, col)
            self._segimg.append(im)
            c.create_image(i * (bw + gap), 0, image=im, anchor="nw")

    def set_nav(self, key):
        """Underline the tab of the page on screen."""
        for k, t in self.nav.items():
            on = k == key
            col = t["col"]
            t["lb"].configure(fg=(col or WHITE) if on else (mix(col, TITLEBAR, .75) if col else TEXT))
            t["ul"].configure(bg=(col or ACCENT) if on else TITLEBAR)

    # ---------- hotkeys
    def register_hotkeys(self):
        """(Re)bind the global hotkeys. A key that can't be bound goes back to its
        default; False when the keyboard hook isn't available at all."""
        try:
            import keyboard
        except Exception as e:
            log_error("hotkeys", e)
            return False
        self.unbind_hotkeys()
        for action in self.keys:
            for key in (self.keys[action], DEFAULT_KEYS[action]):
                try:
                    self._hk.append(keyboard.add_hotkey(key, lambda a=action: self.q.put((a,))))
                    self.keys[action] = key
                    break
                except Exception as e:
                    log_error(f"hotkey {key}", e)
                    continue
        return bool(self._hk)

    def unbind_hotkeys(self):
        """Remove only our own hotkeys (keyboard.unhook_all_hotkeys crashes when the
        keyboard hook hasn't started yet)."""
        import keyboard
        for h in self._hk:
            try:
                keyboard.remove_hotkey(h)
            except Exception:
                pass
        self._hk = []

    def capture_key(self, action):
        if not self.hotkeys_ok:
            self.set_result("!HOTKEYS OFF: run the app as administrator to use and change hotkeys")
            return
        waiting = self.capturing is not None
        self.capturing = action
        self.paint_keys()
        self.set_result(f"HOTKEY: press the new key for {dict(HOTKEY_ACTIONS)[action]} (Esc cancels)")
        if not waiting:
            threading.Thread(target=self._read_key, daemon=True).start()

    def _read_key(self):
        try:
            import keyboard
            self.unbind_hotkeys()              # the old keys must not fire while choosing
            key = keyboard.read_hotkey(suppress=False)
        except Exception as e:
            log_error("hotkey capture", e)
            key = None
        self.q.put(("hotkey", key))

    def set_key(self, key):
        action, self.capturing = self.capturing, None
        names = dict(HOTKEY_ACTIONS)
        key = (key or "").lower()
        other = next((a for a, k in self.keys.items() if k == key and a != action), None)
        if not action or not key or key == "esc":
            msg = "HOTKEY: unchanged"
        elif all(part in MODIFIERS for part in key.split("+")):
            msg = f"!HOTKEY: {key_label(key)} alone can't be a hotkey - add another key"
        elif other:
            msg = f"!HOTKEY: {key_label(key)} is already used for {names[other]}"
        else:
            self.keys[action] = key
            msg = f"HOTKEY: {names[action]} is now {key_label(key)}"
        self.register_hotkeys()
        if action and self.keys[action] != key and msg.startswith("HOTKEY: " + names[action]):
            msg = f"!HOTKEY: {key_label(key)} can't be used - {names[action]} stays " \
                  f"{key_label(self.keys[action])}"
        self.paint_keys()
        self.save_settings()
        self.set_result(msg)

    def reset_keys(self):
        self.keys = dict(DEFAULT_KEYS)
        if self.hotkeys_ok and self.capturing is None:
            self.register_hotkeys()
        self.paint_keys()
        self.save_settings()
        self.set_result("HOTKEY: back to F8 Scan, F9 Move, F10 Clear")

    def paint_keys(self):
        for action, what in HOTKEY_ACTIONS:
            busy = action == self.capturing
            self.key_btns[action].set(text="Press a key..." if busy else
                                      f"{what}  {key_label(self.keys[action])}",
                                      fill=ACCENT if busy else FIELD,
                                      hover=ACCENT_HI if busy else FIELD_HI)
            self.key_chips[action].set(text=f"{key_label(self.keys[action])} {what}")

    def report_bug(self):
        """Zip error.log, settings, timers and the last failed scan onto the Desktop."""
        import subprocess
        import zipfile
        name = f"ROK Gem Notifier bug report {time.strftime('%Y-%m-%d %H%M')}.zip"
        folder = desktop_dir() or os.getcwd()
        path = os.path.join(folder, name)
        files = [f for f in (ERROR_LOG, "scan_debug.png", "scan_debug.txt", SETTINGS_FILE, TIMES_FILE,
                             SMART_FILE, STATE_FILE, SLOTS_FILE) if os.path.exists(f)]
        try:
            self.save_state()
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("system_info.txt", self.system_info())
                for f in files:
                    z.write(f, f)
        except Exception as e:
            log_error("bug report", e)
            self.set_result(f"!BUG REPORT FAILED: {e}")
            return
        try:
            subprocess.Popen(["explorer", "/select,", path])
        except Exception:
            pass
        where = "on your Desktop" if folder != os.getcwd() else "in the data folder"
        msg = f"BUG REPORT: saved '{name}' {where} - send it to @{DISCORD_NAME} on Discord"
        if "scan_debug.png" in files:
            msg += "\nNOTE: it includes a screenshot of your last failed scan - check it before sending"
        self.set_result(msg)

    def system_info(self):
        import platform
        lines = [f"ROK Gem Notifier v{APP_VERSION}", f"Made: {time.strftime('%Y-%m-%d %H:%M:%S')}",
                 f"Windows: {platform.platform()}", f"Running as exe: {bool(getattr(sys, 'frozen', False))}",
                 f"Screen (app): {self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}"]
        try:
            import mss
            with mss.mss() as sct:
                m = sct.monitors[1]
            lines.append(f"Screen (capture): {m['width']}x{m['height']} at {m['left']},{m['top']}"
                         f", {len(sct.monitors) - 1} monitor(s)")
        except Exception as e:
            lines.append(f"Screen (capture): unknown ({e})")
        try:
            lines.append(f"Tesseract: {pytesseract.get_tesseract_version()} "
                         f"({pytesseract.pytesseract.tesseract_cmd})")
        except Exception as e:
            lines.append(f"Tesseract: NOT FOUND ({type(e).__name__})")
        lines += [f"Hotkeys working: {self.hotkeys_ok}  {self.keys}",
                  f"Scan area: {self.region or 'whole screen'}", f"Marches: {self.n}",
                  f"Lead: {self.lead.get()}s  Sound: {self.sound_on}  Smart Gather: {self.smart_on}",
                  f"Overlay: {self.overlay.visible()}"]
        return "\n".join(lines) + "\n"

    def donate(self):
        import webbrowser
        webbrowser.open(DONATE_URL)
        self.set_result("THANK YOU: the PayPal page opened in your browser")

    def copy_discord(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(DISCORD_NAME)
        self.set_result(f"COPIED: {DISCORD_NAME} - paste it in Discord to report a bug")

    # ---------- pages
    def page_head(self, parent, key, chip, title, desc, wrap=620):
        """Compact page header: title and chip on one line, a short grey description under it,
        the page's own buttons on the right."""
        box = tk.Frame(parent, bg=BG)
        box.pack(fill="x", pady=(0, 10))
        b = box
        right = tk.Frame(b, bg=BG)
        right.pack(side="right", anchor="center")
        left = tk.Frame(b, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        top = tk.Frame(left, bg=BG)
        top.pack(anchor="w")
        ttl = self.label(top, title, WHITE, 13, "head", anchor="w")
        ttl.pack(side="left")
        ch = Pill(top, chip, h=20, size=8, padx=8, fill=FIELD, fg=TEXT, kind="med")
        ch.pack(side="left", padx=(10, 0))
        d = self.label(left, desc, MUTED, 9, anchor="w", justify="left", wraplength=wrap)
        d.pack(anchor="w", pady=(1, 0))
        # wrap to the room actually left beside the page's buttons, so nothing is cut off
        left.bind("<Configure>", lambda e: d.configure(wraplength=max(200, min(wrap, e.width - 8))),
                  add="+")
        self.sec[key] = {"box": box, "title": ttl, "chip": ch, "desc": d, "left": left,
                         "right": right}
        return right

    def subhead(self, parent, text, count=None):
        """Section heading on the page background, with an optional count chip."""
        f = tk.Frame(parent, bg=BG)
        f.pack(fill="x", pady=(2, 6))
        self.label(f, text, TEXT, 10, "head").pack(side="left")
        chip = None
        if count is not None:
            chip = Pill(f, str(count), h=18, size=7, padx=7, fill=FIELD, fg=TEXT, kind="med")
            chip.pack(side="left", padx=(8, 0))
        return f, chip

    def divider(self, parent):
        return tk.Frame(parent, bg=BORDER, height=1)

    def show_page(self, key, fetch=True):
        if key != self.page:
            if self.page:
                self.pages[self.page].pack_forget()
            self.pages[key].pack(fill="both", expand=True)
            self.pages[key].cv.yview_moveto(0)
            self.page = key
        self.set_nav(key)
        if key == "board" and fetch:
            self.board_note.configure(text="Loading the list...")
            threading.Thread(target=lambda: self.q.put(("donors",) + fetch_donors()),
                             daemon=True).start()

    def goto(self, key):
        self.show_page(key)

    def show_board(self):
        self.show_page("board")

    def hide_board(self):
        self.show_page("marches")

    def build_news(self, parent):
        """What's New: every version as its own card, newest first."""
        self.page_head(parent, "news", f"v{APP_VERSION} installed", "What's New",
                       "Every update to ROK Gem Notifier, newest first. The app updates itself: "
                       "when a new version is out, a banner appears at the top.")
        self.subhead(parent, "Versions", len(CHANGELOG))
        self.news_cards = []
        for n, (ver, date, items) in enumerate(CHANGELOG):
            box = Box(parent, CARD, radius=8, pad=(16, 10),
                      outline=ACCENT_LINE if n == 0 else BORDER)
            box.pack(fill="x", pady=(0, 8))
            b = box.body
            b.columnconfigure(0, minsize=130)
            b.columnconfigure(1, weight=1)
            left = tk.Frame(b, bg=CARD)
            left.grid(row=0, column=0, sticky="nw")
            self.label(left, f"v{ver}", WHITE, 12, "head").pack(anchor="w")
            self.label(left, date, MUTED, 8).pack(anchor="w")
            if n == 0:
                Pill(left, "Latest", h=20, size=8, padx=8, fill=ACCENT_SOFT, fg=ACCENT,
                     outline=ACCENT_LINE, kind="med").pack(anchor="w", pady=(6, 0))
            right = tk.Frame(b, bg=CARD)
            right.grid(row=0, column=1, sticky="nwe")
            for it in items:
                row = tk.Frame(right, bg=CARD)
                row.pack(fill="x", pady=1)
                self.label(row, "\u2022", ACCENT, 9).pack(side="left", anchor="n")
                self.label(row, it, TEXT, 9, wraplength=560, justify="left", anchor="w"
                           ).pack(side="left", padx=(8, 0), fill="x")
            self.news_cards.append(box)

    def build_titlebar(self, root):
        """The app's own title bar: name, Scan, tool buttons and the window buttons.
        Drag it to move the window (snapping works), double-click to maximise."""
        H = 40
        bar = self.tbar = tk.Frame(root, bg=TITLEBAR, height=H)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)
        grip = tk.Frame(bar, bg=TITLEBAR, height=4, cursor="sb_v_double_arrow" if self.hwnd else "")
        grip.place(x=0, y=0, relwidth=1)               # top edge: resize
        if self.hwnd:
            grip.bind("<ButtonPress-1>", lambda e: self.root.state() != "zoomed"
                      and win_drag(self.hwnd, 12))

        left = tk.Frame(bar, bg=TITLEBAR)
        left.pack(side="left", padx=(14, 0))
        self._logo_tb = self.logo(20)
        lg = tk.Label(left, image=self._logo_tb, bg=TITLEBAR)
        lg.pack(side="left")
        a = self.label(left, "ROK Gem", WHITE, 11, "head")
        a.pack(side="left", padx=(8, 0))
        b = self.label(left, "Notifier", TITLE_RED, 11, "head")
        b.pack(side="left", padx=(4, 0))
        for w in (bar, left, lg, a, b):                 # grab anywhere on the bar to move
            w.bind("<ButtonPress-1>", self._tb_drag)
            w.bind("<Double-Button-1>", lambda e: self.toggle_max())

        # tabs (like Rabbit): the page on screen is underlined
        from PIL import ImageTk
        self._trophy = ImageTk.PhotoImage(make_trophy(14, TROPHY_RED))
        tabs = tk.Frame(bar, bg=TITLEBAR)
        tabs.pack(side="left", fill="y", padx=(10, 0))
        self.nav = {}
        for key, name, col, tip in (("marches", "Marches", None, None),
                                    ("times", "Gather Times", None, None),
                                    ("settings", "Settings", None, None),
                                    ("news", "What's New", NEWS_YELLOW, "Every update, newest first"),
                                    ("board", "Top Donators", TROPHY_RED, "Everyone who supports the app")):
            f = tk.Frame(tabs, bg=TITLEBAR)
            f.pack(side="left", fill="y")
            ul = tk.Frame(f, bg=TITLEBAR, height=2)
            ul.pack(side="bottom", fill="x", padx=6)
            lb = tk.Label(f, text=name, bg=TITLEBAR, fg=TEXT, font=font(10, "med"), padx=7,
                          cursor="hand2", image=self._trophy if key == "board" else "",
                          compound="left")
            lb.pack(fill="y", expand=True)
            lb.bind("<ButtonRelease-1>", lambda e, k=key: self.show_page(k))
            if tip:
                Tip(lb, tip)
            self.nav[key] = {"lb": lb, "ul": ul, "col": col}

        # window buttons: same rounded style as the app's buttons, drawn icons
        from PIL import ImageTk
        self._wicons = {(kind, hot): ImageTk.PhotoImage(make_wicon(kind, 13, WHITE if hot else TEXT))
                        for kind in ("min", "max", "restore", "close") for hot in (False, True)}
        self.win_btns = {}
        for key, cmd, tip, hov in (("close", self.quit_app, "Close", CLOSE_HOVER),
                                   ("max", self.toggle_max, "Maximise", FIELD_HI),
                                   ("min", self.minimize, "Minimise", FIELD_HI)):
            b = Pill(bar, "", "", cmd, fill=FIELD, hover=hov, h=28, width=32,
                     outline=EDGE, img=self._wicons[(key, False)],
                     img_hover=self._wicons[(key, True)], tip=tip)
            b.pack(side="right", padx=(0, 8 if key == "close" else 4))
            self.win_btns[key] = b
        tk.Frame(bar, bg=BORDER, width=1).pack(side="right", fill="y", pady=12, padx=(6, 6))

        # app buttons
        self.scan_btn = Pill(bar, "Scan", glyph("scan"), self.start_scan, fill=ACCENT,
                             fg=ON_ACCENT, hover=ACCENT_HI, h=28, size=9, padx=14,
                             tip=lambda: f"Read the Troops list on screen ({key_label(self.keys['scan'])})")
        self.scan_btn.pack(side="right")
        btn = dict(h=28, width=30, fill=FIELD, hover=FIELD_HI, size=9, fg=WHITE)
        self.tray_btn = Pill(bar, "", glyph("tray"), self.minimize_to_tray,
                             tip="Hide to the system tray (timers keep running)", **btn)
        self.ov_btn = Pill(bar, "", glyph("overlay"), self.toggle_overlay,
                           tip="Overlay on / off", **btn)
        self.move_btn = Pill(bar, "", glyph("move"), self.toggle_move,
                             tip=lambda: "Unlock the overlay to drag it, click again to lock "
                                         f"({key_label(self.keys['move'])})", **btn)
        self.clear_btn = Pill(bar, "", glyph("trash"), self.clear,
                              tip=lambda: f"Clear all timers ({key_label(self.keys['clear'])})",
                              **dict(btn, icon_fg=RED))
        for b in (self.tray_btn, self.ov_btn, self.move_btn, self.clear_btn):
            b.pack(side="right", padx=(0, 4))
        ok = self.hotkeys_ok                           # hotkey status, like Rabbit's "Running"
        live = Pill(bar, "\u25cf  Live" if ok else "\u25cf  Hotkeys off", "", h=28, size=8, padx=11,
                    fill=FIELD, fg=GREEN if ok else RED, kind="med", outline=EDGE)
        live.pack(side="right", padx=(0, 8))
        Tip(live, (lambda: "Live: " + " / ".join(key_label(k) for k in self.keys.values())
                   + " work everywhere, even in the game") if ok else
            "Hotkeys off - they could not be registered. Run the app as administrator.")
        self.root.bind("<Configure>", self._win_state, add="+")

    def _tb_drag(self, e):
        if self.hwnd:
            win_drag(self.hwnd)

    def toggle_max(self):
        self.root.state("normal" if self.root.state() == "zoomed" else "zoomed")

    def minimize(self):
        self.root.iconify()

    def _win_state(self, e=None):
        """Maximise button shows 'restore' while the window is maximised."""
        kind = "restore" if self.root.state() == "zoomed" else "max"
        self.win_btns["max"].set(img=self._wicons[(kind, False)],
                                 img_hover=self._wicons[(kind, True)])

    # ---------- Top Donators page
    def build_board(self, b):
        """Top Donators page."""
        right = self.page_head(
            b, "board", "Supporters", "Top Donators",
            "Tysm for being absolute beasts, for both using and donating to my tiny app. Even you "
            "using it is awesome :p\n"
            "If you have any messages, make sure to write them in a note when donating on PayPal.\n"
            "It might take a while for me to update the list since I do it manually, but thanks "
            "again :p")
        Pill(right, "Donate", glyph("heart"), self.donate, fill=DONATE, hover=DONATE_HI,
             fg=WHITE, icon_fg=PINK, h=28, size=9, padx=14, outline=DONATE_LINE,
             tip="Support the app on PayPal").pack()
        hd, self.board_count = self.subhead(b, "Leaderboard", 0)
        self.board_note = self.label(hd, "", MUTED, 8)
        self.board_note.pack(side="right")
        card = Box(b, CARD, radius=8, pad=(0, 2), outline=BORDER)
        card.pack(fill="x")
        self.board_list = card.body
        self._medals = {}

    def medal(self, rank):
        """Rank mark: a crown for the top 3 (diamond, gold, silver), a grey number after."""
        if rank not in self._medals:
            from PIL import Image, ImageDraw, ImageFont, ImageTk
            S = 34 * 8
            im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            if rank in CROWNS:
                body, band, gem = CROWNS[rank]
                P = lambda x, y: (x * S, y * S)
                d.polygon([P(.14, .72), P(.10, .30), P(.33, .50), P(.50, .20), P(.67, .50),
                           P(.90, .30), P(.86, .72)], fill=body)
                d.rounded_rectangle([.12 * S, .66 * S, .88 * S, .84 * S], radius=int(.05 * S), fill=band)
                r = .07 * S
                for x, y in ((.10, .28), (.50, .17), (.90, .28)):
                    d.ellipse([x * S - r, y * S - r, x * S + r, y * S + r], fill=body)
                r = .055 * S
                for x in (.32, .50, .68):
                    d.ellipse([x * S - r, .75 * S - r, x * S + r, .75 * S + r], fill=gem)
            else:
                d.ellipse([0, 0, S - 1, S - 1], fill=FIELD_HI)
                try:
                    f = ImageFont.truetype(asset(os.path.join("fonts", "Inter-SemiBold.ttf")),
                                           int(S * 0.42))
                    d.text((S / 2, S / 2), str(rank), font=f, fill=TEXT, anchor="mm")
                except Exception:
                    pass
            self._medals[rank] = ImageTk.PhotoImage(im.resize((24, 24), Image.LANCZOS))
        return self._medals[rank]

    def show_donors(self, data, online, why=None):
        for w in self.board_list.winfo_children():
            w.destroy()

        def message(title, sub):
            f = tk.Frame(self.board_list, bg=CARD, padx=20, pady=14)
            f.pack(fill="x")
            self.label(f, title, WHITE, 11, "head").pack(anchor="w")
            if sub:
                self.label(f, sub, MUTED, 9).pack(anchor="w")

        if data is None:
            self.board_note.configure(
                text="The list isn't online yet - try again later." if why == "missing" else
                "Couldn't reach GitHub - check your internet, then open Top Donators again. "
                "(Details in error.log)")
            message("Nothing to show right now", "")
            return
        cur, updated, donors = parse_donors(data)
        note = f"Updated {updated}" if updated else ""
        if not online:
            note = ("Offline - showing the list saved last time. " + note).strip()
        self.board_note.configure(text=note)
        self.board_count.set(text=str(len(donors)))
        if not donors:
            message("No donators yet - be the first!", "Your name could be at the top of this list.")
            return
        for rank, (name, amount, msg) in enumerate(donors, 1):
            if rank > 1:
                self.divider(self.board_list).pack(fill="x", padx=20)
            rb = tk.Frame(self.board_list, bg=CARD, padx=16, pady=4)     # one compact line
            rb.pack(fill="x")
            tk.Label(rb, image=self.medal(rank), bg=CARD, bd=0).pack(side="left", padx=(0, 12))
            self.label(rb, name, CROWNS[rank][0] if rank in CROWNS else WHITE, 11, "head",
                       anchor="w", width=20).pack(side="left")
            if msg:
                self.label(rb, f'"{msg}"', MUTED, 9, anchor="w").pack(side="left", padx=(8, 0))
            self.label(rb, fmt_money(cur, amount), GREEN, 11, "head").pack(side="right")

    def build_update_bar(self, m):
        self.upd_box = Box(m, ACCENT_SOFT, radius=8, pad=(14, 8), outline=ACCENT_LINE)
        ub = self.upd_box.body
        self.icon(ub, "sync", ACCENT, 13).pack(side="left")
        self.upd_text = self.label(ub, "", WHITE, 10, "semi", anchor="w")
        self.upd_text.pack(side="left", padx=(10, 0))
        Tip(self.upd_text, lambda: self.update_rel and self.update_rel["notes"])
        Pill(ub, "Later", "", lambda: self.upd_box.pack_forget(), h=28, size=9, fill=FIELD,
             hover=FIELD_HI).pack(side="right")
        self.upd_go = Pill(ub, "Update now", "", self.start_update, h=28, size=9, fill=ACCENT,
                           hover=ACCENT_HI, fg=ON_ACCENT)
        self.upd_go.pack(side="right", padx=(0, 8))

    def build_log(self, m):
        body, head = self.card(m, "Log", fill="both", expand=True, pady=(0, 0))
        Pill(head, "Clear", "", self.clear_log, h=20, size=8, padx=9, fill=FIELD, hover=FIELD_HI,
             fg=TEXT, kind="med", tip="Empty the log (newest is at the bottom)").pack(side="right")
        t = self.result_txt = tk.Text(body, width=28, height=self.LOG_ROWS, bg=CARD, bd=0,
                                      highlightthickness=0, wrap="word", cursor="arrow",
                                      font=font(8, "log"), takefocus=0, padx=0, pady=0,
                                      spacing1=1, state="disabled")
        t.tag_configure("time", foreground=MUTED)
        t.tag_configure("head", foreground=GREEN, font=(F["log"], 8, "bold"))
        t.tag_configure("body", foreground=WHITE)
        t.tag_configure("err", foreground=RED)
        t.pack(fill="both", expand=True, pady=(6, 0))
        t.bind("<Configure>", lambda e: t.see("end"), add="+")      # resized: keep newest in view
        # the wheel scrolls the log itself, not the page behind it
        t.bind("<MouseWheel>", lambda e: (t.yview_scroll(int(-e.delta / 120) * 2, "units"),
                                          "break")[1])
        self.set_result("READY: open the Troops list in the game and press Scan "
                        f"({key_label(self.keys['scan'])})")

    # ---------- Marches page
    FILTERS = (("all", "All", None), ("gathering", "Gathering", ("gathering",)),
               ("walking", "Marching", ("walking",)), ("returning", "Returning", ("returning",)),
               ("action", "Needs you", ("update", "ready")))

    def build_marches(self, parent):
        # stats row: 4 equal columns - gathers today takes two, then gems, then vs yesterday
        self.stats, self.stat_sub = {}, {}
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(0, 10))
        for c in range(4):
            row.columnconfigure(c, weight=1, uniform="blk")
        gem_tip = ("Gem Mine level x = x*10 gems per finished gather (L1 10 ... L4 40).\n"
                   "Commander talents and buffs are not counted.")

        def block(col, span, title, stretch=False):
            box = Box(row, CARD, radius=8, pad=(14, 9), outline=BORDER, fill_y=True)
            box.grid(row=0, column=col, columnspan=span, sticky="nsew",
                     padx=(0 if col == 0 else 5, 0 if col + span == 4 else 5))
            head = tk.Frame(box.body, bg=CARD)
            head.pack(fill="x")
            self.label(head, title, MUTED, 9).pack(side="left")
            return box.body, head

        # gathers finished today, by mine level
        b, h = block(0, 1, "Gathers today", stretch=True)
        self.gt_count = self.label(h, "", MUTED, 8)
        self.gt_count.pack(side="right")
        lv = tk.Frame(b, bg=CARD)
        lv.pack(fill="x", pady=(4, 0))
        self.gt = {}
        for k, L in enumerate(LEVELS):
            lv.columnconfigure(k, weight=1, uniform="lvl")
            f = tk.Frame(lv, bg=CARD)
            f.grid(row=0, column=k, sticky="w")
            top = tk.Frame(f, bg=CARD)
            top.pack(anchor="w")
            self.label(top, "\u25c6", GEM_RED if L >= 3 else TEXT, 6).pack(side="left", padx=(0, 3))
            self.label(top, f"L{L}", MUTED, 8).pack(side="left")
            n = self.label(f, "0", WHITE, 13, "head", anchor="w")
            n.pack(anchor="w")
            g = self.label(f, "0", MUTED, 8, anchor="w")
            g.pack(anchor="w")
            self.gt[L] = (n, g)
        Tip(lv, "Gem Mines finished today, by level: how many, and the gems they gave")

        # brand box (two columns wide): logo, name and a tip that changes every so often
        bb = Box(row, CARD, radius=8, pad=(16, 10), outline=ACCENT_LINE, fill_y=True)
        bb.grid(row=0, column=1, columnspan=2, sticky="nsew", padx=5)
        brow = tk.Frame(bb.body, bg=CARD)
        brow.pack(fill="x")
        self._logo_brand = self.logo(34, rounded=True)
        tk.Label(brow, image=self._logo_brand, bg=CARD, bd=0).pack(side="left", padx=(0, 10))
        nm = tk.Frame(brow, bg=CARD)
        nm.pack(side="left")
        t1 = tk.Frame(nm, bg=CARD)
        t1.pack(anchor="w")
        self.label(t1, "ROK Gem", WHITE, 12, "head").pack(side="left")
        self.label(t1, "Notifier", TITLE_RED, 12, "head").pack(side="left", padx=(4, 0))
        self.label(nm, "Happy gem farming!", MUTED, 8).pack(anchor="w")
        self.tip_lbl = self.label(bb.body, "", TEXT, 8, anchor="w", justify="left", wraplength=360)
        self.tip_lbl.pack(fill="x", pady=(7, 0))
        bb.body.bind("<Configure>", lambda e: self.tip_lbl.configure(
            wraplength=max(120, e.width - 4)), add="+")
        self.tip_i = 0
        self.next_tip()

        # gems farmed, with today against yesterday
        b, h = block(3, 1, "Gems farmed")
        self.gem_reset = self.label(h, "", MUTED, 8)
        self.gem_reset.pack(side="right")
        Tip(self.gem_reset, "The Today counter starts again at midnight")
        self.tb = {}
        f = tk.Frame(b, bg=CARD)
        f.pack(fill="x", pady=(4, 0))
        m = self.label(f, "\u25c6", GEM_RED, 9)
        m.pack(side="left", padx=(0, 6))
        v = self.tb["today"] = self.label(f, "0", GEM_DIM, 15, "head")
        v.pack(side="left")
        n = self.label(f, "today", MUTED, 8)
        n.pack(side="left", padx=(6, 0), pady=(5, 0))
        Tip(f, gem_tip, (m, v, n))
        self.vy_pct = self.label(f, "-", MUTED, 10, "head")
        self.vy_pct.pack(side="right", pady=(3, 0))
        Tip(self.vy_pct, "Today's gems compared with all of yesterday.\n"
                         "Average: gems per day over the days you farmed.")
        f2 = tk.Frame(b, bg=CARD)
        f2.pack(anchor="w")
        v2 = self.tb["total"] = self.label(f2, "0", GEM_DIM, 9, "semi")
        v2.pack(side="left")
        n2 = self.label(f2, "in total", MUTED, 8)
        n2.pack(side="left", padx=(5, 0))
        Tip(f2, gem_tip, (v2, n2))
        self.vy_diff = self.label(b, "", TEXT, 8, anchor="w")
        self.vy_diff.pack(anchor="w")
        self.vy_avg = self.label(b, "", MUTED, 8, anchor="w")
        self.vy_avg.pack(anchor="w")
        self.sec["marches"] = {}
        self.mfilter, self.mtabs, self._mlay = "all", {}, None

        box = Box(parent, CARD, radius=8, pad=(0, 4), outline=BORDER)
        box.pack(fill="x")
        hd = tk.Frame(box.body, bg=CARD, padx=16, pady=6)
        hd.pack(fill="x")
        self.label(hd, "Marches", MUTED, 9).pack(side="left")
        keys = tk.Frame(hd, bg=CARD)
        keys.pack(side="right")
        self.key_chips = {}
        for action, what in HOTKEY_ACTIONS:             # hotkeys, as a hint
            self.key_chips[action] = Pill(keys, f"{key_label(self.keys[action])} {what}", h=18,
                                          size=7, padx=6, fill=FIELD, fg=TEXT, kind="med")
            self.key_chips[action].pack(side="left", padx=(4, 0))
        cols = tk.Frame(box.body, bg=CARD, padx=16)      # column titles
        cols.pack(fill="x", pady=(0, 2))
        for txt, w, anchor, side, padx in (("#", 3, "w", "left", 0), ("Commander", 20, "w", "left", 26),
                                           ("Progress", 12, "w", "right", 0),
                                           ("Time left", 9, "e", "right", 0),
                                           ("Status", 10, "w", "right", 8)):
            self.label(cols, txt, MUTED, 8, width=w, anchor=anchor).pack(side=side, padx=(padx, 0))
        self.divider(box.body).pack(fill="x", padx=16)
        self.mlist = tk.Frame(box.body, bg=CARD)
        self.mlist.pack(fill="x")
        self.m_empty = self.label(self.mlist, "No marches here right now.", MUTED, 9, anchor="w",
                                  padx=16, pady=10)
        self.rows = []
        for i in range(MAX_MARCHES):
            b = tk.Frame(self.mlist, bg=CARD, padx=16, pady=3)
            w = {"box": b, "div": self.divider(self.mlist), "bg": CARD}
            w["idx"] = self.label(b, f"M{i + 1}", MUTED, 8, "semi", width=3, anchor="w")
            w["icon"] = self.icon(b, "clock", MUTED, 10, width=2)
            mid = tk.Frame(b, bg=CARD)                # name and details on one line
            w["name"] = self.label(mid, "", WHITE, 9, "semi", anchor="w", width=20)
            w["name"].pack(side="left")
            sub = tk.Frame(mid, bg=CARD)
            sub.pack(side="left", padx=(6, 0))
            w["subl"] = [self.label(sub, "", TEXT, 8, padx=0) for _ in range(3)]
            for lb in w["subl"]:
                lb.pack(side="left")
            w["chip"] = Pill(b, "", h=20, size=8, width=84, fill=FIELD, fg=MUTED, kind="med")
            w["time"] = self.label(b, "", WHITE, 10, "head", width=8, anchor="e")
            w["bar"] = Bar(b, 90, 4)
            w["idx"].grid(row=0, column=0, sticky="w")
            w["icon"].grid(row=0, column=1, sticky="w", padx=(0, 6))
            mid.grid(row=0, column=2, sticky="we")
            w["chip"].grid(row=0, column=3, padx=(8, 8))
            w["time"].grid(row=0, column=4, sticky="e", padx=(0, 14))
            w["bar"].grid(row=0, column=5)
            b.columnconfigure(2, weight=1)
            self.rows.append(w)

    def match(self, s, key):
        if key == "all":
            return True
        return s.gatherer and s.status in dict((k, v) for k, _, v in self.FILTERS)[key]

    def layout_rows(self):
        """Show the march rows that fit the chosen tab, with a thin line between rows."""
        vis = [i for i in range(self.n) if self.match(slots[i], self.mfilter)]
        if (vis, self.n) == self._mlay:
            return
        self._mlay = (vis, self.n)
        for w in self.rows:
            w["div"].pack_forget()
            w["box"].pack_forget()
        self.m_empty.pack_forget()
        for k, i in enumerate(vis):
            if k:
                self.rows[i]["div"].pack(fill="x", padx=16)
            self.rows[i]["box"].pack(fill="x")
        if not vis:
            self.m_empty.pack(fill="x")

    def paint_counts(self):
        act = [s for s in slots[:self.n] if s.gatherer]
        c = {k: sum(1 for s in act if s.status in v) for k, _, v in self.FILTERS if v}
        c["all"] = self.n
        for k, lb in self.stats.items():
            if lb.cget("text") != str(c[k]):
                lb.configure(text=str(c[k]))
        for k, name, _ in self.FILTERS:
            if k in self.mtabs:
                on = k == self.mfilter
                self.mtabs[k].set(text=f"{name}  {c[k]}", fill=ACCENT if on else FIELD,
                                  hover=ACCENT_HI if on else FIELD_HI)

    def set_filter(self, key):
        self.mfilter = key
        with lock:
            self.layout_rows()
            self.paint_counts()

    # ---------- Gather Times page
    def build_times(self, parent):
        right = self.page_head(parent, "times", "", "", "", wrap=560)
        self.icon(right, "smart", TEAL, 11).pack(side="left", padx=(0, 6))
        self.label(right, "Smart Gather", WHITE, 9, "semi").pack(side="left", padx=(0, 4))
        self.info(right, "Smart Gather learns each commander's time per level from your scans "
                         "(scan while marching, then again once gathering). On: those learned times "
                         "are used and shown. Off: your own times are used; they are kept either "
                         "way.").pack(side="left", padx=(0, 10))
        self.smart_seg = Seg(right, [(False, "Off"), (True, "On")], self.smart_on, self.set_smart,
                             colors={False: SEL_OFF}, h=30, seg_w=48)
        self.smart_seg.pack(side="left")
        self.paint_times_head()
        _, self.t_count = self.subhead(parent, "Commanders", 0)
        self.t_empty = Box(parent, CARD, radius=8, pad=(16, 10), outline=BORDER)
        self.label(self.t_empty.body, "No commanders yet", WHITE, 11, "head").pack(anchor="w")
        self.label(self.t_empty.body, "Scan first - every gatherer found in the Troops list "
                                      "appears here.", MUTED, 9).pack(anchor="w")
        self.t_empty.pack(fill="x")
        self.t_card = Box(parent, CARD, radius=8, pad=(0, 2), outline=BORDER)
        self.t_holder = self.t_card.body
        self.trows = []
        for i in range(MAX_MARCHES):
            b = tk.Frame(self.t_holder, bg=CARD, padx=16, pady=4)
            self.label(b, f"M{i + 1}", MUTED, 8, "semi", width=3, anchor="w").pack(side="left")
            nm = self.label(b, "", WHITE, 10, "semi", width=20, anchor="w")
            nm.pack(side="left", padx=(4, 0))
            hold = tk.Frame(b, bg=CARD, width=28, height=28)     # keeps the lock's spot
            hold.pack(side="right")
            hold.pack_propagate(False)
            btn = Pill(hold, "", glyph("unlock"), lambda i=i: self.toggle_lock(i), h=28, width=28,
                       size=9, fill=FIELD, hover=FIELD_HI, fg=WHITE,
                       tip="Lock: keep these times (saved). Unlock to edit.")
            btn.pack(side="right")
            # stats: best gems per hour, Fastest chip, how many gathers the times come from
            st = tk.Frame(b, bg=CARD)
            st.pack(side="right", padx=(0, 10))
            gph = self.label(st, "", WHITE, 12, "head")
            gph.pack(side="left")
            unit = self.label(st, "/h", MUTED, 8)
            unit.pack(side="left", padx=(4, 0), pady=(3, 0))
            fast = Pill(st, "Best", h=20, size=8, padx=7, fill=ACCENT_SOFT, fg=ACCENT,
                        outline=ACCENT_LINE, kind="med",
                        tip="Most gems per hour of your gatherers")
            note = self.label(st, "", MUTED, 8, width=8, anchor="e")
            note.pack(side="left", padx=(10, 0), pady=(2, 0))
            row_i = i
            Tip(gph, lambda i=row_i: "Gems per hour at this commander's best Gem Mine level"
                + (f" (Level {self.trows[i]['lvl']})" if self.trows[i].get("lvl") else "")
                + ".\nLevel x 10 gems, divided by the time to clear the mine.")
            Tip(note, "Smart Gather on: how many of this commander's gathers the learned times "
                      "come from (more gathers = more reliable). Off: your own times are used.")
            ents = tk.Frame(b, bg=CARD)
            ents.pack(side="left", padx=(4, 0))
            ent = {}
            for L in LEVELS:
                self.label(ents, f"L{L}", MUTED, 8, "semi").pack(side="left", padx=(0, 3))
                fld = Field(ents, w=56, h=28, size=9)
                fld.pack(side="left", padx=(0, 5))
                ent[L] = fld.entry
            self.trows.append({"box": b, "div": self.divider(self.t_holder), "name": nm,
                               "btn": btn, "ent": ent, "key": None, "locked": False,
                               "smart_view": False, "manual": {}, "gph": gph, "unit": unit,
                               "fast": fast, "note": note, "stat": None, "lvl": None})

    def paint_times_head(self):
        h = self.sec["times"]
        if self.smart_on:
            h["title"].configure(text="Smart Gather Times")
            h["chip"].set(text="Smart Gather on")
            h["desc"].configure(text="Times learned from your scans (read-only). Levels not learned "
                                     "yet use your own time, shown in grey. Turn Smart Gather off "
                                     "to see and edit your own times.")
        else:
            h["title"].configure(text="Gather Times")
            h["chip"].set(text="Smart Gather off")
            h["desc"].configure(text="How long each commander takes to clear a Gem Mine of each "
                                     "level, as MM:SS. When a march arrives at a mine its timer "
                                     "starts by itself. Lock a row to keep its times.")

    # ---------- Settings page
    def build_settings(self, parent):
        self.page_head(parent, "settings", "Saved automatically", "Settings",
                       "Set up your marches, scanning, alerts and hotkeys. Every change is saved "
                       "straight away.")

        def group(title):
            self.subhead(parent, title)
            box = Box(parent, CARD, radius=8, pad=(0, 2), outline=BORDER)
            box.pack(fill="x", pady=(0, 12))
            return box.body

        def row(g, ic, name, desc, first=False):
            if not first:
                self.divider(g).pack(fill="x", padx=16)
            f = tk.Frame(g, bg=CARD, padx=16, pady=8)
            f.pack(fill="x")
            ctl = tk.Frame(f, bg=CARD)
            ctl.pack(side="right")
            self.icon(f, ic, ACCENT, 11).pack(side="left", anchor="n", pady=(1, 0))
            t = tk.Frame(f, bg=CARD)
            t.pack(side="left", padx=(10, 16), fill="x", expand=True)
            self.label(t, name, WHITE, 9, "semi", anchor="w").pack(anchor="w")
            self.label(t, desc, MUTED, 8, anchor="w", justify="left", wraplength=360
                       ).pack(anchor="w")
            return ctl

        g = group("Marches & scanning")
        c = row(g, "people", "Marches", "How many marches you have. Commanders fill in from the "
                                        "first scan, then the count locks; Reset clears the slots.",
                first=True)
        self.n_seg = Seg(c, [(i, str(i)) for i in range(1, MAX_MARCHES + 1)], self.n, self.set_n,
                         seg_w=26, h=28)
        self.n_seg.pack(side="left")
        self.reset_btn = Pill(c, "Reset", glyph("reset"), self.reset_slots, h=30, size=9, padx=10,
                              fill=FIELD, hover=FIELD_HI, tip="Clear the commander slots and scan again")
        self.setup_note = self.label(c, "", MUTED, 8)
        c = row(g, "area", "Scan area", "Set: drag a box around the Troops list, so scans read only "
                                        "that part (faster, fewer misreads). Full: the whole screen.")
        self.area_lbl = self.label(c, "", MUTED, 8)
        self.area_lbl.pack(side="left", padx=(0, 10))
        self.area_btn = Pill(c, "Set", glyph("area"), self.pick_area, h=30, size=9, fill=FIELD,
                             hover=FIELD_HI)
        self.area_btn.pack(side="left")
        self.full_btn = Pill(c, "Full", glyph("full"), lambda: self.set_region(None), h=30,
                             size=9, fill=FIELD, hover=FIELD_HI)
        self.full_btn.pack(side="left", padx=(6, 0))
        self.paint_area()

        g = group("Alerts")
        c = row(g, "timer", "Lead time", "How long before a gather ends the first alert comes; a "
                                         "second one follows at half of that.", first=True)
        self.lead_seg = Seg(c, [(15, "15s"), (30, "30s"), (60, "60s"), (120, "2m")],
                            self.lead.get(), self.set_lead, seg_w=50, h=30)
        self.lead_seg.pack(side="left")
        self.set_lead(self.lead.get())
        c = row(g, "sound", "Sound", "A short beep with every alert. Windows hides notifications "
                                     "while a full-screen game runs; the beep still plays.")
        self.sound_seg = Seg(c, [(False, "Off"), (True, "On")], self.sound_on, self.set_sound,
                             colors={False: SEL_OFF}, seg_w=50, h=30)
        self.sound_seg.pack(side="left")

        g = group("Hotkeys")
        c = row(g, "keyboard", "Keys", "Click a button, then press the key (or combination) you "
                                       "want. Esc cancels. The keys work everywhere, even in the "
                                       "game.", first=True)
        self.key_btns = {}
        for action, what in HOTKEY_ACTIONS:
            b = Pill(c, "", "", lambda a=action: self.capture_key(a), h=30, size=9, padx=12,
                     fill=FIELD, hover=FIELD_HI)
            b.pack(side="left", padx=(0, 6))
            self.key_btns[action] = b
        Pill(c, "", glyph("reset"), self.reset_keys, h=30, width=30, size=9, fill=FIELD,
             hover=FIELD_HI, tip="Back to F8 / F9 / F10").pack(side="left")
        self.paint_keys()

        g = group("Help & support")
        c = row(g, "bug", "Found a bug?", "Generate a bug report (a zip on your Desktop) and send it "
                                         f"to @{DISCORD_NAME} on Discord with a short description.",
                first=True)
        Pill(c, "Generate Bug Report", glyph("bug"), self.report_bug, h=30, size=9, padx=12,
             fill=FIELD, hover=FIELD_HI,
             tip="Saves one zip on your Desktop with the error log, your settings and the last "
                 "failed scan.").pack(side="left")
        disc = Pill(c, f"@{DISCORD_NAME}", "", self.copy_discord, h=30, size=9, padx=12,
                    fill=FIELD, hover=FIELD_HI, fg=DISCORD, tip="Click to copy the Discord name")
        disc.pack(side="left", padx=(6, 0))
        c = row(g, "heart", "Support the app", "Like the app? A donation on PayPal helps me keep "
                                               "working on it. Donators are listed on Top Donators.")
        Pill(c, "Donate", glyph("heart"), self.donate, fill=DONATE, hover=DONATE_HI, fg=WHITE,
             icon_fg=PINK, h=30, size=9, padx=14, outline=DONATE_LINE,
             tip="Opens PayPal in your browser").pack(side="left")

    # ---------- gather times
    def gather_secs(self, i, level):
        """Seconds to clear a gem mine of this level for slot i (None if not set)."""
        if level not in LEVELS:
            return None
        return parse_mmss(self.trows[i]["ent"][level].value()) or None

    def set_row_locked(self, i, locked):
        row = self.trows[i]
        row["locked"] = locked
        for e in row["ent"].values():
            e.set_locked(locked)
        row["btn"].set(icon=glyph("lock" if locked else "unlock"),
                       fill=ACCENT if locked else FIELD, hover=ACCENT_HI if locked else FIELD_HI)

    def toggle_lock(self, i):
        row, s = self.trows[i], slots[i]
        if not s.gatherer or row["smart_view"]:
            return
        if row["locked"]:
            self.set_row_locked(i, False)
            if s.key in GATHER_TIMES:
                GATHER_TIMES[s.key]["locked"] = False
                save_times(f"UNLOCKED {s.full}")
            self.set_result(f"UNLOCKED: {s.full} - edit the times, then lock again")
            return
        times, bad = {}, []
        for L, e in row["ent"].items():
            v = e.value()
            if not v:
                continue
            secs = parse_mmss(v)
            if secs:
                times[L] = secs
            else:
                bad.append(f"L{L}")
                e.mark_bad()
        if bad:
            self.set_result(f"!INVALID TIME: {s.full} {', '.join(bad)} - use MM:SS, e.g. 25:30")
            return
        if not times:
            self.set_result(f"!NOTHING TO LOCK: enter at least one time for {s.full}")
            return
        for L, e in row["ent"].items():        # show cleaned-up MM:SS
            e.set_value(fmt_mmss(times[L]) if L in times else "")
        GATHER_TIMES[s.key] = {"locked": True, "times": times}
        self.set_row_locked(i, True)
        txt = ", ".join(f"L{L} {fmt_mmss(v)}" for L, v in sorted(times.items()))
        save_times(f"LOCKED {s.full}: {txt}")
        self.set_result(f"LOCKED: {s.full} saved ({txt})")

    def refresh_times(self):
        """Show a box for every detected gatherer; load its saved times when it appears."""
        vis = []
        for i, s in enumerate(slots[:self.n]):
            row = self.trows[i]
            if s.gatherer:
                vis.append(i)
                if row["key"] != s.key:
                    row["key"] = s.key
                    prof = GATHER_TIMES.get(s.key)
                    own = {L: fmt_mmss(prof["times"][L]) if prof and L in prof["times"] else ""
                           for L in LEVELS}
                    row["locked"] = bool(prof and prof["locked"] and prof["times"])
                    if row["smart_view"]:
                        row["manual"] = own
                    else:
                        for L, e in row["ent"].items():
                            e.mark_ok()
                            e.set_value(own[L])
                        self.set_row_locked(i, row["locked"])
                    row["name"].configure(text=s.full)
                self.show_times(i, s.key)
            else:
                row["key"] = None
        if vis != self._tvis:
            self._tvis = vis
            for r in self.trows:
                r["div"].pack_forget()
                r["box"].pack_forget()
            for k, i in enumerate(vis):
                if k:
                    self.trows[i]["div"].pack(fill="x", padx=16)
                self.trows[i]["box"].pack(fill="x")
            self.t_count.set(text=str(len(vis)))
            if vis:
                self.t_empty.pack_forget()
                self.t_card.pack(fill="x")
            else:
                self.t_card.pack_forget()
                self.t_empty.pack(fill="x")
        self.paint_tstats(vis)

    def row_stats(self, i):
        """(best gems per hour, its level, gathers measured) for gather-times row i."""
        row, key = self.trows[i], self.trows[i]["key"]
        best, lvl = 0, None
        for L, e in row["ent"].items():
            secs = parse_mmss(e.value())          # the time in use: learned or your own
            if secs:
                g = GEM_VALUE[L] * 3600 / secs
                if g > best:
                    best, lvl = g, L
        n = sum(len(v) for v in SMART.get(key, {}).values()) if key else 0
        return round(best), lvl, n

    def paint_tstats(self, vis):
        stats = {i: self.row_stats(i) for i in vis}
        top = max((g for g, _, _ in stats.values()), default=0)
        for i, (g, lvl, n) in stats.items():
            fastest = g > 0 and g == top and len(vis) > 1
            state = (g, lvl, n, fastest, self.smart_on)
            row = self.trows[i]
            if state == row["stat"]:
                continue
            row["stat"] = state
            row["gph"].configure(text=str(g) if g else "-", fg=WHITE if g else MUTED)
            row["lvl"] = lvl
            if fastest:
                row["fast"].pack(side="left", padx=(8, 0), before=row["note"])
            else:
                row["fast"].pack_forget()
            if n and self.smart_on:
                note = f"{n} gather{'s' if n != 1 else ''}"
            elif g:
                note = "your times"
            else:
                note = "no times"
            row["note"].configure(text=note)

    def show_times(self, i, key):
        """Smart Gather on: the box shows learned times (teal, read-only); a level not
        learned yet shows your own time in grey (that is what gets used). Off: your
        own times come back, editable. Your own times are kept aside meanwhile."""
        row = self.trows[i]
        if self.smart_on:
            if not row["smart_view"]:
                row["manual"] = {L: e.value() for L, e in row["ent"].items()}
                row["smart_view"] = True
                row["btn"].pack_forget()
            for L, e in row["ent"].items():
                secs = smart_secs(key, L)
                text, kind = (fmt_mmss(secs), "smart") if secs else (row["manual"].get(L, ""), "fallback")
                if e.value() != text or e.kind != kind:
                    e.set_value(text, kind)
                if str(e.cget("state")) != "disabled":
                    e.set_locked(True)
        elif row["smart_view"]:
            row["smart_view"] = False
            for L, e in row["ent"].items():
                e.mark_ok()
                e.set_value(row["manual"].get(L, ""))
            self.set_row_locked(i, row["locked"])
            row["btn"].pack(side="right")

    # ---------- setup (march count + locked slots)
    def refresh_setup(self):
        self.n_seg.set(self.n, not self.setup_locked)
        if self.setup_locked:
            self.reset_btn.pack(side="left", padx=(10, 0))
            self.setup_note.pack_forget()
        else:
            self.reset_btn.pack_forget()
        self._mlay = None
        with lock:
            self.layout_rows()
            self.paint_counts()

    def set_n(self, v):
        if self.setup_locked:
            return
        self.n = v
        self.refresh_setup()
        self.save_slots()

    def reset_slots(self):
        with lock:
            for s in slots:
                s.clear_identity()
        self.setup_locked = False
        self.refresh_setup()
        self.set_result("RESET: slots cleared - scan again")
        self.save_slots()
        self.save_state()

    def save_slots(self):
        try:
            with lock:
                data = {"n": self.n, "locked": self.setup_locked,
                        "slots": [{"key": s.key, "raw": s.raw} if s.key else None
                                  for s in slots]}
            with open(SLOTS_FILE, "w") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def load_slots(self):
        try:
            with open(SLOTS_FILE) as f:
                data = json.load(f)
            self.n = max(1, min(MAX_MARCHES, int(data.get("n", self.n))))
            with lock:
                for s, d in zip(slots, data.get("slots", [])):
                    if not d or not d.get("key"):
                        continue
                    if d["key"] in GATHERERS:
                        s.key, s.full, s.short, s.gatherer = d["key"], d["key"], GATHERERS[d["key"]], True
                    elif d["key"].startswith("ng:"):
                        s.key, s.full, s.gatherer = d["key"], d.get("raw") or "Not a gatherer", False
                        s.raw, s.norm = d.get("raw", ""), normalize(d.get("raw", ""))
            self.setup_locked = bool(data.get("locked")) and any(s.key for s in slots)
        except Exception:
            pass

    # ---------- actions
    def set_lead(self, v):
        self.lead.set(v)
        self.lead_seg.set(v)
        self.save_settings()

    def set_sound(self, on):
        self.sound_on = on
        self.paint_sound()
        self.save_settings()
        if on:
            threading.Thread(target=beep, daemon=True).start()   # let them hear it
        self.set_result("SOUND: on - a short beep plays with every alert" if on
                        else "SOUND: off - notifications only")

    def set_smart(self, on):
        self.smart_on = on
        self.paint_smart()
        self.paint_times_head()
        with lock:
            self.refresh_times()
        self.save_settings()
        self.set_result("SMART GATHER: on - learned times are used (read-only); grey = not learned "
                        "yet, your own time is used" if on else
                        "SMART GATHER: off - your own times are back and editable")

    def paint_smart(self):
        self.smart_seg.set(self.smart_on)

    def paint_sound(self):
        self.sound_seg.set(self.sound_on)

    def paint_area(self):
        r = self.region
        self.area_btn.set(fill=ACCENT if r else FIELD, hover=ACCENT_HI if r else FIELD_HI)
        self.full_btn.set(fill=FIELD if r else ACCENT, hover=FIELD_HI if r else ACCENT_HI)
        self.area_lbl.configure(text=f"{r[2]}x{r[3]} at {r[0]},{r[1]}" if r else "whole screen")

    def set_region(self, region):
        self.region = region
        self.paint_area()
        self.save_settings()
        self.set_result(f"SCAN AREA: {region[2]}x{region[3]} at {region[0]},{region[1]} - "
                        "scans read only this part of the screen" if region
                        else "SCAN AREA: whole screen")


    def pick_area(self):
        """Drag a box around the Troops list; scans then read only that part of the screen."""
        if self.picker:
            return
        try:
            import mss
            with mss.mss() as sct:
                mon = next((m for m in sct.monitors[1:] if m["left"] == 0 and m["top"] == 0),
                           sct.monitors[1])
        except Exception as e:
            self.set_result(f"!SCAN AREA FAILED: {e}")
            return
        self.root.attributes("-alpha", 0.0)
        self.overlay.set_alpha(0.0)
        w = self.picker = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.attributes("-alpha", 0.35)
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        w.geometry(f"{sw}x{sh}+0+0")
        c = tk.Canvas(w, bg="black", highlightthickness=0, cursor="crosshair")
        c.pack(fill="both", expand=True)
        c.create_text(sw // 2, 60, fill=WHITE, font=font(16, "semi"),
                      text="DRAG A BOX AROUND THE TROOPS LIST  -  ESC OR RIGHT CLICK CANCELS")
        start = [0, 0]

        def press(e):
            start[:] = e.x, e.y
            c.delete("sel")
            c.create_rectangle(e.x, e.y, e.x, e.y, outline=GOLD, width=3, tags="sel")

        def motion(e):
            c.coords("sel", start[0], start[1], e.x, e.y)

        def release(e):
            x0, x1 = sorted((start[0], e.x))
            y0, y1 = sorted((start[1], e.y))
            if x1 - x0 < 40 or y1 - y0 < 40:
                return                      # just a click: keep picking
            fx, fy = mon["width"] / sw, mon["height"] / sh   # Windows display scaling
            finish([mon["left"] + round(x0 * fx), mon["top"] + round(y0 * fy),
                    round((x1 - x0) * fx), round((y1 - y0) * fy)])

        def finish(region):
            w.destroy()
            self.picker = None
            self.root.attributes("-alpha", 1.0)
            self.overlay.set_alpha(Overlay.ALPHA)
            if region:
                self.set_region(region)

        c.bind("<ButtonPress-1>", press)
        c.bind("<B1-Motion>", motion)
        c.bind("<ButtonRelease-1>", release)
        c.bind("<Button-3>", lambda e: finish(None))
        w.bind("<Escape>", lambda e: finish(None))
        w.focus_force()

    def toggle_overlay(self):
        self.overlay.toggle()
        on = self.overlay.visible()
        self.ov_btn.set(fill=ACCENT if on else FIELD, hover=ACCENT_HI if on else FIELD_HI)
        if not on:
            self.move_btn.set(fill=FIELD, hover=FIELD_HI)
        self.save_settings()

    def toggle_move(self):
        """Unlock the overlay for dragging, or lock it back (click-through)."""
        if not self.overlay.visible():
            self.overlay.show()
            self.ov_btn.set(fill=ACCENT, hover=ACCENT_HI)
            self.overlay.set_locked(False)
            self.save_settings()
        else:
            self.overlay.set_locked(not self.overlay.locked)
        free = not self.overlay.locked
        self.move_btn.set(fill=ACCENT if free else FIELD, hover=ACCENT_HI if free else FIELD_HI)

    def clear(self):
        with lock:
            for s in slots:
                s.reset()
        self.set_result("CLEARED: all timers reset")
        self.save_state()

    LOG_ROWS = 4        # smallest Log height in lines; it grows to fill the column
    LOG_KEEP = 300      # lines kept for scrolling back

    def set_result(self, text, color=None):
        """Add an entry to the Log (newest at the bottom, with the time).
        Errors (lines starting with '!', or color=RED) show red; otherwise
        the heading before ':' is green and the explanation is white."""
        t = self.result_txt
        t.configure(state="normal")
        if t.index("end-1c") != "1.0":
            t.insert("end", "\n")
        stamp = time.strftime("%H:%M")
        lines = text.split("\n")
        for i, ln in enumerate(lines):
            t.insert("end", (stamp if i == 0 else " " * len(stamp)) + "  ", "time")
            nl = "\n" if i < len(lines) - 1 else ""
            if color == RED or ln.startswith("!"):
                t.insert("end", ln.lstrip("!").strip() + nl, "err")
            elif ":" in ln:
                head, body = ln.split(":", 1)
                t.insert("end", head + ":", "head")
                t.insert("end", body + nl, "body")
            else:
                t.insert("end", ln + nl, "body")
        n = int(t.index("end-1c").split(".")[0])
        if n > self.LOG_KEEP:
            t.delete("1.0", f"{n - self.LOG_KEEP + 1}.0")
        t.see("end")
        t.configure(state="disabled")

    def last_log(self):
        """The newest Log entry (its lines, without the times)."""
        out = []
        for ln in reversed(self.result_txt.get("1.0", "end").rstrip("\n").split("\n")):
            out.append(ln[7:])
            if ln[:5].strip():          # the line with the time starts the entry
                break
        return "\n".join(reversed(out))

    def clear_log(self):
        t = self.result_txt
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.configure(state="disabled")

    def start_scan(self):
        if self.scanning:
            return
        self.scanning = True
        self.scan_btn.set(text="Scanning")
        self.set_result("SCANNING: reading the Troops list...")
        threading.Thread(target=self.scan_worker, args=(self.n, self.lead.get()), daemon=True).start()

    def scan_worker(self, n, lead=30):
        try:
            ev = threading.Event()          # hide our own windows so the scan can't read them
            self.q.put(("hide", ev))
            ev.wait(2)
            time.sleep(0.25)
            img = grab(self.region)
            dbg = []
            rows, orphans = read_screen(img, dbg)
            self.q.put(("show",))
            if orphans or not rows:
                try:
                    cv2.imwrite("scan_debug.png", img)
                    with open("scan_debug.txt", "w", encoding="utf-8") as f:
                        f.write("\n".join(dbg))
                except Exception:
                    pass
            info = apply_rows(rows, n, self.smart_on, lead)
            lines = []
            if info["gathering"]:
                lines.append("GATHERING: " + ", ".join(info["gathering"]))
            if info["walking"]:
                lines.append("MARCHING: " + ", ".join(info["walking"]))
            if info["returning"]:
                lines.append("RETURNING: " + ", ".join(info["returning"]))
            if info["nongather"]:
                lines.append(f"NOT A GATHERER: {info['nongather']} march(es)")
            if info["notimer"]:
                lines.append("NO TIMER VISIBLE: " + ", ".join(info["notimer"]))
            for sw in info["swapped"]:
                lines.append("SWAPPED: " + sw)
            lines += info["gems"]
            lines += ["SMART GATHER: " + x for x in info["smart"]]
            with lock:
                empty = sum(1 for s in slots[:n] if s.key is None)
            if empty:
                lines.append(f"SLOTS: {empty} still empty - scroll the list and scan again")
            if info["noslot"]:
                lines.append("!NO FREE SLOT (raise HOW MANY): " + ", ".join(info["noslot"]))
            if orphans:
                lines.append(f"!{orphans} timer(s) with unreadable name skipped "
                             "(saved scan_debug.png / .txt)")
            if not rows:
                lines.insert(0, "!NOTHING FOUND - is the Troops list open?" +
                             (" Is it inside the SCAN AREA?" if self.region else ""))
            self.q.put(("msg", "\n".join(lines), None))
            self.q.put(("lock_if_filled",))
            self.q.put(("save",))
        except Exception as e:
            log_error("scan", e)
            self.q.put(("show",))
            self.q.put(("msg", f"!SCAN FAILED: {e}", RED))
        finally:
            self.q.put(("done",))

    def save_state(self):
        now = time.time()
        try:
            with lock:
                data = [{
                    "march": i + 1, "key": s.key, "commander": s.full, "short": s.short,
                    "gatherer": s.gatherer, "status": s.status,
                    "target": s.target, "gathering_target": s.last_target, "estimated": s.est,
                    "arrive_in_s": int(s.walk_due - now) if s.walk_due else None,
                    "due_epoch": s.gather_due,
                    "gather_left_s": int(s.gather_due - now) if s.gather_due else None,
                    "walk_due": s.walk_due, "start": s.start,
                    "level": s.level,
                    "counted": s.counted, "alert2": s.alert2, "arrived": s.arrived,
                    "done": s.done,
                } for i, s in enumerate(slots[:self.n]) if s.key]
            with open(STATE_FILE, "w") as f:
                json.dump({"updated": now, "marches": data}, f, indent=2)
        except Exception:
            pass

    def load_state(self):
        """Pick the timers up again after a restart. A timer that ran out while the
        app was closed goes through its normal end on the first tick (gems counted,
        no alert, row cleared); a row waiting for a scan is dropped after 30 min."""
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                marches = json.load(f).get("marches", [])
        except Exception:
            return
        now = time.time()
        with lock:
            for d in marches:
                i = int(d.get("march") or 0) - 1
                if not 0 <= i < self.n or not d.get("key"):
                    continue
                s, st = slots[i], d.get("status")
                walk, due, level = d.get("walk_due"), d.get("due_epoch"), d.get("level")
                if not s.gatherer or d["key"] != s.key:
                    continue
                if st == "returning" and (not walk or walk < now):
                    continue                   # got home while the app was closed
                if not (st in ("walking", "update", "returning") and walk
                        or st in ("gathering", "ready") and due):
                    continue
                saved = GATHER_TIMES.get(s.key, {}).get("times", {}).get(level)
                if (st == "update" or st == "walking" and not saved) and walk < now - 1800:
                    continue
                s.reset()
                s.status, s.walk_due, s.gather_due = st, walk, due
                s.start = d.get("start") or now
                s.target, s.last_target = d.get("target"), d.get("gathering_target")
                s.level, s.est = level, bool(d.get("estimated"))
                s.counted, s.alert2 = bool(d.get("counted")), bool(d.get("alert2"))
                s.arrived = d.get("arrived")
                dn = d.get("done")
                s.done = dn.get("at") if isinstance(dn, dict) else dn    # older files: a dict

    def save_settings(self):
        if self.demo:
            return
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump({"lead": self.lead.get(), "sound": self.sound_on, "smart": self.smart_on,
                           "region": list(self.region) if self.region else None,
                           "overlay": self.overlay.visible(),
                           "collapsed": sorted(self.collapsed),
                           "hotkeys": self.keys}, f, indent=2)
        except Exception:
            pass

    # ---------- main loop
    def drain(self):
        while True:
            try:
                item = self.q.get_nowait()
            except queue.Empty:
                return
            k = item[0]
            if k == "scan":
                self.start_scan()
            elif k == "clear":
                self.clear()
            elif k == "move":
                self.toggle_move()
            elif k == "tray_show":
                self.show_from_tray()
            elif k == "tray_overlay":
                self.toggle_overlay()
            elif k == "tray_exit":
                self.quit_app()
                return
            elif k == "hide":
                self.root.attributes("-alpha", 0.0)
                self.overlay.set_alpha(0.0)
                item[1].set()
            elif k == "show":
                self.root.attributes("-alpha", 1.0)
                self.overlay.set_alpha(Overlay.ALPHA)
            elif k == "msg":
                self.set_result(item[1], item[2])
            elif k == "lock_if_filled":
                with lock:
                    filled = any(s.key for s in slots)
                if filled and not self.setup_locked:
                    self.setup_locked = True
                    self.refresh_setup()
            elif k == "save":
                self.save_state()
                self.save_slots()
            elif k == "hotkey":
                self.set_key(item[1])
            elif k == "donors":
                self.show_donors(*item[1:])
            elif k == "update":
                self.show_update(item[1])
            elif k == "restart":
                self.restart(item[1])
                return
            elif k == "update_failed":
                self.updating = False
                self.upd_go.set(text="Update now")
                self.set_result(f"!UPDATE FAILED: {item[1]} - you can try again or keep using this version")
            elif k == "done":
                self.scanning = False
                self.scan_btn.set(text="Scan")

    def tick(self):
        """Runs 5x a second. An error in one round is logged and the timers keep going."""
        try:
            self._tick()
        except Exception as e:
            self.ui_error("tick", e)
        self.root.after(200, self.tick)

    def ui_error(self, where, exc):
        sig = (where, type(exc).__name__, str(exc))
        if sig == self._last_err:            # the same error every tick: log it once
            return
        self._last_err = sig
        log_error(where, exc)
        try:
            self.set_result(f"!ERROR: {type(exc).__name__}: {exc} - saved to error.log, "
                            "use Generate Bug Report to send it")
        except Exception:
            pass

    def _tick(self):
        self.drain()
        self.tick_n += 1
        now, lead = time.time(), self.lead.get()
        changed = False
        with lock:
            self.refresh_times()      # first, so saved times are there for arrivals
            for i, s in enumerate(slots):
                if not s.gatherer:
                    continue
                est = " (est.)" if s.est else ""
                if s.status == "gathering" and now >= s.gather_due - lead:
                    s.status = "ready"
                    changed = True
                    s.alert2 = now >= s.gather_due - lead / 2   # already past halfway: skip 2nd
                    if now < s.gather_due:                      # no alert for one already over
                        self.toast(f"{s.short}: {round(s.gather_due - now)}s left{est} - "
                                   "get ready to resend!")
                if s.status == "ready":
                    if not s.alert2 and now >= s.gather_due - lead / 2:
                        s.alert2 = True
                        changed = True
                        if now < s.gather_due:
                            self.toast(f"{s.short}: {round(s.gather_due - now)}s left{est} - "
                                       "resend now!")
                    if not s.counted and now >= s.gather_due:
                        note = count_gather(s, now)
                        if note:
                            self.set_result(note)
                        changed = True
                    if now > s.gather_due + 300:
                        s.reset()
                        changed = True
                elif s.status == "returning" and s.walk_due and now >= s.walk_due:
                    s.reset()                 # home
                    changed = True
                elif s.status == "walking" and s.walk_due and now >= s.walk_due:
                    secs = self.gather_secs(i, s.level) if i < self.n else None
                    s.arrived = s.walk_due
                    if secs:              # arrived: start the saved gather time, no rescan needed
                        s.start, s.gather_due = s.walk_due, s.walk_due + secs
                        s.walk_due, s.status, s.est = None, "gathering", True
                    else:
                        s.status = "update"   # arrived: flag it, NO notification
                    changed = True
            for s, w in zip(slots, self.rows):
                self.paint_row(s, w, now)
            self.layout_rows()
            self.paint_counts()
            self.overlay.refresh(now, self.tick_n)
        if self.tray:
            self.keep_overlay()
        roll_day()
        self.paint_side(now)
        if changed:
            self.save_state()

    # ---------- system tray
    def minimize_to_tray(self):
        if self.tray:
            return
        try:
            import pystray
            import pystray._win32  # noqa: F401  (makes PyInstaller bundle the Windows backend)
        except Exception as e:
            if os.name != "nt" and isinstance(e, (ImportError, ValueError)) and "pystray" in str(e) and "_win32" in str(e):
                pass  # not Windows: the Windows backend is irrelevant here
            else:
                log_error("tray", e)
                self.set_result(f"!TRAY UNAVAILABLE: could not load pystray ({type(e).__name__}: {e}). "
                                "Run  pip install pystray  and rebuild the exe")
                return
        q = self.q
        menu = pystray.Menu(
            pystray.MenuItem("Show", lambda icon, item: q.put(("tray_show",)), default=True),
            pystray.MenuItem("Overlay", lambda icon, item: q.put(("tray_overlay",)),
                             checked=lambda item: self.overlay.visible()),
            pystray.MenuItem("Exit", lambda icon, item: q.put(("tray_exit",))))
        try:
            self.tray = pystray.Icon("ROKGemNotifier", make_icon_image(64),
                                     "ROK Gem Notifier - by ChanaMasala", menu)
            self.tray.run_detached()
        except Exception as e:
            log_error("tray", e)
            self.tray = None
            self.set_result(f"!TRAY FAILED: {e}")
            return
        self.root.withdraw()
        self.keep_overlay()

    def keep_overlay(self):
        """The overlay must stay visible while the main window is in the tray."""
        ov = self.overlay
        try:
            if ov.win and ov.win.state() == "withdrawn":
                ov.win.deiconify()
                ov.win.attributes("-topmost", True)
                ov._click_through(ov.locked)
        except Exception:
            pass

    def stop_tray(self):
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
            self.tray = None

    def show_from_tray(self):
        self.stop_tray()
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def quit_app(self):
        self.save_state()
        self.stop_tray()
        try:
            self.root.destroy()
        except Exception:
            pass

    # ---------- updates
    def check_update(self):
        try:
            rel = latest_release()
        except Exception:
            return              # offline or GitHub unreachable: check again next start
        if rel:
            self.q.put(("update", rel))

    def show_update(self, rel):
        self.update_rel = rel
        first = rel["notes"].splitlines()[0].strip("#*- ") if rel["notes"] else ""
        self.upd_text.configure(text=f"Update available: v{rel['version']}"
                                     + (f"  -  {first[:90]}" if first else ""))
        if not self.upd_box.winfo_manager():
            self.upd_box.pack(fill="x", padx=(16, 20), pady=(0, 10), before=self.content)

    def start_update(self):
        if self.updating or not self.update_rel:
            return
        if not getattr(sys, "frozen", False):
            self.set_result("!UPDATE: only the exe updates itself - you are running the .py script")
            return
        self.updating = True
        self.upd_go.set(text="Updating...")
        threading.Thread(target=self.update_worker, args=(self.update_rel,), daemon=True).start()

    def update_worker(self, rel):
        """Download the new exe, check its SHA-256, swap it in and restart.
        Windows can't overwrite a running exe but can rename it, so the old one
        becomes .old (deleted on the next start)."""
        import hashlib
        exe = sys.executable
        new, old = exe + ".new", exe + ".old"
        try:
            with http_get(rel["sha"]) as r:
                want = r.read().decode().split()[0].lower()
            h, got, step = hashlib.sha256(), 0, -1
            with http_get(rel["exe"], 60) as r, open(new, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    pct = got * 100 // total if total else 0
                    if pct // 10 != step:
                        step = pct // 10
                        self.q.put(("msg", f"UPDATE: downloading v{rel['version']} - {pct}%", None))
            if h.hexdigest() != want:
                os.remove(new)
                raise ValueError("the download was damaged (checksum mismatch)")
            try:
                os.remove(old)
            except OSError:
                pass
            os.replace(exe, old)
            try:
                os.replace(new, exe)
            except OSError:
                os.replace(old, exe)            # put the old one back
                raise
            self.q.put(("restart", exe))
        except Exception as e:
            log_error("update", e)
            self.q.put(("update_failed", str(e)))

    def restart(self, exe):
        import subprocess
        self.set_result(f"UPDATE: installed - restarting")
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")   # start as a fresh app
        subprocess.Popen([exe], cwd=os.getcwd(), env=env, close_fds=True)
        self.quit_app()

    def remove_old_exe(self):
        if getattr(sys, "frozen", False):
            try:
                os.remove(sys.executable + ".old")
            except OSError:
                pass

    def toast(self, msg):
        threading.Thread(target=notify, args=(msg, self.sound_on), daemon=True).start()

    def set_sub(self, w, parts):
        pre, mine, post = parts
        for lb, text, fg in zip(w["subl"], (pre, mine, post), (TEXT, mine_color(mine), TEXT)):
            if lb.cget("text") != text or lb.cget("fg") != fg:
                lb.configure(text=text, fg=fg)

    def paint_row(self, s, w, now):
        blink = self.tick_n % 4 < 2
        bg = (FLASH if s.status == "ready" and blink else
              FLASH_UPD if s.status == "update" and blink else CARD)
        if bg != w["bg"]:
            recolor(w["box"], w["bg"], bg)
            w["bg"] = bg
        if s.key is None:
            look, name, sub = "empty", "Not scanned yet", ("", "", "")
        elif not s.gatherer:
            look, name, sub = "skip", s.raw or "Unknown commander", ("Not a gatherer - no timer", "", "")
        else:
            look, name, sub = s.status, s.full, sub_parts(s)
        ic, col, chip = LOOK[look]
        w["icon"].configure(text=glyph(ic), fg=col)
        w["name"].configure(text=name, fg=WHITE if s.gatherer else TEXT)
        if col == MUTED:
            w["chip"].set(text=chip, fg=col, fill=FIELD, outline=None)
        else:                       # tinted badge: soft fill + outline in the status colour
            w["chip"].set(text=chip, fg=col, fill=mix(col, CARD, .12), outline=mix(col, CARD, .38))
        self.set_sub(w, sub)
        frac, text, tcol = None, "", WHITE
        if s.gatherer and s.status in ("walking", "returning") and s.walk_due:
            left = s.walk_due - now
            frac, text = left / max(1.0, s.walk_due - s.start), fmt(left)
        elif s.gatherer and s.status == "update":
            text, tcol = "SCAN", GOLD
        elif s.gatherer and s.gather_due:
            left = s.gather_due - now
            frac = left / max(1.0, s.gather_due - s.start)
            text, tcol = fmt(left) if left > 0 else "NOW", RED if s.status == "ready" else WHITE
        elif s.gatherer:
            text, tcol = "--:--:--", MUTED
        w["time"].configure(text=text, fg=tcol)
        w["bar"].set(frac or 0, col if frac is not None else None)

    def load_demo(self):
        now = time.time()
        demo = [("Seondeok", "gathering", 1094, "Level 3 Gem Mine", (214, 718)),
                ("Cleopatra VII", "returning", 413, None, None),
                ("Pepin III", "walking", 278, "Level 3 Gem Mine", (154, 869)),
                ("Ishida Mitsunari", "update", None, "Level 3 Gem Mine", None),
                ("Queen Tamar of Georgia", "ready", 20, "Level 4 Gem Mine", (103, 668))]
        with lock:
            for s, (key, st, secs, tgt, _) in zip(slots, demo):
                s.key, s.full, s.short, s.gatherer = key, key, GATHERERS[key], True
                s.status, s.last_target, s.target = st, tgt, tgt
                if st in ("walking", "returning"):
                    s.walk_due, s.start = now + secs, now - 100
                elif secs is not None:
                    s.gather_due, s.start = now + secs, now - 200
            slots[5].key, slots[5].raw, slots[5].norm = "ng:charlesmartel", "Charles Martel", "charlesmartel"
            slots[5].full = "Charles Martel"
        GEMS.update(total=20856, day=time.strftime('%Y-%m-%d'), daily=340)
        SMART["Cleopatra VII"] = {3: [1500, 1530, 1512]}
        self.n = 7
        self.setup_locked = True
        self.refresh_setup()
        GATHER_TIMES["Seondeok"] = {"locked": True, "times": {1: 1800, 2: 1650, 3: 1500, 4: 1335}}
        GATHER_TIMES["Cleopatra VII"] = {"locked": False, "times": {1: 1930, 2: 1780}}
        self.refresh_times()
        self.set_result("GATHERING: Seondeok, Cleopatra\nMARCHING: Pepin (00:04:38)\n"
                        "NOT A GATHERER: 1 march(es)\nSLOTS: 1 still empty - scroll the list and scan again\n!NO FREE SLOT (raise HOW MANY): example error", None)


# ================================================================ main
DATA_FILES = ("overlay_pos.json", "scan_debug.png", "scan_debug.txt")


def use_data_dir():
    """Work inside a 'data' folder next to the exe, so the exe's folder stays tidy.
    Files an older version left next to the exe are moved in."""
    base = os.path.dirname(sys.executable if getattr(sys, "frozen", False)
                           else os.path.abspath(__file__))
    data = os.path.join(base, "data")
    os.makedirs(data, exist_ok=True)
    for name in os.listdir(base):
        if name.startswith("march_") and name.endswith((".json", ".log")) or name in DATA_FILES:
            if not os.path.exists(os.path.join(data, name)):
                try:
                    os.replace(os.path.join(base, name), os.path.join(data, name))
                except OSError:
                    pass
    os.chdir(data)


def main():
    global STATE_FILE
    ap = argparse.ArgumentParser()
    ap.add_argument("--marches", type=int, default=5, help="how many marches you have (1-7)")
    ap.add_argument("--lead", type=int, help="seconds (default: saved setting, else 30)")
    ap.add_argument("--region", nargs=4, type=int, metavar=("L", "T", "W", "H"))
    ap.add_argument("--test-image")
    ap.add_argument("--tesseract", default=r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    ap.add_argument("--state-file", default=STATE_FILE)
    ap.add_argument("--demo", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--snap", help=argparse.SUPPRESS)
    a = ap.parse_args()
    STATE_FILE = a.state_file

    base = os.path.dirname(sys.executable if getattr(sys, "frozen", False)
                           else os.path.abspath(__file__))
    local = os.path.join(base, "Tesseract-OCR", "tesseract.exe")
    if os.path.exists(local):
        pytesseract.pytesseract.tesseract_cmd = local
    elif os.path.exists(a.tesseract):
        pytesseract.pytesseract.tesseract_cmd = a.tesseract

    if a.test_image:
        rows, orph = read_screen(cv2.imread(a.test_image))
        info = apply_rows(rows, MAX_MARCHES)
        for i, r in enumerate(rows):
            s = match_slot(slots, r)
            who = s.full if s else "?"
            t = f"{r['kind']} {fmt(r['secs'])}" if r["kind"] else "no timer"
            print(f"{who:<24} {t:<20} {sub_text(s) if s else ''}")
        print("Unassigned timers:", orph)
        return

    use_data_dir()
    install_error_log()

    root = tk.Tk()
    app_box = {}
    app = App(root, a.marches, a.lead, a.region, hotkeys_ok=a.demo, demo=a.demo)
    app_box["app"] = app
    app.save_state()

    if a.snap:
        def snap():
            from PIL import ImageGrab
            root.update()
            x, y = root.winfo_rootx(), root.winfo_rooty()
            ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height())).save(a.snap + "_main.png")
            ov = app.overlay
            ov.show()
            ov.set_locked(True)
            root.update()
            ov.win.geometry("+1000+60")
            root.update()
            x, y, w_, h_ = ov.win.winfo_x(), ov.win.winfo_y(), ov.win.winfo_width(), ov.win.winfo_height()
            ImageGrab.grab(bbox=(x, y, x + w_, y + h_)).resize((w_ * 3, h_ * 3)).save(a.snap + "_overlay.png")
            root.destroy()
        root.after(1200, snap)
    root.mainloop()


if __name__ == "__main__":
    main()
