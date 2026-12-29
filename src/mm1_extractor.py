"""
mm1_extractor.py - EGA Mode 0Dh & CGA Mode 04h 40x25 Screen Text Extractor & Translator for MM1.

Supports:
  1. DOSBox EGA Mode 0Dh (`vga.mem.linear` interleaved 4-plane DWORD or 64KB planar layout)
  2. DOSBox EGA shadow buffer (`scrb_seg * 16`, 4 contiguous 8000-byte planes)
  3. DOSBox CGA Mode 04h (`dos_base + 0xB8000`, 16KB interleaved even/odd scanlines)
"""

import json
import os
import re
import time

from mm_build_flags import RELEASE
from mm_dict import DictionaryManager, resource_path

FRAME_CHAR = "\u2502"  # '│' sentinel for box borders / frame graphics
UNKNOWN_CHAR = "\uFFFD"  # sentinel for unrecognized glyphs (distinct from real ASCII '?')
COMBAT_FAVORABLE_FG = "#55FFFF"  # cyan
COMBAT_UNFAVORABLE_FG = "#FFA500"  # orange
INCAP_FG = "#808080"  # gray for incapacitated party members

_FORMATION_SLOT_RE = re.compile(r"^[+* \-]*([1-6])$")
_SLOT_NAME_RE = re.compile(r"^([*+-]?)([1-6])\)\s*(.+)$")
_NUM_NAME_RE = re.compile(r"^([*+-]?)([1-6])\s+(.+)$")
_ALPHA_NAME_RE = re.compile(r"^@?([A-F])\)\s*(.+)$")

EGA_PALETTE = [
    "#000000",  # 0 Black
    "#5555FF",  # 1 Blue
    "#00AA00",  # 2 Green
    "#00AAAA",  # 3 Cyan
    "#CC3333",  # 4 Red
    "#AA00AA",  # 5 Magenta
    "#AA5500",  # 6 Brown
    "#CCCCCC",  # 7 Light Gray
    "#777777",  # 8 Dark Gray
    "#5555FF",  # 9 Bright Blue
    "#55FF55",  # 10 Bright Green
    "#55FFFF",  # 11 Bright Cyan
    "#FF5555",  # 12 Bright Red
    "#FF55FF",  # 13 Bright Magenta
    "#FFFF55",  # 14 Yellow
    "#FFFFFF",  # 15 White
]

CGA_PALETTE = [
    "#000000",  # 0
    "#55FFFF",  # 1 Cyan
    "#FF55FF",  # 2 Magenta
    "#FFFFFF",  # 3 White
]

EGA_RGB = [
    (0, 0, 0), (85, 85, 255), (0, 170, 0), (0, 170, 170),
    (204, 51, 51), (170, 0, 170), (170, 85, 0), (204, 204, 204),
    (119, 119, 119), (85, 85, 255), (85, 255, 85), (85, 255, 255),
    (255, 85, 85), (255, 85, 255), (255, 255, 85), (255, 255, 255),
]
CGA_RGB = [(0, 0, 0), (85, 255, 255), (255, 85, 255), (255, 255, 255)]
_ENCOUNTER_MON_RE = re.compile(r"^[+\-*]?[A-Z]\)\s*([A-Z0-9' -]+?)(?:\.*\s*\(.*|\.{2,}.*)?$")

_HOTKEY_PREFIX_RE = re.compile(r"^([A-Z0-9])\)(-|\s*)(.+)$")
_SINGLE_KEY_PREFIX_RE = re.compile(r"^([A-Z#])\s+([A-Z][A-Z\s]{2,})$")
_ARROW_PREFIX_MAP = {"[": "↑", "\\": "↓", "]": "←", "^": "→"}
_PROMPT_YN_RE = re.compile(r"^(.+?)\s*\(Y/N\)\??$")
_PASSTHROUGH_OK_RE = re.compile(r"^(?:[1-6A-F]\)|/[0-9]+|\([0-9]+\)|@?[A-F1-6]\).+)$")
_SPLIT_TWO_HOTKEYS_RE = re.compile(r"^('[A-Z0-9#]'\s+[A-Z0-9/()+ -]+?)(\s+)('[A-Z0-9#]'\s+.+)$")
_FORMATION_TOKEN_RE = re.compile(r"^[+\-][1-6]$")
_SPLIT_PAREN_STAT_RE = re.compile(r"^(\(\d+\))(\s+)(GEMS=\s*\d*)$")
_BOX_HLINE_RE = re.compile(r"\+-{4,}\+?")
_MENU_LEADER_RE = re.compile(r"^('[A-Z0-9#]+'\.{2,})\S")
_INN_TITLE_RE = re.compile(r"\(\d+\) +INN OF ")
_INN_SHORTCUT_RE = re.compile(r"(?:'A'-'[A-Z]' TO VIEW|\(CTRL\)-'A'-'[A-Z]' ADD/REMOVE)$")
_INPUT_PROMPT_ROW_RE = re.compile(r"^(?:ANSWER|RESPONSE|WHAT AM I\?)\s*:>?", re.I)
_SPLIT_LEFT_SLOT_RE = re.compile(
    r"^('ESC' TO GO BACK|'[A-Z0-9]'-'[A-Z0-9]'\s+[A-Z ]+?)(\s+)([A-F1-6]\).*)$"
)
_SPLIT_SLOT_ITEM_PRICE_RE = re.compile(r"^([A-F1-6]\)(?:-|\s*)(.+?))(\s+)(\d{1,5}|-{2,4})$")
_SPLIT_COMBAT_MONSTER_RE = re.compile(
    r"^(Q QUICKREF|D DELAY|P PROTECT|# VIEW CH|HANDICAP|MONSTER\s*\+\s*\d+|PARTY\s*\+\s*\d+|EVEN)"
    r"(?:\s+(?=[+\-*]?[A-O]\))|(?=[+\-*][A-O]\)))([+\-*]?[A-O]\)\s*.+)$"
)
_PROTECTION_COLS_RE = re.compile(
    r"^(?:(PROTECTION FROM:)\s+)?(FEAR|COLD|FIRE|POISON|ACID|ELEC|MAGIC)(?:\s+([+\-]?\s*\d+%?))?$"
)
_DEATH_VERBS = ("GOES DOWN", "DIES!", "IS KILLED", "IS ERADICATED", "IS TURNED TO STONE", "IS DISINTEGRATED!")
_AFFLICT_VERBS = (
    "IS SLEPT", "IS SCARED", "IS BLINDED", "IS SILENCED", "IS DISEASED",
    "IS POISONED", "IS PARALYZED", "IS RENDERED UNCONSCIOUS", "IS MINDLESS",
    "IS HELD", "IS WEBBED", "IS AFFECTED",
)
_FAIL_OR_FLEE_VERBS = ("RUNS AWAY...", "FAILS TO CAST A SPELL")
_MONSTER_BAD_STANDALONE = {
    "SOME MONSTERS REGENERATE!", "SOME MONSTERS OVERCOME SPELLS!",
    "*** SPELL FAILED ***", "NOT ENOUGH SPELL POINTS", "NOT ENOUGH GEMS",
}
_NEUTRAL_ACTION_RE = re.compile(
    r"^(.+?)\s+(?:ATTACKS|FIGHTS|CHARGES|ASSAULTS|BATTLES|STABS AT|FLAILS AT|LUNGES AT|SWINGS AT|"
    r"CHOPS AT|HACKS AT|THRUSTS AT|SLASHES AT|STRIKES AT|THRASHES AT|SHOOTS AT|SHOOTS|"
    r"CASTS(?:\s+A\s+SPELL:)?|BREATHES|SPRAYS POISON|SPRAYS ACID|GAZES|CALLS UPPON THE ELEMENTS|"
    r"COMMANDS ENERGY|EXPLODE|INFILTRATES THE RANKS!|ADVANCES!|WAITS FOR AN OPENING\.|WANDERS AIMLESSLY)(?:\s|$)"
)
_DIRECT_EFFECT_RE = re.compile(
    r"^(.+?)\s+(?:TAKES FOOD|INFLICTS DISEASE|CAUSES PARALYSIS|INDUCES POISON|STEALS |"
    r"REDUCES ENDURANCE|INDUCES SLEEP|CAUSES BLINDNESS|DRAINS |CAUSES RAPID AGING|INDUCES UNCONSCIOUSNESS)(?:\s|$)"
)
_COMBAT_HIT_RE = re.compile(
    r"^(?:ONCE|\d+\s+TIMES?)\s+AND\s+HITS?(?:\s+(?:ONCE|\d+\s+TIMES?))?\s+FOR\s+\d+\s+POINTS?(?:\s+OF\s+DAMAGE)?!?$"
)
_COMBAT_MISS_RE = re.compile(r"^(?:ONCE|\d+\s+TIMES?)\s+AND\s+MISSES!?$")
_COMBAT_TAKES_DMG_RE = re.compile(r"^(.+?)\s+TAKES\s+\d+\s+POINTS?(?:\s+OF\s+DAMAGE)?!?$")


