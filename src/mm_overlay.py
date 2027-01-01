"""
mm_overlay.py - Might & Magic 1-3 Korean Companion & Transparent Overlay
Modeled after Wizardry Korean Companion (sidecar companion + WS_EX_TRANSPARENT overlay).
Currently supports MM1 (Phase 1), with MM2 and MM3 queued for Phases 2-3.
"""

import atexit
import ctypes
from ctypes import wintypes
import json
import math
import os
import re
import subprocess
import sys
import time
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

from PIL import Image, ImageDraw, ImageFont, ImageTk  # noqa: F401 (Pillow used for bundling/verify)

from mm_build_flags import RELEASE
from mm_dict import DictionaryManager, resource_path
from mm_hook import DOSBoxHook
from mm1_extractor import MM1ScreenExtractor
from mm2_extractor import MM2ScreenExtractor
from mm3_extractor import MM3ScreenExtractor
from mm1_midi import MIDI_INSTRUMENTS, MM1MidiPlayer, set_process_audio_mute
from mm1_state import (
    BEHAV_ANTI_MAGIC,
    BEHAV_DANGEROUS,
    BEHAV_DARK,
    BEHAV_ENCOUNTER,
    MM1_ICON_LABELS,
    MM1_ITEM_TABS,
    MM1State,
    build_quest_sections,
    can_cast_spell,
    classify_mm1_item,
    character_quest_log,
    map_quest_log,
    party_item_ids,
    visible_quest_sections,
    compute_visible_tiles,
    decode_cell_walls,
    decode_wall_byte,
    format_mm1_item_special,
    is_char_incapacitated,
    load_mm1_map_icons,
    surface_map_neighbors,
    read_mm1_items,
    read_mm1_mazedata,
    spell_school_for_class,
)
from mm2_state import (
    MM2_OUTDOOR_MAPS,
    MM2State,
    build_mm2_quest_sections,
    can_cast_mm2_spell,
    classify_mm2_item,
    format_mm2_item_special,
    is_mm2_char_incapacitated,
    load_mm2_map_icons,
    mm2_item_blocked,
    read_mm2_items,
    read_mm2_mapdata,
    spell_school_for_mm2_class,
    mm2_event_inactive,
    mm2_event_state,
    surface_map_neighbors_mm2,
)
from mm3_state import (
    MM3State,
    build_mm3_quest_sections,
    can_cast_mm3_spell,
    classify_mm3_item,
    decode_mm3_cell_walls,
    format_mm3_item_special,
    is_mm3_char_incapacitated,
    load_mm3_map_icons,
    read_mm3_items,
    read_mm3_mapdata,
    spell_school_for_mm3_class,
    surface_map_neighbors_mm3,
)

from map_terrain import is_surface, mm1_edge_color, surface_tile

# Enable Per-Monitor High-DPI Awareness on Windows
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

try:
    ctypes.windll.winmm.timeBeginPeriod(1)
except Exception:
    pass

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
dwmapi = getattr(ctypes.windll, "dwmapi", None)

GWL_EXSTYLE = -20
GWLP_HWNDPARENT = -8
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
GA_ROOT = 2
FR_PRIVATE = 0x10

user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL

_set_window_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
_set_window_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_set_window_long.restype = ctypes.c_ssize_t

_get_window_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
_get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
_get_window_long.restype = ctypes.c_ssize_t

TRANSPARENT_KEY = "#010101"
BG_DARK = "#161922"
BG_PANEL = "#1F2430"
FG_TEXT = "#E6EAF2"
FG_MUTED = "#9AA4B8"
ACCENT = "#4EA1FF"

FACING_LABELS = {0: "북(N)", 1: "동(E)", 2: "남(S)", 3: "서(W)"}
_SPELL_WHEN_KO = {
    "any": "항상 가능",
    "combat": "전투 전용",
    "noncombat": "비전투 전용",
    "outdoor_combat": "야외 전투 전용",
    "outdoor_noncombat": "야외 비전투 전용",
}


# Overlay polling & mid-typing stabilization (Option B: zero empty-area pre-masking)
_OV_TICK_MS = 6
_UNTRANS_HOLD_SEC = 0.035
_PARTY_SLOT_PREFIX_RE = re.compile(r"^(?:[*+-]?[1-8]\)|@?[A-F]\)|[*+-]?[1-8]\s)\s*")

_HI_RES_TIMER_ACTIVE = False


def _set_hi_res_timer(enable):
    """Toggle Windows 1ms timer resolution so Tk.after(6) fires accurately instead of 15.6-31ms."""
    global _HI_RES_TIMER_ACTIVE
    enable = bool(enable)
    if enable == _HI_RES_TIMER_ACTIVE:
        return
    try:
        winmm = ctypes.windll.winmm
        rc = winmm.timeBeginPeriod(1) if enable else winmm.timeEndPeriod(1)
        if rc == 0 or not enable:
            _HI_RES_TIMER_ACTIVE = enable
    except Exception:
        pass


atexit.register(_set_hi_res_timer, False)


def project_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def load_private_font():
    """Register bundled neodgm.ttf privately for this process."""
    ttf = resource_path("neodgm.ttf")
    if os.path.exists(ttf):
        try:
            gdi32.AddFontResourceExW(ttf, FR_PRIVATE, 0)
            return "Neo둥근모"
        except Exception:
            pass
    return "Malgun Gothic"


def dark_titlebar(win):
    if not dwmapi:
        return
    try:
        hwnd = user32.GetAncestor(win.winfo_id(), GA_ROOT)
        val = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


