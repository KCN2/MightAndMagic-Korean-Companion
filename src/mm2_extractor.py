"""
mm2_extractor.py - VGA Mode 13h (MCGA 320x200x8bpp) & EGA Mode 0Dh 40x25 Screen Extractor for MM2.
"""

import json
import os
import re
import time

from mm_build_flags import RELEASE
from mm_dict import DictionaryManager, resource_path, text_hash
from mm1_extractor import (
    CGA_PALETTE,
    COMBAT_FAVORABLE_FG,
    COMBAT_UNFAVORABLE_FG,
    EGA_PALETTE,
    EGA_RGB,
    FRAME_CHAR,
    INCAP_FG,
    MM1ScreenExtractor, match_paragraphs,
    UNKNOWN_CHAR,
    _ALPHA_NAME_RE,
    _FORMATION_TOKEN_RE,
    _HOTKEY_PREFIX_RE,
    _MENU_LEADER_RE,
    _PROMPT_YN_RE,
    _SINGLE_KEY_PREFIX_RE,
    _SPLIT_SLOT_ITEM_PRICE_RE,
    _SPLIT_TWO_HOTKEYS_RE,
    _is_frame_glyph,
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
_MM2_SLOT_ITEM_PRICE_RE = re.compile(r"^([A-F1-8]\)(?:-|\s*)(.+?))(\s+)(\d{1,5}|-{2,4})$", re.I)
_MM2_SINGLE_KEY_PREFIX_RE = re.compile(r"^([A-Z#])\s+([A-Za-z][A-Za-z\s]{2,})$")

_MM2_DEATH_VERBS = (
    "GOES DOWN", "DIES", "IS KILLED", "IS ERADICATED",
    "TURNS TO STONE", "COLLAPSES", "IS ASSASSINATED", "DISINTEGRATED",
)
_MM2_AFFLICT_VERBS = (
    "FALLS ASLEEP", "IS CURSED", "IS AGED", "IS POISONED", "IS DISEASED",
    "IS SILENCED", "IS PARALYZED", "IS WEAKENED", "IS FRIGHTENED", "IS SLEPT",
    "IS HELD", "IS MINDLESS", "IS ENCASED", "LOST GOLD", "LOST GEMS",
    "LOST FOOD", "LOST ALL ", "LOST ITEM", "LOST BACKPACK", "LOST VALUABLES",
    "LOST STATISTICS", "LOST LEVEL", "LOST EXPERIENCE", "LOST SPELL POINTS",
    "ITEMS SCRAMBLED",
)
_MM2_HIT_RE = re.compile(r"^(?:\d+\s+TIMES?\s+)?HIT(?:\s+\d+\s+TIMES?)?\s+FOR\s+\d+\s+PTS?\.?!?$" )
_MM2_MISS_RE = re.compile(r"^(?:ONCE|\d+\s+TIMES?)\s+(?:AND\s+)?MISS(?:ED|ES)!?$")
_MM2_TAKES_DMG_RE = re.compile(r"^(.+?)\s+(?:RESISTED AND\s+)?TAKES\s+\d+\s+(?:POINTS?(?:\s+OF\s+DAMAGE)?|PTS?\.?)!?$")
_MM2_NEUTRAL_RE = re.compile(
    r"^(.+?)\s+(?:ATTACKS|FIGHTS|CHARGES|BATTLES|THRUSTS AT|SLASHES AT|STRIKES AT|"
    r"ENGAGES|BACK STABS|CRITICALS|SHOOTS|CASTS(?:\s+A\s+SPELL:)?|BREATHES|"
    r"SPRAYS POISON|SPRAYS ACID|GAZES|EXPLODES|DRAINS |VAPORIZES VALUABLES|"
    r"JUGGLES PARTY|FRENZIES|SWARMS|ADVANCES!|WAITS FOR OPENING!|ADDS FRIENDS!)(?:\s|$)"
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
        self.last_encounter_portrait = None
        self.portrait_cache = {}

    def _load_glyphs(self):
        path = resource_path("mm2_glyphs.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.glyphs = data.get("glyphs", {})
            self._glyphs_bytes = {bytes.fromhex(k): v for k, v in self.glyphs.items()}
            self._frame_bytes = {bytes.fromhex(k) for k in data.get("frame_glyphs", [])}

    def reset(self):
        self.vga_base = None
        self.vga_layout = "mcga"
        self._last_scan_ts = 0.0
        self._last_raw_buf = None
        self._last_decoded = None
        self._vga_bad_streak = 0
        self._vga_no_text_since = None
        self._vga_confirmed = False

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

    def decode_mcga(self, buf):
        """Decode 64,000-byte VGA Mode 13h (320x200x8bpp) linear framebuffer -> (grid, colors)."""
        if not buf or len(buf) < 64000:
            return None, None
        grid = []
        colors = []
        inverted_grid = []
        for row in range(25):
            r_chars = []
            r_cols = []
            r_inv = []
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
                    r_chars.append(" ")
                    r_cols.append("#FFFFFF")
                    r_inv.append(False)
                    continue

                # Background color is pixel[0] or most frequent pixel in cell
                bg_px = max(counts, key=counts.get)
                mask = bytearray(8)
                fg_counts = {}
                for y in range(8):
                    off = (base_y + y) * 320 + base_x
                    m = 0
                    for x in range(8):
                        px = buf[off + x]
                        if px != bg_px:
                            m |= 0x80 >> x
                            fg_counts[px] = fg_counts.get(px, 0) + 1
                    mask[y] = m

                ch, _known, is_inv = self.decode_cell_glyph(mask)
                if not _known and bg_px != 0:
                    # Try treating color 0 as background in case text fills >50% of cell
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
                        ch, is_inv, fg_counts = ch0, inv0, fg0

                dom_fg = max(fg_counts, key=fg_counts.get) if fg_counts else 15
                if _known and not is_inv and bg_px in (7, 10, 11, 14, 15) and dom_fg in (0, 1, 4, 8):
                    is_inv = True
                r_chars.append(ch)
                r_inv.append(is_inv)
                r_cols.append(self._mcga_color_hex(dom_fg))
            grid.append("".join(r_chars))
            colors.append(r_cols)
            inverted_grid.append(r_inv)
        self._last_inverted = inverted_grid
        return grid, colors

    def _decode_ega_cells(self, get_planes_fn):
        grid = []
        colors = []
        inverted_grid = []
        for row in range(25):
            r_chars = []
            r_cols = []
            r_inv = []
            base_y = row * 8
            for col in range(40):
                mask = bytearray(8)
                planes_rows = []
                nonzero = False
                same_planes = True
                for y in range(8):
                    p0, p1, p2, p3 = get_planes_fn(base_y + y, col)
                    m = p0 | p1 | p2 | p3
                    mask[y] = m
                    if m:
                        nonzero = True
                        if same_planes and not (p0 == p1 == p2 == p3):
                            same_planes = False
                    planes_rows.append((p0, p1, p2, p3))
                if not nonzero:
                    r_chars.append(" ")
                    r_inv.append(False)
                    r_cols.append("#FFFFFF")
                    continue
                ch, _known, is_inv = self.decode_cell_glyph(mask)
                r_chars.append(ch)
                r_inv.append(is_inv)
                if same_planes:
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
            grid.append("".join(r_chars))
            colors.append(r_cols)
            inverted_grid.append(r_inv)
        self._last_inverted = inverted_grid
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

    def _split_row_spans(self, row_str, row_colors, row_inv):
        spans = []
        col = 0
        n = len(row_str)
        while col < n:
            ch = row_str[col]
            if ch in (" ", FRAME_CHAR, UNKNOWN_CHAR):
                col += 1
                continue
            start = col
            space_run = 0
            while col < n:
                c = row_str[col]
                if c in (FRAME_CHAR, UNKNOWN_CHAR):
                    break
                if c == " ":
                    space_run += 1
                    if space_run >= 2:
                        break
                else:
                    space_run = 0
                col += 1
            end = col
            while end > start and row_str[end - 1] == " ":
                end -= 1
            text = row_str[start:end]
            if text:
                fg = row_colors[start] if row_colors else "#FFFFFF"
                inv_flags = [row_inv[i] for i in range(start, end)] if row_inv else []
                is_inv = any(inv_flags)
                spans.append((start, end - start, text, fg, is_inv, inv_flags))
        return spans

    def _translate_span(self, text, ctx=None, combat=None):
        """Translate a single line/segment, preserving hotkeys ('A) ', 'B ...')."""
        t = text.strip()
        if not t or len(t) <= 1 or t.isdigit():
            return None

        ko = self.dict.lookup(t, ctx=ctx, combat=combat)
        if ko is not None:
            return ko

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

        m_yn = _MM2_PROMPT_YN_RE.match(t)
        if m_yn:
            ko_body = self.dict.lookup(m_yn.group(1), ctx=ctx, combat=combat)
            if ko_body is not None:
                return f"{ko_body} (Y/N)?"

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

        m = _SPLIT_TWO_HOTKEYS_RE.match(span_text.upper())
        if m:
            left = span_text[: len(m.group(1))]
            right = span_text[m.start(3) :]
            if self.dict.lookup(left) is not None and self.dict.lookup(right) is not None:
                return [(col, len(left), left), (col + m.start(3), len(right), right)]

        m_ip = _MM2_SLOT_ITEM_PRICE_RE.match(span_text)
        if m_ip:
            full_key = m_ip.group(1).strip().upper()
            item_key = m_ip.group(2).strip().upper()
            if item_key in self.dict.items or item_key in self.dict.ui or self.dict.lookup(full_key) is not None:
                return [
                    (col, len(m_ip.group(1)), m_ip.group(1)),
                    (col + m_ip.start(4), len(m_ip.group(4)), m_ip.group(4)),
                ]
        return [(col, len(span_text), span_text)]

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

    def extract_directives(self, grid, colors=None, ctx=None, incap_slots=None, incap_names=None):
        if not grid:
            return []
        num_rows = min(25, len(grid))
        is_combat = (
            len(grid) >= 2
            and (
                grid[0].lstrip().upper().startswith("COMBAT")
                or grid[1].lstrip().upper().startswith("ROUND #")
                or any(
                    "D-DELAY P-PROT Q-QUICK" in r.upper()
                    or "OPTIONS FOR:" in r.upper()
                    or ("F-FIGHT" in r.upper() and "B-BLOCK" in r.upper())
                    for r in grid[:num_rows]
                )
            )
        )
        inv_grid = getattr(self, "_last_inverted", None)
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
        directives, reserved = (
            ([], set())
            if is_combat
            else match_paragraphs(self.dict, grid, colors, inv_grid, skip_rows=cipher_reserved)
        )
        reserved.update(cipher_reserved)
        if not ctx and any(
            row.replace(FRAME_CHAR, " ").strip().upper().startswith(("SPELL BOOK", "CAST SPELL LEVEL:"))
            for row in grid
        ):
            ctx = "spellbook"
        raw_spans = []
        for r in range(num_rows):
            if r in reserved:
                continue
            rc = colors[r] if colors and r < len(colors) else None
            ri = inv_grid[r] if inv_grid and r < len(inv_grid) else None
            row_has_unk = UNKNOWN_CHAR in grid[r]
            for c, slen, txt, fg, is_inv_span, inv_flags in self._split_row_spans(grid[r], rc, ri):
                for scol, slen2, stext in self._split_multicol_span(c, txt):
                    off = scol - c
                    sub_flags = inv_flags[off : off + slen2] if inv_flags else []
                    nonspace_cnt = max(1, sum(1 for ch in stext if ch != " "))
                    inv_cnt = sum(sub_flags)
                    is_inv = inv_cnt > (nonspace_cnt / 2.0)

                    inv_run = None
                    inv_bg = "#E2E8F0"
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

                    if is_inv:
                        s_fg = "#111827"
                        s_bg = "#E2E8F0"
                        if rc and scol < len(rc) and rc[scol] not in ("#FFFFFF", "#CCCCCC", "#000000"):
                            s_bg = rc[scol]
                    else:
                        s_fg = rc[scol] if rc and scol < len(rc) else fg
                        s_bg = "#000000"

                    align = "center" if stext.upper() in ("(EQUIPPED)", "(BACKPACK)") else "left"
                    ko = self._translate_span(stext, ctx=ctx, combat=is_combat)
                    if ko is not None:
                        leader = _MENU_LEADER_RE.match(stext)
                        if leader and not inv_run and ko.startswith(leader[1]):
                            align = "menu_leader"
                        elif (
                            not is_combat
                            and align == "left"
                            and not inv_run
                            and not is_inv
                            and MM1ScreenExtractor._is_centered_span(grid, r, scol, slen2)
                        ):
                            align = "center"
                        directives.append({
                            "row": r,
                            "col": scol,
                            "span_cols": slen2,
                            "rows": 1,
                            "text": ko,
                            "fg": s_fg,
                            "bg": s_bg,
                            "align": align,
                            **({"leader_cols": len(leader[1])} if align == "menu_leader" else {}),
                            "src": stext,
                            "translated": True,
                            "inv_run": inv_run,
                            "inv_bg": inv_bg,
                        })
                    else:
                        raw_spans.append((r, scol, slen2, stext, s_fg, s_bg, row_has_unk, is_inv, inv_run, inv_bg))

        # Multi-line paragraph join (2..14 consecutive untranslated lines)
        used = set()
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
                if _should_render_untranslated(t0, row_unk0, is_inv0):
                    if l0 == 1:
                        u_align = "center"
                    elif _FORMATION_TOKEN_RE.match(t0):
                        u_align = "cell_grid"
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
            for row in grid[14:21]:
                for entry in _MCGA_SPLIT_RE.split(row.strip()):
                    m_slot = _MM2_SLOT_NAME_RE.fullmatch(entry)
                    if m_slot:
                        party_by_slot[int(m_slot.group(2))] = " ".join(m_slot.group(3).split()).upper()
            party_names = set(party_by_slot.values())
            last_actor_side = None
            for d in sorted((d for d in directives if d["row"] >= 19), key=lambda x: (x["row"], x["col"])):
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
                if is_combat and d["row"] >= 19:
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

        if reserved:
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
            or any("OPTIONS FOR:" in r.upper() for r in grid[18:24])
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

        for r in range(17, min(24, len(grid))):
            pos = grid[r].upper().find("OPTIONS FOR:")
            if pos != -1:
                after = grid[r][pos + len("OPTIONS FOR:") :]
                for line in (after, *grid[r + 1 : r + 3]):
                    name = _norm(re.split(r" {2,}", line.strip(), maxsplit=1)[0])
                    if name in by_name:
                        return by_name[name]

        for r in range(min(24, len(grid))):
            line = grid[r].strip()
            for idx, ch in enumerate(party, 1):
                nm = _norm(ch.get("name", ""))
                if nm and line.upper().startswith(f"{idx}) {nm}"):
                    if inv_grid and r < len(inv_grid) and any(inv_grid[r]):
                        return ch

        for r in range(15, min(22, len(grid))):
            if "GOLD=" in grid[r][:14].upper() and r > 0:
                nm = _norm(grid[r - 1][:18])
                if nm in by_name:
                    return by_name[nm]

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
    def detect_cast_spell_level(grid):
        """Detect entered spell circle (1..9) on MM2 'Cast Spell Level: N' prompt."""
        if not grid:
            return None
        for row in grid:
            row_u = row.replace(FRAME_CHAR, " ").upper()
            m = re.search(r"CAST\s+SPELL\s+LEVEL\s*[:=]\s*([1-9])\b", row_u)
            if m:
                return int(m.group(1))
        return None
