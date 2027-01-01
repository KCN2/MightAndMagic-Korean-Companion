"""
mm2_extractor.py - VGA Mode 13h (MCGA 320x200x8bpp) & EGA Mode 0Dh 40x25 Screen Extractor for MM2.
"""

import heapq
import itertools
import json
import os
import re
import time

from mm_build_flags import RELEASE
from mm_dict import DictionaryManager, compact_hash, resource_path, text_hash
from mm1_extractor import (
    CGA_PALETTE,
    COMBAT_FAVORABLE_FG,
    COMBAT_UNFAVORABLE_FG,
    EGA_PALETTE,
    EGA_RGB,
    FRAME_CHAR,
    INCAP_FG,
    MM1ScreenExtractor, apply_layout_alignment, match_paragraphs,
    UNKNOWN_CHAR,
    _ALPHA_NAME_RE,
    _HOTKEY_PREFIX_RE,
    _MENU_LEADER_RE,
    _PROMPT_YN_RE,
    _SINGLE_KEY_PREFIX_RE,
    _SPLIT_SLOT_ITEM_PRICE_RE,
    _SPLIT_TWO_HOTKEYS_RE,
    _compartment_bounds,
    _is_frame_glyph,
    _is_underline_anchored,
    _should_render_untranslated,
    _single_box_bounds,
)

_MCGA_SPLIT_RE = re.compile(r"\s{2,}")
_MM2_PARTY_LIST_RE = re.compile(r"[*+]?([1-8])\)\s*([A-Za-z0-9' -]{2,14})")
_MM2_FORMATION_SLOT_RE = re.compile(r"^[+* \-]*([1-8])$")
_MM2_SLOT_NAME_RE = re.compile(r"^([*+-]?)([1-8])\)\s*(.+)$")
_MM2_NUM_NAME_RE = re.compile(r"^([*+-]?)([1-8])\s+(.+)$")
_MM2_ALPHA_NAME_RE = re.compile(r"^@?([A-F])\)\s*(.+)$")
_MM2_PROMPT_YN_RE = re.compile(r"^(.+?)\s*\(Y/N\)\??$", re.I)
_MM2_SLOT_ITEM_PRICE_RE = re.compile(r"^([A-F1-8]\)(?:-|\s*)(.+?))(\s+)(\d{1,5}K?|-{2,4})$", re.I)
_MM2_SPLIT_COND_RE = re.compile(r"^(.+?)(\s+)(COND\s*=\s*.+)$", re.I)
_MM2_SPLIT_ROSTER_CLS_RE = re.compile(
    r"^([A-X]-\s+.+?)(\s+)([KPACSRNB]/\d{1,3}|Kni|Pal|Arc|Cle|Sor|Rob|Nin|Bar)$"
)
_MM2_SPLIT_PARTY_HP_RE = re.compile(
    r"^([*+-]?[1-8]\)\s+.+?)(\s+)(/\d{1,4}|/\+{3}|Good|Hurt|Siln|Weak|Afrd|Aslp|Held|Mdls|Enca|Pois|Dise|Para|Curs|Dead|Ston|Erad|Uncn|Uncon)$",
    re.I,
)
_MM2_SPLIT_PROTECT_VAL_RE = re.compile(
    r"^(Magic|Forces|Light)(\s+)(\d{1,3}%|\(?\s*\d{1,3}\s*\))$",
    re.I,
)
_MM2_ARROW_LABEL_RE = re.compile(
    r"^[↑↓←→$<>]\s+(Forward|Move Back|Turn Left|Turn Rght)$",
    re.I,
)
_MM2_BOX_KV_RE = re.compile(
    r"^(Day|Year|Face|Gold|Gems|Food|Cost|HP|SP|AC|SL|Lvl|Age|Exp)=\s*\S+$",
    re.I,
)
_MM2_BATTLES_ROW_RE = re.compile(r"^Battles:\s+\d+\s+won\s*/\s*\d+\s+lost\.?$", re.I)
_MM2_SPLIT_CREATE_STAT_RE = re.compile(
    r"^([A-G]\s*-\s*(?:Might|Intellect|Personality|Endurance|Speed|Accuracy|Luck)\.+?=)(\s+)(\d{1,3})$",
    re.I,
)
_MM2_SPLIT_RES_NUM_RE = re.compile(
    r"^((?:Magic|Energy|Fire|Sleep|Electricity|Poison|Cold|Acid)\s*-+)(\s+)(\d{1,3}%?)$",
    re.I,
)
_MM2_SPLIT_CTRL_SLASH_RE = re.compile(
    r"^([12]\)\s*(?:Sounds|Walk Beep)\s*/)(\s+)(ON|OFF)$",
    re.I,
)
_MM2_SPLIT_NUM_DASH_CLS_RE = re.compile(
    r"^([1-8])(\s+)(-\s+(?:Knight|Paladin|Archer|Cleric|Sorcerer|Robber|Ninja|Barbarian))$",
    re.I,
)
_MM2_SPLIT_OPTIONS_HOTKEY_RE = re.compile(
    r"^(Options for:)(\s+)([A-Z]-[A-Za-z]+.*)$",
    re.I,
)
_MM2_FIELD_RE = re.compile(r"[A-Z][A-Za-z]{1,3}=\d+")
_MM2_SPLIT_SPELLBOOK_LVL_RE = re.compile(
    r"^(Lvl)(\s+)(1\s+2\s+3(?:\s+\d)+)$",
    re.I,
)
_MM2_QUICKREF_TOP_HP_RE = re.compile(r"^(\s*[1-8]\)\s+.+?)(\s+)(\d{1,5})\s*$")
_MM2_LEADER_CREATE_RE = re.compile(
    r"^([A-G])\s*-\s*(Might|Intellect|Personality|Endurance|Speed|Accuracy|Luck)\.+=$",
    re.I,
)
_MM2_LEADER_RES_RE = re.compile(
    r"^(Magic|Energy|Fire|Sleep|Electricity|Poison|Cold|Acid)\s*-+$",
    re.I,
)
_MM2_LEADER_CTRL_RE = re.compile(
    r"^([12])\)\s*(Sounds|Walk Beep)\s*/$",
    re.I,
)
_MM2_CTRL_CHOICES_RE = re.compile(r"(?:(ON)(/)(OFF)|(4\) Delay) " + "".join(f"({n})" for n in range(10)) + ")")
# "3) Mace +2", "A) Torch" or "Sir Felgar found Mace +2"
_MM2_ITEM_LINE_RE = re.compile(
    r"(?:(?P<who>.+) found |(?P<slot>[1-6A-F])\) ?)(?P<item>.+?)(?: *\+(?P<bonus>\d+))?\s*$")
_MM2_PROF_EQ_COL_RE = re.compile(r"^(Class|Race|Align|Sex)=\s*(.*)$", re.I)
_MM2_DASH_WORD_RE = re.compile(r"^-\s+([A-Za-z][A-Za-z -]*)$")
_MM2_NUM_DASH_WORD_RE = re.compile(r"^([1-8])\s*-\s*([A-Za-z][A-Za-z -]*)$")
_MM2_STAR_WRAP_RE = re.compile(r"^(\*{1,3})\s*(.+?)\s*(\*{1,3})$")
_MM2_SINGLE_KEY_PREFIX_RE = re.compile(r"^([A-Z#])\s+([A-Za-z][A-Za-z\s]{2,})$")

_MM2_CREATE_STAT_KO = {
    "MIGHT": "힘", "INTELLECT": "지능", "PERSONALITY": "신앙",
    "ENDURANCE": "체질", "SPEED": "속도", "ACCURACY": "명중", "LUCK": "행운",
}
_MM2_RES_ELEM_KO = {
    "MAGIC": "마법", "ENERGY": "에너지", "FIRE": "화염", "SLEEP": "수면",
    "ELECTRICITY": "전기", "POISON": "독", "COLD": "냉기", "ACID": "산성",
}

_MM2_POPUP_FRAME_FG = "#5555FF"
_MM2_ENCOUNTER_FRAME_FG = "#FFFF55"
_MM2_POPUP_BG = "#0000AA"
_MM2_COMMAND_RE = re.compile(r"(?<!\S)[A-Z]-[A-Z][a-z]+(?!\S)")
# 'A) Skeleton....../Hurt': dots pad the name so every status sits in the same column.
_MM2_WOUNDED_RE = re.compile(r"([A-Z]\)\s*)([^/]+?)\.*/\s*([A-Za-z]+)")

_MM2_DEATH_VERBS = (
    "GOES DOWN", "DIES", "IS KILLED", "IS ERADICATED",
    "TURNS TO STONE", "COLLAPSES", "IS ASSASSINATED", "IS DISINTEGRATED",
)
_MM2_AFFLICT_VERBS = (
    "FALLS ASLEEP", "IS CURSED", "IS AGED", "IS POISONED", "IS DISEASED",
    "IS SILENCED", "IS PARALYZED", "IS WEAKENED", "IS FRIGHTENED", "IS SLEPT",
    "IS HELD", "IS MINDLESS", "IS ENCASED", "LOST GOLD", "LOST GEMS",
    "LOST FOOD", "LOST ALL ", "LOST ITEM", "LOST BACKPACK", "LOST VALUABLES",
    "LOST STATISTICS", "LOST LEVEL", "LOST EXPERIENCE", "LOST SPELL POINTS",
    "ITEMS SCRAMBLED",
)
_MM2_HIT_RE = re.compile(r"^(?:\d+\s+TIMES?\s+(?:AND\s+)?)?HIT(?:\s+\d+\s+TIMES?)?\s+FOR\s+\d+\s+PTS?\.?!?$" )
_MM2_MISS_RE = re.compile(r"^(?:ONCE|\d+\s+TIMES?)\s+(?:AND\s+)?MISS(?:ED|ES)!?$")
_MM2_TAKES_DMG_RE = re.compile(r"^(.+?)\s+(?:RESISTED AND\s+)?TAKES\s+\d+\s+(?:POINTS?(?:\s+OF\s+DAMAGE)?|PTS?\.?)!?$")
_MM2_NEUTRAL_RE = re.compile(
    r"^(.+?)\s+(?:ATTACKS|FIGHTS|CHARGES|BATTLES|THRUSTS AT|SLASHES AT|STRIKES AT|"
    r"ENGAGES|BACK STABS|CRITICALS|SHOOTS|CASTS(?:\s+A\s+SPELL:)?|BREATHES|"
    r"SPRAYS POISON|SPRAYS ACID|GAZES|EXPLODES|DRAINS|VAPORIZES VALUABLES|"
    r"JUGGLES PARTY|FRENZIES|SWARMS|ADVANCES!|WAITS FOR OPENING!|ADDS FRIENDS!)(?:\s|$)"
)


_MCGA_BG_PALETTE = (
    "#000000", "#0000AA", "#00AA00", "#00AAAA",
    "#AA0000", "#AA00AA", "#AA5500", "#AAAAAA",
    "#555555", "#5555FF", "#55FF55", "#55FFFF",
    "#FF5555", "#FF55FF", "#FFFF55", "#FFFFFF",
)