class MMCompanionApp:
    """Dual-mode Might & Magic Korean Companion & Transparent Overlay."""

    def __init__(self, root):
        self.root = root
        self.font_family = load_private_font()
        try:
            self.dpi_scale = max(1.0, float(self.root.winfo_fpixels("1i")) / 96.0)
        except Exception:
            self.dpi_scale = 1.0
        self.root.title("MM13 Korean Companion")
        self.root.configure(bg=BG_DARK)

        self.settings_path = os.path.join(project_dir(), "mm_overlay_settings.json")
        self.settings = self._load_settings()

        self.hook = DOSBoxHook()
        self.active_game = self.settings.get("game", "mm1")
        if self.active_game not in ("mm1", "mm2", "mm3"):
            self.active_game = "mm1"
        self.dict_mgr = DictionaryManager(self.active_game)
        self.extractor = (
            MM3ScreenExtractor(self.dict_mgr) if self.active_game == "mm3"
            else (MM2ScreenExtractor(self.dict_mgr) if self.active_game == "mm2" else MM1ScreenExtractor(self.dict_mgr))
        )
        self.midi_player = MM1MidiPlayer()
        self._dosbox_mute_applied = None
        self.state_reader = None
        self.connected_game = None
        self.anchor = None
        self.vram_mode = "-"
        self.last_directive_count = 0
        self.overlay_active = False
        self._user_stopped_overlay = False
        self._launched_pid = None
        self._launch_ts = 0.0

        self.maps = []
        self.items = []
        self.map_icons = (
            load_mm3_map_icons() if self.active_game == "mm3"
            else (load_mm2_map_icons() if self.active_game == "mm2" else load_mm1_map_icons())
        )
        self.explored = self._load_explored()
        self.map_fow = tk.BooleanVar(value=self.settings.get("map_fow", True))
        self.quest_show_all = tk.BooleanVar(value=bool(self.settings.get("quest_show_all", False)))

        # Popup windows
        self.map_win = None
        self.spell_win = None
        self.spell_nb = None
        self.spell_trees = {}
        self._spell_tabs = {}
        self._spell_by_iid = {}
        self._spell_tip_win = None
        self._spell_tip_iid = None
        self._spell_tip_labels = None
        self.spell_ctx_lbl = None
        self.item_win = None
        self.quest_win = None
        self.quest_nb = None
        self.quest_texts = []
        self.quest_message = None
        self._quest_views, self._quest_tab = {}, None  # by character name: the line at the top, and the open tab
        self._latest_snap = None

        # Overlay windows
        self.ov_win = None
        self.ov_canvas = None
        self._last_frame_sig = None
        self._last_tick_fast_key = None
        self._ov_tick_count = 0
        self._untrans_first_seen = {}
        self._pending_untrans_reveal = False
        self._last_raw_directives = []
        self._last_portrait = None
        self._last_ov_rect = None
        self._last_z_key = None
        self._cached_scr_segs = (0xA000, 0)
        self._ov_portrait_tk = None
        self._ov_portrait_cache_key = None

        # Window docking / relative popup tracking
        self._dosbox_pos_seen = None
        self._dosbox_pos_job = None
        self._popup_jobs = {}
        self._popup_follow_to = {}
        self._last_comp_pos = None

        # Hotkey edge state & party incapacity cache
        self._fk_prev = {}
        self._incap_slots = frozenset()
        self._incap_names = frozenset()
        self._item_marks = (None, frozenset())
        self._latest_party = []
        self._active_char = None
        self._last_active_char_key = None
        self._mm2_caster_key = None
        self._last_active_school = None
        self._last_spell_cast_sig = None
        self._cast_spell_level = None
        self._last_cast_spell_level = None
        self._in_combat = None
        self._is_outdoor = None

        self._configure_styles()
        self._build_companion_ui()
        self.root.update_idletasks()
        req_w = self.root.winfo_reqwidth() + self._s(12)
        req_h = self.root.winfo_reqheight() + self._s(8)
        cx, cy = 80, 80
        comp_pos = self.settings.get("comp_pos")
        if isinstance(comp_pos, list) and len(comp_pos) == 2 and all(isinstance(v, int) for v in comp_pos):
            sw = max(640, self.root.winfo_screenwidth())
            sh = max(480, self.root.winfo_screenheight())
            cx = max(0, min(comp_pos[0], sw - req_w))
            cy = max(0, min(comp_pos[1], sh - req_h))
        self.root.geometry(f"{req_w}x{req_h}+{cx}+{cy}")
        self.root.minsize(req_w, req_h)
        self.root.resizable(True, True)
        dark_titlebar(self.root)
        self._reload_static_data()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        _set_hi_res_timer(True)
        self.midi_player.set_mode(self.sound_var.get())
        self.midi_player.start_background_poller()
        self.root.after(120, self._restore_open_popups)
        self.root.after(150, self._tick_companion)
        self.root.after(16, self._tick_hotkeys)

    def _configure_styles(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "MM.Treeview",
            background=BG_DARK,
            fieldbackground=BG_DARK,
            foreground=FG_TEXT,
            rowheight=self._s(26),
            font=(self.font_family, 10),
            borderwidth=0,
        )
        style.configure(
            "MM.Treeview.Heading",
            background=BG_PANEL,
            foreground=FG_TEXT,
            font=(self.font_family, 10, "bold"),
            relief="flat",
        )
        style.map("MM.Treeview", background=[("selected", "#2B6CB0")], foreground=[("selected", "#FFFFFF")])
        style.configure("MM.TNotebook", background=BG_DARK, borderwidth=0)
        tab_pad = (self._s(14), self._s(6))
        style.configure(
            "MM.TNotebook.Tab",
            background=BG_PANEL,
            foreground=FG_MUTED,
            font=(self.font_family, 10, "bold"),
            padding=tab_pad,
        )
        style.map(
            "MM.TNotebook.Tab",
            background=[("selected", "#2B6CB0")],
            foreground=[("selected", "#FFFFFF")],
            padding=[("selected", tab_pad)],
            expand=[("selected", [0, 0, 0, 0])],
        )
        style.configure("MM.Small.TNotebook", background=BG_DARK, borderwidth=0)
        small_pad = (self._s(7), self._s(5))
        style.configure(
            "MM.Small.TNotebook.Tab",
            background=BG_PANEL,
            foreground=FG_MUTED,
            font=(self.font_family, 9, "bold"),
            padding=small_pad,
        )
        style.map(
            "MM.Small.TNotebook.Tab",
            background=[("selected", "#2B6CB0")],
            foreground=[("selected", "#FFFFFF")],
            padding=[("selected", small_pad)],
            expand=[("selected", [0, 0, 0, 0])],
        )

    def _s(self, px):
        return int(round(px * self.dpi_scale))

    def _popup_geometry(self, w_px, h_px):
        sw = max(640, self.root.winfo_screenwidth())
        sh = max(480, self.root.winfo_screenheight())
        w = min(self._s(w_px), int(sw * 0.90))
        h = min(self._s(h_px), int(sh * 0.90))
        return f"{w}x{h}"

    def _load_settings(self):
        if os.path.exists(self.settings_path):
            try:
                with open(self.settings_path, encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {
            "game": "mm1",
            "dosbox": "",
            "mm1_dir": "",
            "mm2_dir": "",
            "mm3_dir": "",
            "window_size": "75%",
            "sound_mode": "MIDI (하프시코드)",
            "map_fow": True,
        }

    def _save_settings(self):
        try:
            self.settings["game"] = self.game_var.get()
            self.settings["dosbox"] = self.dosbox_var.get().strip()
            self.settings[f"{self.game_var.get()}_dir"] = self.dir_var.get().strip()
            self.settings["window_size"] = self.size_var.get()
            self.settings["sound_mode"] = self.sound_var.get()
            self.settings["map_fow"] = bool(self.map_fow.get())
            self.settings["quest_show_all"] = bool(self.quest_show_all.get())
            if self.root.winfo_width() > 1:
                self.settings["comp_pos"] = [self.root.winfo_x(), self.root.winfo_y()]
            with open(self.settings_path, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2, ensure_ascii=False)
        except OSError:
            pass

    def _explored_path(self):
        return os.path.join(project_dir(), f"{self.active_game}_explored.json")

    def _load_explored(self):
        p = self._explored_path()
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_explored(self):
        try:
            with open(self._explored_path(), "w", encoding="utf-8") as f:
                json.dump(self.explored, f, ensure_ascii=False)
        except OSError:
            pass

    def _build_companion_ui(self):
        top = tk.Frame(self.root, bg=BG_DARK)
        top.pack(fill="both", expand=True, padx=self._s(8), pady=self._s(8))

        tk.Label(
            top, text="MM 1–3 한글 컴패니언",
            font=(self.font_family, 11, "bold"), fg=ACCENT, bg=BG_DARK
        ).pack(anchor="w", pady=(0, self._s(6)))

        # Game selection
        gf = tk.LabelFrame(top, text="작품 선택", fg=FG_MUTED, bg=BG_PANEL, padx=self._s(8), pady=self._s(4))
        gf.pack(fill="x", pady=self._s(3))
        self.game_var = tk.StringVar(value=self.settings.get("game", "mm1"))
        for val, lbl, state in [
            ("mm1", "MM1 (1편)", "normal"),
            ("mm2", "MM2 (2편)", "normal"),
            ("mm3", "MM3 (3편)", "normal"),
        ]:
            tk.Radiobutton(
                gf, text=lbl, variable=self.game_var, value=val, state=state,
                fg=FG_TEXT, bg=BG_PANEL, selectcolor=BG_DARK,
                activebackground=BG_PANEL, activeforeground=FG_TEXT,
                command=self._on_game_radio,
            ).pack(side="left", padx=self._s(4))

        # Paths
        pf = tk.LabelFrame(top, text="실행 경로", fg=FG_MUTED, bg=BG_PANEL, padx=self._s(8), pady=self._s(4))
        pf.pack(fill="x", pady=self._s(3))

        self.dosbox_var = tk.StringVar(value=self.settings.get("dosbox", ""))
        init_dir = self.settings.get(f"{self.active_game}_dir", "")
        self.dir_var = tk.StringVar(value=init_dir)

        for lbl, var, browse_cmd in [
            ("DOSBox:", self.dosbox_var, self._browse_dosbox),
            ("게임 폴더:", self.dir_var, self._browse_game_dir),
        ]:
            row = tk.Frame(pf, bg=BG_PANEL)
            row.pack(fill="x", pady=self._s(2))
            tk.Label(row, text=lbl, width=9, anchor="w", fg=FG_TEXT, bg=BG_PANEL).pack(side="left")
            tk.Entry(row, textvariable=var, width=24, bg=BG_DARK, fg=FG_TEXT, insertbackground=FG_TEXT, relief="flat").pack(
                side="left", fill="x", expand=True, padx=self._s(4)
            )
            tk.Button(row, text="찾기", command=browse_cmd, bg="#2C3344", fg=FG_TEXT, relief="flat", padx=self._s(6)).pack(side="right")

        # Window size & Launch
        lf = tk.Frame(top, bg=BG_DARK)
        lf.pack(fill="x", pady=(self._s(6), self._s(3)))
        tk.Label(lf, text="창 크기:", fg=FG_TEXT, bg=BG_DARK).pack(side="left")
        self.size_var = tk.StringVar(value=self.settings.get("window_size", "75%"))
        ttk.Combobox(lf, textvariable=self.size_var, values=["최대", "75%", "50%", "원본"], width=7, state="readonly").pack(
            side="left", padx=self._s(6)
        )
        tk.Label(lf, text="사운드:", fg=FG_TEXT, bg=BG_DARK).pack(side="left", padx=(self._s(6), 0))
        snd_vals = [lbl for lbl, _prog in MIDI_INSTRUMENTS]
        cur_snd = self.settings.get("sound_mode", "MIDI (하프시코드)")
        if cur_snd not in snd_vals:
            cur_snd = "MIDI (하프시코드)"
        self.sound_var = tk.StringVar(value=cur_snd)
        snd_cb = ttk.Combobox(lf, textvariable=self.sound_var, values=snd_vals, width=16, state="readonly")
        snd_cb.pack(side="left", padx=(self._s(4), self._s(2)))
        snd_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_sound_change())
        tk.Button(
            lf, text="♪", command=lambda: self.midi_player.preview(self.root),
            bg="#2C3344", fg=FG_TEXT, relief="flat", padx=self._s(5)
        ).pack(side="left")

        act = tk.Frame(top, bg=BG_DARK)
        act.pack(fill="x", pady=(0, self._s(4)))
        tk.Button(
            act, text="게임 실행", command=self._launch_dosbox,
            bg="#2B6CB0", fg="#FFFFFF", relief="flat", padx=self._s(10), pady=self._s(4)
        ).pack(side="left", fill="x", expand=True, padx=(0, self._s(4)))
        self.ov_btn = tk.Button(
            act, text="오버레이 켜기", command=self.toggle_overlay,
            bg="#2F855A", fg="#FFFFFF", relief="flat", padx=self._s(10), pady=self._s(4)
        )
        self.ov_btn.pack(side="left", fill="x", expand=True)

        # Connection & Status
        sf = tk.LabelFrame(top, text="연결 및 현재 상태", fg=FG_MUTED, bg=BG_PANEL, padx=self._s(8), pady=self._s(6))
        sf.pack(fill="x", pady=self._s(3))
        self.status_lbl = tk.Label(sf, text="DOSBox 대기 중...", fg="#F6AD55", bg=BG_PANEL, anchor="w")
        self.status_lbl.pack(fill="x")
        self.loc_lbl = tk.Label(sf, text="위치: -", fg=FG_TEXT, bg=BG_PANEL, anchor="w")
        self.loc_lbl.pack(fill="x", pady=(self._s(2), 0))

        # Party box
        self.party_txt = tk.Text(
            sf, width=48, height=8, bg=BG_DARK, fg=FG_TEXT, font=(self.font_family, 9),
            relief="flat", state="disabled", wrap="none"
        )
        self.party_txt.tag_configure("incap", foreground="#808080")
        self.party_txt.pack(fill="x", pady=(self._s(6), 0))

        # Feature buttons
        bf = tk.LabelFrame(top, text="보조 도구", fg=FG_MUTED, bg=BG_PANEL, padx=self._s(8), pady=self._s(6))
        bf.pack(fill="x", pady=self._s(4))
        row = tk.Frame(bf, bg=BG_PANEL)
        row.pack(fill="x")
        for col, (text, cmd) in enumerate([
            ("지도(F1)", self.toggle_map),
            ("주문(F2)", self.toggle_spells),
            ("아이템(F3)", self.toggle_items),
            ("퀘스트(F4)", self.toggle_quests),
        ]):
            row.columnconfigure(col, weight=1, uniform="tool")
            tk.Button(
                row, text=text, command=cmd, bg="#2C3344", fg=FG_TEXT,
                relief="flat", pady=self._s(4)
            ).grid(row=0, column=col, sticky="ew", padx=self._s(2))

        if not RELEASE:
            tk.Button(
                bf, text="[DEV] 메모리/화면 덤프 (F8)", command=self._dev_dump,
                bg="#4A3222", fg="#FBD38D", relief="flat", pady=self._s(4)
            ).pack(fill="x", pady=(self._s(4), 0))

    def _browse_dosbox(self):
        p = filedialog.askopenfilename(title="DOSBox.exe 선택", filetypes=[("Executable", "*.exe")])
        if p:
            self.dosbox_var.set(p)
            self._save_settings()

    def _browse_game_dir(self):
        gid = self.game_var.get().upper()
        p = filedialog.askdirectory(title=f"{gid} 게임 폴더 선택")
        if p:
            self.dir_var.set(p)
            self._save_settings()
            self._reload_static_data()

    def _on_game_radio(self):
        gid = self.game_var.get()
        d = self.settings.get(f"{gid}_dir", "")
        self.dir_var.set(d)
        self._switch_active_game(gid)
        self._save_settings()

    def _switch_active_game(self, gid):
        if gid not in ("mm1", "mm2", "mm3"):
            return
        if gid != self.active_game:
            self._save_explored()
            reopen = []
            for key, attr, show in self._popup_specs():
                win = getattr(self, attr, None)
                if win and win.winfo_exists():
                    reopen.append(show)
                    self._close_popup(key, attr)
            self._latest_party = []
            self._latest_snap = None
            self._cast_spell_level = None
            self._mm2_combat_screen = False
            self._set_active_spell_character(None)
            self.active_game = gid
            self.dict_mgr = DictionaryManager(gid)
            self.extractor = (
                MM3ScreenExtractor(self.dict_mgr) if gid == "mm3"
                else (MM2ScreenExtractor(self.dict_mgr) if gid == "mm2" else MM1ScreenExtractor(self.dict_mgr))
            )
            self.map_icons = (
                load_mm3_map_icons() if gid == "mm3"
                else (load_mm2_map_icons() if gid == "mm2" else load_mm1_map_icons())
            )
            self.explored = self._load_explored()
            self._last_frame_sig = None
            self._last_spell_cast_sig = None
            self._dosbox_mute_applied = None
            self._sync_dosbox_mute(force=True)
            self._reload_static_data()
            for show in reopen:
                show()
            return
        self._reload_static_data()

    def _reload_static_data(self):
        gdir = self.dir_var.get().strip()
        if gdir and os.path.isdir(gdir):
            if self.active_game == "mm3":
                self.maps = read_mm3_mapdata(gdir)
                self.items = read_mm3_items(gdir)
            elif self.active_game == "mm2":
                self.maps = read_mm2_mapdata(gdir)
                self.items = read_mm2_items(gdir)
            else:
                self.maps = read_mm1_mazedata(gdir)
                self.items = read_mm1_items(gdir)
        else:
            self.maps = []
            self.items = []

    def _calc_window_res(self):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        sz = self.size_var.get()
        if sz == "원본":
            return "original"
        ratio = {"최대": 0.90, "75%": 0.75, "50%": 0.50}.get(sz, 0.75)
        h = int(sh * ratio)
        w = int(h * 4 / 3)
        if w > int(sw * 0.85):
            w = int(sw * 0.85)
            h = int(w * 3 / 4)
        return f"{w}x{h}"

    def _launch_dosbox(self):
        dosbox = self.dosbox_var.get().strip().strip('"')
        gdir = self.dir_var.get().strip().strip('"').rstrip("\\/")
        gid = self.game_var.get()
        if gid == "mm3":
            exe_name = "Mm3.com" if os.path.isfile(os.path.join(gdir, "Mm3.com")) else "MM3.EXE"
        elif gid == "mm2":
            exe_name = "MM2.EXE"
        else:
            exe_name = "MM.EXE"
        if not dosbox or not os.path.isfile(dosbox):
            messagebox.showwarning("경로 오류", "DOSBox.exe 경로를 지정해 주세요.")
            return
        if not gdir or not os.path.isfile(os.path.join(gdir, exe_name)):
            messagebox.showwarning("경로 오류", f"{exe_name}가 있는 {gid.upper()} 폴더를 지정해 주세요.")
            return
        if self.hook.is_alive():
            messagebox.showinfo("알림", "이미 DOSBox가 연결되어 있습니다.")
            return

        self._switch_active_game(gid)
        self._save_settings()
        conf_path = os.path.join(project_dir(), "mm_dosbox.conf")
        wres = self._calc_window_res()
        snd_mode = self.sound_var.get()
        want_dosbox_sound = (snd_mode == "원본 비프") if gid in ("mm1", "mm2") else (snd_mode != "음소거")
        nosound_val = "false" if want_dosbox_sound else "true"
        pcspeaker_val = "true" if want_dosbox_sound else "false"
        spkr_line = "mixer spkr 30:30 /NOSHOW\n" if want_dosbox_sound else ""
        machine_val = "svga_s3" if gid in ("mm2", "mm3") else "ega"
        cycles_val = "fixed 12000" if gid == "mm3" else ("fixed 8000" if gid == "mm2" else "fixed 1000")
        launch_cmd = f"loadfix -4 {exe_name}" if gid == "mm2" else exe_name
        conf_text = (
            "[sdl]\n"
            "fullscreen=false\n"
            "fullresolution=desktop\n"
            f"windowresolution={wres}\n"
            "output=ddraw\n"
            "autolock=false\n\n"
            "[render]\n"
            "aspect=true\n\n"
            "[dosbox]\n"
            f"machine={machine_val}\n\n"
            "[mixer]\n"
            f"nosound={nosound_val}\n\n"
            "[speaker]\n"
            f"pcspeaker={pcspeaker_val}\n\n"
            "[cpu]\n"
            f"cycles={cycles_val}\n\n"
            "[autoexec]\n"
            "@echo off\n"
            f"{spkr_line}"
            f'mount c "{gdir}"\n'
            "c:\n"
            f"{launch_cmd}\n"
        )
        try:
            with open(conf_path, "w", encoding="mbcs") as f:
                f.write(conf_text)
        except UnicodeEncodeError:
            with open(conf_path, "w", encoding="utf-8") as f:
                f.write(conf_text)

        env = os.environ.copy()
        saved_pos = self.settings.get("dosbox_pos")
        if isinstance(saved_pos, list) and len(saved_pos) == 2:
            rx, ry = int(saved_pos[0]), int(saved_pos[1])
        else:
            rx = self.root.winfo_x() + self.root.winfo_width() + 6
            ry = max(20, self.root.winfo_y())
        env["SDL_VIDEO_WINDOW_POS"] = f"{rx},{ry}"
        try:
            proc = subprocess.Popen(
                [dosbox, "-conf", conf_path, "-noconsole"],
                cwd=os.path.dirname(dosbox),
                close_fds=True,
                env=env,
            )
            self._launched_pid = proc.pid
            self._launch_ts = time.monotonic()
            self._user_stopped_overlay = False
        except Exception as exc:
            messagebox.showerror("게임 실행", f"DOSBox를 실행하지 못했습니다:\n{exc}", parent=self.root)

    def _tick_companion(self):
        if not getattr(sys, "frozen", False) and self.dict_mgr.reload_hashed_if_changed():
            self._last_frame_sig = None
        if not self.hook.is_alive():
            self.hook.close()
            self._map_follow_position = None
            self.state_reader = None
            self.connected_game = None
            self.anchor = None
            self.extractor.reset()
            self._cached_scr_segs = (0xA000, 0)
            self._last_frame_sig = None
            self._dosbox_mute_applied = None
            self._incap_slots = frozenset()
            self._incap_names = frozenset()
            self._latest_party = []
            self._active_char = None
            self._last_active_char_key = None
            self._last_active_school = None
            self._cast_spell_level = None
            self._in_combat = None
            self._is_outdoor = None
            self._refresh_spell_castability()
            if self.overlay_active:
                self._stop_overlay()
            self._user_stopped_overlay = False
            req_sig = (time.monotonic() - self._launch_ts) < 10.0
            if self.hook.connect(require_signature=req_sig, preferred_pid=self._launched_pid):
                gid, anc = self.hook.detect_game()
                if gid in ("mm1", "mm2", "mm3") and anc is not None:
                    self._attach_detected_game(gid, anc)
        else:
            need_hwnd = (
                not self.hook.hwnd
                or not user32.IsWindow(self.hook.hwnd)
                or not user32.IsWindowVisible(self.hook.hwnd)
            )
            if not need_hwnd and not user32.IsIconic(self.hook.hwnd):
                crect = self.hook.get_client_rect_on_screen()
                if not crect or crect[2] < 100 or crect[3] < 100:
                    need_hwnd = True
            if need_hwnd:
                new_hwnd = self.hook.find_dosbox_hwnd()
                if new_hwnd and new_hwnd != self.hook.hwnd:
                    self.hook.hwnd = new_hwnd
                    self._last_ov_rect = None
                    self._last_z_key = None
                    self._last_frame_sig = None
            if self.state_reader is None:
                gid, anc = self.hook.detect_game()
                if gid in ("mm1", "mm2", "mm3") and anc is not None:
                    self._attach_detected_game(gid, anc)

        if self.hook.is_alive():
            self._sync_dosbox_mute()
        self._sync_midi_target()
        snap = None
        if self.state_reader is not None:
            snap = self.state_reader.read_snapshot()
            if snap:
                self._latest_snap = snap
                new_segs = (snap["scr_seg"], snap["scrb_seg"])
                if new_segs[0] != self._cached_scr_segs[0]:
                    self.extractor.reset()
                    self._last_frame_sig = None
                self._cached_scr_segs = new_segs
                self._update_status_ui(snap)
                self._record_explored(snap)
                if self.map_win and self.map_win.winfo_exists():
                    self._redraw_map_canvas(snap)
                if not self.overlay_active and not self._user_stopped_overlay and self.hook.hwnd:
                    self._start_overlay()
        elif self.hook.is_alive():
            self.status_lbl.config(text=f"DOSBox 연결됨 ({self.active_game.upper()} 로딩 대기 중...)", fg="#FAF089")
        else:
            self.status_lbl.config(text="DOSBox 대기 중...", fg="#F6AD55")

        if self.quest_win and self.quest_win.winfo_exists():
            self._refresh_quests(snap)
        self._snap_companion_to_dosbox()
        self.root.after(150, self._tick_companion)

    def _attach_detected_game(self, gid, anc):
        if gid != self.active_game:
            self.game_var.set(gid)
            d = self.settings.get(f"{gid}_dir", "")
            self.dir_var.set(d)
            self._switch_active_game(gid)
        self.connected_game = gid
        self.anchor = anc
        self.state_reader = (
            MM3State(self.hook, anc) if gid == "mm3"
            else (MM2State(self.hook, anc) if gid == "mm2" else MM1State(self.hook, anc))
        )
        self._sync_midi_target()

    def _update_status_ui(self, snap):
        mdata = self._find_map_by_id(snap["map_index"])
        mname = mdata["name_ko"] if mdata else f"지역 {snap['map_index']}"
        f_lbl = FACING_LABELS.get(snap["facing"], str(snap["facing"]))
        mode = self.vram_mode if (self.overlay_active and self.vram_mode != "-") else (
            "MCGA-PROP" if self.active_game == "mm3"
            else ("MCGA" if self.active_game == "mm2" else ("CGA" if snap["scr_seg"] == 0xB800 else "EGA"))
        )
        extra = f" · 번역 {self.last_directive_count}건" if self.overlay_active else ""
        self.status_lbl.config(text=f"연결됨: {self.active_game.upper()} ({mode}{extra})", fg="#68D391")
        era_suffix = ""
        if self.active_game == "mm2":
            era = mm2_event_state(snap).get("era", 9)
            if era != 9:
                era_suffix = f" · {era + 1}세기"
        self.loc_lbl.config(text=f"{mname}  ({snap['x']}, {snap['y']}) {f_lbl}{era_suffix}")

        self.party_txt.config(state="normal")
        self.party_txt.delete("1.0", "end")
        incap_slots = set()
        incap_names = set()
        incap_fn = (
            is_mm3_char_incapacitated if self.active_game == "mm3"
            else (is_mm2_char_incapacitated if self.active_game == "mm2" else is_char_incapacitated)
        )
        if snap["party"]:
            for idx, ch in enumerate(snap["party"], 1):
                line = (
                    f"{idx}) {ch['name'][:15]:<15s} L{ch['level']:<2d} "
                    f"HP{ch['cur_hp']:>3d}/{ch['max_hp']:<3d} "
                    f"SP{ch['cur_sp']:>3d}/{ch['max_sp']:<3d} {ch['condition']}"
                )
                is_incap = incap_fn(ch)
                if is_incap:
                    incap_slots.add(idx)
                    nm = ch["name"].strip().upper()
                    if nm:
                        incap_names.add(nm)
                if idx > 1:
                    self.party_txt.insert("end", "\n")
                self.party_txt.insert("end", line, "incap" if is_incap else ())
        else:
            self.party_txt.insert("1.0", "파티 정보 없음")
        self.party_txt.config(state="disabled")
        self._incap_slots = frozenset(incap_slots)
        self._incap_names = frozenset(incap_names)
        self._latest_party = snap["party"]
        self._in_combat = bool(snap.get("in_combat", False)) or getattr(self, "_mm2_combat_screen", False)
        self._is_outdoor = snap.get("is_outdoor")
        if self._last_active_char_key:
            active = next((ch for ch in self._latest_party
                           if ch.get("name", "").strip().upper() == self._last_active_char_key), None)
            self._set_active_spell_character(active)
        self._refresh_spell_castability()

    def _find_map_by_id(self, mid):
        for m in self.maps:
            if m.get("index") == mid:
                return m
        return self.maps[mid] if 0 <= mid < len(self.maps) else None

    def _find_map_combo_idx(self, mid):
        for idx, m in enumerate(self.maps):
            if m.get("index") == mid:
                return idx
        return mid if 0 <= mid < len(self.maps) else None

    def _record_explored(self, snap):
        mid_int = snap["map_index"]
        mdata = self._find_map_by_id(mid_int)
        if mdata is None:
            return
        size = mdata.get("size", 16)
        mid = str(mid_int)
        x, y = snap["x"], snap["y"]
        if not (0 <= x < size and 0 <= y < size):
            return
        gid = getattr(self, "active_game", "mm1")
        if size == 16 and gid != "mm3" and not (gid == "mm2" and is_surface(gid, mid_int)):
            vis = compute_visible_tiles(mdata, x, y, snap["facing"], max_dist=3)
        else:
            vis = [
                (nx, ny)
                for ny in range(max(0, y - 2), min(size, y + 3))
                for nx in range(max(0, x - 2), min(size, x + 3))
            ]
        cur = set(self.explored.get(mid, []))
        added = False
        for nx, ny in vis:
            key = f"{nx},{ny}"
            if key not in cur:
                cur.add(key)
                added = True
        if added:
            self.explored[mid] = sorted(cur)
            self._save_explored()

    def _visible_window_rect(self, hwnd):
        """Return (left, top, right, bottom) excluding invisible DWM shadow borders."""
        rect = wintypes.RECT()
        if dwmapi:
            try:
                hr = dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect))
                if hr == 0 and rect.right > rect.left and rect.bottom > rect.top:
                    return (rect.left, rect.top, rect.right, rect.bottom)
            except Exception:
                pass
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return (rect.left, rect.top, rect.right, rect.bottom)
        return None

    def _watch_dosbox_pos(self):
        hwnd = self.hook.hwnd
        if not hwnd or user32.IsIconic(hwnd):
            return
        rect = self.hook.get_client_rect_on_screen()
        if not rect or rect[:2] == self._dosbox_pos_seen:
            return
        self._dosbox_pos_seen = rect[:2]
        if self._dosbox_pos_job:
            self.root.after_cancel(self._dosbox_pos_job)

        def _save_pos(pos=list(rect[:2])):
            self._dosbox_pos_job = None
            self.settings["dosbox_pos"] = pos
            self._save_settings()

        self._dosbox_pos_job = self.root.after(1000, _save_pos)

    def _place_popup(self, key, win, def_w, def_h, force=False):
        if not win or not win.winfo_exists():
            return
        if not force and (key in self._popup_jobs or bool(user32.GetAsyncKeyState(0x01) & 0x8000)):
            return
        rx, ry = self.root.winfo_x(), self.root.winfo_y()
        rh = self.root.winfo_height()
        saved = self.settings.get(key)
        if isinstance(saved, list) and len(saved) == 4 and all(isinstance(v, int) for v in saved):
            dx, dy, w, h = saved
        else:
            dx, dy = 0, rh + 4
            w = min(self._s(def_w), int(self.root.winfo_screenwidth() * 0.90))
            h = min(self._s(def_h), int(self.root.winfo_screenheight() * 0.90))
        tx, ty = max(0, rx + dx), max(0, ry + dy)
        cur_x, cur_y = win.winfo_x(), win.winfo_y()
        cur_w, cur_h = win.winfo_width(), win.winfo_height()
        if abs(cur_x - tx) > 3 or abs(cur_y - ty) > 3 or abs(cur_w - w) > 3 or abs(cur_h - h) > 3:
            self._popup_follow_to[key] = (tx, ty, w, h)
            win.geometry(f"{w}x{h}+{tx}+{ty}")

    def _bind_popup_tracking(self, key, win):
        def _on_cfg(_evt):
            if not win.winfo_exists():
                return
            follow = self._popup_follow_to.get(key)
            gx, gy, gw, gh = win.winfo_x(), win.winfo_y(), win.winfo_width(), win.winfo_height()
            if follow and all(abs(a - b) <= 4 for a, b in zip((gx, gy, gw, gh), follow)):
                return
            if key in self._popup_jobs:
                self.root.after_cancel(self._popup_jobs[key])

            def _commit():
                if not win.winfo_exists():
                    self._popup_jobs.pop(key, None)
                    return
                if user32.GetAsyncKeyState(0x01) & 0x8000:
                    self._popup_jobs[key] = self.root.after(200, _commit)
                    return
                self._popup_jobs.pop(key, None)
                dx = win.winfo_x() - self.root.winfo_x()
                dy = win.winfo_y() - self.root.winfo_y()
                self.settings[key] = [dx, dy, win.winfo_width(), win.winfo_height()]
                self._save_settings()

            self._popup_jobs[key] = self.root.after(400, _commit)

        win.bind("<Configure>", _on_cfg)

    def _popup_specs(self):
        return [
            ("map_window", "map_win", self.toggle_map),
            ("spell_window", "spell_win", self.toggle_spells),
            ("item_window", "item_win", self.toggle_items),
            ("quest_window", "quest_win", self.toggle_quests),
        ]

    def _sync_open_popups(self):
        open_list = [
            key for key, attr, _cb in self._popup_specs()
            if getattr(self, attr, None) and getattr(self, attr).winfo_exists()
        ]
        self.settings["open_popups"] = open_list
        self._save_settings()

    def _flush_open_popups_geometry(self):
        open_list = []
        rx, ry = self.root.winfo_x(), self.root.winfo_y()
        for key, attr, _cb in self._popup_specs():
            win = getattr(self, attr, None)
            if win and win.winfo_exists():
                open_list.append(key)
                if win.winfo_width() > 1 and win.winfo_height() > 1:
                    self.settings[key] = [
                        win.winfo_x() - rx, win.winfo_y() - ry,
                        win.winfo_width(), win.winfo_height(),
                    ]
        self.settings["open_popups"] = open_list

    def _close_popup(self, key, attr):
        win = getattr(self, attr, None)
        if win and win.winfo_exists():
            if win.winfo_width() > 1 and win.winfo_height() > 1:
                self.settings[key] = [
                    win.winfo_x() - self.root.winfo_x(),
                    win.winfo_y() - self.root.winfo_y(),
                    win.winfo_width(),
                    win.winfo_height(),
                ]
            win.destroy()
        setattr(self, attr, None)
        if attr == "spell_win":
            self._hide_spell_tooltip(destroy=True)
            self.spell_nb = None
            self.spell_trees = {}
            self._spell_tabs = {}
            self._spell_by_iid = {}
            self.spell_ctx_lbl = None
            self._last_spell_cast_sig = None
            self._last_cast_spell_level = None
            self._spell_level_buttons = {}
            self._manual_spell_level = None
        elif attr == "quest_win":
            self.quest_nb = None
            self.quest_texts = []
            self.quest_message = None
        self._last_z_key = None
        self._sync_open_popups()

    def _set_active_spell_character(self, ch):
        self._active_char = ch
        if not ch:
            self._last_active_char_key = None
            self._last_active_school = None
            return
        key = ch.get("name", "").strip().upper()
        gid_cur = getattr(self, "active_game", "mm1")
        school_fn = (
            spell_school_for_mm3_class if gid_cur == "mm3"
            else (spell_school_for_mm2_class if gid_cur == "mm2" else spell_school_for_class)
        )
        school = school_fn(ch.get("class"))
        if key == self._last_active_char_key and school == self._last_active_school:
            return
        self._last_active_char_key = key
        self._last_active_school = school
        if school in ("마법사", "성직자") and self.spell_nb and self.spell_nb.winfo_exists():
            try:
                self.spell_nb.select(0 if school == "마법사" else 1)
            except Exception:
                pass

    def _choose_spell_level(self, level):
        self._manual_spell_level = level
        self._refresh_spell_castability(force=True)

    def _sync_mm2_spell_screen(self, grid, inv_grid):
        active = self.extractor.detect_active_character(grid, inv_grid, self._latest_party)
        casting, level = self.extractor.cast_prompt(grid)
        # The prompt replaces the rows naming the caster, and a half-drawn frame may show neither,
        # so keep the last named character separately from the current one.
        if active:
            self._mm2_caster_key = active["name"].strip().upper()
        elif casting and self._mm2_caster_key:
            active = next((ch for ch in self._latest_party
                           if ch["name"].strip().upper() == self._mm2_caster_key), None)
        if casting or self._cast_spell_level is not None or active is not self._active_char:
            self._manual_spell_level = None
        self._mm2_combat_screen = self.extractor.is_combat_screen(grid)
        self._in_combat = self._mm2_combat_screen or bool((self._latest_snap or {}).get("in_combat"))
        self._cast_spell_level = level
        self._set_active_spell_character(active)
        self._refresh_spell_castability()

    def _refresh_spell_castability(self, force=False):
        if not self.spell_win or not self.spell_win.winfo_exists():
            return
        ch = self._active_char
        cast_lv = getattr(self, "_cast_spell_level", None) or getattr(self, "_manual_spell_level", None)
        sig = (
            (
                ch.get("name", ""),
                ch.get("class", ""),
                ch.get("level", 0),
                ch.get("spell_level", 0),
                ch.get("known_spells"),
                ch.get("cur_sp", 0),
                ch.get("cur_hp"),
                ch.get("gems", 0),
                ch.get("condition_raw", 0),
            )
            if ch
            else None,
            self._in_combat,
            self._is_outdoor,
            cast_lv,
        )
        if not force and sig == self._last_spell_cast_sig:
            return
        self._last_spell_cast_sig = sig

        gid_cur = getattr(self, "active_game", "mm1")
        school_fn = (
            spell_school_for_mm3_class if gid_cur == "mm3"
            else (spell_school_for_mm2_class if gid_cur == "mm2" else spell_school_for_class)
        )
        can_cast_fn = (
            can_cast_mm3_spell if gid_cur == "mm3"
            else (can_cast_mm2_spell if gid_cur == "mm2" else can_cast_spell)
        )

        if self.spell_ctx_lbl and self.spell_ctx_lbl.winfo_exists():
            if self._in_combat is not None:
                sit = "전투" if self._in_combat else "평상"
                env = (" · 야외" if self._is_outdoor else " · 실내") if self._is_outdoor is not None else ""
                prefix = f"[{sit}{env}] "
            else:
                prefix = ""
            lv_suffix = f" · {cast_lv}서클" if cast_lv is not None else ""
            if ch is None:
                body = f"{cast_lv}서클 표시" if cast_lv is not None else "전체 표시"
                self.spell_ctx_lbl.config(text=f"{prefix}{body}")
            elif school_fn(ch.get("class")) is None:
                self.spell_ctx_lbl.config(text=f"{prefix}{ch['name']} (주문 불가{lv_suffix})")
            else:
                self.spell_ctx_lbl.config(
                    text=f"{prefix}{ch['name']} (주문Lv{ch['spell_level']} · SP {ch['cur_sp']} · 보석 {ch['gems']}{lv_suffix})"
                )

        buttons = getattr(self, "_spell_level_buttons", {})
        if buttons:
            available = {sp["level"] for sp in self.dict_mgr.spells
                         if can_cast_fn(ch, sp, in_combat=self._in_combat, is_outdoor=self._is_outdoor)}
            for lv, btn in buttons.items():
                enabled = self._cast_spell_level is None and (lv is None or lv in available)
                btn.configure(state="normal" if enabled else "disabled",
                              relief="sunken" if lv == cast_lv else "flat",
                              bg="#36567A" if lv == cast_lv else BG_DARK)
        lv_changed = cast_lv != getattr(self, "_last_cast_spell_level", None)
        spell_tabs = getattr(self, "_spell_tabs", {})
        for school, (tree, row_items) in self.spell_trees.items():
            if not tree.winfo_exists():
                continue
            if cast_lv is not None:
                visible = [(iid, sp) for iid, sp in row_items if sp.get("level") == cast_lv]
                hidden = [iid for iid, sp in row_items if sp.get("level") != cast_lv]
            else:
                visible = row_items
                hidden = []
            if hidden:
                tree.detach(*hidden)
            castable, disabled = [], []
            for iid, sp in visible:
                ok = can_cast_fn(ch, sp, in_combat=self._in_combat, is_outdoor=self._is_outdoor)
                tag = sp.get("category", "기타") if ok else "disabled"
                tree.item(iid, tags=(tag,))
                (castable if ok else disabled).append(iid)
            for pos, iid in enumerate(castable + disabled):
                tree.move(iid, "", pos)
            if lv_changed or (buttons and force):
                try:
                    tree.yview_moveto(0)
                except Exception:
                    pass
            if school in spell_tabs and self.spell_nb and self.spell_nb.winfo_exists():
                tab_txt = f"{school} ({cast_lv}서클: {len(visible)})" if cast_lv is not None else f"{school} ({len(row_items)})"
                try:
                    self.spell_nb.tab(spell_tabs[school], text=tab_txt)
                except Exception:
                    pass
        self._last_cast_spell_level = cast_lv

    def _restore_open_popups(self):
        to_open = list(self.settings.get("open_popups", []))
        spec_map = {key: (attr, cb) for key, attr, cb in self._popup_specs()}
        self._restoring_popups = True
        try:
            for key in to_open:
                if key not in spec_map:
                    continue
                attr, cb = spec_map[key]
                win = getattr(self, attr, None)
                if not (win and win.winfo_exists()):
                    cb()
        finally:
            self._restoring_popups = False

    def _snap_companion_to_dosbox(self):
        self._sync_all_z_orders()
        if user32.GetAsyncKeyState(0x01) & 0x8000:
            return
        if self.hook.hwnd and user32.IsWindow(self.hook.hwnd) and not user32.IsIconic(self.hook.hwnd):
            self._watch_dosbox_pos()
            root_hwnd = user32.GetAncestor(self.root.winfo_id(), GA_ROOT)
            dos_vis = self._visible_window_rect(self.hook.hwnd)
            comp_vis = self._visible_window_rect(root_hwnd)
            raw_rect = wintypes.RECT()
            user32.GetWindowRect(root_hwnd, ctypes.byref(raw_rect))
            if dos_vis and comp_vis and raw_rect.right > raw_rect.left:
                comp_vis_w = comp_vis[2] - comp_vis[0]
                margin_left = comp_vis[0] - raw_rect.left
                ox = max(0, dos_vis[0] - comp_vis_w - margin_left)
                oy = max(0, dos_vis[1])
                if abs(self.root.winfo_x() - ox) > 2 or abs(self.root.winfo_y() - oy) > 2:
                    self.root.geometry(f"+{ox}+{oy}")
                    self.root.update_idletasks()

        comp_pos = (self.root.winfo_x(), self.root.winfo_y())
        if comp_pos != self._last_comp_pos:
            self._last_comp_pos = comp_pos
            if self.map_win and self.map_win.winfo_exists():
                self._place_popup("map_window", self.map_win, 480, 540)
            if self.spell_win and self.spell_win.winfo_exists():
                self._place_popup("spell_window", self.spell_win, 760, 520)
            if self.item_win and self.item_win.winfo_exists():
                self._place_popup("item_window", self.item_win, 760, 540)
            if self.quest_win and self.quest_win.winfo_exists():
                self._place_popup("quest_window", self.quest_win, 530, 420)

    def _sync_dosbox_mute(self, force=False):
        if not self.hook.is_alive() or not self.hook.pid:
            return
        has_midi = (self.connected_game or self.active_game) in ("mm1", "mm2")
        want_mute = (self.sound_var.get() != "원본 비프") if has_midi else (self.sound_var.get() == "음소거")
        key = (self.hook.pid, want_mute)
        if not force and self._dosbox_mute_applied == key:
            return
        if set_process_audio_mute(self.hook.pid, want_mute):
            self._dosbox_mute_applied = key

    def _on_sound_change(self):
        self.midi_player.set_mode(self.sound_var.get())
        self._sync_dosbox_mute(force=True)
        self._save_settings()

    def _sync_midi_target(self):
        if self.state_reader is not None and self.anchor is not None and self.hook.is_alive():
            self.midi_player.set_target(self.connected_game, self.hook, self.anchor)
        else:
            self.midi_player.set_target(None, None, None)

    # ---------------- Overlay Mode ----------------
    def toggle_overlay(self):
        if self.overlay_active:
            self._user_stopped_overlay = True
            self._stop_overlay()
        else:
            self._user_stopped_overlay = False
            self._start_overlay()

    def _apply_overlay_styles(self):
        if not self.ov_win or not self.ov_win.winfo_exists():
            return
        hwnd = user32.GetAncestor(self.ov_win.winfo_id(), GA_ROOT)
        if not hwnd:
            return
        _set_window_long(hwnd, GWLP_HWNDPARENT, 0)
        ex = _get_window_long(hwnd, GWL_EXSTYLE)
        _set_window_long(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT)

    def _start_overlay(self):
        if not self.hook.hwnd:
            messagebox.showinfo("알림", f"먼저 DOSBox에서 {self.active_game.upper()}을 실행해 주세요.")
            return
        self.overlay_active = True
        self.ov_btn.config(text="오버레이 끄기", bg="#C53030")

        self.ov_win = tk.Toplevel(self.root)
        self.ov_win.withdraw()
        self.ov_win.overrideredirect(True)
        self.ov_win.configure(bg=TRANSPARENT_KEY)
        self.ov_win.attributes("-transparentcolor", TRANSPARENT_KEY)
        self.ov_canvas = tk.Canvas(self.ov_win, bg=TRANSPARENT_KEY, highlightthickness=0)
        self.ov_canvas.pack(fill="both", expand=True)

        self._last_frame_sig = None
        self._last_tick_fast_key = None
        self._ov_tick_count = 0
        self._untrans_first_seen = {}
        self._pending_untrans_reveal = False
        self._last_raw_directives = []
        self._last_portrait = None
        self._last_ov_rect = None
        self._last_z_key = None

        rect = self.hook.get_client_rect_on_screen()
        if rect and rect[2] > 0 and rect[3] > 0 and not user32.IsIconic(self.hook.hwnd):
            self._last_ov_rect = rect
            self.ov_win.geometry(f"{rect[2]}x{rect[3]}+{rect[0]}+{rect[1]}")
            self.ov_win.deiconify()

        self.ov_win.update_idletasks()
        self._apply_overlay_styles()
        self._sync_all_z_orders(force=True)
        _set_hi_res_timer(True)
        self.root.after(_OV_TICK_MS, self._tick_overlay)

    def _stop_overlay(self):
        self.overlay_active = False
        self.ov_btn.config(text="오버레이 켜기", bg="#2F855A")
        if self.ov_win and self.ov_win.winfo_exists():
            self.ov_win.destroy()
        self.ov_win = None
        self.ov_canvas = None
        self._last_frame_sig = None
        self._last_tick_fast_key = None
        self._untrans_first_seen = {}
        self._pending_untrans_reveal = False
        self._last_raw_directives = []
        self._last_portrait = None
        if self._cast_spell_level is not None:
            self._cast_spell_level = None
            self._refresh_spell_castability()

    def _sync_all_z_orders(self, force=False):
        fg = user32.GetForegroundWindow()
        if not fg:
            return
        our_hwnds = {
            user32.GetAncestor(w.winfo_id(), GA_ROOT)
            for w in (self.root, self.ov_win, self.map_win, self.spell_win, self.item_win, self.quest_win)
            if w and w.winfo_exists()
        }
        topmost = (self.hook.hwnd and fg == self.hook.hwnd) or (fg in our_hwnds)
        z_key = (fg, bool(topmost), tuple(sorted(our_hwnds)))
        if not force and z_key == self._last_z_key:
            return
        self._last_z_key = z_key
        flag = HWND_TOPMOST if topmost else HWND_NOTOPMOST

        # Overlay sits above DOSBox, and Companion + Popups sit ABOVE Overlay
        ordered = [self.ov_win, self.root, self.map_win, self.spell_win, self.item_win, self.quest_win]
        for w in ordered:
            if not w or not w.winfo_exists():
                continue
            hwnd = user32.GetAncestor(w.winfo_id(), GA_ROOT)
            w.attributes("-topmost", bool(topmost))
            user32.SetWindowPos(hwnd, flag, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def _stabilize_untranslated_directives(self, directives, party_names, now):
        """
        Cover brand-new untranslated alpha spans with black immediately (hiding raw DOSBox
        pixels) and hold their English text for _UNTRANS_HOLD_SEC so mid-typing text at
        low DOSBox cycles finishes translating without flashing partial English.
        """
        party_u = {" ".join(n.strip().split()).upper() for n in (party_names or ()) if n}
        seen = getattr(self, "_untrans_first_seen", None)
        if seen is None:
            seen = {}
            self._untrans_first_seen = seen
        next_seen = {}
        out = []
        has_pending = False
        for d in directives:
            txt = d.get("text", "")
            if (
                not d.get("translated", True)
                and d.get("bg") == "#000000"
                and sum(1 for c in txt if c.isascii() and c.isalpha()) >= 3
            ):
                stripped = _PARTY_SLOT_PREFIX_RE.sub("", txt.strip())
                norm_body = " ".join(stripped.split()).upper()
                if norm_body not in party_u:
                    key = (d.get("row", -1), d.get("col", -1), txt)
                    first_ts = seen.get(key, now)
                    next_seen[key] = first_ts
                    if (now - first_ts) < _UNTRANS_HOLD_SEC:
                        out.append(dict(d, text=""))
                        has_pending = True
                        continue
            out.append(d)
        self._untrans_first_seen = next_seen
        return out, has_pending

    def _tick_overlay(self):
        if not self.overlay_active or not self.ov_win or not self.ov_win.winfo_exists():
            return
        rect = self.hook.get_client_rect_on_screen()
        if not rect or rect[2] <= 0 or rect[3] <= 0 or user32.IsIconic(self.hook.hwnd):
            if self._last_ov_rect is not None:
                self.ov_win.withdraw()
                self._last_ov_rect = None
            self.root.after(50, self._tick_overlay)
            return

        x, y, w, h = rect
        rect_changed = rect != self._last_ov_rect
        if rect_changed:
            self._last_ov_rect = rect
            self.ov_win.geometry(f"{w}x{h}+{x}+{y}")
            self.ov_win.deiconify()
            self.ov_win.update_idletasks()
            self._apply_overlay_styles()
            self._last_frame_sig = None
            self._last_tick_fast_key = None
            self._last_z_key = None
        self._ov_tick_count += 1
        if rect_changed or (self._ov_tick_count % 5 == 0):
            self._sync_all_z_orders()

        if self.hook.is_alive():
            scr_seg, scrb_seg = self._cached_scr_segs
            mode, raw_buf, grid, colors = self.extractor.read_screen(
                self.hook, scr_seg, scrb_seg
            )
            if mode:
                self.vram_mode = mode
            if grid:
                party_names = tuple(ch.get("name") for ch in self._latest_party)
                marks = self._mm2_item_marks()
                fast_key = (id(raw_buf), self._incap_slots, self._incap_names, party_names, marks)
                if fast_key == self._last_tick_fast_key and self._last_frame_sig is not None:
                    if self._pending_untrans_reveal:
                        now = time.monotonic()
                        if any((now - ts) >= _UNTRANS_HOLD_SEC for ts in self._untrans_first_seen.values()):
                            render_dirs, self._pending_untrans_reveal = self._stabilize_untranslated_directives(
                                self._last_raw_directives, party_names, now
                            )
                            self._render_overlay_directives(render_dirs, w, h, portrait=self._last_portrait)
                    self.root.after(_OV_TICK_MS, self._tick_overlay)
                    return

                inv_grid = getattr(self.extractor, "_last_inverted", None)
                inv_sig = tuple(tuple(r) for r in inv_grid) if inv_grid else None
                if isinstance(grid[0], dict):
                    grid_sig = tuple((r["px_x"], r["px_y"], r["text"]) for r in grid)
                else:
                    grid_sig = "\n".join(grid)
                sig = hash((grid_sig, inv_sig, self._incap_slots, self._incap_names, party_names, marks))
                self._last_tick_fast_key = fast_key
                if sig != self._last_frame_sig:
                    self._last_frame_sig = sig
                    self.extractor.update_encounter_portrait(mode, raw_buf, grid)
                    portrait = self.extractor.get_combat_portrait(grid)
                    self.extractor.party_names = frozenset(
                        " ".join(n.split()).upper() for n in party_names if n)
                    self.extractor.item_alignments = marks
                    directives = self.extractor.extract_directives(
                        grid, colors,
                        incap_slots=self._incap_slots,
                        incap_names=self._incap_names,
                    )
                    self.last_directive_count = sum(1 for d in directives if d.get("translated", True))
                    self._last_raw_directives = directives
                    self._last_portrait = portrait
                    render_dirs, self._pending_untrans_reveal = self._stabilize_untranslated_directives(
                        directives, party_names, time.monotonic()
                    )
                    self._render_overlay_directives(render_dirs, w, h, portrait=portrait)
                    if isinstance(self.extractor, MM2ScreenExtractor):
                        self._sync_mm2_spell_screen(grid, inv_grid)
                    else:
                        act_slot = self._latest_snap.get("acting_slot") if self._latest_snap else None
                        if isinstance(self.extractor, MM3ScreenExtractor):
                            active_ch = self.extractor.detect_active_character(grid, inv_grid, self._latest_party, acting_slot=act_slot)
                        else:
                            active_ch = self.extractor.detect_active_character(grid, inv_grid, self._latest_party)
                        if isinstance(grid[0], str) and len(grid) >= 2 and (grid[0].lstrip().startswith("COMBAT") or grid[1].lstrip().startswith("ROUND #")):
                            self._in_combat = True
                        detect_lv_fn = getattr(self.extractor, "detect_cast_spell_level", None)
                        self._cast_spell_level = detect_lv_fn(grid) if callable(detect_lv_fn) else None
                        self._set_active_spell_character(active_ch)
                        self._refresh_spell_castability()
                elif self._pending_untrans_reveal:
                    now = time.monotonic()
                    if any((now - ts) >= _UNTRANS_HOLD_SEC for ts in self._untrans_first_seen.values()):
                        render_dirs, self._pending_untrans_reveal = self._stabilize_untranslated_directives(
                            self._last_raw_directives, party_names, now
                        )
                        self._render_overlay_directives(render_dirs, w, h, portrait=self._last_portrait)
            elif self._last_frame_sig is not None:
                self.ov_canvas.delete("all")
                self._last_frame_sig = None
                self._last_tick_fast_key = None
                self._untrans_first_seen = {}
                self._pending_untrans_reveal = False
                self._last_raw_directives = []
                self._last_portrait = None
                self._cast_spell_level = None
                self._set_active_spell_character(None)
                self._refresh_spell_castability()

        self.root.after(_OV_TICK_MS, self._tick_overlay)

    def _mm2_item_marks(self):
        """The snapshot's item alignments keyed by the item name the game prints."""
        raw = (self._latest_snap or {}).get("item_alignments") if self.active_game == "mm2" else None
        if not raw or not self.items:
            return frozenset()
        if raw != self._item_marks[0]:
            self._item_marks = (raw, frozenset(
                (who, slot, self.items[iid]["name_en"].upper(), bonus, mark,
                 mm2_item_blocked(self.items[iid], class_id, fits))
                for who, slot, iid, bonus, mark, class_id, fits in raw if iid < len(self.items)))
        return self._item_marks[1]

    def _render_dialogue(self, directive, font, w, ch, y):
        c = self.ov_canvas
        metrics = tkfont.Font(root=c, font=font)
        inset = w * 0.035
        width = w - 2 * inset - 4
        text = directive["text"]
        if directive.get("rows", 1) == 1 and "\n" not in text and metrics.measure(text) <= width:
            c.create_text(inset, y + ch * 0.5, text=text, anchor="w", fill=directive["fg"], font=font)
            return True
        top = y + ch * 0.12
        line_height = metrics.metrics("linespace")
        step = max(line_height, ch * 1.05)
        bottom = directive["dialogue_end"] * ch - ch * 0.15
        sentences = re.split(r'(?:(?<=[.!?])|(?<=[.!?][\'"]))\s+|\n+', text)

        # Prefer a fresh line for each sentence. Repack the words when space is limited.
        for blocks in (sentences, [text]):
            lines = []
            for block in blocks:
                line = ""
                for word in re.findall(r"\([^()\n]+\)|\S+", block):
                    candidate = f"{line} {word}" if line else word
                    if line and metrics.measure(candidate) > width:
                        lines.append(line)
                        line = word
                    else:
                        line = candidate
                if line:
                    lines.append(line)
            if (lines and top + (len(lines) - 1) * step + line_height <= bottom
                    and all(metrics.measure(line) <= width for line in lines)):
                for index, line in enumerate(lines):
                    c.create_text(inset, top + index * step, text=line, anchor="nw",
                                  fill=directive["fg"], font=font)
                return True
        return False

    def _render_overlay_directives(self, directives, w, h, portrait=None):
        c = self.ov_canvas
        c.delete("all")
        cw = w / 40.0
        ch = h / 25.0
        fsize = -max(11, int(ch * 0.85))
        font = (self.font_family, fsize)
        font_bold = (self.font_family, fsize, "bold")
        geom = []
        for d in directives:
            d_font = font_bold if d.get("bold") else font
            rows = d.get("rows", 1)
            if "px_x" in d:
                x0 = d["px_x"] * w / 320.0
                y0 = d["px_y"] * h / 200.0
                x1 = min(w, (d["px_x"] + d["px_w"]) * w / 320.0)
                y1 = min(h, (d["px_y"] + d["px_h"]) * h / 200.0)
            else:
                x0 = d["col"] * cw
                y0 = d["row"] * ch
                x1 = min(w, (d["col"] + d["span_cols"]) * cw)
                if rows > 1 and d["col"] == 0:
                    x1 = max(x1, float(w))
                y1 = y0 + rows * ch
            geom.append((d, d_font, rows, x0, y0, x1, y1))

        # Precompute shared left x for each 'block_center_left' group (block centered, lines left-aligned).
        block_x = {}
        block_groups = {}
        for d, d_font, _rows, _x0, _y0, _x1, _y1 in geom:
            if d.get("align") == "block_center_left" and "block_id" in d and d.get("text"):
                block_groups.setdefault(d["block_id"], []).append((d, d_font))
        if block_groups or any(d.get("align") == "leader_fill" or d.get("on_graphic") for d, *_ in geom):
            metrics_reg = tkfont.Font(root=c, font=font)
            metrics_bold = tkfont.Font(root=c, font=font_bold)
        else:
            metrics_reg = metrics_bold = None

        # Precompute high-contrast union-width plaque rectangles for 3D-viewport graphic overlays
        # so both the original English glyphs and wider/centered Korean text are cleanly backed.
        plaque_boxes = {}
        pad_y_bot = max(3, int(round(ch * 0.06)))
        pad_x_r = max(4, int(round(cw * 0.15)))
        for idx_g, (d, d_font, rows, x0, y0, x1, y1) in enumerate(geom):
            if not (d.get("on_graphic") and d.get("text")):
                continue
            m_f = metrics_bold if d_font is font_bold else metrics_reg
            bl_x = d.get("box_l", 0) * cw
            br_x = d.get("box_r", 40) * cw
            if rows == 1:
                tw = m_f.measure(d["text"]) if m_f else (x1 - x0)
                align_g = d.get("align", "left")
                if align_g in ("center", "screen_center"):
                    cx = (w * 0.5) if align_g == "screen_center" else (d["center_col"] * cw if "center_col" in d else (x0 + x1) * 0.5)
                    tx0, tx1 = cx - tw * 0.5, cx + tw * 0.5
                else:
                    tx0, tx1 = x0 + 2, x0 + 2 + tw
                px0 = max(bl_x + 2, min(x0, tx0) - 6)
                px1 = min(br_x - 2, max(x1, tx1) + 6)
                py0 = max(0, int(y0) - 3)
                py1 = min(h, int(math.ceil(y1)) + pad_y_bot + 1)
            else:
                px0 = max(bl_x + 4, min(x0 - 6, bl_x + cw * 0.5))
                px1 = min(br_x - 4, max(x1 + 6, br_x - cw * 0.5))
                wrap_w = max(60, int(px1 - px0 - 12))
                n_lines = 0
                if m_f:
                    for para in d["text"].split("\n"):
                        cur_l = ""
                        for tok in para.split():
                            cand = f"{cur_l} {tok}" if cur_l else tok
                            if cur_l and m_f.measure(cand) > wrap_w:
                                n_lines += 1
                                cur_l = tok
                            else:
                                cur_l = cand
                        n_lines += 1
                    line_h = m_f.metrics("linespace")
                else:
                    n_lines = rows
                    line_h = int(round(ch))
                py0 = max(0, int(y0) - 3)
                py1 = min(h, max(int(math.ceil(y1)) + pad_y_bot, int(py0 + max(1, n_lines) * (line_h + 2) + 10)))
            plaque_boxes[idx_g] = (px0, py0, px1, py1)

        # Pass 1: cover all original DOSBox glyph pixels first (padded vertically to hide
        # scaled descender slivers like y/g/, without ever clipping adjacent overlay text).
        for idx_g, (d, _df, _rows, x0, y0, x1, y1) in enumerate(geom):
            if idx_g in plaque_boxes:
                px0, py0, px1, py1 = plaque_boxes[idx_g]
                c.create_rectangle(px0, py0, px1, py1, fill="#0B0F19", outline="")
                continue
            if d["fg"] != "#111827":
                rx0 = max(0, int(x0))
                ry0 = max(0, int(y0) - 2)
                # DOSBox scaling bleeds edge pixels (e.g. '%') past the cell right edge;
                # keep rx0 exact so checkmarks in col 1 / col 20 touching '1)' / '2)' are untouched.
                rx1 = min(w, int(math.ceil(x1)) + pad_x_r)
                ry1 = min(h, int(math.ceil(y1)) + pad_y_bot)
                sides = d.get("frame_sides", "")
                if "l" in sides:
                    rx0 = int(x0)
                if "r" in sides:
                    rx1 = int(math.ceil(x1))
                if "t" in sides:
                    ry0 = int(y0)
                if "b" in sides:
                    ry1 = int(math.ceil(y1))
            else:
                rx0, ry0, rx1, ry1 = x0, y0, x1, y1
            c.create_rectangle(rx0, ry0, rx1, ry1, fill=d["bg"], outline="")
        if block_groups:
            for bid, grp in block_groups.items():
                max_tw = max(
                    (metrics_bold if df is font_bold else metrics_reg).measure(dd["text"])
                    for dd, df in grp
                )
                bl = grp[0][0].get("box_l", 0)
                br = grp[0][0].get("box_r", 40)
                comp_cx = ((bl + br) * 0.5) * cw
                block_x[bid] = max(bl * cw + 4, comp_cx - max_tw * 0.5)

        # Pass 2: draw all text on top of the black cover layer.
        for idx_g, (d, d_font, rows, x0, y0, x1, y1) in enumerate(geom):
            if d["text"]:
                if d.get("symbol"):
                    c.create_text((x0+x1)/2, (y0+y1)/2, anchor="center", text=d["text"],
                                  fill=d["fg"], font=("Segoe UI Symbol", -max(8, int(min(cw, ch)*0.9))))
                    continue
                if "dialogue_end" in d and self._render_dialogue(d, d_font, w, ch, y0):
                    continue
                if rows > 1:
                    centered = d.get("align") == "center"
                    if idx_g in plaque_boxes:
                        px0, py0, px1, _py1 = plaque_boxes[idx_g]
                        c.create_text(
                            (px0 + px1) * 0.5 if centered else px0 + 6, py0 + 5,
                            text=d["text"], anchor="n" if centered else "nw",
                            justify="center" if centered else "left",
                            width=max(60, int(px1 - px0 - 12)),
                            fill=d["fg"], font=d_font
                        )
                    else:
                        c.create_text(
                            (x0 + x1) * 0.5 if centered else x0 + 2, y0 + 2,
                            text=d["text"], anchor="n" if centered else "nw",
                            justify="center" if centered else "left",
                            width=max(60, int(x1 - x0 - 6)),
                            fill=d["fg"], font=d_font
                        )
                else:
                    inv_run = d.get("inv_run")
                    if (
                        isinstance(inv_run, (tuple, list))
                        and len(inv_run) == 2
                        and 0 <= inv_run[0] < inv_run[1] <= len(d["text"])
                    ):
                        i0, i1 = inv_run
                        bx0 = x0 + i0 * cw
                        bx1 = min(w, x0 + i1 * cw)
                        c.create_rectangle(
                            bx0, y0, bx1, y1,
                            fill=d.get("inv_bg", "#E2E8F0"), outline=""
                        )
                        if i0 > 0:
                            if d.get("align") == "cell_grid" or i0 == 1:
                                c.create_text(
                                    x0 + i0 * 0.5 * cw, y0 + ch * 0.5, text=d["text"][:i0], anchor="center",
                                    fill=d["fg"], font=d_font
                                )
                            else:
                                c.create_text(
                                    x0 + 2, y0 + ch * 0.5, text=d["text"][:i0], anchor="w",
                                    fill=d["fg"], font=d_font
                                )
                        c.create_text(
                            (bx0 + bx1) * 0.5, y0 + ch * 0.5, text=d["text"][i0:i1], anchor="center",
                            fill="#111827", font=d_font
                        )
                        if i1 < len(d["text"]):
                            c.create_text(
                                bx1 + 2, y0 + ch * 0.5, text=d["text"][i1:], anchor="w",
                                fill=d["fg"], font=d_font
                            )
                    else:
                        align = d.get("align", "left")
                        txt = d["text"]
                        if align in ("cell_grid", "menu_leader"):
                            leader_cols = d.get("leader_cols", len(txt))
                            for k, ch_c in enumerate(txt[:leader_cols]):
                                c.create_text(
                                    x0 + (k + 0.5) * cw, y0 + ch * 0.5, text=ch_c, anchor="center",
                                    fill=d["fg"], font=d_font
                                )
                            if align == "menu_leader":
                                c.create_text(
                                    x0 + leader_cols * cw + 2, y0 + ch * 0.5,
                                    text=txt[leader_cols:], anchor="w", fill=d["fg"], font=d_font
                                )
                        elif align == "leader_fill":
                            m_f = metrics_bold if d_font is font_bold else metrics_reg
                            l_txt = d.get("leader_left", txt)
                            l_ch = d.get("leader_char", ".")
                            r_txt = d.get("leader_right", "")
                            ym = y0 + ch * 0.5
                            c.create_text(
                                x0 + 2, ym, text=l_txt, anchor="w",
                                fill=d["fg"], font=d_font
                            )
                            wl = m_f.measure(l_txt) if m_f else 0
                            wr = 0
                            if r_txt:
                                c.create_text(
                                    x1 - 2, ym, text=r_txt, anchor="e",
                                    fill=d["fg"], font=d_font
                                )
                                wr = m_f.measure(r_txt) if m_f else 0
                            if l_ch and l_ch != " " and m_f:
                                wc = max(1, m_f.measure(l_ch))
                                gap_l = x0 + 2 + wl + 3
                                gap_r = x1 - 2 - wr - (2 if r_txt else 0)
                                avail = gap_r - gap_l
                                if avail >= wc:
                                    cnt = int(avail // wc)
                                    c.create_text(
                                        gap_r, ym, text=l_ch * cnt, anchor="e",
                                        fill=d["fg"], font=d_font
                                    )
                        elif align == "block_center_left" and d.get("block_id") in block_x:
                            c.create_text(
                                block_x[d["block_id"]], y0 + ch * 0.5, text=txt, anchor="w",
                                fill=d["fg"], font=d_font
                            )
                        elif align in ("center", "screen_center"):
                            if align == "screen_center":
                                center_x = w * 0.5
                            elif "center_col" in d:
                                center_x = d["center_col"] * cw
                            else:
                                center_x = (x0 + x1) * 0.5
                            tid = c.create_text(
                                center_x, y0 + ch * 0.5, text=txt, anchor="center",
                                fill=d["fg"], font=d_font
                            )
                            bb = c.bbox(tid) if d.get("dash_sides") else None
                            for k in range(d["span_cols"] if bb else 0):
                                cx0 = x0 + k * cw
                                if cx0 + cw <= bb[0] or cx0 >= bb[2]:  # same shape as MM2.CH '-'
                                    c.create_rectangle(cx0 + cw / 8, y0 + ch * 3 / 8, cx0 + cw * 7 / 8,
                                                       y0 + ch / 2, fill=d["fg"], outline="")
                        elif align == "right":
                            c.create_text(
                                min(w - 2, x1), y0 + ch * 0.5, text=txt, anchor="e",
                                fill=d["fg"], font=d_font
                            )
                        elif (
                            len(txt) >= 4
                            and txt[0] in "+-"
                            and txt[1].isupper()
                            and txt[2] == ")"
                            and txt[3] == " "
                        ):
                            c.create_text(
                                x0 + 0.5 * cw, y0 + ch * 0.5, text=txt[0], anchor="center",
                                fill=d["fg"], font=d_font
                            )
                            c.create_text(
                                x0 + cw + 2, y0 + ch * 0.5, text=txt[1:], anchor="w",
                                fill=d["fg"], font=d_font
                            )
                        elif d.get("effect_fg") and ": " in txt:
                            prefix_raw, rest = txt.split(": ", 1)
                            prefix_str = prefix_raw + ": "
                            tid = c.create_text(
                                x0 + 2, y0 + ch * 0.5, text=prefix_str, anchor="w",
                                fill=d["fg"], font=font
                            )
                            bb = c.bbox(tid)
                            x_rest = bb[2] if bb else (x0 + 2 + len(prefix_str) * cw * 0.6)
                            e_font = font_bold if d.get("effect_bold") else font
                            c.create_text(
                                x_rest, y0 + ch * 0.5, text=rest, anchor="w",
                                fill=d["effect_fg"], font=e_font
                            )
                        else:
                            c.create_text(
                                x0 + 2, y0 + ch * 0.5, text=txt, anchor="w",
                                fill=d["fg"], font=d_font
                            )

        if portrait is not None:
            pw = max(32, int(round(13.0 * cw * 0.90)))
            ph = max(32, int(round(12.0 * ch * 0.90)))
            px = max(0, int(round(w - pw - 0.5 * cw)))
            py = max(0, int(round(0.5 * ch)))
            key = (id(portrait), pw, ph)
            if self._ov_portrait_cache_key != key:
                resample = getattr(Image, "Resampling", Image).NEAREST
                scaled = portrait.resize((pw, ph), resample)
                self._ov_portrait_tk = ImageTk.PhotoImage(scaled)
                self._ov_portrait_cache_key = key
            c.create_image(px, py, image=self._ov_portrait_tk, anchor="nw")
        else:
            self._ov_portrait_tk = None
            self._ov_portrait_cache_key = None

    # ---------------- Hotkeys (GetAsyncKeyState) ----------------
    def _tick_hotkeys(self):
        fg = user32.GetForegroundWindow()
        our_hwnds = {
            user32.GetAncestor(w.winfo_id(), GA_ROOT)
            for w in (self.root, self.ov_win, self.map_win, self.spell_win, self.item_win, self.quest_win)
            if w and w.winfo_exists()
        }
        active = fg and (fg == self.hook.hwnd or fg in our_hwnds)
        if active:
            for vk, cb in [(0x70, self.toggle_map), (0x71, self.toggle_spells), (0x72, self.toggle_items),
                           (0x73, self.toggle_quests)]:
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down and not self._fk_prev.get(vk, False):
                    cb()
                self._fk_prev[vk] = down
            if not RELEASE:
                down_f8 = bool(user32.GetAsyncKeyState(0x77) & 0x8000)
                if down_f8 and not self._fk_prev.get(0x77, False):
                    self._dev_dump()
                self._fk_prev[0x77] = down_f8
        self.root.after(30, self._tick_hotkeys)

    # ---------------- F1: Map Viewer ----------------
    def toggle_map(self):
        if self.map_win and self.map_win.winfo_exists():
            self._close_popup("map_window", "map_win")
            return
        self.map_win = tk.Toplevel(self.root)
        self.map_win.transient(self.root)
        self.map_win.title(f"{self.active_game.upper()} 미궁 지도 (F1)")
        self.map_win.configure(bg=BG_DARK)
        self.map_win.update_idletasks()
        self._place_popup("map_window", self.map_win, 480, 540, force=True)
        self.map_win.update_idletasks()
        dark_titlebar(self.map_win)
        self._bind_popup_tracking("map_window", self.map_win)
        self.map_win.protocol("WM_DELETE_WINDOW", lambda: self._close_popup("map_window", "map_win"))
        self._last_z_key = None
        self._sync_open_popups()
        self._last_z_key = None

        ctrl = tk.Frame(self.map_win, bg=BG_DARK)
        ctrl.pack(fill="x", padx=self._s(8), pady=self._s(6))
        self.map_sel_var = tk.StringVar()
        names = [f"{m['index']:02d}: {m['name_ko']}" for m in self.maps] or ["00: 지도 없음"]
        self.map_combo = ttk.Combobox(ctrl, textvariable=self.map_sel_var, values=names, state="readonly", width=24)
        self._map_follow_position = None
        self.map_combo.current(0)
        self.map_combo.pack(side="left", padx=(0, self._s(4)))
        self.map_combo.bind("<<ComboboxSelected>>", lambda _e: self._redraw_map_canvas(None))
        tk.Button(
            ctrl, text="초기화", command=self._reset_current_map_fow,
            bg="#2C3344", fg=FG_TEXT, relief="flat", padx=self._s(6)
        ).pack(side="right", padx=(self._s(4), 0))
        tk.Checkbutton(
            ctrl, text="안개(FOW)", variable=self.map_fow,
            fg=FG_TEXT, bg=BG_DARK, selectcolor=BG_PANEL,
            command=lambda: self._redraw_map_canvas(None),
        ).pack(side="right")

        self.map_canvas = tk.Canvas(self.map_win, bg="#0E1117", highlightthickness=0)
        self.map_canvas.pack(fill="both", expand=True, padx=self._s(8), pady=(0, self._s(4)))
        self.map_canvas.bind("<Configure>", lambda _e: self._redraw_map_canvas(None))
        self.map_canvas.bind("<Button-1>", self._on_map_click)
        self.map_canvas.bind("<Motion>", self._on_map_hover)
        self._map_geom = None
        self._map_info_cell = None
        self._map_links = {}
        self.map_canvas.bind("<Leave>", lambda _event: self.map_canvas.config(cursor=""))

        self.map_info_lbl = tk.Label(
            self.map_win,
            text="타일에 마우스를 올리거나 클릭해 정보를 확인하세요.",
            fg=FG_MUTED, bg=BG_DARK, anchor="nw", justify="left",
            height=3, font=(self.font_family, 8),
        )
        self.map_info_lbl.pack(fill="x", padx=self._s(8), pady=(0, self._s(2)))

    def _reset_current_map_fow(self):
        if not self.maps:
            return
        cidx = max(0, self.map_combo.current())
        mid = str(self.maps[cidx].get("index", cidx)) if cidx < len(self.maps) else str(cidx)
        if messagebox.askyesno("지도 초기화", "현재 보고 있는 지도의 탐험 기록을 초기화할까요?", parent=self.map_win):
            self.explored.pop(mid, None)
            self._save_explored()
            self._redraw_map_canvas(None)

    def _describe_map_cell(self, gx, gy):
        if not self._map_geom or not self.maps:
            return
        _ox, _oy, _cell, mid = self._map_geom
        mdata = self._find_map_by_id(mid)
        if mdata is None:
            return
        size = mdata.get("size", 16)
        if not (0 <= gx < size and 0 <= gy < size):
            return
        self._map_info_cell = (mid, gx, gy)
        key = f"{gx},{gy}"
        prefix = f"({gx}, {gy})"
        if self.map_fow.get() and key not in self.explored.get(str(mid), []):
            self.map_info_lbl.config(text=f"{prefix} 미탐험 구역")
            return
        tile_index = gy * size + gx
        at = mdata["attributes"][tile_index]
        map_key = str(mid)
        kind = self.map_icons.get(map_key, {}).get(key)
        kind_ko = MM1_ICON_LABELS.get(kind, "") if kind else ""
        hint = self.dict_mgr.map_hints.get(map_key, {}).get(key)
        if not hint:
            hint = self.dict_mgr.map_event_hints.get(map_key, {}).get(key)
        flags = []
        game = getattr(self, "active_game", "mm1")
        terrain = is_surface(game, mid)
        if terrain:
            name, _color, _drawing, need = surface_tile(game, mdata, tile_index)
            if name:
                flags.append(f"{name} ({need})" if need else name)
        if game == "mm3":
            at = 0  # MM3 attributes do not use MM1's danger/anti-magic bits.
        if kind_ko and (kind not in ("npc", "minor") or not hint):
            flags.append(kind_ko)
        if self._event_inactive(mdata, gx, gy, kind):
            if game == "mm2" and terrain:
                era = mm2_event_state(getattr(self, "_map_snap", None)).get("era", 9)
                flags.append(f"현재 비활성 ({era + 1}세기)" if era != 9 else "현재 비활성")
            else:
                flags.append("현재 비활성")
        if terrain:
            walls = {}
        elif getattr(self, "active_game", "mm1") == "mm3":
            walls = decode_mm3_cell_walls(mdata["cells"][tile_index])
        else:
            walls = decode_cell_walls(mdata["appearance"][tile_index], at, None if getattr(self, "active_game", "mm1") == "mm2" else mid)
        sides = [label for side, label in zip("NESW", ("북", "동", "남", "서"))
                 if walls.get(side) in ("grate", "passable_grate")]
        if sides:
            flags.append(f"철창 ({'·'.join(sides)})")
        if at & BEHAV_DARK:
            flags.append("어둠")
        if at & BEHAV_ANTI_MAGIC:
            flags.append("마법무효")
        if at & BEHAV_DANGEROUS:
            flags.append("휴식 불가" if getattr(self, "active_game", "mm1") == "mm2" else "위험")
        if not hint and (at & BEHAV_ENCOUNTER or kind in ("npc", "stat", "quest", "device")):
            flags.append("상세 조건 미확인")
        if hint:
            flags.append(hint)
        self.map_info_lbl.config(text=f"{prefix} " + " · ".join(flags or ["일반 타일"]))

    def _on_map_click(self, event):
        if not self._map_geom or not self.maps:
            return
        linked = self._map_link_at(event.x, event.y)
        if linked is not None:
            cidx = self._find_map_combo_idx(linked)
            if cidx is not None:
                self.map_combo.current(cidx)
            self._redraw_map_canvas(None)
            return
        ox, oy, cell, mid = self._map_geom
        mdata = self._find_map_by_id(mid)
        size = mdata.get("size", 16) if mdata else 16
        gx = int((event.x - ox) // cell)
        gy = (size - 1) - int((event.y - oy) // cell)
        self._describe_map_cell(gx, gy)

    def _on_map_hover(self, event):
        if not self._map_geom or not self.maps:
            return
        linked = self._map_link_at(event.x, event.y)
        self.map_canvas.config(cursor="hand2" if linked is not None else "")
        if linked is not None:
            return
        ox, oy, cell, mid = self._map_geom
        mdata = self._find_map_by_id(mid)
        size = mdata.get("size", 16) if mdata else 16
        gx = int((event.x - ox) // cell)
        gy = (size - 1) - int((event.y - oy) // cell)
        if (mid, gx, gy) == self._map_info_cell:
            return
        self._describe_map_cell(gx, gy)

    def _map_link_at(self, x, y):
        for (left, top, right, bottom), target in self._map_links.items():
            if left <= x <= right and top <= y <= bottom:
                return target
        return None

    def _draw_map_links(self, ox, oy, side, neighbors, margin):
        self._map_links = {}
        r = margin * 0.30
        centers = {
            "N": (ox + side / 2, oy - margin / 2, 0, -1),
            "S": (ox + side / 2, oy + side + margin / 2, 0, 1),
            "W": (ox - margin / 2, oy + side / 2, -1, 0),
            "E": (ox + side + margin / 2, oy + side / 2, 1, 0),
        }
        for direction, target in neighbors.items():
            x, y, dx, dy = centers[direction]
            hit = margin / 2
            bounds = (x - hit, y - hit, x + hit, y + hit)
            self._map_links[bounds] = target
            self.map_canvas.create_polygon(
                x + dx * r, y + dy * r,
                x - dx * r / 2 - dy * r, y - dy * r / 2 + dx * r,
                x - dx * r / 2 + dy * r, y - dy * r / 2 - dx * r,
                fill="#9CCBEB", outline="#253544",
            )

    def _event_inactive(self, mdata, gx, gy, kind):
        """MM2 event that is already dealt with, or whose condition (century, theft, lever...) is not met."""
        if getattr(self, "active_game", "mm1") != "mm2":
            return False
        is_outdoor = mdata.get("index") in MM2_OUTDOOR_MAPS
        if not is_outdoor and kind not in ("encounter", "trap"):
            return False
        snap, idx = getattr(self, "_map_snap", None), gy * 16 + gx
        if (kind in ("encounter", "trap") and snap and snap["map_index"] == mdata["index"]
                and snap.get("live_appearance") == mdata["appearance"]
                and mdata["attributes"][idx] & ~snap["live_attributes"][idx] & BEHAV_ENCOUNTER):
            return True  # the game clears the event bit of the loaded map once the event is over
        return mm2_event_inactive(
            mdata["events"].get(f"{gx},{gy}", ()), mm2_event_state(snap),
            is_outdoor=is_outdoor, kind=kind,
        )

    @staticmethod
    def _fade_items_above(c, below, background):
        """Blend the canvas items drawn after `below` into the tile color (Tk has no transparency)."""
        def mix(color):
            pairs = zip(bytes.fromhex(color[1:]), bytes.fromhex(background[1:]))
            return "#" + "".join(f"{(a * 4 + b * 6) // 10:02X}" for a, b in pairs)
        for item in c.find_all():
            if item > below:
                for option in ("fill", "outline") if c.type(item) not in ("line", "text") else ("fill",):
                    if c.itemcget(item, option):
                        c.itemconfig(item, {option: mix(c.itemcget(item, option))})

    @staticmethod
    def _draw_terrain(c, sx, sy, cell, drawing):
        """Faint terrain mark: road arms toward the named sides, or a mountain/forest/swamp shape."""
        cx, cy, r = sx + cell / 2, sy + cell / 2, cell * 0.3
        if drawing.isupper():
            ends = {"N": (cx, sy + 1), "S": (cx, sy + cell), "W": (sx + 1, cy), "E": (sx + cell, cy)}
            for side in drawing:
                c.create_line(cx, cy, *ends[side], fill="#8A6A48", width=max(2, cell * 0.2), capstyle="round")
        elif drawing == "mountain":
            c.create_line(cx - r, cy + r * 0.7, cx, cy - r * 0.7, cx + r, cy + r * 0.7, fill="#8D7668", width=max(1, cell * 0.05))
        elif drawing == "forest":
            c.create_polygon(cx, cy - r, cx - r * 0.7, cy + r * 0.7, cx + r * 0.7, cy + r * 0.7, fill="#2C5238", outline="")
        else:
            for dy in (-0.4, 0.5):
                c.create_line(cx - r * 0.8, cy + r * dy, cx + r * 0.8, cy + r * dy, fill="#54705E", width=max(1, cell * 0.05))

    @staticmethod
    def _draw_map_icon(c, sx, sy, cell, kind):
        cx = sx + cell / 2.0
        cy = sy + cell / 2.0
        r = max(4.0, cell * 0.30)
        if kind == "inn":
            # Muted slate-blue house (roof + body + dark door)
            c.create_polygon(cx, cy - r, cx - r, cy - r * 0.05, cx + r, cy - r * 0.05, fill="#4B7A96", outline="#0F172A")
            c.create_rectangle(cx - r * 0.72, cy - r * 0.05, cx + r * 0.72, cy + r * 0.9, fill="#4B7A96", outline="#0F172A")
            c.create_rectangle(cx - r * 0.22, cy + r * 0.3, cx + r * 0.22, cy + r * 0.9, fill="#0F172A", outline="")
        elif kind == "blacksmith":
            c.create_arc(cx - r * 0.4, cy - r, cx + r * 0.4, cy - r * 0.05,
                         start=0, extent=180, style="arc", outline="#D9B273", width=max(1, r * 0.18))
            c.create_polygon(cx - r * 0.65, cy - r * 0.5, cx + r * 0.65, cy - r * 0.5,
                             cx + r * 0.82, cy + r * 0.8, cx - r * 0.82, cy + r * 0.8,
                             fill="#AD804A", outline="#0F172A")
        elif kind == "market":
            # Muted sage-green food apple/sack
            c.create_oval(cx - r * 0.72, cy - r * 0.45, cx + r * 0.72, cy + r * 0.85, fill="#4D7C5F", outline="#0F172A")
            c.create_line(cx, cy - r * 0.45, cx + r * 0.25, cy - r * 0.85, fill="#7A8E58", width=max(1.5, r * 0.28))
        elif kind == "tavern":
            # Muted terracotta tankard mug
            c.create_rectangle(cx - r * 0.65, cy - r * 0.65, cx + r * 0.45, cy + r * 0.8, fill="#8F5E43", outline="#0F172A")
            c.create_arc(cx + r * 0.2, cy - r * 0.35, cx + r * 0.85, cy + r * 0.5, start=-90, extent=180, style="arc", outline="#8F5E43", width=max(1.5, r * 0.28))
            c.create_line(cx - r * 0.6, cy - r * 0.65, cx + r * 0.4, cy - r * 0.65, fill="#9A8D7B", width=max(1.5, r * 0.3))
        elif kind == "temple":
            # Muted ochre cross
            t = max(1.8, r * 0.42)
            c.create_rectangle(cx - t * 0.5, cy - r * 0.85, cx + t * 0.5, cy + r * 0.85, fill="#8E844A", outline="")
            c.create_rectangle(cx - r * 0.75, cy - t * 0.65, cx + r * 0.75, cy + t * 0.35, fill="#8E844A", outline="")
        elif kind == "training":
            for y in (cy - r * 0.38, cy + r * 0.36):
                c.create_line(cx - r * 0.68, y + r * 0.3, cx, y - r * 0.32, cx + r * 0.68, y + r * 0.3,
                              fill="#AD92D4", width=max(1.5, r * 0.25))
        elif kind == "castle_entrance":
            c.create_polygon(cx - r, cy + r * 0.8, cx - r, cy - r * 0.8,
                             cx - r * 0.6, cy - r * 0.8, cx - r * 0.6, cy - r * 0.3,
                             cx - r * 0.2, cy - r * 0.3, cx - r * 0.2, cy - r * 0.8,
                             cx + r * 0.2, cy - r * 0.8, cx + r * 0.2, cy - r * 0.3,
                             cx + r * 0.6, cy - r * 0.3, cx + r * 0.6, cy - r * 0.8,
                             cx + r, cy - r * 0.8, cx + r, cy + r * 0.8,
                             fill="#A2ABC4", outline="#0F172A")
            c.create_rectangle(cx - r * 0.25, cy + r * 0.15, cx + r * 0.25, cy + r * 0.8,
                               fill="#0F172A", outline="")
        elif kind == "town_entrance":
            for x, y in ((cx - r * 0.42, cy + r * 0.18), (cx + r * 0.42, cy - r * 0.15)):
                c.create_polygon(x, y - r * 0.65, x + r * 0.47, y - r * 0.05,
                                 x + r * 0.40, y - r * 0.05, x + r * 0.40, y + r * 0.52,
                                 x - r * 0.40, y + r * 0.52, x - r * 0.40, y - r * 0.05,
                                 x - r * 0.47, y - r * 0.05, fill="#80AE8B", outline="#0F172A")
        elif kind == "cave_entrance":
            c.create_polygon(cx - r, cy + r * 0.72, cx - r * 0.50, cy - r * 0.42,
                             cx + r * 0.16, cy - r * 0.86, cx + r * 0.65, cy - r * 0.36,
                             cx + r, cy + r * 0.72, fill="#907C71", outline="#0F172A")
            c.create_polygon(cx - r * 0.48, cy + r * 0.72, cx, cy - r * 0.32,
                             cx + r * 0.48, cy + r * 0.72, fill="#0F172A", outline="")
        elif kind == "stairs_up":
            # Muted steel-blue ascending steps + up arrow
            lw = max(1.5, r * 0.3)
            c.create_line(
                cx - r * 0.8, cy + r * 0.75,
                cx - r * 0.3, cy + r * 0.75,
                cx - r * 0.3, cy + r * 0.2,
                cx + r * 0.25, cy + r * 0.2,
                cx + r * 0.25, cy - r * 0.35,
                cx + r * 0.8, cy - r * 0.35,
                fill="#547299", width=lw,
            )
            c.create_polygon(cx - r * 0.3, cy - r * 0.85, cx - r * 0.7, cy - r * 0.35, cx + r * 0.1, cy - r * 0.35, fill="#6F8CB0", outline="")
        elif kind == "stairs_down":
            # Muted cobalt descending steps + down arrow
            lw = max(1.5, r * 0.3)
            c.create_line(
                cx - r * 0.8, cy - r * 0.35,
                cx - r * 0.25, cy - r * 0.35,
                cx - r * 0.25, cy + r * 0.2,
                cx + r * 0.3, cy + r * 0.2,
                cx + r * 0.3, cy + r * 0.75,
                cx + r * 0.8, cy + r * 0.75,
                fill="#4A658A", width=lw,
            )
            c.create_polygon(cx + r * 0.3, cy + r * 0.1, cx - r * 0.1, cy - r * 0.4, cx + r * 0.7, cy - r * 0.4, fill="#6B86AA", outline="")
        elif kind == "exit":
            # Muted teal doorway + exit arrow
            lw = max(1.5, r * 0.28)
            c.create_line(
                cx + r * 0.2, cy - r * 0.75,
                cx - r * 0.7, cy - r * 0.75,
                cx - r * 0.7, cy + r * 0.75,
                cx + r * 0.2, cy + r * 0.75,
                fill="#477D6C", width=lw,
            )
            c.create_line(cx - r * 0.2, cy, cx + r * 0.75, cy, fill="#609986", width=lw, arrow="last", arrowshape=(max(4, r * 0.6), max(5, r * 0.7), max(2, r * 0.35)))
        elif kind == "portal":
            # Muted plum portal ring + inner star
            c.create_oval(cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8, outline="#82568A", width=max(1.5, r * 0.28))
            c.create_polygon(cx, cy - r * 0.48, cx + r * 0.48, cy, cx, cy + r * 0.48, cx - r * 0.48, cy, fill="#996EA1", outline="")
        elif kind == "statue":
            # Muted stone-gray bust & pedestal
            c.create_oval(cx - r * 0.32, cy - r * 0.85, cx + r * 0.32, cy - r * 0.25, fill="#7A8594", outline="")
            c.create_rectangle(cx - r * 0.42, cy - r * 0.2, cx + r * 0.42, cy + r * 0.55, fill="#647080", outline="")
            c.create_rectangle(cx - r * 0.68, cy + r * 0.55, cx + r * 0.68, cy + r * 0.85, fill="#525D6B", outline="")
        elif kind == "fountain":
            # Muted teal-cyan water drop
            c.create_polygon(
                cx, cy - r * 0.9,
                cx + r * 0.65, cy + r * 0.2,
                cx, cy + r * 0.85,
                cx - r * 0.65, cy + r * 0.2,
                fill="#487E8A", outline="#0F172A",
            )
            c.create_oval(cx - r * 0.62, cy - r * 0.1, cx + r * 0.62, cy + r * 0.85, fill="#487E8A", outline="")
        elif kind == "chest":
            # Muted brass chest with lock
            c.create_rectangle(cx - r * 0.78, cy - r * 0.55, cx + r * 0.78, cy + r * 0.72, fill="#8C7A3F", outline="#0F172A")
            c.create_line(cx - r * 0.78, cy - r * 0.08, cx + r * 0.78, cy - r * 0.08, fill="#0F172A", width=max(1.2, r * 0.22))
            c.create_rectangle(cx - r * 0.16, cy - r * 0.2, cx + r * 0.16, cy + r * 0.15, fill="#0F172A", outline="")
        elif kind == "trap":
            # Muted brick-red warning triangle
            c.create_polygon(cx, cy - r * 0.85, cx + r * 0.82, cy + r * 0.75, cx - r * 0.82, cy + r * 0.75, fill="#8C4E52", outline="#0F172A")
            c.create_line(cx, cy - r * 0.35, cx, cy + r * 0.25, fill="#0F172A", width=max(1.5, r * 0.28))
            c.create_oval(cx - r * 0.12, cy + r * 0.42, cx + r * 0.12, cy + r * 0.62, fill="#0F172A", outline="")
        elif kind == "debuff":
            # Muted plum-magenta downward warning triangle with down bar (status/debuff event)
            c.create_polygon(cx, cy + r * 0.85, cx + r * 0.82, cy - r * 0.75, cx - r * 0.82, cy - r * 0.75, fill="#854B8F", outline="#0F172A")
            c.create_line(cx, cy - r * 0.35, cx, cy + r * 0.25, fill="#0F172A", width=max(1.5, r * 0.28))
            c.create_line(cx - r * 0.32, cy - r * 0.02, cx, cy + r * 0.32, cx + r * 0.32, cy - r * 0.02, fill="#0F172A", width=max(1.4, r * 0.24))
        elif kind == "spinner":
            # Muted rose spin arc
            lw = max(1.5, r * 0.3)
            c.create_arc(cx - r * 0.72, cy - r * 0.72, cx + r * 0.72, cy + r * 0.72, start=40, extent=270, style="arc", outline="#8A5363", width=lw)
            c.create_polygon(cx + r * 0.8, cy - r * 0.2, cx + r * 0.3, cy - r * 0.55, cx + r * 0.65, cy - r * 0.78, fill="#8A5363", outline="")
        elif kind == "encounter":
            # Muted crimson crossed X
            er = max(3.0, cell * 0.22)
            lw = max(1.5, er * 0.35)
            c.create_line(cx - er, cy - er, cx + er, cy + er, fill="#7C4246", width=lw, capstyle="round")
            c.create_line(cx + er, cy - er, cx - er, cy + er, fill="#7C4246", width=lw, capstyle="round")
        elif kind == "sign":
            # Muted slate T-shaped signpost
            sr = max(3.0, cell * 0.24)
            c.create_rectangle(cx - sr * 0.85, cy - sr * 0.7, cx + sr * 0.85, cy - sr * 0.1, fill="#596575", outline="")
            c.create_line(cx, cy - sr * 0.1, cx, cy + sr * 0.85, fill="#596575", width=max(1.5, sr * 0.32))
        elif kind == "stat":
            # Bright green plus: a permanent gain is worth a detour
            a, b = r * 0.9, r * 0.32
            c.create_polygon(cx - b, cy - a, cx + b, cy - a, cx + b, cy - b, cx + a, cy - b, cx + a, cy + b, cx + b, cy + b,
                             cx + b, cy + a, cx - b, cy + a, cx - b, cy + b, cx - a, cy + b, cx - a, cy - b, cx - b, cy - b,
                             fill="#4ADE80", outline="#0F172A")
        elif kind == "quest":
            # Bright yellow exclamation mark
            c.create_polygon(cx - r * 0.34, cy - r * 0.95, cx + r * 0.34, cy - r * 0.95, cx + r * 0.16, cy + r * 0.3,
                             cx - r * 0.16, cy + r * 0.3, fill="#FACC15", outline="#0F172A")
            c.create_oval(cx - r * 0.27, cy + r * 0.45, cx + r * 0.27, cy + r * 0.98, fill="#FACC15", outline="#0F172A")
        elif kind == "learn":
            # Muted blue open book
            for side in (-1, 1):
                c.create_polygon(cx, cy - r * 0.4, cx + side * r * 0.95, cy - r * 0.7, cx + side * r * 0.95, cy + r * 0.45,
                                 cx, cy + r * 0.75, fill="#5B8DD0", outline="#0F172A")
        elif kind == "device":
            # Gray gear
            pts = []
            for i in range(32):
                a, d = math.pi * i / 16, r * (0.95 if i % 4 < 2 else 0.68)
                pts += [cx + d * math.cos(a), cy + d * math.sin(a)]
            c.create_polygon(*pts, fill="#8B95A3", outline="#0F172A")
            c.create_oval(cx - r * 0.25, cy - r * 0.25, cx + r * 0.25, cy + r * 0.25, fill="#0F172A", outline="")
        elif kind == "minor":
            d = max(1.0, cell * 0.06)
            c.create_oval(cx - d, cy - d, cx + d, cy + d, fill="#596575", outline="")
        else:
            # Muted violet diamond for other special events
            nr = max(3.0, cell * 0.24)
            c.create_polygon(cx, cy - nr, cx + nr, cy, cx, cy + nr, cx - nr, cy, fill="#735B8A", outline="#0F172A")

    def _redraw_map_canvas(self, snap):
        if not self.map_win or not self.map_win.winfo_exists() or not self.maps:
            return
        moved = False
        if snap:
            self._map_snap = snap
            cidx = self._find_map_combo_idx(snap["map_index"])
            if cidx is not None:
                position = (snap["map_index"], snap["x"], snap["y"])
                if position != self._map_follow_position:
                    self.map_combo.current(cidx)
                    self._map_follow_position = position
                    moved = True
        cidx = max(0, self.map_combo.current())
        if cidx >= len(self.maps):
            return
        mdata = self.maps[cidx]
        mid = mdata.get("index", cidx)
        size = mdata.get("size", 16)
        c = self.map_canvas
        c.delete("all")
        w = max(200, c.winfo_width())
        h = max(200, c.winfo_height())
        gid_cur = getattr(self, "active_game", "mm1")
        if gid_cur == "mm2" and snap:
            era = mm2_event_state(snap).get("era", 9)
            self.map_win.title(f"MM2 미궁 지도 (F1) · {era + 1}세기" if era != 9 else "MM2 미궁 지도 (F1)")
            if era != getattr(self, "_map_last_era", None):
                self._map_last_era = era
                moved = True
        neighbor_fn = (
            surface_map_neighbors_mm3 if gid_cur == "mm3"
            else (surface_map_neighbors_mm2 if gid_cur == "mm2" else surface_map_neighbors)
        )
        neighbors = {direction: target for direction, target in neighbor_fn(mid).items()
                     if self._find_map_by_id(target) is not None}
        margin = self._s(24) if neighbors else 12
        cell = max(4, (min(w, h) - 2 * margin) // size)
        ox = (w - cell * size) // 2
        oy = (h - cell * size) // 2
        changed_map = not self._map_geom or self._map_geom[3] != mid
        self._map_geom = (ox, oy, cell, mid)
        if moved or changed_map:
            self._map_info_cell = None
            if self._map_follow_position and self._map_follow_position[0] == mid:
                self._map_info_cell = self._map_follow_position
            else:
                self.map_info_lbl.config(text="타일에 마우스를 올리거나 클릭해 정보를 확인하세요.")
        if self._map_info_cell and (moved or changed_map or snap is None):
            self.map_info_lbl.config(wraplength=w)
            self._describe_map_cell(*self._map_info_cell[1:])

        terrain = is_surface(gid_cur, mid)
        fow_on = self.map_fow.get()
        seen = set(self.explored.get(str(mid), []))
        app = mdata.get("appearance")
        cells_u16 = mdata.get("cells")
        attr = mdata["attributes"]

        wall_styles = {
            "wall": ("#E2E8F0", 2, None),
            "door": ("#F6AD55", 3, None),
            "locked_door": ("#FC8181", 3, None),
            "secret": ("#38BDF8", 2, (3, 2)),
            "invisible": ("#94A3B8", 1, (2, 2)),
            "grate": ("#9CCBE2", 2, None),
            "passable_grate": ("#9CCBE2", 1, (3, 2)),
        }
        # Endpoints inside each tile keep the bars visible when the adjacent tile is drawn.
        near, far = 1, cell - 1
        edges = {
            "N": (near, near, far, near, 0, 1),
            "E": (far, near, far, far, -1, 0),
            "S": (near, far, far, far, 0, -1),
            "W": (near, near, near, far, 1, 0),
        }

        for gx in range(size):
            for gy in range(size):
                sx = ox + gx * cell
                sy = oy + (size - 1 - gy) * cell
                is_seen = (not fow_on) or (f"{gx},{gy}" in seen)
                if not is_seen:
                    c.create_rectangle(sx, sy, sx + cell, sy + cell, fill="#11151C", outline="#1B212C")
                    continue
                idx = gy * size + gx
                at = attr[idx]
                fill = "#1F2937"
                if terrain:
                    _name, fill, drawing, _need = surface_tile(gid_cur, mdata, idx, self._find_map_by_id)
                elif gid_cur != "mm3":
                    if at & BEHAV_DARK:
                        fill = "#0D1117"
                    elif at & BEHAV_ANTI_MAGIC:
                        fill = "#2E1F3A"
                    elif at & BEHAV_DANGEROUS:
                        fill = "#3B1E24"
                c.create_rectangle(sx, sy, sx + cell, sy + cell, fill=fill, outline="#2A3241")

                kind = self.map_icons.get(str(mid), {}).get(f"{gx},{gy}")
                if terrain:
                    if drawing and (not kind or drawing.isupper()):
                        self._draw_terrain(c, sx, sy, cell, drawing)
                if kind:
                    dim = self._event_inactive(mdata, gx, gy, kind)
                    below = c.find_all()[-1] if dim else 0
                    self._draw_map_icon(c, sx, sy, cell, kind)
                    if dim:
                        self._fade_items_above(c, below, fill)
                if terrain:
                    if gid_cur == "mm1":
                        # MM1 still has real directional barriers outdoors.
                        for side, mask, scene in zip("NESW", (64, 16, 4, 1), decode_wall_byte(app[idx])):
                            x0, y0, x1, y1, dx, dy = edges[side]
                            tint = mm1_edge_color(mid, idx, side, scene) if scene else None
                            if tint:
                                band = max(1, cell // 7)
                                offset = band / 2
                                c.create_line(sx+x0+dx*offset, sy+y0+dy*offset,
                                              sx+x1+dx*offset, sy+y1+dy*offset,
                                              fill=tint, width=band)
                            if at & mask:
                                c.create_line(sx+x0, sy+y0, sx+x1, sy+y1,
                                              fill="#94A3B8", width=1)
                    continue
                if not kind and gid_cur != "mm3" and (at & BEHAV_ENCOUNTER):
                    dr = max(2, cell * 0.12)
                    c.create_oval(
                        sx + cell - dr * 2.2, sy + dr * 0.8,
                        sx + cell - dr * 0.6, sy + dr * 2.4,
                        fill="#64748B", outline=""
                    )

                if gid_cur == "mm3" and cells_u16 is not None:
                    walls = decode_mm3_cell_walls(cells_u16[idx])
                else:
                    walls = decode_cell_walls(app[idx], at, None if gid_cur == "mm2" else mid)
                for side, kind in walls.items():
                    if kind == "open":
                        continue
                    col, lw, dash = wall_styles[kind]
                    x0, y0, x1, y1, dx, dy = edges[side]
                    c.create_line(sx + x0, sy + y0, sx + x1, sy + y1, fill=col, width=lw, dash=dash)
                    if kind in ("grate", "passable_grate"):
                        for bar in range(1, 5):
                            x = sx + x0 + (x1 - x0) * bar / 5
                            y = sy + y0 + (y1 - y0) * bar / 5
                            length = max(2, cell * 0.12)
                            c.create_line(x, y, x + dx * length, y + dy * length, fill=col, width=lw)

        if snap and snap["map_index"] == mid:
            px, py = snap["x"], snap["y"]
            if 0 <= px < size and 0 <= py < size:
                cx = ox + px * cell + cell / 2
                cy = oy + (size - 1 - py) * cell + cell / 2
                r_bg = cell * 0.42
                c.create_oval(
                    cx - r_bg, cy - r_bg, cx + r_bg, cy + r_bg,
                    fill="#0B0F17", outline="#FFE033", width=1.5,
                )
                r = cell * 0.34
                f = snap["facing"]
                if f == 0:
                    pts = [cx, cy - r, cx - r * 0.7, cy + r * 0.7, cx + r * 0.7, cy + r * 0.7]
                elif f == 1:
                    pts = [cx + r, cy, cx - r * 0.7, cy - r * 0.7, cx - r * 0.7, cy + r * 0.7]
                elif f == 2:
                    pts = [cx, cy + r, cx - r * 0.7, cy - r * 0.7, cx + r * 0.7, cy - r * 0.7]
                else:
                    pts = [cx - r, cy, cx + r * 0.7, cy - r * 0.7, cx + r * 0.7, cy + r * 0.7]
                c.create_polygon(pts, fill="#FFE033", outline="#0B0F17")
        self._draw_map_links(ox, oy, cell * size, neighbors, margin)

    # ---------------- F2: Spell Book ----------------
    def _hide_spell_tooltip(self, destroy=False):
        self._spell_tip_iid = None
        win = getattr(self, "_spell_tip_win", None)
        if not win:
            return
        try:
            if win.winfo_exists():
                if destroy:
                    win.destroy()
                else:
                    win.withdraw()
        except Exception:
            pass
        if destroy:
            self._spell_tip_win = None
            self._spell_tip_labels = None

    def _show_spell_tooltip(self, key, sp, x_root, y_root, cat_colors):
        if not self.spell_win or not self.spell_win.winfo_exists():
            return
        win = getattr(self, "_spell_tip_win", None)
        if not win or not win.winfo_exists():
            win = tk.Toplevel(self.spell_win)
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg="#4A5568")
            inner = tk.Frame(win, bg="#141923", padx=self._s(10), pady=self._s(7))
            inner.pack(padx=1, pady=1)
            lbl_title = tk.Label(
                inner, text="", fg=FG_TEXT, bg="#141923",
                font=(self.font_family, 10, "bold"), anchor="w", justify="left",
            )
            lbl_title.pack(fill="x")
            lbl_meta = tk.Label(
                inner, text="", fg=FG_MUTED, bg="#141923",
                font=(self.font_family, 9), anchor="w", justify="left",
            )
            lbl_meta.pack(fill="x", pady=(self._s(2), self._s(4)))
            lbl_desc = tk.Label(
                inner, text="", fg="#F1F5F9", bg="#141923",
                font=(self.font_family, 10), anchor="w", justify="left",
                wraplength=self._s(340),
            )
            lbl_desc.pack(fill="x")
            win.update_idletasks()
            try:
                hwnd = user32.GetAncestor(win.winfo_id(), GA_ROOT)
                if hwnd:
                    ex = _get_window_long(hwnd, GWL_EXSTYLE)
                    _set_window_long(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT)
            except Exception:
                pass
            self._spell_tip_win = win
            self._spell_tip_labels = (lbl_title, lbl_meta, lbl_desc)

        if key != self._spell_tip_iid:
            lbl_title, lbl_meta, lbl_desc = self._spell_tip_labels
            cat = sp.get("category", "기타")
            sp_txt = f"{sp['sp']}/Lv" if sp.get("per_level") else str(sp["sp"])
            gem_txt = str(sp["gems"]) if sp.get("gems") else "없음"
            when_ko = _SPELL_WHEN_KO.get(sp.get("when", "any"), "항상 가능")
            lbl_title.config(
                text=f"[{sp['level']}-{sp['number']}] {sp['name_ko']} ({sp['name_en']})",
                fg=cat_colors.get(cat, "#CBD5E1"),
            )
            lbl_meta.config(
                text=f"SP: {sp_txt} · 보석: {gem_txt} · 대상: {sp.get('target', '-')} · {when_ko}"
            )
            lbl_desc.config(text=sp.get("desc", ""))
            self._spell_tip_iid = key

        win.update_idletasks()
        tw = win.winfo_reqwidth()
        th = win.winfo_reqheight()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        tx = x_root + self._s(14)
        ty = y_root + self._s(16)
        if tx + tw > sw - 6:
            tx = x_root - tw - self._s(12)
        if ty + th > sh - 6:
            ty = y_root - th - self._s(12)
        tx = max(4, min(tx, max(4, sw - tw - 4)))
        ty = max(4, min(ty, max(4, sh - th - 4)))
        win.geometry(f"+{tx}+{ty}")
        win.deiconify()
        win.lift()

    def _on_spell_tree_motion(self, tree, event, cat_colors):
        region = tree.identify_region(event.x, event.y)
        iid = tree.identify_row(event.y) if region in ("cell", "tree") else ""
        if not iid:
            self._hide_spell_tooltip()
            return
        sp = self._spell_by_iid.get((tree, iid))
        if not sp:
            self._hide_spell_tooltip()
            return
        self._show_spell_tooltip((tree, iid), sp, event.x_root, event.y_root, cat_colors)

    def toggle_spells(self):
        if self.spell_win and self.spell_win.winfo_exists():
            self._close_popup("spell_window", "spell_win")
            return
        self.spell_win = tk.Toplevel(self.root)
        self.spell_win.transient(self.root)
        self.spell_win.title(f"{self.active_game.upper()} 주문 목록 (F2)")
        self.spell_win.configure(bg=BG_DARK)
        self.spell_win.update_idletasks()
        self._place_popup("spell_window", self.spell_win, 760, 520, force=True)
        self.spell_win.update_idletasks()
        dark_titlebar(self.spell_win)
        self._bind_popup_tracking("spell_window", self.spell_win)
        self.spell_win.protocol("WM_DELETE_WINDOW", lambda: self._close_popup("spell_window", "spell_win"))
        self._last_z_key = None
        self._sync_open_popups()

        cat_colors = {
            "공격": "#FC8181",
            "회복": "#68D391",
            "버프": "#63B3ED",
            "디버프": "#D6BCFA",
            "기타": "#CBD5E1",
        }
        leg = tk.Frame(self.spell_win, bg=BG_DARK)
        leg.pack(fill="x", padx=self._s(10), pady=(self._s(6), 0))
        for cat, col in cat_colors.items():
            tk.Label(
                leg, text=f"● {cat}", fg=col, bg=BG_DARK,
                font=(self.font_family, 9, "bold"), padx=self._s(3)
            ).pack(side="left")
        self.spell_ctx_lbl = tk.Label(
            leg, text="전체 표시", fg=FG_MUTED, bg=BG_DARK,
            font=(self.font_family, 9), anchor="e"
        )
        self.spell_ctx_lbl.pack(side="right", padx=self._s(2))

        self._spell_level_buttons = {}
        if self.active_game == "mm2":
            bar = tk.Frame(self.spell_win, bg=BG_DARK)
            bar.pack(fill="x", padx=self._s(8))
            for lv in (None, *range(1, 10)):
                btn = tk.Button(bar, text=str(lv) if lv else "전체", fg="#E2E8F0",
                                disabledforeground="#64748B", bg=BG_DARK, relief="flat",
                                font=(self.font_family, 10), padx=self._s(8), pady=1,
                                command=lambda n=lv: self._choose_spell_level(n))
                btn.pack(side="left", expand=True, fill="x")
                self._spell_level_buttons[lv] = btn
        nb = ttk.Notebook(self.spell_win, style="MM.TNotebook")
        nb.pack(fill="both", expand=True, padx=self._s(8), pady=self._s(6))
        self.spell_nb = nb
        self.spell_trees = {}
        self._spell_tabs = {}
        self._spell_by_iid = {}
        self._hide_spell_tooltip(destroy=True)
        nb.bind("<<NotebookTabChanged>>", lambda _e: self._hide_spell_tooltip())
        cols = ("lv", "name", "cost", "target", "desc")
        cell_font = tkfont.Font(root=self.spell_win, family=self.font_family, size=10)
        hdr_font = tkfont.Font(root=self.spell_win, family=self.font_family, size=10, weight="bold")
        pad_px = self._s(12)
        schools = ("마법사", "성직자", "드루이드") if self.active_game == "mm3" else ("마법사", "성직자")
        for school in schools:
            school_spells = [sp for sp in self.dict_mgr.spells if sp.get("school") == school]
            tab = tk.Frame(nb, bg=BG_DARK)
            nb.add(tab, text=f"{school} ({len(school_spells)})")
            self._spell_tabs[school] = tab
            tree = ttk.Treeview(tab, columns=cols, show="headings", style="MM.Treeview")
            for cat, col in cat_colors.items():
                tree.tag_configure(cat, foreground=col)
            tree.tag_configure("disabled", foreground="#4A5568")
            vsb = ttk.Scrollbar(tab, orient="vertical", command=tree.yview)
            tree.configure(yscrollcommand=vsb.set)
            row_items = []
            rows_vals = []
            for sp in school_spells:
                sp_txt = f"{sp['sp']}/Lv" if sp.get("per_level") else str(sp["sp"])
                gem_txt = str(sp["gems"]) if sp.get("gems") else "-"
                cat = sp.get("category", "기타")
                vals = (
                    f"{sp['level']}-{sp['number']}",
                    f"{sp['name_ko']}({sp['name_en']})",
                    f"{sp_txt} / {gem_txt}", sp["target"], sp["desc"],
                )
                iid = tree.insert("", "end", tags=(cat,), values=vals)
                row_items.append((iid, sp))
                self._spell_by_iid[(tree, iid)] = sp
                rows_vals.append(vals)
            headers = ("Lv", "주문명", "SP/보석", "대상", "효과")
            for idx, (cid, htxt) in enumerate(zip(cols, headers)):
                tree.heading(cid, text=htxt)
                if cid == "desc":
                    tree.column(cid, width=self._s(280), minwidth=self._s(160), stretch=True, anchor="w")
                else:
                    max_w = hdr_font.measure(htxt)
                    for rv in rows_vals:
                        w_val = cell_font.measure(str(rv[idx]))
                        if w_val > max_w:
                            max_w = w_val
                    col_w = max_w + pad_px
                    tree.column(cid, width=col_w, minwidth=col_w, stretch=False, anchor="w")
            self.spell_trees[school] = (tree, row_items)
            tree.bind("<Motion>", lambda e, t=tree: self._on_spell_tree_motion(t, e, cat_colors))
            tree.bind("<Leave>", lambda _e: self._hide_spell_tooltip())
            tree.bind("<ButtonPress>", lambda _e: self._hide_spell_tooltip())
            tree.bind("<MouseWheel>", lambda _e: self._hide_spell_tooltip())
            tree.pack(side="left", fill="both", expand=True)
            vsb.pack(side="right", fill="y")
        self._refresh_spell_castability(force=True)
        if self._last_active_school in ("마법사", "성직자"):
            try:
                nb.select(0 if self._last_active_school == "마법사" else 1)
            except Exception:
                pass

    # ---------------- F3: Item Catalog ----------------
    @staticmethod
    def _apply_item_sort(tree, col_id, col_headers, desc):
        rows = [(iid, str(tree.set(iid, col_id))) for iid in tree.get_children("")]
        if col_id in ("id", "dmg", "ac", "cost"):
            def _num_key(item):
                try:
                    return int(item[1])
                except ValueError:
                    return 0
            rows.sort(key=_num_key, reverse=desc)
            if col_id in ("dmg", "ac"):
                rows.sort(key=lambda row: row[1] == "")
        elif col_id == "special":
            has_val = [r for r in rows if r[1] != "-"]
            no_val = [r for r in rows if r[1] == "-"]
            has_val.sort(key=lambda r: r[1].lower(), reverse=desc)
            rows = has_val + no_val
        else:
            rows.sort(key=lambda r: r[1].lower(), reverse=desc)

        for pos, (iid, _v) in enumerate(rows):
            tree.move(iid, "", pos)
        arrow = "▼" if desc else "▲"
        for cid, base_lbl in col_headers:
            tree.heading(cid, text=f"{base_lbl} {arrow}" if cid == col_id else base_lbl)

    @staticmethod
    def _sort_item_tree(tree, col_id, col_headers, sort_state):
        if sort_state["col"] == col_id:
            desc = not sort_state["desc"]
        else:
            desc = False
        sort_state["col"] = col_id
        sort_state["desc"] = desc
        MMCompanionApp._apply_item_sort(tree, col_id, col_headers, desc)

    def toggle_items(self):
        if self.item_win and self.item_win.winfo_exists():
            self._close_popup("item_window", "item_win")
            return
        self.item_win = tk.Toplevel(self.root)
        self.item_win.transient(self.root)
        self.item_win.title(f"{self.active_game.upper()} 아이템 도감 (F3)")
        self.item_win.configure(bg=BG_DARK)
        self.item_win.update_idletasks()
        self._place_popup("item_window", self.item_win, 880, 560, force=True)
        self.item_win.update_idletasks()
        dark_titlebar(self.item_win)
        self._bind_popup_tracking("item_window", self.item_win)
        self.item_win.protocol("WM_DELETE_WINDOW", lambda: self._close_popup("item_window", "item_win"))
        self._last_z_key = None
        self._sync_open_popups()

        search_bar = tk.Frame(self.item_win, bg=BG_DARK)
        search_bar.pack(fill="x", padx=self._s(8), pady=(self._s(8), 0))
        tk.Label(
            search_bar, text="검색:", fg=FG_MUTED, bg=BG_DARK,
            font=(self.font_family, 10, "bold"),
        ).pack(side="left", padx=(0, self._s(6)))
        search_var = tk.StringVar(master=self.item_win, value="")
        search_entry = tk.Entry(
            search_bar, textvariable=search_var, bg=BG_PANEL, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief="flat", highlightthickness=1,
            highlightbackground="#3A4254", highlightcolor=ACCENT,
            font=(self.font_family, 10),
        )
        search_entry.pack(side="left", fill="x", expand=True, ipady=self._s(3))
        clear_btn = tk.Button(
            search_bar, text="×", bg=BG_PANEL, fg=FG_MUTED,
            activebackground="#2D3748", activeforeground=FG_TEXT,
            relief="flat", bd=0, padx=self._s(8), font=(self.font_family, 10, "bold"),
            command=lambda: (search_var.set(""), search_entry.focus_set()),
        )
        clear_btn.pack(side="left", padx=(self._s(4), self._s(8)))
        count_lbl = tk.Label(
            search_bar, text="", fg=FG_MUTED, bg=BG_DARK,
            font=(self.font_family, 9), anchor="e",
        )
        count_lbl.pack(side="right")

        nb = ttk.Notebook(self.item_win, style="MM.Small.TNotebook")
        nb.pack(fill="both", expand=True, padx=self._s(8), pady=self._s(6))
        cols = ("id", "name", "usable", "dmg", "ac", "cost", "special")
        col_headers = [
            ("id", "#"), ("name", "아이템명"), ("usable", "장비 가능"),
            ("dmg", "피해"), ("ac", "방어력(AC)"), ("cost", "가격(G)"), ("special", "특수 능력"),
        ]
        classify_fn = (
            classify_mm3_item if self.active_game == "mm3"
            else (classify_mm2_item if self.active_game == "mm2" else classify_mm1_item)
        )
        special_fn = (
            format_mm3_item_special if self.active_game == "mm3"
            else (format_mm2_item_special if self.active_game == "mm2" else format_mm1_item_special)
        )
        valid_items = [(it, classify_fn(it)) for it in self.items]
        valid_items = [(it, cat) for it, cat in valid_items if cat is not None]

        row_cache = {}
        search_cache = {}
        all_rows = []
        for it, cat in valid_items:
            en = it["name_en"]
            ko = self.dict_mgr.items.get(en.upper(), en)
            name_disp = f"{ko}({en})" if ko and ko != en else en
            special = special_fn(it, self.dict_mgr.spells)
            damage = it["damage"] if cat in ("한손무기", "양손무기", "원거리") else ""
            has_base_ac = cat in ("방어구", "방패")
            if self.active_game == "mm2":
                ac = it["damage"] if has_base_ac else 0
                if it.get("equip_attr") == 15:
                    ac += it.get("equip_bonus", 0)
            else:
                ac = it["extra"] if has_base_ac else 0
                if it["equip_attr"] == 60:
                    ac += it["equip_bonus"]
            vals = (it["id"], name_disp, it["usable_str"], damage, ac if has_base_ac or ac else "", it["cost"], special)
            row_cache[it["id"]] = vals
            hay = f"{it['id']} {name_disp} {cat} {it['usable_str']} {special}".lower()
            search_cache[it["id"]] = (hay, re.sub(r"\s+", "", hay))
            all_rows.append(vals)

        cell_font = tkfont.Font(root=self.item_win, family=self.font_family, size=10)
        hdr_font = tkfont.Font(root=self.item_win, family=self.font_family, size=10, weight="bold")
        pad_px = self._s(12)
        arrow_px = self._s(16)
        col_widths = {}
        for idx, (cid, htxt) in enumerate(col_headers[:-1]):
            max_w = hdr_font.measure(htxt) + arrow_px
            for rv in all_rows:
                w_val = cell_font.measure(str(rv[idx]))
                if w_val > max_w:
                    max_w = w_val
            col_widths[cid] = max_w + pad_px

        tab_records = []
        for tab_name in MM1_ITEM_TABS:
            sub_items = [it for it, _cat in valid_items] if tab_name == "전체" else [it for it, cat in valid_items if cat == tab_name]
            tab = tk.Frame(nb, bg=BG_DARK)
            nb.add(tab, text=f"{tab_name} ({len(sub_items)})")
            tree = ttk.Treeview(tab, columns=cols, show="headings", style="MM.Treeview")
            vsb = ttk.Scrollbar(tab, orient="vertical", command=tree.yview)
            tree.configure(yscrollcommand=vsb.set)
            sort_state = {"col": None, "desc": False}
            for cid, txt in col_headers:
                tree.heading(
                    cid, text=txt,
                    command=lambda c=cid, t=tree, st=sort_state: self._sort_item_tree(t, c, col_headers, st),
                )
                if cid == "special":
                    tree.column(cid, width=self._s(260), minwidth=self._s(180), stretch=True, anchor="w")
                else:
                    cw = col_widths[cid]
                    tree.column(cid, width=cw, minwidth=cw, stretch=False, anchor="w")
            tab_entries = []
            for it in sub_items:
                iid = tree.insert("", "end", values=row_cache[it["id"]])
                hay, compact_hay = search_cache[it["id"]]
                tab_entries.append((iid, hay, compact_hay))
            tab_records.append((tab, tab_name, tree, tab_entries, sort_state))
            tree.pack(side="left", fill="both", expand=True)
            vsb.pack(side="right", fill="y")

        count_lbl.config(text=f"총 {len(valid_items)}건")

        def _apply_item_filter(*_args):
            q = search_var.get().strip().lower()
            tokens = [tok for tok in q.split() if tok]
            all_matched = 0
            for tab, tab_name, tree, tab_entries, sort_state in tab_records:
                if not tree.winfo_exists():
                    continue
                if tokens:
                    matched = [
                        iid for iid, hay, compact_hay in tab_entries
                        if all(tok in hay or tok in compact_hay for tok in tokens)
                    ]
                    matched_set = set(matched)
                    hidden = [iid for iid, _h, _ch in tab_entries if iid not in matched_set]
                else:
                    matched = [iid for iid, _h, _ch in tab_entries]
                    hidden = []
                if hidden:
                    tree.detach(*hidden)
                for pos, iid in enumerate(matched):
                    tree.move(iid, "", pos)
                if sort_state["col"]:
                    self._apply_item_sort(tree, sort_state["col"], col_headers, sort_state["desc"])
                tree.yview_moveto(0)
                nb.tab(tab, text=f"{tab_name} ({len(matched)})")
                if tab_name == "전체":
                    all_matched = len(matched)
            count_lbl.config(text=f"검색 결과: {all_matched}건" if tokens else f"총 {len(valid_items)}건")

        search_var.trace_add("write", _apply_item_filter)
        search_entry.bind("<Escape>", lambda _e: (search_var.set(""), "break") if search_var.get() else None)
        self.item_win.bind("<Control-f>", lambda _e: (search_entry.focus_set(), search_entry.select_range(0, "end"), "break"))
        self._item_search_var = search_var
        self._item_search_entry = search_entry
        self._item_tab_records = tab_records

        force_focus = not getattr(self, "_restoring_popups", False)
        search_entry.focus_set()

        def _focus_search():
            if not (self.item_win and self.item_win.winfo_exists() and search_entry.winfo_exists()):
                return
            if force_focus:
                self.item_win.lift()
                try:
                    user32.SetForegroundWindow(user32.GetAncestor(self.item_win.winfo_id(), GA_ROOT))
                except Exception:
                    pass
                search_entry.focus_force()
            else:
                search_entry.focus_set()

        self.item_win.after_idle(_focus_search)

    def toggle_quests(self):
        if self.quest_win and self.quest_win.winfo_exists():
            self._close_popup("quest_window", "quest_win")
            return
        win = self.quest_win = tk.Toplevel(self.root)
        win.transient(self.root)
        win.configure(bg=BG_DARK)
        win.title(f"{self.active_game.upper()} 퀘스트 로그 (F4)")

        top = tk.Frame(win, bg=BG_PANEL, padx=self._s(8), pady=self._s(5))
        top.pack(fill="x")
        for lbl, fg in [("● 보고", "#68D391"), ("● 진행", "#63B3ED"), ("● 해제", "#F6AD55"), ("● 완료", "#718096")]:
            tk.Label(top, text=lbl, fg=fg, bg=BG_PANEL, font=(self.font_family, 9, "bold")).pack(
                side="left", padx=(0, self._s(8))
            )
        tk.Checkbutton(
            top, text="전체 보기", variable=self.quest_show_all,
            command=self._on_quest_filter_change,
            fg=FG_TEXT, bg=BG_PANEL, selectcolor=BG_DARK,
            activebackground=BG_PANEL, activeforeground=FG_TEXT,
            font=(self.font_family, 9),
        ).pack(side="right")

        self.quest_nb = ttk.Notebook(win, style="MM.Small.TNotebook")
        self.quest_nb.pack(fill="both", expand=True)
        self.quest_texts = []
        self.quest_message = None
        snap = self.state_reader.read_snapshot() if self.state_reader else None
        if snap:
            self._latest_snap = snap
        self._refresh_quests(snap)
        self._place_popup("quest_window", win, 560, 520, force=True)
        win.update_idletasks()
        dark_titlebar(win)
        self._bind_popup_tracking("quest_window", win)
        win.protocol("WM_DELETE_WINDOW", lambda: self._close_popup("quest_window", "quest_win"))
        self._last_z_key = None
        self._sync_open_popups()

    def _on_quest_filter_change(self):
        self._save_settings()
        self.quest_message = [(title, None) for title, _ in self.quest_message or []] or None
        self._refresh_quests(self._latest_snap)

    def _configure_quest_tags(self, text):
        text.tag_configure(
            "cat_hdr", font=(self.font_family, 10, "bold"),
            foreground="#E2E8F0", background="#252B3B",
            spacing1=self._s(6), spacing3=self._s(4), lmargin1=self._s(6), lmargin2=self._s(6),
        )
        text.tag_configure(
            "cat_sum", font=(self.font_family, 9),
            foreground="#9AA4B8", background="#252B3B",
        )
        text.tag_configure("badge_ready", font=(self.font_family, 9, "bold"), foreground="#111827", background="#68D391")
        text.tag_configure("badge_active", font=(self.font_family, 9, "bold"), foreground="#111827", background="#63B3ED")
        text.tag_configure("badge_warn", font=(self.font_family, 9, "bold"), foreground="#111827", background="#F6AD55")
        text.tag_configure("badge_done", font=(self.font_family, 9), foreground="#CBD5E0", background="#334155")
        text.tag_configure("badge_idle", font=(self.font_family, 9), foreground="#9AA4B8", background="#252B3B")
        text.tag_configure("q_name", font=(self.font_family, 10, "bold"), foreground="#F7FAFC", spacing1=self._s(4))
        text.tag_configure("q_name_muted", font=(self.font_family, 10), foreground="#94A3B8", spacing1=self._s(4))
        text.tag_configure(
            "q_detail", font=(self.font_family, 9), foreground="#CBD5E0",
            lmargin1=self._s(16), lmargin2=self._s(16), spacing3=self._s(3),
        )
        text.tag_configure(
            "q_detail_ready", font=(self.font_family, 9, "bold"), foreground="#9AE6B4",
            lmargin1=self._s(16), lmargin2=self._s(16), spacing3=self._s(3),
        )
        text.tag_configure(
            "q_detail_warn", font=(self.font_family, 9, "bold"), foreground="#FBD38D",
            lmargin1=self._s(16), lmargin2=self._s(16), spacing3=self._s(3),
        )
        text.tag_configure(
            "q_detail_muted", font=(self.font_family, 9), foreground="#718096",
            lmargin1=self._s(16), lmargin2=self._s(16), spacing3=self._s(3),
        )

    @staticmethod
    def _quest_view(text):
        """What a quest page shows: its lines and the index at the top edge."""
        return text.get("1.0", "end-1c").split("\n"), *map(int, text.index("@0,0").split("."))

    @staticmethod
    def _restore_quest_view(text, view):
        """Put the same line back at the top; if it changed or left the list, the first line below it that remains."""
        old, line, char = view
        if (line, char) == (1, 0):
            return
        new = text.get("1.0", "end-1c").split("\n")
        for i in range(line - 1, len(old)):
            same = [n for n, s in enumerate(new) if s == old[i]] if old[i] else []
            if same:
                near = min(same, key=lambda n: abs(n - i)) - (i - line + 1)
                line = max(0, near) + 1
                break
        # By index, not by fraction: the height of freshly inserted wrapped lines is not known yet.
        text.yview(f"{line}.{char}")

    def _render_quest_text(self, text, content, view=None):
        view = view or self._quest_view(text)
        text.configure(state="normal")
        text.delete("1.0", "end")
        if isinstance(content, str):
            text.insert("1.0", content, "q_detail")
        else:
            for s_idx, sec in enumerate(content):
                if s_idx > 0:
                    text.insert("end", "\n")
                text.insert("end", f" {sec['title']} ", "cat_hdr")
                if sec.get("summary"):
                    text.insert("end", f" ({sec['summary']}) ", "cat_sum")
                text.insert("end", "\n", "cat_hdr")
                for item in sec["items"]:
                    st = item["status"]
                    badge_tag = f"badge_{st}" if st in ("ready", "active", "warn", "done", "idle") else "badge_idle"
                    name_tag = "q_name_muted" if st in ("done", "idle") else "q_name"
                    det_tag = (
                        "q_detail_ready" if st == "ready"
                        else ("q_detail_warn" if st == "warn"
                              else ("q_detail_muted" if st in ("done", "idle") else "q_detail"))
                    )
                    text.insert("end", f" {item['badge']} ", badge_tag)
                    text.insert("end", f"  {item['name']}\n", name_tag)
                    text.insert("end", f"{item['detail']}\n", det_tag)
        text.configure(state="disabled")
        self._restore_quest_view(text, view)

    def _refresh_quests(self, snap):
        if not snap:
            tabs = [("대기", f"{self.active_game.upper()} 파티 정보를 기다리는 중입니다.")]
        elif not snap["party"]:
            tabs = [("파티 없음", "파티를 구성하면 퀘스트 기록이 표시됩니다.")]
        else:
            owned = party_item_ids(snap["party"])
            show_all = bool(self.quest_show_all.get())
            if self.active_game in ("mm2", "mm3"):
                item_names_ko = {
                    it["id"]: self.dict_mgr.items.get(it["name_en"].upper(), it["name_en"])
                    for it in self.items
                }
                q_fn = build_mm3_quest_sections if self.active_game == "mm3" else build_mm2_quest_sections
                tabs = [
                    (f"{i}. {m['name']}", q_fn(m, snap, owned, show_all=show_all, item_names_ko=item_names_ko))
                    for i, m in enumerate(snap["party"], 1)
                ]
            else:
                tabs = [
                    (f"{i}. {m['name']}", build_quest_sections(m, snap, owned, show_all=show_all))
                    for i, m in enumerate(snap["party"], 1)
                ]
            tabs = [
                (title, visible_quest_sections(secs, show_all) or "표시할 퀘스트가 없습니다. '전체 보기'를 켜면 모두 표시됩니다.")
                for title, secs in tabs
            ]
        if tabs == self.quest_message:
            return
        if [t[0] for t in tabs] != [t[0] for t in self.quest_message or []]:
            if self.quest_texts:  # kept by character name, also while the party cannot be read for a moment
                names = [t[0].split(". ", 1)[-1] for t in self.quest_message]
                self._quest_views.update(zip(names, map(self._quest_view, self.quest_texts)))
                if len(names) > 1 or names[0] not in ("대기", "파티 없음"):
                    self._quest_tab = names[self.quest_nb.index("current")]
            for tab in self.quest_nb.tabs():
                self.quest_nb.forget(tab)
            self.quest_texts = []
            for title, _ in tabs:
                frame = tk.Frame(self.quest_nb, bg=BG_DARK)
                text = tk.Text(
                    frame, wrap="word", bg=BG_DARK, fg=FG_TEXT,
                    font=(self.font_family, 10), padx=self._s(10),
                    pady=self._s(8), relief="flat", cursor="arrow",
                )
                self._configure_quest_tags(text)
                scroll = ttk.Scrollbar(frame, command=text.yview)
                scroll.pack(side="right", fill="y")
                text.configure(yscrollcommand=scroll.set)
                text.pack(fill="both", expand=True)
                self.quest_nb.add(frame, text=title)
                self.quest_texts.append(text)
            names = [t[0].split(". ", 1)[-1] for t in tabs]
            self.quest_nb.select(names.index(self._quest_tab) if self._quest_tab in names else 0)
            for text, name, (_, body) in zip(self.quest_texts, names, tabs):
                self._render_quest_text(text, body, self._quest_views.get(name))
            self.quest_message = tabs
            return
        prev_map = {t[0]: t[1] for t in (self.quest_message or [])}
        for text, (title, body) in zip(self.quest_texts, tabs):
            if prev_map.get(title) != body or not text.get("1.0", "end-1c"):
                self._render_quest_text(text, body)
        self.quest_message = tabs

    # ---------------- F8: Dev Dump ----------------
    def _dev_dump(self):
        if RELEASE or not self.hook.is_alive():
            return
        dump_dir = os.path.join(project_dir(), "reference", "dumps")
        os.makedirs(dump_dir, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        ram = self.hook.read_bytes(0, 0xA0000)
        if ram:
            with open(os.path.join(dump_dir, f"mm1_ram_{ts}.bin"), "wb") as f:
                f.write(ram)
        if self.state_reader:
            snap = self.state_reader.read_snapshot()
            if snap:
                mode, raw_buf, grid, _ = self.extractor.read_screen(
                    self.hook, snap["scr_seg"], snap["scrb_seg"]
                )
                if raw_buf:
                    with open(os.path.join(dump_dir, f"mm1_vram_{mode}_{ts}.bin"), "wb") as f:
                        f.write(raw_buf)
                if grid:
                    with open(os.path.join(dump_dir, f"mm1_grid_{ts}.txt"), "w", encoding="utf-8") as f:
                        f.write("\n".join(grid) + "\n")
        try:
            ctypes.windll.user32.MessageBeep(0)
        except Exception:
            pass

    def _on_close(self):
        self._flush_open_popups_geometry()
        self._save_settings()
        self._save_explored()
        if self._dosbox_mute_applied and self._dosbox_mute_applied[1]:
            set_process_audio_mute(self._dosbox_mute_applied[0], False)
        self.midi_player.close()
        self._stop_overlay()
        self.hook.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    MMCompanionApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