def _should_render_untranslated(text, row_has_unknown=False, is_inv=False):
    """True if untranslated span is real UI/name/number text (not pure dashes/3D noise)."""
    if len(text) < 2:
        return (len(text) == 1) and (not row_has_unknown) and (text.isdigit() or text == "#" or (is_inv and text.isalnum()))
    if _PASSTHROUGH_OK_RE.match(text):
        return True
    return any(c.isalnum() for c in text) and not set(text).issubset({"-", "=", ".", "_", "*"})


def _is_frame_glyph(rows):
    """Detect solid horizontal/vertical border glyphs that shouldn't be read as text."""
    if not any(rows):
        return False
    if all(r == 0xFF for r in rows):
        return True
    if all(r in (0x18, 0x3C, 0x10, 0x08, 0xC0, 0x03, 0x80, 0x01) for r in rows):
        return True
    nonzero = [r for r in rows if r != 0]
    if len(nonzero) <= 2 and all(r == 0xFF for r in nonzero):
        return True
    return False


def _single_box_bounds(line):
    """Return (box_l, box_r) if all non-frame text on `line` sits inside one frame-free compartment."""
    non_empty = []
    n = len(line)
    i = 0
    while i < n:
        if line[i] == FRAME_CHAR:
            i += 1
            continue
        j = i
        while j < n and line[j] != FRAME_CHAR:
            j += 1
        if line[i:j].strip():
            non_empty.append((i, j))
        i = j
    return non_empty[0] if len(non_empty) == 1 else None


def match_paragraphs(dm, grid, colors, inverted, skip_rows=(), bg_colors=None):
    """Reserve the longest known text before individual cells consume its words."""
    directives, used = [], set(skip_rows)
    for start, row in enumerate(grid):
        if start in used:
            continue
        box = _single_box_bounds(row)
        if not box:
            continue
        box_l, box_r = box
        candidates = []
        for r in range(start, min(start + 14, len(grid))):
            if r in used:
                break
            line = grid[r]
            if r > start:
                r_box = _single_box_bounds(line)
                if r_box is None:
                    if (
                        FRAME_CHAR in line[box_l:box_r]
                        or line[box_l:box_r].strip()
                        or line[:box_l].strip(f" {FRAME_CHAR}")
                        or line[box_r:].strip(f" {FRAME_CHAR}")
                    ):
                        break
                elif r_box != box:
                    break
            seg = line[box_l:box_r]
            if UNKNOWN_CHAR in seg or (inverted and r < len(inverted) and any(inverted[r][box_l:box_r])):
                break
            if not seg.strip():
                if r == start or not grid[r - 1][box_l:box_r].strip():
                    break
                continue
            if r > start and _INPUT_PROMPT_ROW_RE.match(seg.strip()):
                break
            if r > start or (dm.game_id == "mm2" and "  " in seg.strip()):
                candidates.append(r)
        match_end, match_src, match_ko = None, None, None
        for end in reversed(candidates):
            src = " ".join(
                grid[r][box_l:box_r].strip()
                for r in range(start, end + 1)
                if grid[r][box_l:box_r].strip()
            )
            ko = dm.lookup_sentence(src)
            if ko:
                match_end, match_src, match_ko = end, src, ko
                break
        if match_ko is None:
            for end in reversed(candidates):
                nonempty_segs = [
                    grid[r][box_l:box_r].strip()
                    for r in range(start, end + 1)
                    if grid[r][box_l:box_r].strip()
                ]
                if not nonempty_segs or dm.lookup(nonempty_segs[-1], combat=False) is not None:
                    continue
                if not any(dm.lookup(seg, combat=False) is None for seg in nonempty_segs):
                    continue
                src = " ".join(nonempty_segs)
                ko = dm.lookup_compound_sentence(src)
                if ko:
                    match_end, match_src, match_ko = end, src, ko
                    break
        if match_ko is not None:
            end, src, ko = match_end, match_src, match_ko
            spans = []
            for r in range(start, end + 1):
                seg = grid[r][box_l:box_r]
                if seg.strip():
                    spans.append((r, box_l + len(seg) - len(seg.lstrip()), len(seg.strip())))
            col = min(c for _, c, _ in spans)
            right = max(c + n for _, c, n in spans)
            centered = all(MM1ScreenExtractor._is_centered_span(grid, r, c, n) for r, c, n in spans)
            fg = colors[start][spans[0][1]] if colors and start < len(colors) and colors[start] else "#FFFFFF"
            bg = bg_colors[start][spans[0][1]] if bg_colors and start < len(bg_colors) and bg_colors[start] else "#000000"
            directives.append(dict(row=start, col=col, span_cols=right-col, rows=end-start+1,
                                   src=src, text=ko, translated=True, fg=fg, bg=bg,
                                   align="center" if centered else "left"))
            used.update(range(start, end + 1))
    return directives, used


def _compartment_bounds(line, col, end):
    """Return (box_l, box_r) of the FRAME_CHAR compartment enclosing [col, end)."""
    left = line.rfind(FRAME_CHAR, 0, col) + 1
    right = line.find(FRAME_CHAR, end)
    if right < 0:
        right = len(line)
    return left, right


def _is_underline_anchored(grid, row, col, end, box_l, box_r):
    """True when row+1 has a matching underline ('-', '=', '_', '{', FRAME_CHAR) directly under [col, end)."""
    if row + 1 >= len(grid) or (end - col) < 3:
        return False
    below = grid[row + 1]
    seg = below[col:end]
    if not seg or len(set(seg)) != 1 or seg[0] not in f"-=_{FRAME_CHAR}":
        return False
    return below[box_l:box_r].strip() == seg


_BLOCK_LIST_PREFIX_RE = re.compile(r"^(?:[A-Z0-9]\s*[-).:]|'[A-Z0-9#]')\s+", re.I)