class MM2ScreenExtractor:
    """Decodes 40x25 character grids from MM2 MCGA (Mode 13h) or EGA/CGA framebuffers."""

    def __init__(self, dict_mgr=None):
        self.dict = dict_mgr or DictionaryManager("mm2")
        self._logged_untranslated = set()
        self.glyphs = {}
        self._glyphs_bytes = {}
        self._frame_bytes = set()
        self._load_glyphs()
        self.vga_base = None
        self.vga_layout = "mcga"
        self._last_scan_ts = 0.0
        self._last_raw_buf = None
        self._last_decoded = None
        self._vga_bad_streak = 0
        self._vga_no_text_since = None
        self._vga_confirmed = False
        self._last_inverted = None
        self._last_bg_colors = None
        self._last_on_graphic = None
        self._last_alt_chars = None
        self._vp_white = {}  # row -> (decoded text, white pixels of each cell as an int)
        self._vp_wall_cache = (None, None)
        self.last_encounter_portrait = None
        self.portrait_cache = {}

    def _load_glyphs(self):
        path = resource_path("mm2_glyphs.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.glyphs = data.get("glyphs", {})
            self._glyphs_bytes = {bytes.fromhex(k): v for k, v in self.glyphs.items()}
            self._glyph_popcounts = {
                k: sum(bin(b).count("1") for b in k)
                for k, v in self._glyphs_bytes.items()
                if v != " "
            }
            self._glyph_ints = [(int.from_bytes(k, "big"), self._glyph_popcounts[k], v)
                                for k, v in self._glyphs_bytes.items() if v not in " {|}~"]
            self._frame_bytes = {bytes.fromhex(k) for k in data.get("frame_glyphs", [])}
            self._glyph_subsets = {}
            for gb_big, ch_big in self._glyphs_bytes.items():
                if not ch_big.isalnum():
                    continue
                subs = [
                    (self._glyph_popcounts.get(gb_big, 0) - self._glyph_popcounts.get(gb_sub, 0), ch_sub)
                    for gb_sub, ch_sub in self._glyphs_bytes.items()
                    if ch_sub != ch_big and ch_sub.isalnum()
                    and 0 < (self._glyph_popcounts.get(gb_big, 0) - self._glyph_popcounts.get(gb_sub, 0)) <= 4
                    and all((gb_big[y] & gb_sub[y]) == gb_sub[y] for y in range(8))
                ]
                if subs:
                    subs.sort()
                    self._glyph_subsets[ch_big] = (ch_big, *(c for _, c in subs[:2]))
        else:
            self._glyph_popcounts = {}
            self._glyph_ints = []
            self._glyph_subsets = {}

    def reset(self):
        self.vga_base = None
        self.vga_layout = "mcga"
        self._last_scan_ts = 0.0
        self._last_raw_buf = None
        self._last_decoded = None
        self._vga_bad_streak = 0
        self._vga_no_text_since = None
        self._vga_confirmed = False
        self._last_on_graphic = None
        self._last_alt_chars = None

    def decode_cell_glyph(self, rows8):
        """Return (char_or_sentinel, is_known_text, is_inverted)."""
        if not any(rows8):
            return (" ", True, False)
        if all(r == 0xFF for r in rows8):
            return (FRAME_CHAR, False, False)

        key = bytes(rows8)
        if key in self._frame_bytes:
            return (FRAME_CHAR, False, False)

        ch = self._glyphs_bytes.get(key)
        if ch is not None:
            return (ch, True, False)

        inv_key = bytes(b ^ 0xFF for b in rows8)
        inv_ch = self._glyphs_bytes.get(inv_key)
        if inv_ch is not None and inv_ch != " ":
            return (inv_ch, True, True)

        if _is_frame_glyph(rows8):
            return (FRAME_CHAR, False, False)
        return (UNKNOWN_CHAR, False, False)

    @staticmethod
    def _mcga_color_hex(idx):
        if 0 <= idx < len(EGA_PALETTE):
            return EGA_PALETTE[idx] if idx != 0 else "#FFFFFF"
        return "#FFFFFF"

    def _superset_glyph_candidates(self, mask8, pop, max_diff, min_glyph_pop=10):
        """Return [(diff, -popcount, ch)] for glyphs strictly contained in mask8."""
        cands = []
        for gb, ch_g in self._glyphs_bytes.items():
            if ch_g in (" ", "{", "|", "}", "~"):
                continue
            p_g = self._glyph_popcounts.get(gb, 0)
            diff = pop - p_g
            if (p_g >= min_glyph_pop and 0 < diff <= max_diff) or (5 <= p_g < min_glyph_pop and 0 < diff <= 3):
                if all((mask8[y] & gb[y]) == gb[y] for y in range(8)):
                    cands.append((diff, -p_g, ch_g))
        cands.sort()
        return cands

    def _recover_graphic_row(self, row, r_chars, r_cols, r_bgs, r_inv, r_graphic, r_alts, row_mask, row_pop, fg_hex="#FFFFFF"):
        """Recover 3D-viewport text cells touching bright background pixels + transparent spaces."""
        def _is_text(c):
            return 0 <= c < 40 and r_graphic[c] and r_chars[c] not in (" ", UNKNOWN_CHAR, FRAME_CHAR)

        def _apply(c, cands):
            best_diff = cands[0][0]
            r_chars[c] = cands[0][2]
            r_inv[c] = False
            r_cols[c] = fg_hex
            if r_bgs is not None:
                r_bgs[c] = "#000000"
            r_graphic[c] = True
            alts = []
            for d_val, _np, ch_c in cands:
                if d_val <= best_diff + 4 and ch_c not in alts:
                    alts.append(ch_c)
                    if len(alts) >= 3:
                        break
            if len(alts) > 1:
                r_alts[c] = tuple(alts)

        # Seed check: if every letter of a viewport sign touches 1..6 bright pixels, recover tight seeds.
        if not any(r_graphic) and 1 <= row <= 15:
            seeds = []
            for col in range(1, 27):
                if r_chars[col] == UNKNOWN_CHAR and row_mask[col] is not None:
                    cands = self._superset_glyph_candidates(row_mask[col], row_pop[col], max_diff=6, min_glyph_pop=12)
                    if cands and (cands[0][2].isalnum() or cands[0][2] in "-'"):
                        seeds.append((col, cands))
            if len(seeds) >= 3 and any(seeds[k + 1][0] - seeds[k][0] <= 2 for k in range(len(seeds) - 1)):
                for col, cands in seeds:
                    _apply(col, cands)

        if not any(r_graphic):
            return

        # Pass 1: iterative outward expansion from recovered graphic text cells (max_diff=8).
        changed = True
        while changed:
            changed = False
            for col in range(40):
                if r_chars[col] != UNKNOWN_CHAR or row_mask[col] is None:
                    continue
                if any(_is_text(nb) for nb in (col - 2, col - 1, col + 1, col + 2)):
                    cands = self._superset_glyph_candidates(row_mask[col], row_pop[col], max_diff=8, min_glyph_pop=10)
                    if cands:
                        _apply(col, cands)
                        changed = True

        # Pass 2: interior high-noise gap recovery (flanked on both sides within distance 2, max_diff=16).
        for col in range(40):
            if r_chars[col] != UNKNOWN_CHAR or row_mask[col] is None:
                continue
            has_left = any(_is_text(col - d) for d in (1, 2))
            has_right = any(_is_text(col + d) for d in (1, 2))
            if has_left and has_right:
                cands = self._superset_glyph_candidates(row_mask[col], row_pop[col], max_diff=16, min_glyph_pop=10)
                if cands:
                    _apply(col, cands)

        # Pass 3: transparent inter-word space recovery (e.g. 'Gateway\ufffdTemple' -> 'Gateway Temple').
        col = 1
        while col < 39:
            if r_chars[col] == UNKNOWN_CHAR:
                c1 = col
                while c1 + 1 < 39 and r_chars[c1 + 1] == UNKNOWN_CHAR:
                    c1 += 1
                if (c1 - col + 1) <= 2 and _is_text(col - 1) and _is_text(c1 + 1):
                    for cc in range(col, c1 + 1):
                        r_chars[cc] = " "
                        if r_bgs is not None:
                            r_bgs[cc] = "#000000"
                        r_graphic[cc] = True
                col = c1 + 1
            else:
                col += 1

    def decode_mcga(self, buf):
        """Decode 64,000-byte VGA Mode 13h (320x200x8bpp) linear framebuffer -> (grid, colors)."""
        if not buf or len(buf) < 64000:
            return None, None
        grid = []
        colors = []
        bg_colors = []
        inverted_grid = []
        on_graphic_grid = []
        alt_chars_grid = []
        for row in range(25):
            r_chars = []
            r_cols = []
            r_bgs = []
            r_inv = []
            r_graphic = []
            r_alts = [None] * 40
            row_mask15 = [None] * 40
            row_pop15 = [0] * 40
            white = [0] * 40
            gfx_fg_counts = {}
            base_y = row * 8
            for col in range(40):
                base_x = col * 8
                # Sample pixels in the 8x8 cell
                counts = {}
                for y in range(8):
                    off = (base_y + y) * 320 + base_x
                    for x in range(8):
                        px = buf[off + x]
                        counts[px] = counts.get(px, 0) + 1
                if len(counts) == 1:
                    only_px = next(iter(counts))
                    r_chars.append(" ")
                    r_cols.append("#FFFFFF")
                    r_bgs.append(_MCGA_BG_PALETTE[only_px] if 0 <= only_px < 16 else "#000000")
                    r_inv.append(False)
                    r_graphic.append(False)
                    continue

                # Step A: Try black (color 0) background first so wide white glyphs (M, N, B, D, R)
                # that fill >50% of the 8x8 cell are never misread as inverted white boxes.
                ch, _known, is_inv = UNKNOWN_CHAR, False, False
                fg_counts = {}
                cell_bg_px = 0
                is_graphic = False
                if 0 in counts:
                    mask0 = bytearray(8)
                    fg0 = {}
                    for y in range(8):
                        off = (base_y + y) * 320 + base_x
                        m = 0
                        for x in range(8):
                            px = buf[off + x]
                            if px != 0:
                                m |= 0x80 >> x
                                fg0[px] = fg0.get(px, 0) + 1
                        mask0[y] = m
                    ch0, k0, inv0 = self.decode_cell_glyph(mask0)
                    if k0:
                        ch, _known, is_inv, fg_counts = ch0, True, inv0, fg0
                        cell_bg_px = 0

                # Step B: Two-color non-black panels (e.g. blue popup boxes or highlight bars).
                # Restrict to len(counts) == 2 so 3+ color 3D cells never merge background textures.
                if not _known and len(counts) == 2:
                    edge_counts = {}
                    for ex, ey in ((0, 7), (7, 7), (0, 0), (7, 0), (3, 7), (4, 7)):
                        ep = buf[(base_y + ey) * 320 + base_x + ex]
                        edge_counts[ep] = edge_counts.get(ep, 0) + 1
                    cands = [max(edge_counts, key=edge_counts.get)]
                    max_px = max(counts, key=counts.get)
                    if max_px not in cands:
                        cands.append(max_px)
                    for bg_px in cands:
                        mask = bytearray(8)
                        fg_m = {}
                        for y in range(8):
                            off = (base_y + y) * 320 + base_x
                            m = 0
                            for x in range(8):
                                px = buf[off + x]
                                if px != bg_px:
                                    m |= 0x80 >> x
                                    fg_m[px] = fg_m.get(px, 0) + 1
                            mask[y] = m
                        ch_c, k_c, inv_c = self.decode_cell_glyph(mask)
                        if k_c and not inv_c:
                            ch, _known, is_inv, fg_counts, cell_bg_px = ch_c, True, False, fg_m, bg_px
                            dom_fg_m = max(fg_m, key=fg_m.get) if fg_m else 15
                            if bg_px in (7, 10, 11, 14, 15) and dom_fg_m in (0, 1, 4, 8):
                                is_inv = True
                            break
                        if not _known and bg_px == cands[-1]:
                            ch, _known, is_inv, fg_counts, cell_bg_px = ch_c, k_c, inv_c, fg_m, bg_px
                            dom_fg_m = max(fg_m, key=fg_m.get) if fg_m else 15
                            if _known and not is_inv and bg_px in (7, 10, 11, 14, 15) and dom_fg_m in (0, 1, 4, 8):
                                is_inv = True
                    if _known and not is_inv and cell_bg_px not in (0, 1):
                        is_graphic = True
                        cell_bg_px = 0

                # Step C: Transparent single-foreground-color bitmask on multi-color 3D cells.
                if not _known:
                    for fg_c in (15, 14, 11, 10, 13, 12, 7):
                        cnt_fg = counts.get(fg_c, 0)
                        if not (2 <= cnt_fg <= 52):
                            continue
                        mask_fg = bytearray(8)
                        for y in range(8):
                            off = (base_y + y) * 320 + base_x
                            m = 0
                            for x in range(8):
                                if buf[off + x] == fg_c:
                                    m |= 0x80 >> x
                            mask_fg[y] = m
                        ch_fg = self._glyphs_bytes.get(bytes(mask_fg))
                        if ch_fg is not None and ch_fg != " ":
                            ch = ch_fg
                            _known = True
                            is_inv = False
                            fg_counts = {fg_c: cnt_fg}
                            cell_bg_px = 0
                            is_graphic = True
                            gfx_fg_counts[fg_c] = gfx_fg_counts.get(fg_c, 0) + 1
                            if ch in self._glyph_subsets:
                                r_alts[col] = self._glyph_subsets[ch]
                            break

                # Save px == 15 bitmask for Step D cloud/stone-overlap superset recovery.
                if counts.get(15, 0):
                    m15 = bytearray(8)
                    for y in range(8):
                        off = (base_y + y) * 320 + base_x
                        m = 0
                        for x in range(8):
                            if buf[off + x] == 15:
                                m |= 0x80 >> x
                        m15[y] = m
                    white[col] = int.from_bytes(m15, "big")
                    if ch == UNKNOWN_CHAR and 5 <= counts[15] <= 54:
                        row_mask15[col] = bytes(m15)
                        row_pop15[col] = counts[15]

                dom_fg = max(fg_counts, key=fg_counts.get) if fg_counts else 15
                r_chars.append(ch)
                r_inv.append(is_inv)
                r_cols.append(self._mcga_color_hex(dom_fg))
                r_bgs.append(_MCGA_BG_PALETTE[cell_bg_px] if 0 <= cell_bg_px < 16 else "#000000")
                r_graphic.append(is_graphic)

            # Step D: Row post-pass for transparent 3D text (superset recovery + inter-word spaces).
            dom_gfx_fg = max(gfx_fg_counts, key=gfx_fg_counts.get) if gfx_fg_counts else 15
            if dom_gfx_fg != 15:
                row_mask_fg = [None] * 40
                row_pop_fg = [0] * 40
                for col in range(40):
                    if r_chars[col] == UNKNOWN_CHAR:
                        bx = col * 8
                        mfg = bytearray(8)
                        cnt_f = 0
                        for y in range(8):
                            off = (base_y + y) * 320 + bx
                            m = 0
                            for x in range(8):
                                if buf[off + x] == dom_gfx_fg:
                                    m |= 0x80 >> x
                                    cnt_f += 1
                            mfg[y] = m
                        if 5 <= cnt_f <= 54:
                            row_mask_fg[col] = bytes(mfg)
                            row_pop_fg[col] = cnt_f
                self._recover_graphic_row(
                    row, r_chars, r_cols, r_bgs, r_inv, r_graphic, r_alts,
                    row_mask_fg, row_pop_fg, fg_hex=self._mcga_color_hex(dom_gfx_fg),
                )
            else:
                self._recover_graphic_row(
                    row, r_chars, r_cols, r_bgs, r_inv, r_graphic, r_alts,
                    row_mask15, row_pop15, fg_hex="#FFFFFF",
                )

            grid.append("".join(r_chars))
            self._vp_white[row] = (grid[-1].replace("{", FRAME_CHAR).replace("|", FRAME_CHAR), white)
            colors.append(r_cols)
            bg_colors.append(r_bgs)
            inverted_grid.append(r_inv)
            on_graphic_grid.append(r_graphic)
            alt_chars_grid.append(r_alts)
        self._last_inverted = inverted_grid
        self._last_bg_colors = bg_colors
        self._last_on_graphic = on_graphic_grid
        self._last_alt_chars = alt_chars_grid
        return grid, colors

    def _decode_ega_cells(self, get_planes_fn):
        grid = []
        colors = []
        inverted_grid = []
        on_graphic_grid = []
        alt_chars_grid = []
        for row in range(25):
            r_chars = []
            r_cols = []
            r_inv = []
            r_graphic = []
            r_alts = [None] * 40
            row_mask15 = [None] * 40
            row_pop15 = [0] * 40
            white = [0] * 40
            base_y = row * 8
            for col in range(40):
                mask = bytearray(8)
                mask15 = bytearray(8)
                planes_rows = []
                nonzero = False
                same_planes = True
                for y in range(8):
                    p0, p1, p2, p3 = get_planes_fn(base_y + y, col)
                    m = p0 | p1 | p2 | p3
                    mask[y] = m
                    mask15[y] = p0 & p1 & p2 & p3
                    if m:
                        nonzero = True
                        if same_planes and not (p0 == p1 == p2 == p3):
                            same_planes = False
                    planes_rows.append((p0, p1, p2, p3))
                if not nonzero:
                    r_chars.append(" ")
                    r_inv.append(False)
                    r_cols.append("#FFFFFF")
                    r_graphic.append(False)
                    continue
                ch, _known, is_inv = self.decode_cell_glyph(mask)
                is_graphic = False
                if not _known and not same_planes:
                    ch15 = self._glyphs_bytes.get(bytes(mask15))
                    if ch15 is not None and ch15 != " ":
                        ch = ch15
                        _known = True
                        is_inv = False
                        is_graphic = True
                if not same_planes:
                    white[col] = int.from_bytes(mask15, "big")
                if ch == UNKNOWN_CHAR and not same_planes:
                    p15 = sum(bin(b).count("1") for b in mask15)
                    if 5 <= p15 <= 54:
                        row_mask15[col] = bytes(mask15)
                        row_pop15[col] = p15
                r_chars.append(ch)
                r_inv.append(is_inv)
                r_graphic.append(is_graphic)
                if same_planes or is_graphic:
                    r_cols.append("#FFFFFF")
                else:
                    color_counts = [0] * 16
                    for y in range(8):
                        m = mask[y]
                        if m:
                            p0, p1, p2, p3 = planes_rows[y]
                            for bit in range(8):
                                sh = 7 - bit
                                c = ((p0 >> sh) & 1) | (((p1 >> sh) & 1) << 1) | (((p2 >> sh) & 1) << 2) | (((p3 >> sh) & 1) << 3)
                                if c:
                                    color_counts[c] += 1
                    dom = max(range(1, 16), key=lambda c: color_counts[c]) if any(color_counts[1:]) else 15
                    r_cols.append(EGA_PALETTE[dom])
            self._recover_graphic_row(
                row, r_chars, r_cols, None, r_inv, r_graphic, r_alts,
                row_mask15, row_pop15, fg_hex="#FFFFFF",
            )
            grid.append("".join(r_chars))
            self._vp_white[row] = (grid[-1].replace("{", FRAME_CHAR).replace("|", FRAME_CHAR), white)
            colors.append(r_cols)
            inverted_grid.append(r_inv)
            on_graphic_grid.append(r_graphic)
            alt_chars_grid.append(r_alts)
        self._last_inverted = inverted_grid
        self._last_on_graphic = on_graphic_grid
        self._last_alt_chars = alt_chars_grid
        return grid, colors

    def decode_ega_interleaved(self, buf):
        if not buf or len(buf) < 32000:
            return None, None
        return self._decode_ega_cells(lambda sy, c: (
            buf[(sy * 40 + c) * 4], buf[(sy * 40 + c) * 4 + 1],
            buf[(sy * 40 + c) * 4 + 2], buf[(sy * 40 + c) * 4 + 3],
        ))

    def decode_ega_planar64k(self, buf):
        if not buf or len(buf) < 0x30000 + 8000:
            return None, None
        return self._decode_ega_cells(lambda sy, c: (
            buf[sy * 40 + c], buf[sy * 40 + c + 0x10000],
            buf[sy * 40 + c + 0x20000], buf[sy * 40 + c + 0x30000],
        ))

    def _score_mcga_candidate(self, buf, full=False):
        if not buf or len(buf) < 64000:
            return 0
        text_hits = 0
        rows_with_hits = 0
        unknown = 0
        # Fast sample every 2nd row if not full
        row_iter = range(25) if full else range(0, 25, 2)
        for row in row_iter:
            row_hits = 0
            base_y = row * 8
            for col in range(40):
                base_x = col * 8
                px0 = buf[base_y * 320 + base_x]
                same = True
                for y in range(8):
                    off = (base_y + y) * 320 + base_x
                    for x in range(8):
                        if buf[off + x] != px0:
                            same = False
                            break
                    if not same:
                        break
                if same:
                    continue
                mask = bytearray(8)
                for y in range(8):
                    off = (base_y + y) * 320 + base_x
                    m = 0
                    for x in range(8):
                        if buf[off + x] != px0:
                            m |= 0x80 >> x
                    mask[y] = m
                ch, known, _inv = self.decode_cell_glyph(mask)
                if known and ch != " ":
                    row_hits += 1
                elif full and ch == UNKNOWN_CHAR:
                    unknown += 1
            if row_hits >= 2:
                rows_with_hits += 1
                text_hits += row_hits
        if (rows_with_hits < 2 and text_hits < 10) or text_hits < 6:
            return 0
        return max(0, text_hits * 3 - unknown) if full else text_hits

    def _score_ega_candidate(self, buf, layout="interleaved", full=False):
        need = 32000 if layout == "interleaved" else (0x30000 + 8000)
        if not buf or len(buf) < need:
            return 0
        text_hits = 0
        unknown = 0
        rows_with_hits = 0
        for row in range(25):
            row_hits = 0
            base_y = row * 8
            for col in range(40):
                mask = bytearray(8)
                nonzero = False
                for y in range(8):
                    if layout == "interleaved":
                        idx = ((base_y + y) * 40 + col) * 4
                        m = buf[idx] | buf[idx + 1] | buf[idx + 2] | buf[idx + 3]
                    else:
                        idx = (base_y + y) * 40 + col
                        m = buf[idx] | buf[idx + 0x10000] | buf[idx + 0x20000] | buf[idx + 0x30000]
                    mask[y] = m
                    if m:
                        nonzero = True
                if not nonzero:
                    continue
                ch, known, _inv = self.decode_cell_glyph(mask)
                if known and ch != " ":
                    row_hits += 1
                elif full and ch == UNKNOWN_CHAR:
                    unknown += 1
            if row_hits >= 2:
                rows_with_hits += 1
                text_hits += row_hits
        if (rows_with_hits < 2 and text_hits < 10) or text_hits < 6:
            return 0
        return max(0, text_hits * 3 - unknown) if full else text_hits

    def find_vga_base(self, hook, force=False):
        now = time.monotonic()
        if not force and (now - self._last_scan_ts) < 1.5:
            return self.vga_base
        self._last_scan_ts = now

        best_addr = None
        best_layout = "mcga"
        best_score = 0
        dos_base = getattr(hook, "dos_base", None)

        for base_addr, region_size in hook.iter_rw_regions(min_size=0x40000, max_size=0x1000000):
            if dos_base is not None and base_addr <= dos_base < base_addr + region_size:
                continue
            read_len = min(region_size, 0x48000)
            buf = hook.read_abs(base_addr, read_len)
            if not buf or len(buf) < 32000:
                continue

            for off in (0x00, 0x10, 0x20, 0x30, 0x40):
                if off + 64000 <= len(buf) and self._score_mcga_candidate(buf[off : off + 64000], full=False) >= 6:
                    sc = self._score_mcga_candidate(buf[off : off + 64000], full=True) * 2 + (2 if off in (0, 0x20) else 0)
                    if sc > best_score:
                        best_score = sc
                        best_addr = base_addr + off
                        best_layout = "mcga"
                if off + 32000 <= len(buf) and self._score_ega_candidate(buf[off : off + 32000], "interleaved", full=False) >= 6:
                    sc = self._score_ega_candidate(buf[off : off + 32000], "interleaved", full=True) * 2 + (2 if off in (0, 0x20) else 0)
                    if sc > best_score:
                        best_score = sc
                        best_addr = base_addr + off
                        best_layout = "interleaved"
                if off + 0x32000 <= len(buf) and self._score_ega_candidate(buf[off : off + 0x32000], "planar64k", full=False) >= 6:
                    sc = self._score_ega_candidate(buf[off : off + 0x32000], "planar64k", full=True) * 2 + (2 if off in (0, 0x20) else 0)
                    if sc > best_score:
                        best_score = sc
                        best_addr = base_addr + off
                        best_layout = "planar64k"

        if best_score >= 20:
            if best_addr != self.vga_base:
                self._vga_no_text_since = None
                self._vga_bad_streak = 0
            self.vga_base = best_addr
            self.vga_layout = best_layout
            self._vga_confirmed = best_score >= 60
        return self.vga_base

    def _need_bytes(self):
        if self.vga_layout == "mcga":
            return 64000
        if self.vga_layout == "planar64k":
            return 0x30000 + 8000
        return 32000

    def _decode_current(self, buf):
        if self.vga_layout == "mcga":
            g, c = self.decode_mcga(buf)
            return ("MCGA", g, c)
        if self.vga_layout == "planar64k":
            g, c = self.decode_ega_planar64k(buf)
            return ("EGA-P64", g, c)
        g, c = self.decode_ega_interleaved(buf)
        return ("EGA", g, c)

    def read_screen(self, hook, scr_seg=0xA000, scrb_seg=0):
        if self.vga_base is not None:
            need = self._need_bytes()
            buf = hook.read_abs(self.vga_base, need)
            if not buf:
                self.reset()
            else:
                if buf == self._last_raw_buf and self._last_decoded is not None:
                    cached_grid = self._last_decoded[2]
                    has_text = any(ch.isalnum() for row in cached_grid for ch in row) if cached_grid else False
                    if has_text and self._vga_confirmed:
                        self._vga_no_text_since = None
                        return self._last_decoded
                    now = time.monotonic()
                    if not has_text:
                        self._vga_no_text_since = self._vga_no_text_since or now
                    if (not self._vga_confirmed and now - self._last_scan_ts >= 1.5) or (
                        not has_text and now - self._vga_no_text_since >= 1.5
                    ):
                        old_base = self.vga_base
                        new_base = self.find_vga_base(hook)
                        if new_base is not None and new_base != old_base:
                            self._last_raw_buf = None
                            self._last_decoded = None
                            buf = hook.read_abs(self.vga_base, self._need_bytes()) or buf
                        else:
                            return self._last_decoded
                    else:
                        return self._last_decoded

                mode, grid, colors = self._decode_current(buf)
                known = sum(1 for row in grid for ch in row if ch.isalnum()) if grid else 0
                if known >= 10:
                    self._vga_no_text_since = None
                    if known >= 20:
                        self._vga_confirmed = True
                elif known == 0:
                    now = time.monotonic()
                    self._vga_no_text_since = self._vga_no_text_since or now
                    if now - self._vga_no_text_since >= 2.0:
                        old_base = self.vga_base
                        new_base = self.find_vga_base(hook)
                        if new_base is not None and new_base != old_base:
                            buf2 = hook.read_abs(self.vga_base, self._need_bytes())
                            if buf2:
                                buf = buf2
                                mode, grid, colors = self._decode_current(buf)
                self._last_raw_buf = buf
                self._last_decoded = (mode, buf, grid, colors)
                return self._last_decoded

        vga_addr = self.find_vga_base(hook)
        if vga_addr is not None:
            buf = hook.read_abs(vga_addr, self._need_bytes())
            if buf:
                mode, grid, colors = self._decode_current(buf)
                self._last_raw_buf = buf
                self._last_decoded = (mode, buf, grid, colors)
                return self._last_decoded
        return (None, None, None, None)

    def _starts_shop_item(self, row_str, col, end):
        """Stock starts at a fixed column, one space from the left menu or touching it: "G-Gather Gold-D) Thief's Pick"."""
        if row_str[col] not in "-ABCDEF" or (row_str[col] != "-" and row_str[col - 1] != " "):
            return False
        if re.match(r"-?[A-F]\)\s*$", row_str[col:end]):  # an empty slot, but not the end of "Sell (A-F)"
            return row_str[col - 2:col] != "(A"
        m = re.match(r"-?[A-F]\) (\S.*?)(?= {2}| ?\+\d| -\d|\s*$)", row_str[col:end])
        return bool(m and self.dict._item_ko(m[1].upper()))

    def _split_row_spans(self, row_str, row_colors, row_inv):
        spans = []
        n = len(row_str)
        seg_start = 0
        while seg_start < n:
            if row_str[seg_start] in (FRAME_CHAR, UNKNOWN_CHAR):
                seg_start += 1
                continue
            seg_end = seg_start
            while seg_end < n and row_str[seg_end] not in (FRAME_CHAR, UNKNOWN_CHAR):
                seg_end += 1
            seg = row_str[seg_start:seg_end]
            stripped = seg.strip()
            # Keep narrow single-value status boxes like '│Day=  1 │' intact as one span so
            # 'Day=' and '1' stay together and center cleanly like 'Year= 900' and 'Face= N'.
            # Also keep 'Battles: 385 won / 60 lost.' intact across its wide blank-padding spaces.
            if stripped and (
                ((seg_end - seg_start) <= 12 and _MM2_BOX_KV_RE.match(stripped))
                or _MM2_BATTLES_ROW_RE.match(stripped)
            ):
                l_pad = len(seg) - len(seg.lstrip())
                start = seg_start + l_pad
                end = start + len(stripped)
                fg = row_colors[start] if row_colors else "#FFFFFF"
                inv_flags = [row_inv[i] for i in range(start, end)] if row_inv else []
                spans.append((start, end - start, stripped, fg, any(inv_flags), inv_flags))
                seg_start = seg_end
                continue
            col = seg_start
            while col < seg_end:
                if row_str[col] == " ":
                    col += 1
                    continue
                if re.match(r"-[A-F]\) \S", row_str[col:seg_end]):  # shop mark: this class cannot use the item
                    spans.append((col, 1, "-", row_colors[col] if row_colors else "#FFFFFF", False, [False]))
                    col += 1
                start = col
                space_run = 0
                while col < seg_end:
                    if row_str[col] == " ":
                        space_run += 1
                        if space_run >= 2:
                            # "A scale!  Who will step on (1-8)?" is one sentence, not two columns.
                            whole = row_str[start:seg_end].rstrip()
                            if row_str[col - 2] not in ".!?" or self._translate_span(whole) is None:
                                break
                    elif col > start and self._starts_shop_item(row_str, col, seg_end):
                        break
                    elif space_run and row_str[col].isalpha() and _MM2_FIELD_RE.fullmatch(row_str, start, col - 1):
                        break  # a three-digit value reaches the next column: "Mgt=100 SP=28"
                    elif (
                        space_run == 1
                        and col >= 18
                        and re.match(r"[*+-]?[2468]\)\s", row_str[col:seg_end])
                        and re.search(r"/(?:\d{1,4}|\+{3})$", row_str[start : col - 1])
                    ):
                        break  # 3-digit HP ('/107') or '/+++' leaves only 1 space before the right-column party slot
                    elif (
                        space_run == 1
                        and col >= 18
                        and re.match(r"[M-X]-(?:\s|$)", row_str[col:seg_end])
                        and re.search(r"[KPACSRNB]/\d{2,3}$", row_str[start : col - 1])
                    ):
                        break  # level 100+ ('K/100') leaves only 1 space before the right-column roster slot
                    else:
                        space_run = 0
                    col += 1
                end = col
                while end > start and row_str[end - 1] == " ":
                    end -= 1
                text = row_str[start:end]
                # The game pads an item name to 12 columns before its bonus: "3) Mace        +2".
                item = re.sub(r"^.* found |^(?:[A-Z1-8]\) ?|Identify - )", "", text).upper()
                bonus = re.match(r" {2,}(\+\d+)(?=[ -]|$)", row_str[end:seg_end])
                price = re.match(r"(.+\+\d+) ?-\d+K?$", item)  # "2K" is 2000
                if bonus and self.dict._item_ko(item):
                    text += " " + bonus[1]
                    col = end = end + bonus.end()
                elif price and self.dict._item_ko(price[1]):
                    text = text[:text.rindex("-")].rstrip()
                    col = end = start + len(text)
                if text:
                    fg = row_colors[start] if row_colors else "#FFFFFF"
                    inv_flags = [row_inv[i] for i in range(start, end)] if row_inv else []
                    spans.append((start, end - start, text, fg, any(inv_flags), inv_flags))
            seg_start = seg_end
        return spans

    party_names = frozenset()  # upper-case names of the current party, set by the overlay

    item_alignments = frozenset()  # (owner, slot, item name, bonus, alignment, cannot equip), set by the overlay

    def _mark_item_alignments(self, grid, directives):
        """Add "(선)" after items only one alignment may wear, and the shop's "-" before those this character cannot."""
        if not self.item_alignments:
            return
        owner = next((m[1] for row in grid[:3] if (m := re.search(r"[1-8]\) ([^:]+):", row))), "")
        owner = " ".join(owner.split()).upper()
        for d in list(directives):
            m = _MM2_ITEM_LINE_RE.match(d.get("src", ""))
            if not m or d.get("rows", 1) != 1:
                continue
            who = " ".join(m["who"].split()).upper() if m["who"] else owner
            item = (m["item"].strip().upper(), int(m["bonus"] or 0))
            hits = [a for a in self.item_alignments if a[0] == who and a[2:4] == item and m["slot"] in (None, a[1])]
            if m["slot"] and any(a[5] for a in hits) and grid[d["row"]][d["col"] - 1] == " ":
                directives.append({**d, "col": d["col"] - 1, "span_cols": 1, "text": "-", "src": "-", "align": "center"})
            marks = {a[4] for a in hits}
            mark = marks.pop() if len(marks) == 1 else None  # two alike with different alignments: do not guess
            if mark:
                head, tail = (d["text"][:-4], " 발견!") if d["text"].endswith(" 발견!") else (d["text"], "")
                d["text"] = f"{head} ({mark}){tail}"

    def _is_party_name(self, text):
        name = re.sub(r"^[*+]?[A-X1-8](?:\)|-)\s*", "", text.strip())
        return " ".join(name.split()).upper() in self.party_names

    def _translate_span(self, text, ctx=None, combat=None):
        """Translate a single line/segment, preserving hotkeys ('A) ', 'B ...')."""
        t = text.strip()
        if not t or len(t) <= 1 or t.isdigit() or self._is_party_name(t):
            return None  # character names are never translated, even when one is also a game word

        wounded = _MM2_WOUNDED_RE.fullmatch(t)
        if wounded:
            monster = self.dict.monsters.get(wounded[2].strip().upper())
            condition = self.dict.lookup(wounded[3])
            if monster and condition:
                return f"{wounded[1]}{monster} ({condition})"
        ko = self.dict.lookup(t, ctx=ctx, combat=combat)
        if ko is not None:
            # Lookup upper-cases its input; restore names as the game shows them ('Sir Felgar').
            for name in re.findall(r"[A-Z][A-Z' ]*[A-Z]", ko):
                i = t.upper().find(name)
                if i >= 0:
                    ko = ko.replace(name, t[i:i + len(name)])
            return ko

        # Arrow prefix on exploration sidebar ('↑ Forward', '↓ Move Back', '← Turn Left', '→ Turn Rght'):
        if len(t) >= 3 and t[0] in "↑↓←→" and t[1] == " ":
            ko_rest = self.dict.lookup(t[2:].strip(), ctx=ctx, combat=combat)
            if ko_rest is not None:
                return f"{t[0]} {ko_rest}"

        # The game echoes the pressed key right after a prompt: "Fly to (A-E)?B"
        if len(t) > 4 and t[-2] == "?" and t[-1].isalnum():
            ko_rest = self.dict.lookup(t[:-1], ctx=ctx, combat=combat)
            if ko_rest is not None:
                return f"{ko_rest} {t[-1]}"

        m = _HOTKEY_PREFIX_RE.match(t)
        if m:
            key, sep, rest = m.group(1), m.group(2), m.group(3).strip()
            ko_rest = self.dict.lookup(rest, ctx=ctx, combat=combat)
            if ko_rest is not None:
                out_sep = "-" if sep == "-" else " "
                return f"{key}){out_sep}{ko_rest}"

        m_sk = _MM2_SINGLE_KEY_PREFIX_RE.match(t)
        if m_sk:
            key, rest = m_sk.group(1), m_sk.group(2).strip()
            ko_rest = self.dict.lookup(rest, ctx=ctx, combat=combat)
            if ko_rest is not None:
                return f"{key} {ko_rest}"

        m_dw = _MM2_DASH_WORD_RE.match(t)
        if m_dw:
            ko_rest = self.dict.lookup(m_dw.group(1).strip(), ctx=ctx, combat=combat)
            if ko_rest is not None:
                return f"- {ko_rest}"

        m_ndw = _MM2_NUM_DASH_WORD_RE.match(t)
        if m_ndw:
            ko_rest = self.dict.lookup(m_ndw.group(2).strip(), ctx=ctx, combat=combat)
            if ko_rest is not None:
                return f"{m_ndw.group(1)} - {ko_rest}"

        m_yn = _MM2_PROMPT_YN_RE.match(t)
        if m_yn:
            ko_body = self.dict.lookup(m_yn.group(1), ctx=ctx, combat=combat)
            if ko_body is not None:
                return f"{ko_body} (Y/N)?"

        m_sw = _MM2_STAR_WRAP_RE.match(t)
        if m_sw and m_sw.group(1) == m_sw.group(3):
            ko_inner = self.dict.lookup(m_sw.group(2), ctx=ctx, combat=combat)
            if ko_inner is not None:
                return f"{m_sw.group(1)} {ko_inner} {m_sw.group(3)}"

        if t.endswith("!!"):  # "is eradicated!!" + "!"
            ko_rest = self.dict.lookup(t.rstrip("!") + "!", ctx=ctx, combat=combat)
            if ko_rest is not None:
                return ko_rest

        if t.startswith("[ "):  # "[ Exit to DOS (Y/N)?  ]"
            ko_rest = self.dict.lookup(t[2:], ctx=ctx, combat=combat)
            if ko_rest is not None:
                return f"[ {ko_rest}"

        stripped = t.strip('"').strip()
        if stripped and stripped != t:
            ko_s = self.dict.lookup(stripped, ctx=ctx, combat=combat)
            if ko_s is not None:
                return ko_s

        return None

    def _split_multicol_span(self, col, span_text):
        """Split adjacent single-space columns like '-----(Equipped)-------(Backpack)-----' or item+price."""
        if span_text.upper() == "-----(EQUIPPED)-------(BACKPACK)-----":
            return [(col + 5, 10, span_text[5:15]), (col + 22, 10, span_text[22:32])]

        # 'A-Attack B-Block V-View': keep every command at its original column.
        cmds = list(_MM2_COMMAND_RE.finditer(span_text))
        if len(cmds) >= 2 and not _MM2_COMMAND_RE.sub("", span_text[cmds[0].start():]).strip():
            parts = [(0, span_text[:cmds[0].start()].rstrip())] + [(c.start(), c[0]) for c in cmds]
            parts = [(off, s) for off, s in parts if s]
            if all(self._translate_span(s) for _, s in parts):
                return [(col + off, len(s), s) for off, s in parts]

        # Controls: one span per choice, so that only the inverted one is highlighted.
        m_ch = _MM2_CTRL_CHOICES_RE.fullmatch(span_text)
        if m_ch:
            return [(col + m_ch.start(i), len(s), s) for i, s in enumerate(m_ch.groups(), 1) if s]

        # The icon is drawn separately so the command stays at its original column.
        m_arr = _MM2_ARROW_LABEL_RE.match(span_text)
        if m_arr:
            return [(col + m_arr.start(1), len(m_arr.group(1)), m_arr.group(1))]

        m = _SPLIT_TWO_HOTKEYS_RE.match(span_text.upper())
        if m:
            left = span_text[: len(m.group(1))]
            right = span_text[m.start(3) :]
            if self.dict.lookup(left) is not None and self.dict.lookup(right) is not None:
                return [(col, len(left), left), (col + m.start(3), len(right), right)]

        m_cond = _MM2_SPLIT_COND_RE.match(span_text)
        if m_cond:
            return [
                (col, len(m_cond.group(1)), m_cond.group(1)),
                (col + m_cond.start(3), len(m_cond.group(3)), m_cond.group(3)),
            ]

        m_rc = _MM2_SPLIT_ROSTER_CLS_RE.match(span_text)
        if m_rc:
            return [
                (col, len(m_rc.group(1)), m_rc.group(1)),
                (col + m_rc.start(3), len(m_rc.group(3)), m_rc.group(3)),
            ]

        m_opt = _MM2_SPLIT_OPTIONS_HOTKEY_RE.match(span_text)
        if m_opt:
            rest_off = m_opt.start(3)
            out = [(col, len(m_opt.group(1)), m_opt.group(1))]
            for mk in re.finditer(r"[A-Z]-[A-Za-z]+", span_text[rest_off:]):
                out.append((col + rest_off + mk.start(), len(mk.group()), mk.group()))
            return out if len(out) > 1 else [(col, len(span_text), span_text)]

        if (
            span_text.upper() != "D-DELAY P-PROT Q-QUICK"
            and re.fullmatch(r"[A-Z]-[A-Za-z]+(?:\s+[A-Z]-[A-Za-z]+)+", span_text)
        ):
            return [
                (col + mk.start(), len(mk.group()), mk.group())
                for mk in re.finditer(r"[A-Z]-[A-Za-z]+", span_text)
            ]

        for pat in (
            _MM2_SPLIT_SPELLBOOK_LVL_RE,
            _MM2_SPLIT_PARTY_HP_RE,
            _MM2_SPLIT_PROTECT_VAL_RE,
            _MM2_SPLIT_CREATE_STAT_RE,
            _MM2_SPLIT_RES_NUM_RE,
            _MM2_SPLIT_CTRL_SLASH_RE,
            _MM2_SPLIT_NUM_DASH_CLS_RE,
        ):
            m_sp = pat.match(span_text)
            if m_sp:
                return [
                    (col, len(m_sp.group(1)), m_sp.group(1)),
                    (col + m_sp.start(3), len(m_sp.group(3)), m_sp.group(3)),
                ]

        m_ip = _MM2_SLOT_ITEM_PRICE_RE.match(span_text)
        if m_ip:
            full_key = m_ip.group(1).strip().upper()
            item_key = m_ip.group(2).strip().upper()
            if item_key in self.dict.items or item_key in self.dict.ui or self.dict.lookup(full_key) is not None:
                return [
                    (col, len(m_ip.group(1)), m_ip.group(1)),
                    (col + m_ip.start(4), len(m_ip.group(4)), m_ip.group(4)),
                ]
        # The game prints prompts, values and hints separately, often just one space apart
        # ("Cast Spell Level: 1 'Return' to cast"), so split the row back into phrases we know.
        if " " in span_text and self._translate_span(span_text) is None:
            parts = self._segment_known(span_text)
            if parts:
                return [(col + off, len(s), s) for off, s in parts]
        return [(col, len(span_text), span_text)]

    def _segment_known(self, text):
        """Split text at spaces into [(offset, phrase)] that are all translatable or numeric, else None."""
        words = [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]
        # Without a prompt mark this may be a name ('The Hermit'); list rows ('6) The Hermit') always are.
        if not re.search(r"[:=?!'()-]", text) or re.match(r"[*+]?[A-X1-8](?:\)|-\s)", text):
            return None
        dead = set()

        def _from(i):
            if i == len(words):
                return []
            if i in dead:
                return None
            start = words[i][0]
            # Lower-case starts are running prose; leave those to paragraph matching.
            if not text[start].islower():
                for j in range(len(words) - 1, i - 1, -1):
                    part = text[start:words[j][1]]
                    if part.upper() in ("THE", "A", "AN"):
                        continue
                    if (re.fullmatch(r"[\d/%.,+-]+K?", part) or self._is_party_name(part)
                            or self._translate_span(part) is not None):
                        rest = _from(j + 1)
                        if rest is not None:
                            return [(start, part)] + rest
            dead.add(i)
            return None

        parts = _from(0)
        return parts if parts and len(parts) > 1 else None

    def classify_combat_style(self, src_text, party_names, last_actor_side):
        """Return (fg_override_or_None, is_bold, new_last_actor_side) for an MM2 combat log line."""
        norm = " ".join(src_text.strip().split()).upper()
        if not norm:
            return (None, False, last_actor_side)

        def _actor_side(name):
            n = name.strip()
            if n in party_names:
                return "party"
            if n in self.dict.monsters:
                return "monster"
            return "party"

        if norm in ("*** SPELL FAILED ***", "* SPELL FAILED *", "NOT ENOUGH PTS", "NOT ENOUGH GEMS"):
            return (COMBAT_UNFAVORABLE_FG, False, last_actor_side)

        if last_actor_side is None and (_MM2_HIT_RE.match(norm) or _MM2_MISS_RE.match(norm)):
            return (None, False, None)  # attacker's line not on screen: don't guess a side
        if _MM2_HIT_RE.match(norm):
            fg = COMBAT_FAVORABLE_FG if last_actor_side == "party" else COMBAT_UNFAVORABLE_FG
            return (fg, False, last_actor_side)
        if _MM2_MISS_RE.match(norm):
            fg = COMBAT_FAVORABLE_FG if last_actor_side == "monster" else COMBAT_UNFAVORABLE_FG
            return (fg, False, last_actor_side)

        for v in _MM2_DEATH_VERBS:
            if norm.endswith(v) or norm.endswith(v + "!") or norm.endswith(v + "!!") or (" " + v) in norm:
                idx = norm.find(" " + v)
                subj = norm[:idx].strip() if idx != -1 else norm[: -len(v)].strip()
                side = _actor_side(subj)
                fg = COMBAT_FAVORABLE_FG if side == "monster" else COMBAT_UNFAVORABLE_FG
                return (fg, True, last_actor_side)

        if norm.endswith("IS NOT AFFECTED!") or norm.endswith("RESISTED!"):
            tok = "IS NOT AFFECTED!" if norm.endswith("IS NOT AFFECTED!") else "RESISTED!"
            subj = norm[: -len(tok)].strip()
            side = _actor_side(subj)
            fg = COMBAT_FAVORABLE_FG if side == "party" else COMBAT_UNFAVORABLE_FG
            return (fg, False, last_actor_side)

        m_td = _MM2_TAKES_DMG_RE.match(norm)
        if m_td:
            side = _actor_side(m_td.group(1).strip())
            fg = COMBAT_FAVORABLE_FG if side == "monster" else COMBAT_UNFAVORABLE_FG
            return (fg, False, last_actor_side)

        for v in _MM2_AFFLICT_VERBS:
            if (" " + v) in norm:
                subj = norm[: norm.find(" " + v)].strip()
                side = _actor_side(subj)
                fg = COMBAT_FAVORABLE_FG if side == "monster" else COMBAT_UNFAVORABLE_FG
                return (fg, False, last_actor_side)

        if " RUNS AWAY!" in norm:
            actor = norm[: norm.find(" RUNS AWAY!")].strip()
            side = _actor_side(actor)
            fg = COMBAT_FAVORABLE_FG if side == "monster" else COMBAT_UNFAVORABLE_FG
            return (fg, False, side)

        m_neu = _MM2_NEUTRAL_RE.match(norm)
        if m_neu:
            side = _actor_side(m_neu.group(1).strip())
            return (None, False, side)

        return (None, False, last_actor_side)

    def _extract_quickref_directives(self, grid, colors, bg_grid):
        """Parse MM2 Quick Reference ('Q') top & bottom tables with exact MM2.EXE column alignment."""
        r_h2 = next(
            (r for r in range(10, min(15, len(grid))) if "# LVL SL AC AGE GEMS" in grid[r].upper()),
            None,
        )
        r_h1 = next(
            (
                r
                for r in range(0, min(4, len(grid)))
                if "HIT POINTS" in grid[r].upper() and "SPELL POINTS" in grid[r].upper()
            ),
            None,
        )
        if r_h2 is None or r_h1 is None or r_h1 >= r_h2:
            return [], set()

        def _fg(r, c):
            return colors[r][c] if colors and r < len(colors) and c < len(colors[r]) else "#FFFFFF"

        def _bg(r, c):
            return bg_grid[r][c] if bg_grid and r < len(bg_grid) and c < len(bg_grid[r]) else "#000000"

        def _emit(r, c, span, text, src, translated, align="left", center_col=None, fg=None, bg=None):
            d = {
                "row": r,
                "col": c,
                "span_cols": span,
                "rows": 1,
                "text": text,
                "fg": fg or _fg(r, c),
                "bg": bg or _bg(r, c),
                "align": align,
                "src": src,
                "translated": translated,
                "inv_run": None,
                "inv_bg": "#E2E8F0",
            }
            if center_col is not None:
                d["center_col"] = center_col
            return d

        qr_dirs = []
        reserved = {r_h1, r_h2}

        # Top table header (r_h1): '#     Name    Hit Points  Spell Points'
        qr_dirs.append(_emit(r_h1, 1, 2, "#", "#", False, align="left"))
        qr_dirs.append(_emit(r_h1, 4, 10, "이름", "Name", True, align="center", center_col=8.5))
        qr_dirs.append(_emit(r_h1, 15, 10, "체력(HP)", "Hit Points", True, align="center", center_col=20.0))
        qr_dirs.append(_emit(r_h1, 27, 12, "주문력(SP)", "Spell Points", True, align="center", center_col=31.0))

        # Top data rows (1)..8) cur_hp /max_hp cur_sp /max_sp)
        for r in range(r_h1 + 1, r_h2):
            line = grid[r].replace(FRAME_CHAR, " ")
            if not re.match(r"^[1-8]\)", line[1:39].strip()):
                continue
            reserved.add(r)
            name_hp = line[1:20].rstrip()
            m_nh = _MM2_QUICKREF_TOP_HP_RE.match(name_hp)
            if m_nh:
                name_part = m_nh.group(1).strip()
                hp_cur = m_nh.group(3)
                qr_dirs.append(_emit(r, 1, len(name_part), name_part, name_part, False, align="left"))
                digit_col = 1 + m_nh.start(3)
                c_hp = min(digit_col, 15)
                span_hp = max(4, digit_col + len(hp_cur) - c_hp)
                qr_dirs.append(_emit(r, c_hp, span_hp, hp_cur, hp_cur, False, align="right"))
            elif name_hp.strip():
                nm = name_hp.strip()
                qr_dirs.append(_emit(r, 1, len(nm), nm, nm, False, align="left"))

            hp_max = line[20:27].strip()
            if hp_max:
                qr_dirs.append(_emit(r, 20, max(3, len(hp_max)), hp_max, hp_max, False, align="left"))

            slash_sp = line.find("/", 27, 36)
            if slash_sp != -1:
                sp_cur = line[27:slash_sp].strip()
                if sp_cur:
                    qr_dirs.append(_emit(r, 27, max(3, slash_sp - 27), sp_cur, sp_cur, False, align="right"))
                sp_max = line[slash_sp:39].strip()
                if sp_max:
                    qr_dirs.append(_emit(r, slash_sp, max(3, len(sp_max)), sp_max, sp_max, False, align="left"))
            else:
                sp_cur = line[27:32].strip()
                if sp_cur:
                    qr_dirs.append(_emit(r, 27, 4, sp_cur, sp_cur, False, align="right"))
                sp_max = line[32:39].strip()
                if sp_max:
                    qr_dirs.append(_emit(r, 32, max(3, len(sp_max)), sp_max, sp_max, False, align="left"))

        # Bottom table header (r_h2): '# Lvl SL AC Age Gems  Food Condition  '
        bot_cols = [
            (1, 2, "left", None, "#", "#"),
            (3, 3, "center", 4.5, "레벨", "Lvl"),
            (7, 2, "center", 8.2, "주Lv", "SL"),
            (10, 2, "center", 11.0, "방어", "AC"),
            (13, 3, "center", 14.8, "나이", "Age"),
            (17, 4, "center", 18.8, "보석", "Gems"),
            (23, 4, "center", 24.8, "식량", "Food"),
            (28, 10, "left", None, "상태", "Condition"),
        ]
        for c, sp, al, cc, ko_h, src_h in bot_cols:
            qr_dirs.append(_emit(r_h2, c, sp, ko_h, src_h, ko_h != "#", align=al, center_col=cc))

        # Bottom data rows (1)..8) Lvl SL AC Age Gems Food Condition)
        data_windows = (
            (4, 8, 4.5),
            (8, 10, 8.2),
            (10, 14, 11.0),
            (14, 18, 14.8),
            (18, 24, 18.8),
            (24, 28, 24.8),
        )
        for r in range(r_h2 + 1, min(23, len(grid))):
            line = grid[r].replace(FRAME_CHAR, " ")
            if not re.match(r"^[1-8]\)", line[1:39].strip()):
                continue
            reserved.add(r)
            slot_s = line[1:3].strip()
            if slot_s:
                qr_dirs.append(_emit(r, 1, 2, slot_s, slot_s, False, align="left"))
            for ws, we, cc in data_windows:
                seg = line[ws:we]
                val = seg.strip()
                if val:
                    c_start = ws + (len(seg) - len(seg.lstrip()))
                    qr_dirs.append(
                        _emit(r, c_start, len(val), val, val, False, align="center", center_col=cc)
                    )
            cond_seg = line[28:39]
            cond_raw = cond_seg.strip()
            if cond_raw:
                cond_ko = self.dict.lookup(cond_raw, ctx="quickref_cond") or cond_raw
                qr_dirs.append(
                    _emit(r, 28, max(len(cond_raw), 9), cond_ko, cond_raw, cond_ko != cond_raw, align="left")
                )

        return qr_dirs, reserved

    def _wall_row_readings(self, row, keep=1000):
        """Likely readings of one centred viewport row, as sentence-line hashes.

        A letter fits where all its pixels are white. A reading costs the white pixels its letters leave
        unexplained, plus a little per letter. Decoded characters are not used: brick edges can spell some.
        """
        cells = []
        for white in self._vp_white[row][1][1:27]:
            pop = bin(white).count("1")
            fits = sorted((pop - n + (4 if g.isalnum() else 10) * (n < pop), g)
                          for gb, n, g in self._glyph_ints if gb & white == gb)
            cells.append([(pop, " ")] + fits[:9])
        blank = [opts[0][0] for opts in cells]
        low = [min(opts)[0] for opts in cells]
        edge = [opts[1][0] if len(opts) > 1 else 999 for opts in cells]  # a line starts and ends with a letter
        best = {}
        # Hints are centred on column 14; shop and place names (2PLAY.OVL 0x1300) round odd lengths the other way.
        def cost(span):
            lo, hi = span
            return sum(blank[:lo]) + edge[lo] + sum(low[lo + 1:hi - 1]) + edge[hi - 1] + sum(blank[hi:])

        spans = {(13 - w // 2 - d, 13 - w // 2 - d + w) for w in range(2, 27) for d in (0, w % 2) if w // 2 + d <= 13}
        # The true span is nearly always among the three cheapest, so search those deeply instead of all of them.
        spans = heapq.nsmallest(4, spans, key=lambda s: (cost(s), s))
        if sum(blank) - cost(spans[0]) < 40:
            return best  # letters explain little of the white here: bare wall (0-11 on most rows, text 60+)
        for lo, hi in spans:
            beam = [(sum(blank[:lo]) + sum(blank[hi:]), "")]
            for i in range(lo, hi):
                opts = [o for o in cells[i] if o[1] != " "] if i in (lo, hi - 1) else cells[i]
                beam = heapq.nsmallest(keep, (
                    (a + b + (0 if ch == " " or ch.isalnum() or i == lo or s[-1] != " " else 6), s + ch)
                    for a, s in beam for b, ch in opts))
            for _cost, text in beam:
                best.setdefault(compact_hash(text), sum(ch.isalnum() for ch in text))
        return best

    def _lookup_wall_text(self, grid):
        """(first row, last row, Korean) for wall text whose letters run into the white brick edges.

        The dictionary only holds hashes, so each row's likely readings are compared with the known sign lines.
        Two thirds of a sign's lines settle it; a tie between two signs settles nothing.
        """
        rows = [r for r in range(1, 16) if r in self._vp_white and self._vp_white[r][0] == grid[r]]
        key = tuple((r, tuple(self._vp_white[r][1][1:27])) for r in rows)
        if key == self._vp_wall_cache[0]:
            return self._vp_wall_cache[1]
        read = {r: hashes for r in rows for hashes in (self._wall_row_readings(r),) if hashes}
        scores = {}
        for sign, lines in self.dict.hashed_walls.items() if read else ():
            for top in range(min(read) - 1, max(read) + 1):
                hits = [read[top + i][h] for i, h in enumerate(lines) if h in read.get(top + i, ())]
                if 3 * len(hits) >= 2 * len(lines) and sum(hits) >= 6:
                    ko = self.dict.hashed_compact.get(sign)
                    if ko:
                        scores[(top, top + len(lines) - 1, ko)] = (sum(hits), len(hits) / len(lines))
        found = None
        if scores:
            top_score = max(scores.values())
            winners = [k for k, v in scores.items() if v == top_score]
            found = winners[0] if len(winners) == 1 else None
        self._vp_wall_cache = (key, found)
        return found

    def _extract_viewport_overlays(self, grid, colors, on_graphic_grid, cipher_reserved, popup=None):
        """Extract & translate single/multi-line signs and speeches inside the 3D viewport (cols 1..26, rows 1..15)
        independently of the right-hand OPTIONS sidebar (cols 28..38).
        """
        if len(grid) < 16 or sum(1 for r in range(1, 16) if len(grid[r]) > 27 and grid[r][27] == FRAME_CHAR) < 10:
            return [], grid

        # A popup covers the right part of the viewport; its text belongs to the popup, not to the picture.
        ends = {r: min(27, popup[2]) for r in range(popup[0], popup[1] + 1)} if popup else {}
        vp_rows = []
        for r in range(1, 16):
            if r in cipher_reserved:
                continue
            vp = grid[r][1:ends.get(r, 27)]
            text_cols = [1 + idx for idx, ch in enumerate(vp) if ch not in (" ", UNKNOWN_CHAR, FRAME_CHAR)]
            if not text_cols:
                continue
            clean = " ".join(vp.replace(UNKNOWN_CHAR, " ").replace(FRAME_CHAR, " ").split())
            if len(clean) <= 1 or not any(c.isalpha() for c in clean):
                continue
            c_min = text_cols[0]
            c_max = text_cols[-1] + 1
            is_gfx = bool(on_graphic_grid and any(on_graphic_grid[r][c] for c in range(c_min, c_max))) or (UNKNOWN_CHAR in vp)
            vp_rows.append({"row": r, "c_min": c_min, "c_max": c_max, "clean": clean, "is_gfx": is_gfx})

        new_grid = list(grid)
        vp_directives = []
        alt_grid = getattr(self, "_last_alt_chars", None)

        def _lookup_vp(txt, single_row):
            res = self.dict.lookup_sentence(txt) or self.dict.lookup_compound_sentence(txt)
            if res is None and single_row:
                res = self.dict.lookup(txt, combat=False) or self._translate_span(txt, combat=False)
            return res

        i = 0
        while i < len(vp_rows):
            matched = False
            max_cnt = min(14, len(vp_rows) - i)
            for count in range(max_cnt, 0, -1):
                grp = vp_rows[i : i + count]
                if count > 1 and any(not (1 <= grp[k]["row"] - grp[k - 1]["row"] <= 2) for k in range(1, count)):
                    continue
                src = " ".join(g["clean"] for g in grp)
                ko = _lookup_vp(src, count == 1)
                if ko is None and alt_grid:
                    amb = []
                    for g in grp:
                        rr = g["row"]
                        if rr < len(alt_grid):
                            for cc in range(g["c_min"], min(len(alt_grid[rr]), g["c_max"])):
                                alts = alt_grid[rr][cc]
                                if alts and len(alts) > 1:
                                    amb.append((rr, cc, alts))
                                    if len(amb) >= 4:
                                        break
                        if len(amb) >= 4:
                            break
                    if amb:
                        total = 1
                        for _, _, alts in amb:
                            total *= len(alts)
                        if total <= 32:
                            for combo in itertools.product(*(a[2] for a in amb)):
                                subs = {(rr, cc): ch for (rr, cc, _), ch in zip(amb, combo)}
                                cand_parts = []
                                for g in grp:
                                    rr = g["row"]
                                    end_c = ends.get(rr, 27)
                                    row_chars = list(grid[rr][1:end_c])
                                    for (sr, sc), ch_sub in subs.items():
                                        if sr == rr and 1 <= sc < end_c:
                                            row_chars[sc - 1] = ch_sub
                                    cand_parts.append(" ".join("".join(row_chars).replace(UNKNOWN_CHAR, " ").replace(FRAME_CHAR, " ").split()))
                                cand = " ".join(cand_parts)
                                if cand != src:
                                    ko = _lookup_vp(cand, count == 1)
                                    if ko is not None:
                                        src = cand
                                        break
                if ko is not None:
                    r_start = grp[0]["row"]
                    r_end = grp[-1]["row"]
                    min_c = min(g["c_min"] for g in grp)
                    max_end = max(g["c_max"] for g in grp)
                    vp_directives.append({
                        "row": r_start,
                        "col": min_c,
                        "span_cols": max_end - min_c,
                        "rows": r_end - r_start + 1,
                        "text": ko,
                        "fg": "#FFFFFF",
                        "bg": "#0B0F19",
                        "align": "center",
                        "center_col": 14.0,
                        "box_l": 1,
                        "box_r": 27,
                        "src": src,
                        "translated": True,
                        "on_graphic": True,
                    })
                    for rr in range(r_start, r_end + 1):
                        end = ends.get(rr, 27)
                        new_grid[rr] = new_grid[rr][:1] + " " * (end - 1) + new_grid[rr][end:]
                    i += count
                    matched = True
                    break
            if not matched:
                i += 1
        done = sum(d["rows"] for d in vp_directives)
        if (done < len(vp_rows) or not vp_rows) and not popup and any(UNKNOWN_CHAR in grid[r][1:27] for r in range(1, 16)):
            wall = self._lookup_wall_text(grid)
            if wall and wall[1] - wall[0] + 1 > done:
                r_start, r_end, ko = wall
                vp_directives, new_grid = [], list(grid)
                vp_directives.append({
                    "row": r_start, "col": 1, "span_cols": 26, "rows": r_end - r_start + 1, "text": ko,
                    "fg": "#FFFFFF", "bg": "#0B0F19", "align": "center", "center_col": 14.0, "box_l": 1, "box_r": 27,
                    "src": " ".join(grid[r][1:27].replace(UNKNOWN_CHAR, " ").strip() for r in range(r_start, r_end + 1)),
                    "translated": True, "on_graphic": True,
                })
                for rr in range(r_start, r_end + 1):
                    new_grid[rr] = new_grid[rr][:1] + " " * 26 + new_grid[rr][27:]
        return vp_directives, new_grid

    @staticmethod
    def is_combat_screen(grid):
        if not grid:
            return False
        return any(token in line.upper() for line in grid for token in (
            "D-DELAY P-PROT Q-QUICK", "OPTIONS FOR:", "F-FIGHT", "ROUND #")
        ) or grid[0].lstrip().upper().startswith("COMBAT")

    @staticmethod
    def _find_popup(grid, colors, bg_grid):
        """Return (top, bottom, left, right) text rows/border columns of a popup (blue or yellow frame, or blue panel) drawn over another screen."""
        def _is_text_row(r, left, right):
            if r >= len(grid) or len(grid[r]) <= right or {FRAME_CHAR, UNKNOWN_CHAR} & set(grid[r][left + 1:right]):
                return False
            if bg_grid and bg_grid[r][left + 1] == bg_grid[r][right - 1] == _MM2_POPUP_BG:
                return {grid[r][left], grid[r][right]} <= {FRAME_CHAR, UNKNOWN_CHAR}
            return any(
                all(grid[r][c] == FRAME_CHAR and colors[r][c] == fg for c in (left, right))
                for fg in (_MM2_POPUP_FRAME_FG, _MM2_ENCOUNTER_FRAME_FG)
            )

        for top, row in enumerate(grid if colors else ()):
            frames = [c for c, ch in enumerate(row) if ch in (FRAME_CHAR, UNKNOWN_CHAR)]
            for left, right in zip(frames, frames[1:]):
                bottom = top
                while right - left >= 10 and _is_text_row(bottom, left, right):
                    bottom += 1
                # An encounter list may hold a single monster; its yellow frame must then close above and below.
                closed = bottom > top > 0 and bottom < len(grid) and colors[top][left] == _MM2_ENCOUNTER_FRAME_FG and all(
                    set(grid[r][left:right + 1]) <= {FRAME_CHAR, UNKNOWN_CHAR} for r in (top - 1, bottom)
                )
                if bottom - top >= 3 or closed:
                    return top, bottom - 1, left, right
        return None

    def _join_wrapped_combat_lines(self, grid, colors, reserved):
        """A combat message longer than its 38-column box continues on the next row, cut mid-word."""
        def translate(text):
            ko = self._translate_span(text, combat=True)
            rest = ko or "xx"
            for name in self.party_names:
                rest = re.sub(re.escape(name), "", rest, flags=re.I)
            return None if re.search(r"[A-Za-z]{2,}", rest) else ko

        out = []
        for r in range(15, min(17, len(grid) - 1)):
            head, tail = grid[r][1:39], grid[r + 1][1:39].strip()
            if r in reserved or not tail or UNKNOWN_CHAR in head + tail or FRAME_CHAR in head + tail:
                continue
            if head.rstrip()[-1:] in ("", ".", "!") or len(head.rstrip()) + 1 + len(tail.split()[0]) <= 38:
                continue
            if translate(head.strip()):
                continue
            src = head.strip() + tail
            ko = translate(src)
            if ko is None:
                src = f"{head.strip()} {tail}"
                ko = translate(src)
            if ko:
                col = 1 + len(head) - len(head.lstrip())
                out.append({"row": r, "col": 1, "span_cols": 38, "rows": 2, "text": ko, "src": src, "translated": True,
                            "fg": colors[r][col] if colors and r < len(colors) and colors[r] else "#FFFFFF",
                            "bg": "#000000", "align": "left"})
                reserved.update((r, r + 1))
        return out

    @staticmethod
    def _price_beside_name(name_row, price_row, price, col, fg, bg):
        """The Korean name fits on the first line of a wrapped dish: move its price up there and blank the old one."""
        base = {"col": col, "span_cols": len(price), "rows": 1, "fg": fg, "bg": bg, "align": "left",
                "src": price, "translated": True, "keep_align": True}
        return [{**base, "row": name_row, "text": price}, {**base, "row": price_row, "text": ""}]

    def _join_column_sentences(self, grid, directives, raw_spans):
        """Join a sentence wrapped inside one column, even when another column shares its rows.

        "You need 1242" / "more experience." sits beside the training menu, so neither the
        full-width paragraph pass nor the consecutive-span pass sees the two halves together.
        Replaces already translated halves; returns the raw_spans indexes that were consumed.
        """
        spans = [(s[0], s[1], s[2], s[3], s[4], s[5], i) for i, s in enumerate(raw_spans) if not s[7]]
        spans += [
            (d["row"], d["col"], d["span_cols"], d["src"], d["fg"], d["bg"], d)
            for d in directives
            if d.get("rows", 1) == 1 and d.get("src") and d.get("fg") != "#111827" and not d.get("inv_run")
        ]
        spans.sort(key=lambda s: s[:2])
        used, gone = set(), set()
        for n, first in enumerate(spans):
            if n in gone or re.match(r"[1-8]\)\s", first[3]):  # "1) Sir Felgar" names a character
                continue
            chain = [n]
            for k in range(n + 1, len(spans)):
                r, c, ln = spans[k][:3]
                pr, pc, pl = spans[chain[-1]][:3]
                if r > pr + 1 or len(chain) == 5:
                    break
                if (
                    r == pr + 1 and k not in gone and c < pc + pl and pc < c + ln
                    and not re.match(r"\S{1,3}[-)]|'|[^=]{1,16}=", spans[k][3])  # a menu item or field starts anew
                    and _compartment_bounds(grid[r], c, c + ln) == _compartment_bounds(grid[pr], pc, pc + pl)
                ):
                    chain.append(k)
            for size in range(len(chain), 1, -1):
                group = [spans[k] for k in chain[:size]]
                joined = " ".join(g[3] for g in group)
                ko = self.dict.lookup_sentence(joined)
                if ko is None and any(isinstance(g[6], int) for g in group):
                    ko = self._translate_span(joined, combat=False)
                price, dish = None, re.match(r"[A-F]\) ", first[3])
                if ko is None and dish:  # a menu price one space after the second line
                    price = re.fullmatch(r"(.+?) (\d+)", joined)
                    if price and group[-1][3] == price[2]:
                        price = None  # a number alone on its line is another field: "Lvl" above "1"
                    ko = price and self.dict.lookup_sentence(price[1])
                if ko is None:
                    continue
                col = min(g[1] for g in group)
                directives[:] = [d for d in directives if not any(g[6] is d for g in group)]
                used.update(g[6] for g in group if isinstance(g[6], int))
                gone.update(chain[:size])
                directives.append({
                    "row": first[0], "col": col, "span_cols": max(g[1] + g[2] for g in group) - col,
                    "rows": size, "text": ko, "fg": first[4], "bg": first[5], "align": "left",
                    "src": joined, "translated": True,
                })
                last = group[-1]
                if price:
                    directives[-1]["src"] = price[1]
                    cost = (price[2], last[1] + last[2] - len(price[2]))
                elif not dish:
                    cost = None
                else:  # the same price further right is a span of its own
                    cost = next(((s[3], s[1]) for s in spans if isinstance(s[6], int) and s[6] not in used
                                 and s[0] == last[0] and s[1] >= last[1] + last[2] and s[3].isdigit()), None)
                    used.update(s[6] for s in spans if cost and s[:2] == (last[0], cost[1]))
                if cost:
                    directives[-1]["span_cols"] = min(max(g[1] + g[2] for g in group), cost[1]) - col
                    directives += self._price_beside_name(first[0], last[0], *cost, last[4], last[5])
                break
        # A dish whose name takes one line still has its price on the next: "B) Puree of Gnome" / "50".
        for s in spans:
            if isinstance(s[6], int) and s[6] not in used and s[3].isdigit():
                dish = next((d for d in directives if d["row"] == s[0] - 1 and d.get("rows", 1) == 1
                             and re.match(r"[A-F]\) \S", d["src"]) and d["col"] + d["span_cols"] <= s[1]), None)
                if dish and not (grid[s[0]][dish["col"]:s[1]] + grid[s[0] - 1][s[1]:s[1] + s[2]]).strip():
                    directives += self._price_beside_name(dish["row"], s[0], s[3], s[1], s[4], s[5])
                    used.add(s[6])
        return used

    _typed_prompt = None  # (row, the row up to where typing starts) of the last answer seen

    @staticmethod
    def _find_input_cursor(grid):
        """(row, col) of the spinning cursor (| / - \\, all read as frame cells) right after the last text of a line."""
        for r in range(1, min(23, len(grid) - 1)):
            m = re.match(rf"(.*[^ {FRAME_CHAR}{UNKNOWN_CHAR}] ?)([{FRAME_CHAR}|{{]) *[{FRAME_CHAR}|{{]$", grid[r].rstrip())
            if m and not all(grid[n][m.end(1):m.end(1) + 1] in (FRAME_CHAR, "|", "{", UNKNOWN_CHAR) for n in (r - 1, r + 1)):  # not a separator
                return r, m.end(1)
        return None

    def extract_directives(self, grid, colors=None, ctx=None, incap_slots=None, incap_names=None):
        """Translate the screen; an answer being typed is set apart from its question and put after the Korean."""
        def run(rows):
            return self._extract_directives(rows, colors, ctx, incap_slots, incap_names)

        cursor = self._find_input_cursor(grid) if grid else None
        if cursor:
            r, end = cursor
            line = grid[r][:end].rstrip()
            starts = [m.end() for m in re.finditer(r"[?:.!>][\"']?(?= |$)", line)]
            tries = [len(line), *(s for s in reversed(starts) if s < len(line))]
            tries.sort(key=lambda s: line[s - 1] != ":")  # "Name: y" is a field and an answer, not a phrase
        elif grid and self._typed_prompt and grid[self._typed_prompt[0]].startswith(self._typed_prompt[1] + " "):
            r, prompt = self._typed_prompt  # Enter was pressed: the cursor is gone, the answer still there
            end = len(grid[r].rstrip(f"{FRAME_CHAR}|")) - 1
            line, tries = grid[r][:end + 1].rstrip(), [len(prompt)]
        else:
            self._typed_prompt = None
            return run(grid)
        for start in tries:
            typed = line[start:].strip()
            rows = list(grid)
            rows[r] = line[:start] + " " * (end + 1 - start) + grid[r][end + 1:]
            directives = run(rows)
            on_row = [d for d in directives if d["row"] <= r < d["row"] + d.get("rows", 1)]
            asked = next((d for d in on_row if d.get("translated") and d["col"] < start <= d["col"] + d["span_cols"]), None)
            if not asked or (typed and any(not d.get("translated") for d in on_row)):
                continue
            if typed:
                self._typed_prompt = (r, line[:start])
                if asked["align"] in ("left", "center"):
                    asked["text"] += f" {typed}" + ("_" if cursor else "")
                    asked["span_cols"] = max(asked["span_cols"], end + 1 - asked["col"])
            return directives
        return run(grid)

    def _match_side_paragraphs(self, grid, colors, bg_grid, skip_rows):
        """Join multi-line prose sitting beside a left-side graphic/frame box (e.g. MM2 ending screen)."""
        num_rows = min(25, len(grid))
        rows_info = []
        for r in range(num_rows):
            if r in skip_rows:
                continue
            line = grid[r]
            rbg = bg_grid[r] if bg_grid and r < len(bg_grid) else None
            n = len(line)

            def _is_barrier(col):
                ch = line[col]
                if ch in (FRAME_CHAR, UNKNOWN_CHAR):
                    return True
                if ch == " " and rbg and col < len(rbg) and rbg[col] not in ("#000000", "#0000AA"):
                    return True
                return False

            box_r = n
            while box_r > 0 and _is_barrier(box_r - 1):
                box_r -= 1
            seg_l = box_r
            while seg_l > 0 and not _is_barrier(seg_l - 1):
                seg_l -= 1
            if seg_l < 8:
                continue
            seg = line[seg_l:box_r]
            txt = seg.strip()
            if not txt:
                continue
            c_min = seg_l + (len(seg) - len(seg.lstrip()))
            c_max = seg_l + len(seg.rstrip())
            has_left_unk = UNKNOWN_CHAR in line[:seg_l]
            rows_info.append({
                "r": r,
                "seg_l": seg_l,
                "box_r": box_r,
                "c_min": c_min,
                "c_max": c_max,
                "txt": txt,
                "has_left_unk": has_left_unk,
            })

        directives = []
        new_grid = list(grid)
        consumed = set()
        i = 0
        while i < len(rows_info):
            if i in consumed:
                i += 1
                continue
            chain = [rows_info[i]]
            j = i + 1
            while j < len(rows_info) and len(chain) < 14:
                prev = chain[-1]
                cur = rows_info[j]
                if (
                    cur["r"] != prev["r"] + 1
                    or abs(cur["seg_l"] - chain[0]["seg_l"]) > 2
                    or cur["box_r"] != chain[0]["box_r"]
                ):
                    break
                chain.append(cur)
                j += 1

            matched = False
            for count in range(len(chain), 1, -1):
                grp = chain[:count]
                if not any(g["has_left_unk"] for g in grp):
                    continue
                src = " ".join(g["txt"] for g in grp)
                ko = self.dict.lookup_sentence(src)
                if ko is not None:
                    r0 = grp[0]["r"]
                    r_end = grp[-1]["r"]
                    min_c = min(g["c_min"] for g in grp)
                    max_end = max(g["c_max"] for g in grp)
                    first_c = grp[0]["c_min"]
                    fg = colors[r0][first_c] if colors and r0 < len(colors) and first_c < len(colors[r0]) else "#FFFFFF"
                    bg = bg_grid[r0][first_c] if bg_grid and r0 < len(bg_grid) and first_c < len(bg_grid[r0]) else "#000000"
                    directives.append({
                        "row": r0,
                        "col": min_c,
                        "span_cols": max_end - min_c,
                        "rows": r_end - r0 + 1,
                        "text": ko,
                        "fg": fg,
                        "bg": bg,
                        "align": "left",
                        "src": src,
                        "translated": True,
                    })
                    for g in grp:
                        rr = g["r"]
                        new_grid[rr] = new_grid[rr][:min_c] + " " * (max_end - min_c) + new_grid[rr][max_end:]
                    for k in range(i, i + count):
                        consumed.add(k)
                    i += count
                    matched = True
                    break
            if not matched:
                i += 1
        return directives, new_grid

    def _extract_directives(self, grid, colors, ctx, incap_slots, incap_names):
        if not grid:
            return []
        num_rows = min(25, len(grid))
        # In MM2.CH, '{' (0x7B) is a horizontal box/underline bar and '|' (0x7C) is a vertical bar;
        # neither ever appears as English text. Convert them to FRAME_CHAR so borders are never overwritten.
        grid = [row.replace("{", FRAME_CHAR).replace("|", FRAME_CHAR) for row in grid]
        is_combat = self.is_combat_screen(grid)
        inv_grid = getattr(self, "_last_inverted", None)
        bg_grid = getattr(self, "_last_bg_colors", None)
        on_graphic_grid = getattr(self, "_last_on_graphic", None)
        cipher_reserved = set()
        if not is_combat:
            # Leave the two-line colored ciphers in the original pixel grid, including spaces.
            for r in range(num_rows - 1):
                b0 = _single_box_bounds(grid[r])
                b1 = _single_box_bounds(grid[r + 1])
                if b0 and b0 == b1:
                    s0 = grid[r][b0[0] : b0[1]].strip()
                    s1 = grid[r + 1][b1[0] : b1[1]].strip()
                    if s0 and s1 and text_hash(s0 + " " + s1) in self.dict.verbatim_pairs:
                        cipher_reserved.update((r, r + 1))
        # 0x17 is the status tick. '$', '<' and '>' share bitmaps with
        # directional arrows, so replace them only in directional commands.
        icons = []
        for r, line in enumerate(grid):
            if r in cipher_reserved:
                continue
            for match in re.finditer(r"✓|[↑↓←→]|[$<>](?=\s+(?:Forward|Move Back|Turn Left|Turn Rght)\b)", line, re.I):
                c = match.start()
                symbol = {"$": "↑", "<": "←", ">": "→"}.get(match[0], match[0])
                fg = colors[r][c] if colors and r < len(colors) and c < len(colors[r]) else "#FFFFFF"
                bg = bg_grid[r][c] if bg_grid and r < len(bg_grid) and c < len(bg_grid[r]) else "#000000"
                icons.append(dict(row=r, col=c, span_cols=1, rows=1, fg=fg, bg=bg,
                                  src=match[0], text=symbol, translated=True, align="center", symbol=True))
                if symbol == "✓":
                    grid[r] = grid[r][:c] + " " + grid[r][c+1:]
        # A popup hides parts of the screen below it: match its paragraphs on their own and
        # drop the clipped word fragments ('Rght', 'rols') left beside its border.
        popup = self._find_popup(grid, colors, bg_grid)
        popup_directives, clipped = [], []
        if popup:
            top, bottom, left, right = popup
            inner = [
                " " * (left + 1) + row[left + 1:right] + " " * (40 - right) if top <= r <= bottom else " " * 40
                for r, row in enumerate(grid)
            ]
            # Blank rows separate the title from the body, so match each block before joining blocks.
            done = set()
            blocks = [list(g) for blank, g in itertools.groupby(range(num_rows), lambda r: not inner[r].strip()) if not blank]
            for rows in blocks + [range(num_rows)]:
                found, _ = match_paragraphs(self.dict, inner, colors, inv_grid,
                                               skip_rows=done | (set(range(num_rows)) - set(rows)), bg_colors=bg_grid)
                popup_directives += found
                for d in found:
                    done.update(range(d["row"], d["row"] + d["rows"]))
            for d in popup_directives:
                d["align"], d["center_col"] = "center", (left + 1 + right) / 2
                for r in range(d["row"], d["row"] + d["rows"]):
                    grid[r] = grid[r][:left + 1] + " " * (right - left - 1) + grid[r][right:]
            for r in range(max(0, top - 1), min(num_rows, bottom + 2)):
                for c, slen, txt, *_ in self._split_row_spans(grid[r], None, None):
                    if (0 < c - right <= 2 or 0 <= left - (c + slen) <= 1) and self._translate_span(txt) is None:
                        clipped.append(dict(row=r, col=c, span_cols=slen, rows=1, fg="#FFFFFF", bg="#000000",
                                            src=txt, text="", translated=True, align="left"))
                        grid[r] = grid[r][:c] + " " * slen + grid[r][c + slen:]
        vp_directives = []
        qr_directives = []
        qr_reserved = set()
        if not is_combat:
            qr_directives, qr_reserved = self._extract_quickref_directives(grid, colors, bg_grid)
            vp_directives, grid = self._extract_viewport_overlays(grid, colors, on_graphic_grid, cipher_reserved | qr_reserved, popup)
        directives, reserved = (
            ([], set())
            if is_combat
            else match_paragraphs(self.dict, grid, colors, inv_grid, skip_rows=cipher_reserved | qr_reserved, bg_colors=bg_grid)
        )
        # A row of separate columns ("'E' Equip      'G' Gather  'R' Remove") may also be a known sentence;
        # joining it would lose the column positions, so leave it to the per-column pass.
        for d in [d for d in directives if d["rows"] == 1 and "  " in d["src"]]:
            cells = _MCGA_SPLIT_RE.split(d["src"].strip())
            if len(cells) > 1 and all(self._translate_span(s) for s in cells):
                directives.remove(d)
                reserved.discard(d["row"])
        if qr_directives:
            directives.extend(qr_directives)
            reserved.update(qr_reserved)
        if vp_directives:
            directives.extend(vp_directives)
        reserved.update(cipher_reserved)
        if not is_combat:
            side_directives, grid = self._match_side_paragraphs(grid, colors, bg_grid, reserved)
            if side_directives:
                directives.extend(side_directives)
        if not ctx and any(
            row.replace(FRAME_CHAR, " ").strip().upper().startswith(("SPELL BOOK", "CAST SPELL LEVEL:"))
            for row in grid
        ):
            ctx = "spellbook"
        elif not ctx and any(
            kw in row for row in grid[:6] for kw in ("(View All)", "Other Towns", "Characters", "Hirelings")
        ) and any("A-" in row for row in grid[4:12]):
            ctx = "roster"
        elif not ctx and any(
            kw in row for row in grid for kw in ("Press 1-4 to toggle", "1) Sounds")
        ):
            ctx = "controls"
        # Unify the stylized 3-line MM2 main title logo ('MIGHT' / 'and' / 'MAGIC') to '마이트' / '앤' / '매직'.
        is_logo_banner = (
            num_rows >= 8
            and "MIGHT" in grid[1]
            and "and" in grid[3]
            and "MAGIC" in grid[5]
        )
        logo_word_ko = {1: ("MIGHT", "마이트"), 3: ("AND", "앤"), 5: ("MAGIC", "매직")}
        raw_spans = []
        if is_combat:
            directives += self._join_wrapped_combat_lines(grid, colors, reserved)
        for r in range(num_rows):
            if r in reserved:
                continue
            rc = colors[r] if colors and r < len(colors) else None
            ri = inv_grid[r] if inv_grid and r < len(inv_grid) else None
            row_has_unk = UNKNOWN_CHAR in grid[r]
            for c, slen, txt, fg, is_inv_span, inv_flags in self._split_row_spans(grid[r], rc, ri):
                for scol, slen2, stext in self._split_multicol_span(c, txt):
                    if stext == txt:
                        slen2 = slen  # closed-up padding still has to be covered on screen
                    off = scol - c
                    sub_flags = inv_flags[off : off + slen2] if inv_flags else []
                    nonspace_cnt = max(1, sum(1 for ch in stext if ch != " "))
                    inv_cnt = sum(sub_flags)
                    is_inv = inv_cnt > (nonspace_cnt / 2.0)

                    inv_run = None
                    inv_bg = "#FFFFFF"
                    if not is_inv and inv_cnt > 0:
                        first = next((idx for idx, flag in enumerate(sub_flags) if flag), None)
                        if first is not None and first <= 3:
                            last = first + 1
                            while last < len(sub_flags) and sub_flags[last]:
                                last += 1
                            inv_run = (first, last)
                            if rc and (scol + first) < len(rc):
                                cand = rc[scol + first]
                                if cand not in ("#FFFFFF", "#CCCCCC", "#000000"):
                                    inv_bg = cand

                    hl_l, hl_r = scol, scol + slen2
                    if is_inv:
                        s_fg = "#111827"
                        s_bg = "#FFFFFF"
                        rbg = bg_grid[r] if bg_grid and r < len(bg_grid) else []
                        cell_bg = rbg[scol] if scol < len(rbg) else "#000000"
                        if cell_bg not in ("#000000", "#0000AA"):
                            s_bg = cell_bg  # rc holds the letter color when the box itself is colored
                        elif rc and scol < len(rc) and rc[scol] not in ("#FFFFFF", "#CCCCCC", "#000000"):
                            s_bg = rc[scol]
                        while hl_l > 0 and hl_l <= len(rbg) and rbg[hl_l - 1] == s_bg and grid[r][hl_l - 1] == " ":
                            hl_l -= 1
                        while hl_r < len(rbg) and rbg[hl_r] == s_bg and grid[r][hl_r] == " ":
                            hl_r += 1
                    else:
                        s_fg = rc[scol] if rc and scol < len(rc) else fg
                        s_bg = (
                            bg_grid[r][scol]
                            if bg_grid and r < len(bg_grid) and scol < len(bg_grid[r])
                            else "#000000"
                        )

                    align = "center" if stext.upper() in ("(EQUIPPED)", "(BACKPACK)", "OFF") else "left"
                    if _MM2_SPLIT_ROSTER_CLS_RE.match(txt) and off:
                        ko = self._translate_span(stext, ctx="roster", combat=is_combat)
                    elif _MM2_SPLIT_ROSTER_CLS_RE.match(txt):
                        ko = None  # roster row: the part before the class is a character name
                    elif is_logo_banner and r in logo_word_ko and stext.strip().upper() == logo_word_ko[r][0]:
                        ko = logo_word_ko[r][1]
                    elif ctx == "controls" and slen2 == 1:  # "/" and delay digits, also when 3D scenery shares the row
                        ko, align = stext, "center"
                    else:
                        ko = self._translate_span(stext, ctx=ctx, combat=is_combat)
                    if ko is not None:
                        leader = _MENU_LEADER_RE.match(stext)
                        center_col = None
                        leader_meta = {}
                        draw_col = scol
                        draw_span = slen2
                        m_lc = _MM2_LEADER_CREATE_RE.match(stext)
                        m_lr = _MM2_LEADER_RES_RE.match(stext) if not m_lc else None
                        m_lt = _MM2_LEADER_CTRL_RE.match(stext) if not (m_lc or m_lr) else None
                        if stext.upper() in ("(EQUIPPED)", "(BACKPACK)"):
                            leader_meta = {"dash_sides": True}  # the Korean is shorter; extend the rule up to it
                        elif m_lc:
                            align = "leader_fill"
                            leader_meta = {
                                "leader_left": f"{m_lc.group(1).upper()} - {_MM2_CREATE_STAT_KO[m_lc.group(2).upper()]}",
                                "leader_char": ".",
                                "leader_right": "=",
                            }
                        elif m_lr:
                            align = "leader_fill"
                            leader_meta = {
                                "leader_left": f"{_MM2_RES_ELEM_KO[m_lr.group(1).upper()]} ",
                                "leader_char": "-",
                                "leader_right": "",
                            }
                        elif m_wound := _MM2_WOUNDED_RE.fullmatch(stext):
                            name_ko, status_ko = ko[:-1].rsplit(" (", 1)
                            align = "leader_fill"
                            leader_meta = {"leader_left": name_ko, "leader_char": ".", "leader_right": f"/{status_ko}"}
                        elif m_lt:
                            align = "leader_fill"
                            lbl_ko = "효과음" if m_lt.group(2).upper() == "SOUNDS" else "이동음"
                            leader_meta = {
                                "leader_left": f"{m_lt.group(1)}) {lbl_ko}",
                                "leader_char": " ",
                                "leader_right": "/",
                            }
                        else:
                            m_pe = _MM2_PROF_EQ_COL_RE.match(stext)
                            if m_pe and scol >= 23:
                                eq_col = scol + stext.index("=")
                                target_col = eq_col - 5
                                if target_col < scol and not grid[r][target_col:scol].strip():
                                    draw_span = (scol + slen2) - target_col
                                    draw_col = target_col
                            box_l, box_r = _compartment_bounds(grid[r], scol, scol + slen2)
                            m_sk_ml = _MM2_SINGLE_KEY_PREFIX_RE.match(stext) if slen2 <= 14 else None
                            if leader and not inv_run and ko.startswith(leader[1]):
                                align = "menu_leader"
                                leader_cols = len(leader[1])
                            elif m_sk_ml and not inv_run and ko.startswith(m_sk_ml.group(1) + " "):
                                align = "menu_leader"
                                leader_cols = 2
                            elif (  # caption set into a border line, e.g. ('ESC' to go back)
                                align == "left"
                                and grid[r][max(0, scol - 3):scol] == FRAME_CHAR * 3 == grid[r][scol + slen2:scol + slen2 + 3]
                            ):
                                align = "center"
                                center_col = scol + slen2 * 0.5
                            elif (
                                is_combat
                                and align == "left"
                                and not inv_run
                                and not is_inv
                                and box_r - box_l >= 16
                                and not _HOTKEY_PREFIX_RE.match(stext)
                                and "-" not in stext
                                and (scol - box_l) >= 3
                                and (box_r - (scol + slen2)) >= 3
                                and abs((scol - box_l) - (box_r - (scol + slen2))) <= 1
                            ):
                                align = "center"
                                center_col = (box_l + box_r) * 0.5
                            elif (
                                not is_combat
                                and align == "left"
                                and not inv_run
                                and not is_inv
                                and _is_underline_anchored(grid, r, scol, scol + slen2, box_l, box_r)
                            ):
                                align = "center"
                                center_col = scol + slen2 * 0.5
                            elif (
                                is_combat
                                and align == "left"
                                and not inv_run
                                and not is_inv
                                and box_r - box_l >= 16
                                and not _HOTKEY_PREFIX_RE.match(stext)
                                and "-" not in stext
                                and (scol - box_l) >= 3
                                and (box_r - (scol + slen2)) >= 3
                                and abs((scol - box_l) - (box_r - (scol + slen2))) <= 1
                            ):
                                align = "center"
                                center_col = (box_l + box_r) * 0.5
                            elif (
                                not is_combat
                                and align == "left"
                                and not inv_run
                                and not is_inv
                                and not _HOTKEY_PREFIX_RE.match(stext)
                                and not any(ch not in (" ", FRAME_CHAR, UNKNOWN_CHAR) for ch in (grid[r][box_l:scol] + grid[r][scol + slen2 : box_r]))
                                and MM1ScreenExtractor._is_centered_span(grid, r, scol, slen2)
                            ):
                                align = "center"
                        row_is_gfx = bool(
                            on_graphic_grid
                            and r < len(on_graphic_grid)
                            and any(on_graphic_grid[r][cc] for cc in range(scol, min(40, scol + slen2)))
                        )
                        box_l, box_r = _compartment_bounds(grid[r], scol, scol + slen2)
                        row_is_gfx = row_is_gfx and box_l < 27  # the side panel's title sits on black, above the map
                        if align == "left" and hl_l < scol and hl_r > scol + slen2 and abs(scol - hl_l - (hl_r - scol - slen2)) <= 1:
                            # A title centered in its highlight box: repaint the whole box so no edge shows.
                            draw_col, draw_span, align = hl_l, hl_r - hl_l, "center"
                        directives.append({
                            "row": r,
                            "col": draw_col,
                            "span_cols": draw_span,
                            "rows": 1,
                            "text": ko,
                            "fg": "#FFFFFF" if row_is_gfx else s_fg,
                            "bg": "#0B0F19" if row_is_gfx else s_bg,
                            "align": align,
                            **leader_meta,
                            **({"center_col": center_col} if center_col is not None else {}),
                            **({"leader_cols": leader_cols} if align == "menu_leader" else {}),
                            **({"on_graphic": True, "box_l": box_l, "box_r": box_r} if row_is_gfx else {}),
                            "src": stext,
                            "translated": True,
                            "inv_run": inv_run,
                            "inv_bg": inv_bg,
                        })
                    else:
                        raw_spans.append((r, scol, slen2, stext, s_fg, s_bg, row_has_unk, is_inv, inv_run, inv_bg))

        # Multi-line paragraph join (2..14 consecutive untranslated lines)
        used = set() if is_combat else self._join_column_sentences(grid, directives, raw_spans)
        for i in range(len(raw_spans)):
            if i in used:
                continue
            r0, c0, l0, t0, fg0, bg0, row_unk0, is_inv0, inv_run0, inv_bg0 = raw_spans[i]
            matched = False
            for count in range(min(14, len(raw_spans) - i), 1, -1):
                group = raw_spans[i : i + count]
                if any((i + k) in used for k in range(count)):
                    continue
                if all(
                    1 <= (group[k][0] - group[k - 1][0]) <= 2
                    and (abs(group[k][1] - c0) <= 6 or (group[k - 1][1] + group[k - 1][2]) >= 32)
                    for k in range(1, count)
                ):
                    joined = " ".join(g[3] for g in group)
                    ko = self._translate_span(joined, ctx=ctx, combat=is_combat)
                    if ko is not None:
                        min_col = min(g[1] for g in group)
                        max_end = max(g[1] + g[2] for g in group)
                        centered = not is_combat and all(
                            MM1ScreenExtractor._is_centered_span(grid, rr, cc, ll)
                            for rr, cc, ll, *_ in group
                        )
                        directives.append({
                            "row": r0,
                            "col": min_col,
                            "span_cols": max_end - min_col,
                            "rows": group[-1][0] - r0 + 1,
                            "text": ko,
                            "fg": fg0,
                            "bg": bg0,
                            "align": "center" if centered else "left",
                            "src": joined,
                            "translated": True,
                        })
                        for k in range(count):
                            used.add(i + k)
                        matched = True
                        break
            if not matched:
                b_l, b_r = _compartment_bounds(grid[r0], c0, c0 + l0)
                comp_has_unk = UNKNOWN_CHAR in grid[r0][b_l:b_r]
                # Never overwrite partial untranslated fragments inside the 3D exploration viewport
                # (e.g. building signs drawn over sky/clouds/stone in cols 1..27, rows 1..15).
                in_3d_viewport = (not is_combat) and (1 <= r0 <= 15) and b_l <= 1 and b_r <= 28 and comp_has_unk
                if not in_3d_viewport and _should_render_untranslated(t0, row_unk0, is_inv0):
                    if l0 == 1 or re.fullmatch(r"1(?:\s+\d)+", t0):
                        u_align = "center" if l0 == 1 else "cell_grid"
                    else:
                        u_align = "left"
                    directives.append({
                        "row": r0,
                        "col": c0,
                        "span_cols": l0,
                        "rows": 1,
                        "text": t0,
                        "fg": fg0,
                        "bg": bg0,
                        "align": u_align,
                        "src": t0,
                        "translated": False,
                        "inv_run": inv_run0,
                        "inv_bg": inv_bg0,
                    })

                    if not RELEASE and len(t0) >= 4 and any(c.isalpha() for c in t0) and t0 not in self._logged_untranslated:
                        self._logged_untranslated.add(t0)
                        MM1ScreenExtractor._log_untranslated(self, t0)

        party_by_slot = {}
        if is_combat:
            for row in grid[14:24]:
                for entry in _MCGA_SPLIT_RE.split(row.replace(FRAME_CHAR, " ").strip()):
                    m_slot = _MM2_SLOT_NAME_RE.fullmatch(entry)
                    if m_slot:
                        party_by_slot[int(m_slot.group(2))] = m_slot.group(3).split("/")[0].strip().upper()
            party_names = set(party_by_slot.values()) | self.party_names
            last_actor_side = None
            # MM2 prints its combat log in the box at rows 15-17, above the party list (MM1: rows 19+).
            for d in sorted((d for d in directives if d["row"] >= 15), key=lambda x: (x["row"], x["col"])):
                fg_ov, is_bold, last_actor_side = self.classify_combat_style(
                    d["src"], party_names, last_actor_side
                )
                if fg_ov and d["bg"] == "#000000":
                    if ": " in d["text"]:
                        d["effect_fg"] = fg_ov
                        if is_bold:
                            d["effect_bold"] = True
                    else:
                        d["fg"] = fg_ov
                        if is_bold:
                            d["bold"] = True
                elif is_bold:
                    if ": " in d["text"]:
                        d["effect_bold"] = True
                    else:
                        d["bold"] = True

        incap_slots_set = set(incap_slots or ())
        incap_names_set = {" ".join(n.split()).upper() for n in (incap_names or ()) if n}
        if incap_names_set and party_by_slot:
            incap_slots_set.difference_update(party_by_slot)
            incap_slots_set.update(slot for slot, name in party_by_slot.items() if name in incap_names_set)
        if incap_slots_set or incap_names_set:
            for d in directives:
                if d.get("bg") != "#000000":
                    continue
                src_u = " ".join(d.get("src", "").strip().split()).upper()
                if not src_u:
                    continue
                if is_combat and 2 <= d["row"] <= 7 and d["col"] <= 10:
                    mf = _MM2_FORMATION_SLOT_RE.match(src_u)
                    if mf and int(mf.group(1)) in incap_slots_set:
                        d["fg"] = INCAP_FG
                    continue
                ms = _MM2_SLOT_NAME_RE.match(src_u)
                if ms and d.get("translated") is False and (
                    ms.group(3).strip() in incap_names_set
                    or (not incap_names_set and int(ms.group(2)) in incap_slots_set)
                ):
                    d["fg"] = INCAP_FG
                    continue
                mn = _MM2_NUM_NAME_RE.match(src_u)
                if mn and mn.group(3).strip() in incap_names_set:
                    d["fg"] = INCAP_FG
                    continue
                ma = _MM2_ALPHA_NAME_RE.match(src_u)
                if ma and ma.group(2).strip() in incap_names_set:
                    d["fg"] = INCAP_FG
                    continue
                if src_u in incap_names_set:
                    d["fg"] = INCAP_FG

        if not is_combat:
            for d in directives:
                if not (
                    d.get("translated")
                    and d["row"] >= 17
                    and d["col"] <= 2
                    and not grid[d["row"]][: d["col"]].strip(f" {FRAME_CHAR}")
                    and d["bg"] == "#000000"
                    and d["align"] == "left"
                    and not d.get("inv_run")
                    and not _MM2_PROMPT_YN_RE.match(d["src"])
                ):
                    continue
                start = d["row"]
                box = _single_box_bounds(grid[start])
                if not box:
                    continue
                box_l, box_r = box
                end = start + d.get("rows", 1)
                if end == start + 1 and (
                    grid[start][box_l:box_r].strip() != d["src"] or _HOTKEY_PREFIX_RE.match(d["src"])
                    or d["src"][-1:] not in ".!?\"'"  # "Gold=49" is a field, not something being said
                ):
                    continue
                if any(
                    other is not d and other["row"] < end and other["row"] + other.get("rows", 1) > start
                    for other in directives
                ):
                    continue
                while (
                    end < num_rows
                    and FRAME_CHAR not in grid[end][box_l:box_r]
                    and not grid[end][box_l:box_r].strip()
                    and not (grid[end][:box_l].strip(f" {FRAME_CHAR}") or grid[end][box_r:].strip(f" {FRAME_CHAR}"))
                ):
                    end += 1
                d["dialogue_end"] = end

        # Right-align numeric values sitting right after a leader_fill field, shop item slot,
        # or Protect sidebar label ('Light', 'Magic', 'Forces') on the same row.
        leader_rows = {}
        item_slot_rows = set()
        protect_rows = set()
        for d in directives:
            if d.get("align") == "leader_fill":
                leader_rows.setdefault(d["row"], []).append(d["col"] + d["span_cols"])
            elif ctx != "controls" and d.get("rows", 1) == 1 and re.match(r"^[A-F1-8]\)\s*\S", d.get("src", "")):
                item_slot_rows.add(d["row"])
            elif d.get("rows", 1) == 1 and d["col"] >= 27 and d.get("src", "").strip().upper() in ("MAGIC", "FORCES", "LIGHT"):
                protect_rows.add(d["row"])
        if leader_rows or item_slot_rows or protect_rows:
            for d in directives:
                if d.get("rows", 1) != 1 or d.get("keep_align"):
                    continue
                txt = d.get("text", "")
                if re.fullmatch(r"\d{1,5}[%K]?", txt):
                    if any(0 <= (d["col"] - end_c) <= 6 for end_c in leader_rows.get(d["row"], ())):
                        d["align"] = "right"
                    elif d["row"] in item_slot_rows and d["col"] >= 18:
                        d["align"] = "right"
                    elif d["row"] in protect_rows and d["col"] >= 32:
                        d["align"] = "right"
                elif d["row"] in protect_rows and d["col"] >= 32 and re.fullmatch(r"\(?\s*\d{1,3}\s*\)", txt):
                    d["align"] = "right"

        if not is_combat:
            apply_layout_alignment(grid, directives)
        self._mark_item_alignments(grid, directives)

        for icon in icons:
            if icon["text"] == "✓":
                entry = re.match(r"\s*([1-8])\)", grid[icon["row"]][icon["col"]+1:])
                if entry and int(entry[1]) in incap_slots_set:
                    icon["fg"] = INCAP_FG
        directives.extend(icons + popup_directives + clipped)

        # Covers are padded to hide scaled glyph edges. Only a popup's outer frame touches its cell edge, so
        # only text outside it drops the padding; other frames leave a gap, and need it to hide descenders.
        def _frame_in(r, c0, c1):
            if not top - 1 <= r <= bottom + 1:
                return False
            cols = range(max(c0, left), min(c1, right + 1))
            return bool(cols) and (r in (top - 1, bottom + 1) or left in cols or right in cols)
        for d in directives if popup else ():
            r0, r1, c0, c1 = d["row"], d["row"] + d.get("rows", 1), d["col"], d["col"] + d["span_cols"]
            if top <= r0 <= bottom and left < c0 < right:
                continue
            d["frame_sides"] = "".join(side for side, hit in (
                ("t", _frame_in(r0 - 1, c0, c1)), ("b", _frame_in(r1, c0, c1)),
                ("l", c0 > 0 and any(_frame_in(r, c0 - 1, c0) for r in range(r0, r1))),
                ("r", any(_frame_in(r, c1, c1 + 1) for r in range(r0, r1))),
            ) if hit)
        if reserved or icons:
            directives.sort(key=lambda d: (d["row"], d["col"]))
        return directives

    def _find_first_monster_en(self, grid, row_end=15):
        for line in grid[:row_end]:
            seg = line[10:].strip()
            if not seg:
                continue
            m = re.match(r"^[+\-*]?[A-Z]\)\s*([A-Za-z0-9' -]+?)(?:\.*\s*\(.*|\.{2,}.*)?$", seg)
            if m:
                name_en = " ".join(m.group(1).strip().split()).upper()
                if name_en in self.dict.monsters:
                    return name_en
        return None

    def _extract_mcga_portrait(self, raw_buf):
        if not raw_buf or len(raw_buf) < 64000:
            return None
        pw, ph = 104, 96
        pixels = bytearray(pw * ph)
        for ry in range(ph):
            off = (16 + ry) * 320 + 64
            pixels[ry * pw : (ry + 1) * pw] = raw_buf[off : off + pw]
        border_cols = (7, 14, 15)
        top_ok = any(sum(1 for x in range(8, 96) if pixels[y * pw + x] in border_cols) >= 60 for y in range(0, 4))
        bot_ok = any(sum(1 for x in range(8, 96) if pixels[y * pw + x] in border_cols) >= 60 for y in range(92, 96))
        left_ok = any(sum(1 for y in range(8, 88) if pixels[y * pw + x] in border_cols) >= 50 for x in range(0, 4))
        right_ok = any(sum(1 for y in range(8, 88) if pixels[y * pw + x] in border_cols) >= 50 for x in range(100, 104))
        if not (top_ok and bot_ok and left_ok and right_ok):
            return None
        from PIL import Image
        rgb = bytearray(pw * ph * 3)
        for i, ci in enumerate(pixels):
            r, g, b = EGA_RGB[ci & 0x0F]
            j = i * 3
            rgb[j], rgb[j + 1], rgb[j + 2] = r, g, b
        return Image.frombytes("RGB", (pw, ph), bytes(rgb))

    def update_encounter_portrait(self, mode, raw_buf, grid):
        if not raw_buf or not grid or len(grid) < 25:
            return False
        if grid[0].lstrip().upper().startswith("COMBAT") or grid[1].lstrip().upper().startswith("ROUND #"):
            return False
        is_enc = any(("A-ATTACK" in r.upper() or "ENCOUNTER!" in r.upper()) for r in grid[15:25])
        mon_en = self._find_first_monster_en(grid, row_end=12)
        if not is_enc and mon_en is None:
            return False
        img = self._extract_mcga_portrait(raw_buf) if mode == "MCGA" else None
        if img is None:
            return False
        self.last_encounter_portrait = img
        if mon_en:
            self.portrait_cache[mon_en] = img
        return True

    def get_combat_portrait(self, grid):
        if not grid or len(grid) < 2:
            return None
        is_combat = (
            grid[0].lstrip().upper().startswith("COMBAT")
            or grid[1].lstrip().upper().startswith("ROUND #")
            or any("OPTIONS FOR:" in r.upper() for r in grid[14:24])
        )
        if not is_combat:
            return None
        if any("VICTORY!" in r.upper() or "YOUR PARTY HAS WON" in r.upper() for r in grid[:16]):
            return None
        mon_en = self._find_first_monster_en(grid, row_end=15)
        if mon_en and mon_en in self.portrait_cache:
            return self.portrait_cache[mon_en]
        return self.last_encounter_portrait

    def detect_active_character(self, grid, inv_grid, party):
        if not grid or not party:
            return None
        def _norm(s):
            return " ".join(s.strip().split()).upper()

        by_slot = {i: ch for i, ch in enumerate(party, 1)}
        by_name = {_norm(ch["name"]): ch for ch in party if ch.get("name")}

        grid = [line.translate(str.maketrans({FRAME_CHAR: " ", "|": " ", "✓": " "})) for line in grid]
        for r in range(min(24, len(grid))):
            pos = grid[r].upper().find("OPTIONS FOR:")
            if pos != -1:
                after = grid[r][pos + len("OPTIONS FOR:") :]
                for line in (after, *grid[r + 1 : r + 3]):
                    name = _norm(re.split(r" {2,}|\s+[A-Z]-[A-Za-z]", line.strip(), maxsplit=1)[0])
                    if name in by_name:
                        return by_name[name]

        # inv_grid is no hint here: MM2 inverts a party name for a bad condition (2COMBAT.OVL 0x216C), not for its turn.
        for r in range(15, min(22, len(grid))):
            if "GOLD=" in grid[r][:14].upper() and r > 0:
                nm = _norm(grid[r - 1][:18])
                if nm in by_name:
                    return by_name[nm]

        profile = re.match(r"^\s*[A-X1-8]\)\s*([^:]+):", grid[0], re.I)
        if profile:
            return by_name.get(_norm(profile[1]))
        m_hdr = re.match(r"^(?:([1-8])\)?\s+)?([A-Za-z0-9' -]{2,15}?)(?:\s{2,}|:|$)", grid[0].strip())
        if m_hdr:
            nm = _norm(m_hdr.group(2))
            if nm in by_name:
                return by_name[nm]
            if m_hdr.group(1):
                ch = by_slot.get(int(m_hdr.group(1)))
                if ch:
                    return ch

        for r in range(min(25, len(grid))):
            m = re.match(r"^(?:[1-8]\)\s+)?([A-Za-z0-9' -]{2,14})\s*:", grid[r].strip())
            if m:
                ch = by_name.get(_norm(m.group(1)))
                if ch:
                    return ch
        return None

    @staticmethod
    def cast_prompt(grid):
        """Return (prompt visible, entered circle), including wrapped input."""
        rows = [line.replace(FRAME_CHAR, " ").replace("|", " ").strip() for line in grid or ()]
        for i, line in enumerate(rows):
            if not re.search(r"\bCAST\s+SPELL\b", line, re.I):
                continue
            prompt = " ".join(rows[i:i+2])
            m = re.search(r"\bCAST\s+SPELL\s+LEVEL\s*[:=]\s*([1-9](?!\d))?", prompt, re.I)
            if m:
                return True, int(m[1]) if m[1] else None
        return False, None

    @staticmethod
    def detect_cast_spell_level(grid):
        return MM2ScreenExtractor.cast_prompt(grid)[1]