def apply_layout_alignment(grid, directives):
    """
    Classify single-row directives into 3 general layout modes inside each frame compartment:
      1. 'block_center_left': vertically grouped same-col indented lines whose overall
         bounding box is centered inside [box_l, box_r), while individual lines align left.
      2. 'center': underline-anchored headings, symmetrically centered standalone lines,
         and full-width lines paired immediately with a centered line (e.g. copyright pair).
      3. 'left': flush-left prose, multi-column rows, and non-centered indented lists.
    """
    if not grid or not directives:
        return

    num_rows = len(grid)
    by_row = {}
    for d in directives:
        r0 = d.get("row", -1)
        for rr in range(r0, r0 + d.get("rows", 1)):
            by_row.setdefault(rr, []).append(d)

    # Collect eligible single-span-per-row directives per (box_l, box_r) compartment.
    comp_rows = {}
    row_meta = {}
    for d in directives:
        if (
            d.get("rows", 1) != 1
            or d.get("fg") == "#111827"
            or d.get("inv_run")
            or "dialogue_end" in d
            or d.get("align") in ("menu_leader", "cell_grid", "screen_center", "right", "leader_fill")
            or "px_x" in d
        ):
            continue
        r = d["row"]
        if not (0 <= r < num_rows):
            continue
        col = d["col"]
        end = col + d["span_cols"]
        line = grid[r]
        box_l, box_r = _compartment_bounds(line, col, end)
        if box_r - box_l < 8:
            continue
        # Must be the only directive in this compartment on row r, with no other text outside [col, end).
        others = [
            o for o in by_row.get(r, ())
            if o is not d and o.get("col", 0) < box_r and (o.get("col", 0) + o.get("span_cols", 0)) > box_l
        ]
        if others:
            continue
        outside = line[box_l:col] + line[end:box_r]
        if any(ch not in (" ", FRAME_CHAR, UNKNOWN_CHAR) for ch in outside):
            continue
        # Also reject decorative side graphics only when non-symmetric single-side graphic blocks centering?
        # Keep eligible; margins are measured against the frame compartment [box_l, box_r).
        comp_rows.setdefault((box_l, box_r), []).append((r, d))
        row_meta[(box_l, box_r, r)] = d

    next_block_id = 1
    for (box_l, box_r), items in comp_rows.items():
        items.sort(key=lambda it: it[0])
        assigned_rows = set()

        # Pass 1: group consecutive same-col indented lines (gap <= 2 rows, no divider between)
        # into either 'block_center_left' (centered bounding box) or left-aligned list.
        i = 0
        while i < len(items):
            r0, d0 = items[i]
            c0 = d0["col"]
            e0 = c0 + d0["span_cols"]
            if c0 < box_l + 3 or _is_underline_anchored(grid, r0, c0, e0, box_l, box_r):
                i += 1
                continue
            grp = [(r0, d0)]
            j = i + 1
            while j < len(items):
                rj, dj = items[j]
                prev_r = grp[-1][0]
                if rj - prev_r > 2 or dj["col"] != c0:
                    break
                # Intervening row (if gap == 2) must be blank inside this compartment.
                if rj - prev_r == 2:
                    mid = grid[prev_r + 1][box_l:box_r]
                    if FRAME_CHAR in mid or mid.strip():
                        break
                ej = dj["col"] + dj["span_cols"]
                if _is_underline_anchored(grid, rj, dj["col"], ej, box_l, box_r):
                    break
                grp.append((rj, dj))
                j += 1

            if len(grp) >= 2:
                block_l = c0
                block_r = max(d["col"] + d["span_cols"] for _, d in grp)
                block_lm = block_l - box_l
                block_rm = box_r - block_r
                any_asym = any(
                    abs((d["col"] - box_l) - (box_r - (d["col"] + d["span_cols"]))) >= 2
                    for _, d in grp
                )
                is_menu_block = all(_BLOCK_LIST_PREFIX_RE.match(d.get("src", "")) for _, d in grp)
                # 'Share:  1) Gold' over '2) Gems': the block continues a list that starts beside a label.
                continues_list = any(
                    d["col"] == c0 and all(d is not dd for _, dd in grp)
                    for rr in (grp[0][0] - 1, grp[-1][0] + 1) for d in by_row.get(rr, ())
                )
                if (any_asym or is_menu_block) and not continues_list and abs(block_lm - block_rm) <= 3 and block_rm >= 2:
                    bid = next_block_id
                    next_block_id += 1
                    for rr, dd in grp:
                        dd["align"] = "block_center_left"
                        dd["block_id"] = bid
                        dd["box_l"] = box_l
                        dd["box_r"] = box_r
                        assigned_rows.add(rr)
                elif any_asym or is_menu_block:
                    # Non-centered indented list: keep all lines left-aligned together.
                    for rr, dd in grp:
                        dd["align"] = "left"
                        assigned_rows.add(rr)
            i = j

        # Pass 2: individually centered lines & underline-anchored headings.
        centered_rows = set()
        for r, d in items:
            if r in assigned_rows:
                continue
            col = d["col"]
            end = col + d["span_cols"]
            # Never center a list item ('3) Disposition: ...') that shares its left column
            # with an adjacent list row (even when the adjacent row has 2 columns).
            if _BLOCK_LIST_PREFIX_RE.match(d.get("src", "")) and any(
                o.get("col") == col and _BLOCK_LIST_PREFIX_RE.match(o.get("src", ""))
                for adj_r in (r - 1, r + 1)
                for o in by_row.get(adj_r, ())
            ):
                d["align"] = "left"
                assigned_rows.add(r)
                continue
            lm = col - box_l
            rm = box_r - end
            if _is_underline_anchored(grid, r, col, end, box_l, box_r):
                d["align"] = "center"
                d["center_col"] = (col + end) * 0.5
                centered_rows.add(r)
                assigned_rows.add(r)
            elif (
                (abs(lm - rm) <= 1 and (lm >= 2 or (box_l >= 3 and box_r <= len(grid[r]) - 3)))
                or (lm >= 4 and rm >= 4 and abs(lm - rm) <= 3)
            ):
                d["align"] = "center"
                d["center_col"] = (box_l + box_r) * 0.5
                centered_rows.add(r)
                assigned_rows.add(r)

        # Pass 3: full-width line paired immediately with a centered line (e.g. Copyright + All Rights Reserved).
        for r, d in items:
            if r in assigned_rows:
                continue
            col = d["col"]
            end = col + d["span_cols"]
            lm = col - box_l
            rm = box_r - end
            if lm <= 1 and rm <= 1 and ((r - 1) in centered_rows or (r + 1) in centered_rows):
                other_adj = (r - 1) if (r + 1) in centered_rows else (r + 1)
                adj_d = row_meta.get((box_l, box_r, other_adj))
                if adj_d is None or adj_d.get("align") == "center":
                    d["align"] = "center"
                    d["center_col"] = (box_l + box_r) * 0.5
                    centered_rows.add(r)
                    assigned_rows.add(r)


class MM1ScreenExtractor:
    """Decodes 40x25 character grids from MM1 EGA/CGA framebuffers and translates spans."""

    def __init__(self, dict_mgr=None):
        self.dict = dict_mgr or DictionaryManager("mm1")
        self.glyphs = {}
        self._glyphs_bytes = {}
        self._load_glyphs()
        self.vga_base = None
        self.vga_layout = "interleaved"
        self._last_scan_ts = 0.0
        self._last_raw_buf = None
        self._last_decoded = None
        self._vga_bad_streak = 0
        self._vga_no_text_since = None
        self._vga_confirmed = False
        self._logged_untranslated = set()
        self.last_encounter_portrait = None
        self.portrait_cache = {}

    def reset(self):
        """Reset cached VRAM base and frame state (e.g. on disconnect or video mode switch)."""
        self.vga_base = None
        self.vga_layout = "interleaved"
        self._last_scan_ts = 0.0
        self._last_raw_buf = None
        self._last_decoded = None
        self._vga_bad_streak = 0
        self._vga_no_text_since = None
        self._vga_confirmed = False

    def _load_glyphs(self):
        path = resource_path("mm1_glyphs.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.glyphs = data.get("glyphs", {})
            self._glyphs_bytes = {bytes.fromhex(k): v for k, v in self.glyphs.items()}

    def decode_cell_glyph(self, rows8):
        """Return (char_or_sentinel, is_known_text, is_inverted)."""
        if not any(rows8):
            return (" ", True, False)
        if all(r == 0xFF for r in rows8):
            return (FRAME_CHAR, False, False)

        key = bytes(rows8)
        if self._glyphs_bytes:
            ch = self._glyphs_bytes.get(key)
        else:
            ch = self.glyphs.get(key.hex())
        if ch is not None:
            if ch == "`":
                return (FRAME_CHAR, False, False)
            return (ch, True, False)

        # Inverted glyph check (MM1 puts XORs 0xFF for highlighted headers/keys)
        inv_key = bytes(b ^ 0xFF for b in rows8)
        if self._glyphs_bytes:
            inv_ch = self._glyphs_bytes.get(inv_key)
        else:
            inv_ch = self.glyphs.get(inv_key.hex())
        if inv_ch is not None and inv_ch not in (" ", "`"):
            return (inv_ch, True, True)

        if _is_frame_glyph(rows8):
            return (FRAME_CHAR, False, False)
        return (UNKNOWN_CHAR, False, False)

    def _decode_ega_cells(self, get_planes_fn):
        """Shared 40x25 EGA decoder given get_planes_fn(scan_y, col) -> (p0, p1, p2, p3)."""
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
                                c = (
                                    ((p0 >> sh) & 1)
                                    | (((p1 >> sh) & 1) << 1)
                                    | (((p2 >> sh) & 1) << 2)
                                    | (((p3 >> sh) & 1) << 3)
                                )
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
        """Decode 32,000-byte DOSBox EGA Mode 0Dh vga.mem.linear buffer -> (grid, colors)."""
        if not buf or len(buf) < 32000:
            return None, None

        def _get(scan_y, col):
            idx = (scan_y * 40 + col) * 4
            return buf[idx], buf[idx + 1], buf[idx + 2], buf[idx + 3]

        return self._decode_ega_cells(_get)

    def decode_ega_planar(self, buf):
        """Decode 32,000-byte planar EGA buffer (4 contiguous 8000-byte planes) -> (grid, colors)."""
        if not buf or len(buf) < 32000:
            return None, None

        def _get(scan_y, col):
            off = scan_y * 40 + col
            return buf[off], buf[off + 8000], buf[off + 16000], buf[off + 24000]

        return self._decode_ega_cells(_get)

    def decode_ega_planar64k(self, buf):
        """Decode 256KB planar EGA buffer (planes at +0, +0x10000, +0x20000, +0x30000)."""
        if not buf or len(buf) < 0x30000 + 8000:
            return None, None

        def _get(scan_y, col):
            off = scan_y * 40 + col
            return buf[off], buf[off + 0x10000], buf[off + 0x20000], buf[off + 0x30000]

        return self._decode_ega_cells(_get)

    def decode_cga(self, buf):
        """Decode 16KB CGA Mode 04h framebuffer -> (grid, colors)."""
        if not buf or len(buf) < 16000:
            return None, None
        grid = []
        colors = []
        inverted_grid = []
        for row in range(25):
            r_chars = []
            r_cols = []
            r_inv = []
            for col in range(40):
                mask = bytearray(8)
                color_counts = [0] * 4
                for y in range(8):
                    scan_y = row * 8 + y
                    off = (0x2000 if (scan_y & 1) else 0) + (scan_y >> 1) * 80 + col * 2
                    w = (buf[off] << 8) | buf[off + 1]
                    m = 0
                    for x in range(8):
                        pix = (w >> (14 - x * 2)) & 3
                        if pix:
                            m |= 0x80 >> x
                            color_counts[pix] += 1
                    mask[y] = m
                ch, _known, is_inv = self.decode_cell_glyph(mask)
                r_chars.append(ch)
                r_inv.append(is_inv)
                dom = max(range(1, 4), key=lambda c: color_counts[c]) if any(color_counts[1:]) else 3
                r_cols.append(CGA_PALETTE[dom])
            grid.append("".join(r_chars))
            colors.append(r_cols)
            inverted_grid.append(r_inv)
        self._last_inverted = inverted_grid
        return grid, colors

    _SIDEBAR_KEYWORDS = ("FORWARD", "BACK", "TURN", "ORDER", "PROTECT", "REST", "SEARCH", "BASH", "UNLOCK")
    _STARTUP_ANCHORS = (
        (4, 12, "MIGHT AND MAGIC"),
        (6, 13, "OF THE INNER SANCTUM"),
        (11, 13, "ARE YOU READY?"),
        (13, 11, "THEN PRESS ENTER!"),
    )

    @classmethod
    def _startup_alignment(cls, grid):
        """Return 1 for aligned startup text, -1 for shifted text, or 0 without anchors."""
        alignment = 0
        for row, col, text in cls._STARTUP_ANCHORS:
            if row < len(grid):
                pos = grid[row].find(text)
                if pos >= 0:
                    if pos != col:
                        return -1
                    alignment = 1
        return alignment

    def _score_ega_candidate(self, buf, layout="interleaved", full=False):
        """Score how well `buf` matches a 40x25 EGA Mode 0Dh screen with fixed-column anchors."""
        need = 32000 if layout == "interleaved" else (0x30000 + 8000)
        if not buf or len(buf) < need:
            return 0
        text_hits = 0
        frame_hits = 0
        unknown = 0
        rows_with_hits = 0
        anchor_bonus = 0
        grid = []
        for row in range(25):
            row_hits = 0
            row_chars = [] if full else None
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
                    if full:
                        row_chars.append(" ")
                    continue
                ch, known, _inv = self.decode_cell_glyph(mask)
                if full:
                    row_chars.append(ch)
                if known and ch != " ":
                    row_hits += 1
                    if full and col == 0:
                        anchor_bonus += 8
                elif ch == FRAME_CHAR:
                    frame_hits += 1
                    if full and col == 30 and row < 16:
                        anchor_bonus += 20
                elif full and ch == UNKNOWN_CHAR:
                    unknown += 1
            if row_hits >= 2:
                rows_with_hits += 1
                text_hits += row_hits
            if full:
                rstr = "".join(row_chars)
                grid.append(rstr)
                if row == 0 and (
                    rstr.startswith("COMBAT") or rstr.startswith("PROTECT:") or rstr.startswith("#     NAME")
                ):
                    anchor_bonus += 60
                if row == 1 and rstr.startswith("ROUND #"):
                    anchor_bonus += 60
                if row == 0 and rstr[32:40].startswith("COMMANDS"):
                    anchor_bonus += 60
                if 2 <= row <= 15 and any(rstr[32:40].startswith(kw) for kw in self._SIDEBAR_KEYWORDS):
                    anchor_bonus += 15
        if (rows_with_hits < 2 and text_hits < 12) or text_hits < 6:
            return 0
        if not full:
            return text_hits
        startup_alignment = self._startup_alignment(grid)
        if startup_alignment < 0:
            return 0
        if startup_alignment > 0:
            anchor_bonus += 120
        hits = text_hits + min(frame_hits, text_hits)
        return max(0, hits * 3 - unknown + anchor_bonus)

    @classmethod
    def is_grid_misaligned(cls, grid):
        """Detect obvious horizontal column shift in decoded 40x25 grid."""
        if not grid or len(grid) < 16:
            return False
        startup_alignment = cls._startup_alignment(grid)
        if startup_alignment:
            return startup_alignment < 0
        r0 = grid[0]
        r1 = grid[1]
        for tok in ("COMBAT", "PROTECT:"):
            pos = r0.find(tok)
            if pos > 0:
                return True
        pos_r = r1.find("ROUND #")
        if pos_r > 0:
            return True
        pos_cmd = r0.find("COMMANDS")
        if pos_cmd != -1 and pos_cmd != 32:
            return True
        col_frames = {}
        for r in grid[:16]:
            for c, ch in enumerate(r):
                if ch == FRAME_CHAR:
                    col_frames[c] = col_frames.get(c, 0) + 1
        if col_frames.get(30, 0) < 4 and any(cnt >= 8 for c, cnt in col_frames.items() if c != 30):
            return True
        return False

    def find_best_ega_offset(self, buf):
        """Find exact 16-byte-aligned (offset, layout, score) inside a region buffer."""
        best_off = None
        best_layout = "interleaved"
        best_score = 0
        if not buf or len(buf) < 32000:
            return (None, best_layout, 0)

        max_off = min(0x60, len(buf) - 32000 + 1)
        for off in range(0, max_off, 16):
            align_tie = 2 if off in (0x00, 0x20) else (1 if off % 16 == 0 else 0)
            sc_i = self._score_ega_candidate(buf[off : off + 32000], "interleaved", full=True)
            if sc_i > 0:
                sc_i = sc_i * 2 + align_tie
            if sc_i > best_score:
                best_score = sc_i
                best_off = off
                best_layout = "interleaved"
            if off + 0x30000 + 8000 <= len(buf):
                sc_p = self._score_ega_candidate(buf[off : off + 0x32000], "planar64k", full=True)
                if sc_p > 0:
                    sc_p = sc_p * 2 + align_tie
                if sc_p > best_score:
                    best_score = sc_p
                    best_off = off
                    best_layout = "planar64k"
        return (best_off, best_layout, best_score)

    def find_vga_base(self, hook, force=False):
        """Locate DOSBox vga.mem.linear EGA framebuffer in process memory (global max score)."""
        now = time.monotonic()
        if not force and (now - self._last_scan_ts) < 1.5:
            return self.vga_base
        self._last_scan_ts = now

        best_addr = None
        best_layout = "interleaved"
        best_score = 0

        dos_base = getattr(hook, "dos_base", None)
        for base_addr, region_size in hook.iter_rw_regions(min_size=0x40000, max_size=0x1000000):
            if dos_base is not None and base_addr <= dos_base < base_addr + region_size:
                continue
            read_len = min(region_size, 0x48000)
            buf = hook.read_abs(base_addr, read_len)
            if not buf or len(buf) < 32000:
                continue

            # Coarse filter at off 0x00 and 0x20
            coarse_hit = False
            for c_off in (0x00, 0x20):
                if c_off + 32000 <= len(buf) and self._score_ega_candidate(buf[c_off : c_off + 32000], "interleaved") >= 6:
                    coarse_hit = True
                    break
                if c_off + 0x30000 + 8000 <= len(buf) and self._score_ega_candidate(buf[c_off : c_off + 0x32000], "planar64k") >= 6:
                    coarse_hit = True
                    break
            if not coarse_hit:
                continue

            off, layout, score = self.find_best_ega_offset(buf)
            if off is not None and score > best_score:
                best_score = score
                best_addr = base_addr + off
                best_layout = layout

        if best_score >= 20:
            if best_addr != self.vga_base:
                self._vga_no_text_since = None
                self._vga_bad_streak = 0
            self.vga_base = best_addr
            self.vga_layout = best_layout
            self._vga_confirmed = best_score >= 80
        return self.vga_base

    def read_screen(self, hook, scr_seg=0xA000, scrb_seg=0):
        """Read live 40x25 screen from DOSBox -> (mode_str, raw_buf, grid, colors)."""
        if scr_seg == 0xB800:
            buf = hook.read_bytes(0xB8000, 16384)
            if buf and buf == self._last_raw_buf and self._last_decoded and self._last_decoded[0] == "CGA":
                return self._last_decoded
            grid, colors = self.decode_cga(buf)
            self._last_raw_buf = buf
            self._last_decoded = ("CGA", buf, grid, colors)
            return self._last_decoded

        if self.vga_base is not None:
            need = 32000 if self.vga_layout == "interleaved" else (0x30000 + 8000)
            buf = hook.read_abs(self.vga_base, need)
            if not buf:
                self.vga_base = None
                self._last_raw_buf = None
                self._last_decoded = None
                self._vga_bad_streak = 0
                self._vga_no_text_since = None
                self._vga_confirmed = False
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
                            need = 32000 if self.vga_layout == "interleaved" else (0x30000 + 8000)
                            buf = hook.read_abs(self.vga_base, need) or buf
                        else:
                            return self._last_decoded
                    else:
                        return self._last_decoded

                if self.vga_base is not None:
                    need = 32000 if self.vga_layout == "interleaved" else (0x30000 + 8000)
                    if len(buf) < need or self.vga_layout == "planar64k":
                        buf = hook.read_abs(self.vga_base, need) or buf
                    if self.vga_layout == "planar64k":
                        grid, colors = self.decode_ega_planar64k(buf)
                        mode = "EGA-P64"
                    else:
                        grid, colors = self.decode_ega_interleaved(buf)
                        mode = "EGA"
                    if self.is_grid_misaligned(grid):
                        last_scan = self._last_scan_ts
                        self.reset()
                        if self._startup_alignment(grid) == 0:
                            self._last_scan_ts = last_scan
                    else:
                        known = sum(1 for row in grid for ch in row if ch.isalnum()) if grid else 0
                        unk = sum(row.count(UNKNOWN_CHAR) for row in grid) if grid else 0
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
                                    self._last_raw_buf = None
                                    self._last_decoded = None
                                    need = 32000 if self.vga_layout == "interleaved" else (0x30000 + 8000)
                                    buf2 = hook.read_abs(self.vga_base, need)
                                    if buf2:
                                        buf = buf2
                                        if self.vga_layout == "planar64k":
                                            grid, colors = self.decode_ega_planar64k(buf)
                                            mode = "EGA-P64"
                                        else:
                                            grid, colors = self.decode_ega_interleaved(buf)
                                            mode = "EGA"
                        if known == 0 and unk > 250:
                            self._vga_bad_streak += 1
                            if self._vga_bad_streak >= 30:
                                self.vga_base = None
                                self._last_raw_buf = None
                                self._last_decoded = None
                                self._vga_bad_streak = 0
                                self._vga_no_text_since = None
                                self._vga_confirmed = False
                        else:
                            self._vga_bad_streak = 0

                    if self.vga_base is not None:
                        self._last_raw_buf = buf
                        self._last_decoded = (mode, buf, grid, colors)
                        return self._last_decoded

        vga_addr = self.find_vga_base(hook)
        if vga_addr is not None:
            need = 32000 if self.vga_layout == "interleaved" else (0x30000 + 8000)
            buf = hook.read_abs(vga_addr, need)
            if buf:
                if self.vga_layout == "planar64k":
                    grid, colors = self.decode_ega_planar64k(buf)
                    mode = "EGA-P64"
                else:
                    grid, colors = self.decode_ega_interleaved(buf)
                    mode = "EGA"
                if self._startup_alignment(grid) >= 0:
                    self._last_raw_buf = buf
                    self._last_decoded = (mode, buf, grid, colors)
                    return self._last_decoded
                self.vga_base = None

        if scrb_seg and 0x1000 <= scrb_seg < 0xA000:
            buf = hook.read_bytes(scrb_seg * 16, 32000)
            if buf and buf == self._last_raw_buf and self._last_decoded and self._last_decoded[0] == "EGA-SHADOW":
                return self._last_decoded
            grid, colors = self.decode_ega_planar(buf)
            if self._startup_alignment(grid) < 0:
                return (None, None, None, None)
            self._last_raw_buf = buf
            self._last_decoded = ("EGA-SHADOW", buf, grid, colors)
            return self._last_decoded

        return (None, None, None, None)

    def _translate_span(self, text, ctx=None, combat=None):
        """Translate a single line/segment, preserving hotkeys ('A) ', 'O ', arrows)."""
        t = text.strip()
        if not t or len(t) <= 1 or t.isdigit():
            return None

        ko = self.dict.lookup(t, ctx=ctx, combat=combat)
        if ko is not None:
            return ko

        # Arrow prefix: '[ FORWARD' -> '↑ 전진'
        if len(t) >= 3 and t[0] in _ARROW_PREFIX_MAP and t[1] == " ":
            arrow = _ARROW_PREFIX_MAP[t[0]]
            rest = t[2:].strip()
            ko_rest = self.dict.lookup(rest, ctx=ctx, combat=combat)
            if ko_rest is not None:
                return f"{arrow} {ko_rest}"

        # Hotkey prefix: 'A) ...' / '1) ...' / 'A)-DAGGER'
        m = _HOTKEY_PREFIX_RE.match(t)
        if m:
            key, sep, rest = m.group(1), m.group(2), m.group(3).strip()
            ko_rest = self.dict.lookup(rest, ctx=ctx, combat=combat)
            if ko_rest is not None:
                out_sep = "-" if sep == "-" else " "
                return f"{key}){out_sep}{ko_rest}"

        # Single-key sidebar prefix: 'O ORDER' -> 'O 순서', '# VIEW CH' -> '# 캐릭터'
        m_sk = _SINGLE_KEY_PREFIX_RE.match(t)
        if m_sk:
            key, rest = m_sk.group(1), m_sk.group(2).strip()
            ko_rest = self.dict.lookup(rest, ctx=ctx, combat=combat)
            if ko_rest is not None:
                return f"{key} {ko_rest}"

        # Trailing (Y/N)?
        m_yn = _PROMPT_YN_RE.match(t)
        if m_yn:
            ko_body = self.dict.lookup(m_yn.group(1), ctx=ctx, combat=combat)
            if ko_body is not None:
                return f"{ko_body} (Y/N)?"

        # Secondary quote-stripped lookup (for wrapped quoted dialog halves)
        stripped = t.strip('"').strip()
        if stripped and stripped != t:
            ko_s = self.dict.lookup(stripped, ctx=ctx, combat=combat)
            if ko_s is not None:
                return ko_s

        return None

    def _split_multicol_span(self, col, span_text, protect_screen=False, is_combat=False):
        """Split adjacent single-space columns like 'SPELL PTS AC' or paired hotkeys."""
        if is_combat and col == 0:
            m_cm = _SPLIT_COMBAT_MONSTER_RE.match(span_text)
            if m_cm:
                return [
                    (col, len(m_cm.group(1)), m_cm.group(1)),
                    (col + m_cm.start(2), len(m_cm.group(2)), m_cm.group(2)),
                ]
        if protect_screen:
            protection = _PROTECTION_COLS_RE.fullmatch(span_text)
            if protection:
                return [
                    (col + protection.start(i), len(text), text)
                    for i, text in enumerate(protection.groups(), 1) if text
                ]
        if span_text == "SPELL PTS AC":
            return [(col, 9, "SPELL PTS"), (col + 10, 2, "AC")]
        if span_text == "-----<EQUIPPED>----------<BACKPACK>-----":
            return [(col + 5, 10, "<EQUIPPED>"), (col + 25, 10, "<BACKPACK>")]
        m = _SPLIT_TWO_HOTKEYS_RE.match(span_text)
        if m and self.dict.lookup(m.group(1)) is not None and self.dict.lookup(m.group(3)) is not None:
            return [
                (col, len(m.group(1)), m.group(1)),
                (col + m.start(3), len(m.group(3)), m.group(3)),
            ]
        m_pg = _SPLIT_PAREN_STAT_RE.match(span_text)
        if m_pg:
            return [
                (col, len(m_pg.group(1)), m_pg.group(1)),
                (col + m_pg.start(3), len(m_pg.group(3)), m_pg.group(3)),
            ]
        m_ls = _SPLIT_LEFT_SLOT_RE.match(span_text)
        if m_ls and self.dict.lookup(m_ls.group(1).strip()) is not None:
            parts = [
                (col, len(m_ls.group(1)), m_ls.group(1)),
                (col + m_ls.start(3), len(m_ls.group(3)), m_ls.group(3)),
            ]
        else:
            parts = [(col, len(span_text), span_text)]

        out = []
        for pcol, plen, ptxt in parts:
            m_ip = _SPLIT_SLOT_ITEM_PRICE_RE.match(ptxt)
            if m_ip:
                full_key = m_ip.group(1).strip().upper()
                item_key = m_ip.group(2).strip().upper()
                if item_key in self.dict.items or item_key in self.dict.ui or self.dict.lookup(full_key) is not None:
                    out.append((pcol, len(m_ip.group(1)), m_ip.group(1)))
                    out.append((pcol + m_ip.start(4), len(m_ip.group(4)), m_ip.group(4)))
                    continue
            out.append((pcol, plen, ptxt))
        return out

    @staticmethod
    def _is_centered_span(grid, row, col, span_cols):
        line = grid[row]
        end = col + span_cols
        left = line.rfind(FRAME_CHAR, 0, col) + 1
        right = line.find(FRAME_CHAR, end)
        if right < 0:
            right = len(line)
        if line[left:col].strip() or line[end:right].strip():
            return False
        # An underline with the same extent anchors the heading directly above it.
        if row + 1 < len(grid) and span_cols >= 3:
            below = grid[row + 1]
            u = below[col:end]
            if u and len(set(u)) == 1 and u[0] in f"-=_{FRAME_CHAR}" and below[left:right].strip() == u:
                return True
        left_margin = col - left
        right_margin = right - end
        if abs(left_margin - right_margin) > 1:
            return False
        if left == 0 and right == len(line) and min(left_margin, right_margin) < 1:
            return False
        for step in (-1, 1):
            for distance in (1, 2):
                index = row + step * distance
                if not 0 <= index < len(grid):
                    break
                inside = grid[index][left:right]
                if not inside.strip() or not inside.strip(f" -_={FRAME_CHAR}"):
                    continue
                if left + len(inside) - len(inside.lstrip()) == col:
                    return False
                break
        return True

    def extract_directives(self, grid, colors=None, ctx=None, incap_slots=None, incap_names=None):
        """
        Convert a 40x25 character grid into overlay drawing directives:
        list of dicts: {row, col, span_cols, rows, text, fg, bg, align, src}
        """
        if not grid:
            return []

        rows_buf = [list(line) for line in grid]
        num_rows = len(rows_buf)
        for c in range(40):
            r = 0
            while r < num_rows:
                if c < len(rows_buf[r]) and rows_buf[r][c] == "!":
                    r_end = r + 1
                    while r_end < num_rows and c < len(rows_buf[r_end]) and rows_buf[r_end][c] == "!":
                        r_end += 1
                    if r_end - r >= 4:
                        for rr in range(r, r_end):
                            rows_buf[rr][c] = FRAME_CHAR
                    r = r_end
                else:
                    r += 1
        for r_idx in range(num_rows):
            row_str = "".join(rows_buf[r_idx])
            if "+" in row_str and "----" in row_str:
                row_str = _BOX_HLINE_RE.sub(lambda m: FRAME_CHAR * len(m.group(0)), row_str)
            rows_buf[r_idx] = list(row_str)
        grid = ["".join(r) for r in rows_buf]
        inn_screen = _INN_TITLE_RE.search(grid[0]) is not None
        protect_screen = grid[0].lstrip().startswith("PROTECT:") and "SPELLS CURRENTLY ACTIVE" in grid[0]
        is_combat = (
            len(grid) >= 2
            and (grid[0].lstrip().startswith("COMBAT") or grid[1].lstrip().startswith("ROUND #"))
        )

        inv_grid = getattr(self, "_last_inverted", None)
        directives, reserved = ([], set()) if is_combat or protect_screen or inn_screen else match_paragraphs(self.dict, grid, colors, inv_grid)
        raw_spans = []  # collect all spans per row for multi-line paragraph join

        for row_idx, line in enumerate(grid):
            if row_idx in reserved:
                continue
            row_has_unknown = UNKNOWN_CHAR in line
            col = 0
            n = len(line)
            while col < n:
                ch = line[col]
                if ch == " " or ch == FRAME_CHAR or ch == UNKNOWN_CHAR:
                    col += 1
                    continue
                end = col
                while end < n:
                    c = line[end]
                    if c == FRAME_CHAR or c == UNKNOWN_CHAR:
                        break
                    if c == " " and (end + 1 >= n or line[end + 1] == " " or line[end + 1] == FRAME_CHAR):
                        break
                    end += 1
                span_text = line[col:end].strip()
                if span_text in ("BONUS ON TOUCH", "SPECIAL ABILITY", "MAGIC RESISTANCE"):
                    value = line[end:].strip()
                    if value in ("Y", "N"):
                        # The appraisal screen can print the flag in a separate right-hand column.
                        span_text = line[col:].rstrip()
                        end = col + len(span_text)
                if span_text:
                    for scol, slen, stext in self._split_multicol_span(col, span_text, protect_screen, is_combat):
                        if len(stext) >= 3 and stext[0] == "@" and stext[1].isalnum() and stext[2] == ")":
                            scol += 1
                            slen -= 1
                            stext = stext[1:]
                        inv_flags = (
                            [bool(inv_grid[row_idx][k]) for k in range(scol, min(40, scol + slen))]
                            if (inv_grid and row_idx < len(inv_grid))
                            else []
                        )
                        nonspace_cnt = max(1, sum(1 for c in stext if c != " "))
                        inv_cnt = sum(inv_flags)
                        is_inv = inv_cnt > (nonspace_cnt / 2.0)

                        inv_run = None
                        inv_bg = "#E2E8F0"
                        if not is_inv and inv_cnt > 0:
                            first = next((idx for idx, flag in enumerate(inv_flags) if flag), None)
                            if first is not None and first <= 3:
                                last = first + 1
                                while last < len(inv_flags) and inv_flags[last]:
                                    last += 1
                                inv_run = (first, last)
                                if colors and row_idx < len(colors) and (scol + first) < len(colors[row_idx]):
                                    cand = colors[row_idx][scol + first]
                                    if cand not in ("#FFFFFF", "#CCCCCC", "#000000"):
                                        inv_bg = cand

                        if is_inv:
                            fg = "#111827"
                            bg = "#E2E8F0"
                            if colors and row_idx < len(colors) and scol < len(colors[row_idx]):
                                cand = colors[row_idx][scol]
                                if cand not in ("#FFFFFF", "#CCCCCC", "#000000"):
                                    bg = cand
                        else:
                            fg = "#FFFFFF"
                            bg = "#000000"
                            if colors and row_idx < len(colors) and scol < len(colors[row_idx]):
                                fg = colors[row_idx][scol]

                        if stext in ("ARE YOU READY?", "THEN PRESS ENTER!") or (
                            inn_screen and (
                                (row_idx == 0 and _INN_TITLE_RE.match(stext))
                                or stext in ("AVAILABLE CHARACTERS", "*** PARTY IS FULL ***", "'X' EXIT INN")
                                or _INN_SHORTCUT_RE.fullmatch(stext)
                                or (row_idx == 24 and stext == "'ESC' TO GO BACK")
                            )
                        ):
                            align = "screen_center"
                        elif (row_idx == 0 and stext in ("NAME", "HIT PTS", "SPELL PTS")) or stext in ("<EQUIPPED>", "<BACKPACK>"):
                            align = "center"
                        elif row_idx == 0 and stext == "AC" and scol >= 36:
                            align = "right"
                        else:
                            align = "left"

                        ko = self._translate_span(stext, ctx=ctx, combat=is_combat)
                        if ko is not None:
                            leader = _MENU_LEADER_RE.match(stext)
                            if leader and not inv_run and ko.startswith(leader[1]):
                                align = "menu_leader"
                            elif not is_combat and align == "left" and not inv_run and (
                                stext == "PLEASE WAIT"
                                or (not is_inv and (not protect_screen or stext == "'ESC' TO GO BACK")
                                    and self._is_centered_span(grid, row_idx, scol, slen))
                            ):
                                align = "center"
                            directives.append(
                                {
                                    "row": row_idx,
                                    "col": scol,
                                    "span_cols": slen,
                                    "rows": 1,
                                    "text": ko,
                                    "fg": fg,
                                    "bg": bg,
                                    "align": align,
                                    **({"leader_cols": len(leader[1])} if align == "menu_leader" else {}),
                                    "src": stext,
                                    "translated": True,
                                    "inv_run": inv_run,
                                    "inv_bg": inv_bg,
                                }
                            )
                        else:
                            raw_spans.append((row_idx, scol, slen, stext, fg, bg, row_has_unknown, is_inv, inv_run, inv_bg))
                col = end + 1

        # Multi-line paragraph join (2..8 consecutive untranslated lines)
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
                    and (abs(group[k][1] - c0) <= 6 or (group[k - 1][1] + group[k - 1][2]) >= 34)
                    for k in range(1, count)
                ):
                    joined = " ".join(g[3] for g in group)
                    ko = self._translate_span(joined, ctx=ctx, combat=is_combat)
                    if ko is not None:
                        min_col = min(g[1] for g in group)
                        max_end = max(g[1] + g[2] for g in group)
                        centered = not is_combat and all(
                            self._is_centered_span(grid, r, c, length) for r, c, length, *_ in group
                        )
                        directives.append(
                            {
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
                            }
                        )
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
                    directives.append(
                        {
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
                        }
                    )
                if not RELEASE and len(t0) >= 4 and any(c.isalpha() for c in t0) and t0 not in self._logged_untranslated:
                    self._logged_untranslated.add(t0)
                    self._log_untranslated(t0)

        party_by_slot = {}
        if is_combat:
            party_by_slot = self._combat_party_by_slot(grid)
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
        if incap_names_set:
            # Combat exchange changes the displayed order before the roster records move.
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
                    mf = _FORMATION_SLOT_RE.match(src_u)
                    if mf and int(mf.group(1)) in incap_slots_set:
                        d["fg"] = INCAP_FG
                    continue
                if is_combat and d["row"] >= 19:
                    continue
                ms = _SLOT_NAME_RE.match(src_u)
                if ms and d.get("translated") is False and (
                    ms.group(3).strip() in incap_names_set
                    or (not incap_names_set and int(ms.group(2)) in incap_slots_set)
                ):
                    d["fg"] = INCAP_FG
                    continue
                mn = _NUM_NAME_RE.match(src_u)
                if mn and mn.group(3).strip() in incap_names_set:
                    d["fg"] = INCAP_FG
                    continue
                ma = _ALPHA_NAME_RE.match(src_u)
                if ma and ma.group(2).strip() in incap_names_set:
                    d["fg"] = INCAP_FG
                    continue
                if src_u in incap_names_set:
                    d["fg"] = INCAP_FG

        if not is_combat and grid[0].find("COMMANDS") >= 30:
            for d in directives:
                if not (d.get("translated") and d["row"] >= 17 and d["col"] == 0
                        and d["bg"] == "#000000" and d["align"] == "left" and not d.get("inv_run")
                        and not _PROMPT_YN_RE.match(d["src"])
                        and not _INPUT_PROMPT_ROW_RE.match(d["src"])):
                    continue
                start = d["row"]
                end = start + d.get("rows", 1)
                if end == start + 1 and (grid[start].rstrip() != d["src"] or _HOTKEY_PREFIX_RE.match(d["src"])):
                    continue
                # Use the full message area only when the text has these rows to itself.
                if any(other is not d and other["row"] < end
                       and other["row"] + other.get("rows", 1) > start for other in directives):
                    continue
                while end < num_rows and not grid[end].strip():
                    end += 1
                d["dialogue_end"] = end
        if reserved:
            directives.sort(key=lambda d: (d["row"], d["col"]))
        return directives

    def classify_combat_style(self, src_text, party_names, last_actor_side):
        """Return (fg_override_or_None, is_bold, new_last_actor_side) for a combat log line."""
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

        if norm == "SOME MONSTERS WERE DESTROYED!":
            return (COMBAT_FAVORABLE_FG, True, last_actor_side)
        if norm in _MONSTER_BAD_STANDALONE:
            return (COMBAT_UNFAVORABLE_FG, False, last_actor_side)
        if norm in ("WEAPON HAS NO EFFECT!", "NO EFFECT!"):
            fg = COMBAT_FAVORABLE_FG if last_actor_side == "monster" else COMBAT_UNFAVORABLE_FG
            return (fg, False, last_actor_side)
        if norm.startswith("AND "):
            if "GOES DOWN" in norm:
                side = "monster" if last_actor_side == "party" else "party"
                fg = COMBAT_FAVORABLE_FG if side == "monster" else COMBAT_UNFAVORABLE_FG
                return (fg, True, last_actor_side)
            return (COMBAT_UNFAVORABLE_FG, False, last_actor_side)

        if _COMBAT_HIT_RE.match(norm):
            fg = COMBAT_FAVORABLE_FG if last_actor_side == "party" else COMBAT_UNFAVORABLE_FG
            return (fg, False, last_actor_side)
        if _COMBAT_MISS_RE.match(norm):
            fg = COMBAT_FAVORABLE_FG if last_actor_side == "monster" else COMBAT_UNFAVORABLE_FG
            return (fg, False, last_actor_side)

        for v in _DEATH_VERBS:
            if norm.endswith(v) or (" " + v) in norm:
                idx = norm.find(" " + v)
                subj = norm[:idx].strip() if idx != -1 else norm[: -len(v)].strip()
                side = _actor_side(subj)
                fg = COMBAT_FAVORABLE_FG if side == "monster" else COMBAT_UNFAVORABLE_FG
                return (fg, True, last_actor_side)

        if norm.endswith(" IS NOT AFFECTED!"):
            subj = norm[: -len(" IS NOT AFFECTED!")].strip()
            side = _actor_side(subj)
            fg = COMBAT_FAVORABLE_FG if side == "party" else COMBAT_UNFAVORABLE_FG
            return (fg, False, last_actor_side)

        for v in _AFFLICT_VERBS:
            if (" " + v) in norm:
                subj = norm[: norm.find(" " + v)].strip()
                side = _actor_side(subj)
                fg = COMBAT_FAVORABLE_FG if side == "monster" else COMBAT_UNFAVORABLE_FG
                return (fg, False, last_actor_side)

        m_td = _COMBAT_TAKES_DMG_RE.match(norm)
        if m_td:
            side = _actor_side(m_td.group(1).strip())
            fg = COMBAT_FAVORABLE_FG if side == "monster" else COMBAT_UNFAVORABLE_FG
            return (fg, False, last_actor_side)

        for v in _FAIL_OR_FLEE_VERBS:
            if (" " + v) in norm:
                actor = norm[: norm.find(" " + v)].strip()
                side = _actor_side(actor)
                fg = COMBAT_FAVORABLE_FG if side == "monster" else COMBAT_UNFAVORABLE_FG
                return (fg, False, side)

        m_eff = _DIRECT_EFFECT_RE.match(norm)
        if m_eff:
            side = _actor_side(m_eff.group(1).strip())
            fg = COMBAT_FAVORABLE_FG if side == "party" else COMBAT_UNFAVORABLE_FG
            return (fg, False, side)

        m_neu = _NEUTRAL_ACTION_RE.match(norm)
        if m_neu:
            side = _actor_side(m_neu.group(1).strip())
            return (None, False, side)

        return (None, False, last_actor_side)

    def extract_portrait_image(self, raw_buf, mode="EGA"):
        """Decode 104x96 monster portrait from EGA/CGA framebuffer if rounded white border is present."""
        if not raw_buf:
            return None
        pw, ph = 104, 96  # DOS x=64..168 (cols 8..20), y=16..112
        pixels = bytearray(pw * ph)
        if mode == "CGA":
            if len(raw_buf) < 16000:
                return None
            for ry in range(ph):
                sy = 16 + ry
                row_base = (0x2000 if (sy & 1) else 0) + (sy >> 1) * 80
                for c_off in range(13):
                    col = 8 + c_off
                    w = (raw_buf[row_base + col * 2] << 8) | raw_buf[row_base + col * 2 + 1]
                    dst = ry * pw + c_off * 8
                    for bit in range(8):
                        pixels[dst + bit] = (w >> (14 - bit * 2)) & 3
            pal = CGA_RGB
            white_idx = 3
        else:
            if mode == "EGA-P64":
                if len(raw_buf) < 0x30000 + 8000:
                    return None
            elif len(raw_buf) < 32000:
                return None
            for ry in range(ph):
                sy = 16 + ry
                for c_off in range(13):
                    col = 8 + c_off
                    if mode == "EGA":
                        idx = (sy * 40 + col) * 4
                        p0, p1, p2, p3 = raw_buf[idx], raw_buf[idx + 1], raw_buf[idx + 2], raw_buf[idx + 3]
                    elif mode == "EGA-P64":
                        idx = sy * 40 + col
                        p0, p1, p2, p3 = raw_buf[idx], raw_buf[idx + 0x10000], raw_buf[idx + 0x20000], raw_buf[idx + 0x30000]
                    else:  # EGA-SHADOW
                        idx = sy * 40 + col
                        p0, p1, p2, p3 = raw_buf[idx], raw_buf[idx + 8000], raw_buf[idx + 16000], raw_buf[idx + 24000]
                    dst = ry * pw + c_off * 8
                    for bit in range(8):
                        sh = 7 - bit
                        pixels[dst + bit] = (
                            ((p0 >> sh) & 1)
                            | (((p1 >> sh) & 1) << 1)
                            | (((p2 >> sh) & 1) << 2)
                            | (((p3 >> sh) & 1) << 3)
                        )
            pal = EGA_RGB
            white_idx = 15

        # Verify rounded white border frame (never capture bare dungeon walls)
        top_ok = any(sum(1 for x in range(8, 96) if pixels[y * pw + x] == white_idx) >= 60 for y in range(0, 4))
        bot_ok = any(sum(1 for x in range(8, 96) if pixels[y * pw + x] == white_idx) >= 60 for y in range(92, 96))
        left_ok = any(sum(1 for y in range(8, 88) if pixels[y * pw + x] == white_idx) >= 50 for x in range(0, 4))
        right_ok = any(sum(1 for y in range(8, 88) if pixels[y * pw + x] == white_idx) >= 50 for x in range(100, 104))
        if not (top_ok and bot_ok and left_ok and right_ok):
            return None

        from PIL import Image
        rgb = bytearray(pw * ph * 3)
        for i, ci in enumerate(pixels):
            r, g, b = pal[ci]
            j = i * 3
            rgb[j] = r
            rgb[j + 1] = g
            rgb[j + 2] = b
        return Image.frombytes("RGB", (pw, ph), bytes(rgb))

    def _find_first_monster_en(self, grid, row_end=15):
        for line in grid[:row_end]:
            seg = line[10:].strip()
            if not seg:
                continue
            m = _ENCOUNTER_MON_RE.match(seg)
            if m:
                name_en = " ".join(m.group(1).strip().split()).upper()
                if name_en in self.dict.monsters:
                    return name_en
        return None

    def update_encounter_portrait(self, mode, raw_buf, grid):
        """Capture and cache monster portrait when on an Encounter screen."""
        if not raw_buf or not grid or len(grid) < 25:
            return False
        if grid[0].lstrip().startswith("COMBAT") or grid[1].lstrip().startswith("ROUND #"):
            return False
        is_enc = any(("'A' ATTACK" in r or "'R' RETREAT" in r) for r in grid[19:25])
        mon_en = self._find_first_monster_en(grid, row_end=10)
        if not is_enc and mon_en is None:
            return False
        img = self.extract_portrait_image(raw_buf, mode or "EGA")
        if img is None:
            return False
        self.last_encounter_portrait = img
        if mon_en:
            self.portrait_cache[mon_en] = img
        return True

    def get_combat_portrait(self, grid):
        """Return cached monster portrait for top-right of Combat screen, or None if hidden/unavailable."""
        if not grid or len(grid) < 2:
            return None
        if not (grid[0].lstrip().startswith("COMBAT") or grid[1].lstrip().startswith("ROUND #")):
            return None
        if any("+----" in r or "FOR DEFEATING" in r or "EACH SURVIVOR" in r for r in grid[:12]):
            return None
        mon_en = self._find_first_monster_en(grid, row_end=15)
        if mon_en and mon_en in self.portrait_cache:
            return self.portrait_cache[mon_en]
        return self.last_encounter_portrait

    @staticmethod
    def _combat_party_by_slot(grid):
        """Read the displayed party order, which may already reflect an exchange."""
        slots = {}
        for row in grid[15:20]:
            for entry in re.split(r" {2,}", row.strip()):
                member = _SLOT_NAME_RE.fullmatch(entry)
                if member:
                    slots[int(member[2])] = " ".join(member[3].split()).upper()
        return slots

    @staticmethod
    def detect_active_character(grid, inv_grid=None, party=None):
        """Identify the currently selected/acting party character from screen grid + inversion."""
        if not grid or not party:
            return None
        by_slot = {i: ch for i, ch in enumerate(party, 1)}
        by_name = {
            " ".join(ch["name"].strip().split()).upper(): ch
            for ch in party
            if ch.get("name")
        }

        def _norm(s):
            return " ".join(s.strip().split()).upper()

        is_combat = len(grid) >= 2 and (
            grid[0].lstrip().startswith("COMBAT") or grid[1].lstrip().startswith("ROUND #")
        )
        if is_combat:
            for r in range(18, min(23, len(grid))):
                pos = grid[r].find("OPTIONS FOR:")
                if pos != -1:
                    after = grid[r][pos + len("OPTIONS FOR:"):]
                    for line in (after, *grid[r + 1:r + 3]):
                        name = _norm(re.split(r" {2,}", line.strip(), maxsplit=1)[0])
                        if name in by_name:
                            return by_name[name]
            if inv_grid:
                displayed_slots = MM1ScreenExtractor._combat_party_by_slot(grid)
                for r in range(2, min(7, len(grid), len(inv_grid))):
                    for c in range(min(11, len(grid[r]), len(inv_grid[r]))):
                        if inv_grid[r][c] and grid[r][c] in "123456":
                            slot = int(grid[r][c])
                            if slot in displayed_slots:
                                return by_name.get(displayed_slots[slot])
                            if any(by_name.get(name) is not by_slot.get(index)
                                   for index, name in displayed_slots.items()):
                                return None
                            return by_slot.get(slot)

        m_hdr = re.match(r"^([1-6])\s+([A-Z0-9' -]{2,15}?)(?:\s{2,}|:|$)", grid[0].strip())
        if m_hdr:
            nm = _norm(m_hdr.group(2))
            if nm in by_name:
                return by_name[nm]
            ch = by_slot.get(int(m_hdr.group(1)))
            if ch:
                return ch

        for r in range(16, min(21, len(grid))):
            if "GOLD=" in grid[r][:12] and r > 0:
                nm = _norm(grid[r - 1][:18])
                if nm in by_name:
                    return by_name[nm]

        return None

    @staticmethod
    def detect_cast_spell_level(grid):
        """Detect entered spell circle (1..7) on MM1 'CAST SPELL: ... LEVEL= N' prompt."""
        if not grid:
            return None
        prev_u = ""
        for row in grid:
            row_u = row.replace(FRAME_CHAR, " ").upper()
            if "CAST SPELL:" in row_u or "CAST SPELL:" in prev_u:
                m = re.search(r"\bLEVEL\s*=\s*([1-7])\b", row_u)
                if m:
                    return int(m.group(1))
            prev_u = row_u
        return None

    def _log_untranslated(self, text):
        try:
            base = os.path.dirname(os.path.abspath(__file__))
            log_dir = os.path.join(base, "logs")
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, f"untranslated_{self.dict.game_id}.log"), "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass
