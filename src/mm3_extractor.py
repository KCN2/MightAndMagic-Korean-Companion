"""
mm3_extractor.py - VGA Mode 13h (320x200x8bpp) proportional FNT text extractor for MM3.
Supports both 3-shade beveled FNT glyphs and flat 1-color glyphs over solid or textured backgrounds.
"""

import json
import os
import re
import time

import numpy as np

from mm_dict import DictionaryManager, resource_path
from mm1_extractor import (
    COMBAT_FAVORABLE_FG,
    COMBAT_UNFAVORABLE_FG,
    EGA_PALETTE,
    INCAP_FG,
)

_MM3_FAVORABLE_RE = re.compile(r"(?:DIES|IS KILLED|IS DESTROYED|VICTORY|EXPERIENCE|FOUND )", re.I)
_MM3_UNFAVORABLE_RE = re.compile(r"(?:SPELL FAILED|IS DEAD|ERADICATED|PETRIFIED|PARALYZED|POISONED|UNCONSCIOUS|ASLEEP)", re.I)
_ROW_WEIGHTS = np.array([128, 64, 32, 16, 8, 4, 2, 1], dtype=np.uint16)


class _GlyphMatcher:
    """Precomputed column-bitmask index + 2bpp coordinates for fast proportional FNT matching."""

    def __init__(self, glyphs_dict):
        self.glyphs = {}
        self.nonspace = []
        self.by_col0 = {}
        self.space_w = 5
        for ch, info in glyphs_dict.items():
            w = int(info["width"])
            rows = info["rows_2bpp"]
            if ch == " ":
                self.space_w = w
                continue
            nz_coords = []
            z_coords = []
            col_masks = []
            for x in range(w):
                cm = 0
                for y in range(8):
                    v = rows[y][x]
                    if v:
                        cm |= 128 >> y
                        nz_coords.append((y, x, v))
                    else:
                        z_coords.append((y, x))
                col_masks.append(cm)
            if not nz_coords:
                continue
            nz_ys = np.array([p[0] for p in nz_coords], dtype=np.intp)
            nz_xs = np.array([p[1] for p in nz_coords], dtype=np.intp)
            nz_vs = np.array([p[2] for p in nz_coords], dtype=np.intp)
            z_ys = np.array([p[0] for p in z_coords], dtype=np.intp)
            z_xs = np.array([p[1] for p in z_coords], dtype=np.intp)
            step = max(1, len(z_ys) // 6)
            entry = {
                "ch": ch,
                "w": w,
                "col_masks": tuple(col_masks),
                "nz_ys": nz_ys,
                "nz_xs": nz_xs,
                "nz_vs": nz_vs,
                "z_ys": z_ys[::step],
                "z_xs": z_xs[::step],
                "top_nonempty": any(rows[0][x] != 0 for x in range(w)),
            }
            self.glyphs[ch] = entry
            self.nonspace.append(entry)

        # Prefer taller/denser glyphs and 'l' over 'I' only when context doesn't disambiguate
        self.nonspace.sort(key=lambda g: (-len(g["nz_ys"]), -g["w"], g["ch"]))
        for g in self.nonspace:
            self.by_col0.setdefault(g["col_masks"][0], []).append(g)


class MM3ScreenExtractor:
    """Decodes proportional VGA Mode 13h text runs from MM3 and translates them."""

    def __init__(self, dict_mgr=None):
        self.dict = dict_mgr or DictionaryManager("mm3")
        self.matchers = {}
        self._load_glyphs()
        self.vga_base = None
        self.vga_layout = "mcga"
        self._last_scan_ts = 0.0
        self._last_raw_buf = None
        self._last_decoded = None
        self._vga_no_text_since = None
        self._vga_confirmed = False
        self._last_inverted = None
        self.last_encounter_portrait = None

    def _load_glyphs(self):
        path = resource_path("mm3_glyphs.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            for kind in ("normal", "small"):
                if kind in data:
                    self.matchers[kind] = _GlyphMatcher(data[kind])

    def reset(self):
        self.vga_base = None
        self._last_scan_ts = 0.0
        self._last_raw_buf = None
        self._last_decoded = None
        self._vga_no_text_since = None
        self._vga_confirmed = False

    @staticmethod
    def _color_hex(idx):
        if 0 <= idx < len(EGA_PALETTE):
            return EGA_PALETTE[idx] if idx != 0 else "#FFFFFF"
        return "#FFFFFF"

    @staticmethod
    def _match_glyph_at(arr, y, x, g, palette_hint=None):
        """Return (c1, c2, c3, bg) if glyph `g` matches at (y, x), else None."""
        w = g["w"]
        if x + w > 320 or y + 8 > 200:
            return None
        patch = arr[y : y + 8, x : x + w]
        if palette_hint is not None:
            c1, c2, c3, bg = palette_hint
            nz_vals = patch[g["nz_ys"], g["nz_xs"]]
            lut = (0, c1, c2, c3)
            for idx_p in range(len(nz_vals)):
                if nz_vals[idx_p] != lut[g["nz_vs"][idx_p]]:
                    return None
            if len(g["z_ys"]):
                z_vals = patch[g["z_ys"], g["z_xs"]]
                if np.any((z_vals == c1) | (z_vals == c2) | (z_vals == c3)):
                    return None
            return palette_hint

        nz_vals = patch[g["nz_ys"], g["nz_xs"]]
        vs = g["nz_vs"]
        c1_arr = nz_vals[vs == 1]
        c2_arr = nz_vals[vs == 2]
        c3_arr = nz_vals[vs == 3]
        if len(c1_arr) and not np.all(c1_arr == c1_arr[0]):
            return None
        if len(c2_arr) and not np.all(c2_arr == c2_arr[0]):
            return None
        if len(c3_arr) and not np.all(c3_arr == c3_arr[0]):
            return None
        c1 = int(c1_arr[0]) if len(c1_arr) else None
        c2 = int(c2_arr[0]) if len(c2_arr) else None
        c3 = int(c3_arr[0]) if len(c3_arr) else None
        first_c = next((c for c in (c1, c2, c3) if c is not None), None)
        if first_c is None:
            return None
        if c1 is None:
            c1 = first_c
        if c2 is None:
            c2 = c1
        if c3 is None:
            c3 = c2
        if len(g["z_ys"]):
            z_vals = patch[g["z_ys"], g["z_xs"]]
            if np.any((z_vals == c1) | (z_vals == c2) | (z_vals == c3)):
                return None
            bg = int(z_vals[0])
        else:
            bg = 0
        return (c1, c2, c3, bg)

    def decode_mcga_proportional(self, buf, row_step=1):
        """Scan 320x200x8bpp buffer for proportional FNT text runs using column bitmasks."""
        if not buf or len(buf) < 64000 or not self.matchers:
            return []
        arr = np.frombuffer(buf, dtype=np.uint8, count=64000).reshape(200, 320)
        runs = []
        visited = np.zeros((200, 320), dtype=bool)

        for y in range(0, 193, row_step):
            band = arr[y : y + 8]
            if np.all(band == band[0:1, :]):
                continue

            # Dominant background pixel in this 8-row band (usually solid panel/black)
            vals, counts = np.unique(band[:, ::4], return_counts=True)
            bg = int(vals[int(np.argmax(counts))])
            fg_mask = band != bg
            if not np.any(fg_mask):
                continue
            col_masks = (_ROW_WEIGHTS[:, None] * fg_mask).sum(axis=0).tolist()

            x = 0
            while x < 316:
                cm0 = col_masks[x]
                if cm0 == 0 or visited[y, x]:
                    x += 1
                    continue

                matched = None
                matched_kind = None
                matched_pal = None
                for kind in ("normal", "small"):
                    m = self.matchers.get(kind)
                    if not m:
                        continue
                    cands = m.by_col0.get(cm0)
                    if not cands:
                        continue
                    for g in cands:
                        w = g["w"]
                        if x + w > 320:
                            continue
                        if tuple(col_masks[x : x + w]) != g["col_masks"]:
                            continue
                        pal = self._match_glyph_at(arr, y, x, g)
                        if pal is not None:
                            matched = g
                            matched_kind = kind
                            matched_pal = pal
                            break
                    if matched is not None:
                        break

                if matched is None:
                    x += 1
                    continue

                matcher = self.matchers[matched_kind]
                start_x = x
                chars = [matched["ch"]]
                cur_x = x + matched["w"]
                spans_to_mark = [(x, cur_x)]

                while cur_x < 318:
                    cm_next = col_masks[cur_x]
                    nxt = None
                    if cm_next:
                        for g in matcher.by_col0.get(cm_next, ()):
                            w = g["w"]
                            if cur_x + w <= 320 and tuple(col_masks[cur_x : cur_x + w]) == g["col_masks"]:
                                if self._match_glyph_at(arr, y, cur_x, g, palette_hint=matched_pal) is not None:
                                    nxt = g
                                    break
                    if nxt is not None:
                        ch_out = nxt["ch"]
                        if ch_out == "I" and chars and chars[-1].islower():
                            ch_out = "l"
                        chars.append(ch_out)
                        spans_to_mark.append((cur_x, cur_x + nxt["w"]))
                        cur_x += nxt["w"]
                        continue

                    found_after_space = False
                    for sp_w in (matcher.space_w, matcher.space_w - 1, matcher.space_w + 1):
                        sx = cur_x + sp_w
                        if sx >= 317:
                            continue
                        cm_sp = col_masks[sx]
                        if not cm_sp:
                            continue
                        for g in matcher.by_col0.get(cm_sp, ()):
                            w = g["w"]
                            if sx + w <= 320 and tuple(col_masks[sx : sx + w]) == g["col_masks"]:
                                if self._match_glyph_at(arr, y, sx, g, palette_hint=matched_pal) is not None:
                                    ch_out = g["ch"]
                                    if ch_out == "I" and len(chars) >= 2 and any(c.islower() for c in chars):
                                        # Word-initial 'l' in lowercase sentence (e.g. 'light')
                                        ch_out = "l"
                                    chars.append(" ")
                                    chars.append(ch_out)
                                    spans_to_mark.append((sx, sx + w))
                                    cur_x = sx + w
                                    found_after_space = True
                                    break
                        if found_after_space:
                            break
                    if not found_after_space:
                        break

                text = "".join(chars).strip()
                if len(text) >= 2 and any(c.isalnum() for c in text):
                    for sx0, sx1 in spans_to_mark:
                        visited[y : y + 8, sx0:sx1] = True
                    fg_idx = matched_pal[0]
                    bg_idx = matched_pal[3]
                    runs.append({
                        "px_x": start_x,
                        "px_y": y,
                        "px_w": max(4, cur_x - start_x),
                        "px_h": 8 if matched_kind == "normal" else 7,
                        "text": text,
                        "fg": self._color_hex(fg_idx),
                        "bg": "#000000" if bg_idx == 0 else self._color_hex(bg_idx),
                        "font_kind": matched_kind,
                    })
                    x = cur_x
                else:
                    x += 1
        return runs

    def _score_mcga_candidate(self, buf, full=False):
        runs = self.decode_mcga_proportional(buf, row_step=1 if full else 4)
        total_chars = sum(len(r["text"]) for r in runs)
        if len(runs) < 2 or total_chars < 6:
            return 0
        return total_chars * 2 + len(runs) * 3

    def find_vga_base(self, hook, force=False):
        now = time.monotonic()
        if not force and (now - self._last_scan_ts) < 1.5:
            return self.vga_base
        self._last_scan_ts = now

        best_addr = None
        best_score = 0
        dos_base = getattr(hook, "dos_base", None)

        for base_addr, region_size in hook.iter_rw_regions(min_size=0x40000, max_size=0x1000000):
            if dos_base is not None and base_addr <= dos_base < base_addr + region_size:
                continue
            read_len = min(region_size, 0x48000)
            buf = hook.read_abs(base_addr, read_len)
            if not buf or len(buf) < 64000:
                continue
            for off in (0x00, 0x20):
                if off + 64000 <= len(buf):
                    sc = self._score_mcga_candidate(buf[off : off + 64000], full=False)
                    if sc >= 12:
                        sc_full = self._score_mcga_candidate(buf[off : off + 64000], full=True)
                        if sc_full > best_score:
                            best_score = sc_full
                            best_addr = base_addr + off

        if best_score >= 20:
            if best_addr != self.vga_base:
                self._vga_no_text_since = None
            self.vga_base = best_addr
            self._vga_confirmed = best_score >= 45
        return self.vga_base

    def read_screen(self, hook, scr_seg=0xA000, scrb_seg=0):
        if self.vga_base is not None:
            buf = hook.read_abs(self.vga_base, 64000)
            if not buf or len(buf) < 64000:
                self.reset()
            else:
                if buf == self._last_raw_buf and self._last_decoded is not None:
                    cached_runs = self._last_decoded[2]
                    if cached_runs and self._vga_confirmed:
                        self._vga_no_text_since = None
                        return self._last_decoded
                    now = time.monotonic()
                    if not cached_runs:
                        self._vga_no_text_since = self._vga_no_text_since or now
                    if (not self._vga_confirmed and now - self._last_scan_ts >= 1.5) or (
                        not cached_runs and now - self._vga_no_text_since >= 1.5
                    ):
                        old_base = self.vga_base
                        new_base = self.find_vga_base(hook)
                        if new_base is not None and new_base != old_base:
                            self._last_raw_buf = None
                            self._last_decoded = None
                            buf = hook.read_abs(self.vga_base, 64000) or buf
                        else:
                            return self._last_decoded
                    else:
                        return self._last_decoded
                runs = self.decode_mcga_proportional(buf)
                if not runs:
                    now = time.monotonic()
                    self._vga_no_text_since = self._vga_no_text_since or now
                    if now - self._vga_no_text_since >= 2.0:
                        old_base = self.vga_base
                        new_base = self.find_vga_base(hook)
                        if new_base is not None and new_base != old_base:
                            buf2 = hook.read_abs(self.vga_base, 64000)
                            if buf2 and len(buf2) >= 64000:
                                buf = buf2
                                runs = self.decode_mcga_proportional(buf)
                else:
                    self._vga_no_text_since = None
                    if sum(len(r["text"]) for r in runs) >= 20:
                        self._vga_confirmed = True
                self._last_raw_buf = buf
                self._last_decoded = ("MCGA-PROP", buf, runs, None)
                return self._last_decoded

        vga_addr = self.find_vga_base(hook)
        if vga_addr is not None:
            buf = hook.read_abs(vga_addr, 64000)
            if buf and len(buf) >= 64000:
                runs = self.decode_mcga_proportional(buf)
                self._last_raw_buf = buf
                self._last_decoded = ("MCGA-PROP", buf, runs, None)
                return self._last_decoded
        return (None, None, None, None)

    def extract_directives(self, runs, colors=None, ctx=None, incap_slots=None, incap_names=None):
        """Translate proportional text runs + multi-line paragraph join into pixel directives."""
        if not runs:
            return []
        directives = []
        raw_runs = []

        for r in runs:
            txt = r["text"].strip()
            ko = self.dict.lookup(txt, ctx=ctx)
            if ko is not None:
                d = {
                    "row": r["px_y"] // 8,
                    "col": r["px_x"] // 8,
                    "span_cols": max(1, r["px_w"] // 8),
                    "rows": 1,
                    "px_x": r["px_x"],
                    "px_y": r["px_y"],
                    "px_w": r["px_w"],
                    "px_h": r["px_h"],
                    "text": ko,
                    "fg": r["fg"],
                    "bg": "#000000",
                    "align": "left",
                    "src": txt,
                    "translated": True,
                }
                if _MM3_FAVORABLE_RE.search(txt):
                    d["fg"] = COMBAT_FAVORABLE_FG
                    if "DIES" in txt.upper() or "KILLED" in txt.upper():
                        d["bold"] = True
                elif _MM3_UNFAVORABLE_RE.search(txt):
                    d["fg"] = COMBAT_UNFAVORABLE_FG
                directives.append(d)
            else:
                raw_runs.append(r)

        # Multi-line paragraph join for consecutive proportional runs
        used = set()
        for i in range(len(raw_runs)):
            if i in used:
                continue
            r0 = raw_runs[i]
            matched = False
            for count in range(min(10, len(raw_runs) - i), 1, -1):
                group = raw_runs[i : i + count]
                if any((i + k) in used for k in range(count)):
                    continue
                if all(
                    6 <= (group[k]["px_y"] - group[k - 1]["px_y"]) <= 12
                    and abs(group[k]["px_x"] - r0["px_x"]) <= 24
                    for k in range(1, count)
                ):
                    joined = " ".join(g["text"].strip() for g in group)
                    ko = self.dict.lookup(joined, ctx=ctx)
                    if ko is not None:
                        min_x = min(g["px_x"] for g in group)
                        max_x = max(g["px_x"] + g["px_w"] for g in group)
                        min_y = group[0]["px_y"]
                        max_y = group[-1]["px_y"] + group[-1]["px_h"]
                        directives.append({
                            "row": min_y // 8,
                            "col": min_x // 8,
                            "span_cols": max(1, (max_x - min_x) // 8),
                            "rows": count,
                            "px_x": min_x,
                            "px_y": min_y,
                            "px_w": max_x - min_x,
                            "px_h": max_y - min_y,
                            "text": ko,
                            "fg": r0["fg"],
                            "bg": "#000000",
                            "align": "left",
                            "src": joined,
                            "translated": True,
                        })
                        for k in range(count):
                            used.add(i + k)
                        matched = True
                        break
            if not matched:
                txt = r0["text"].strip()
                if len(txt) >= 2 and any(c.isalnum() for c in txt):
                    fg = r0["fg"]
                    if incap_names and txt.upper() in {n.strip().upper() for n in incap_names}:
                        fg = INCAP_FG
                    directives.append({
                        "row": r0["px_y"] // 8,
                        "col": r0["px_x"] // 8,
                        "span_cols": max(1, r0["px_w"] // 8),
                        "rows": 1,
                        "px_x": r0["px_x"],
                        "px_y": r0["px_y"],
                        "px_w": r0["px_w"],
                        "px_h": r0["px_h"],
                        "text": txt,
                        "fg": fg,
                        "bg": "#000000",
                        "align": "left",
                        "src": txt,
                        "translated": False,
                    })
        return directives

    def update_encounter_portrait(self, mode, raw_buf, grid):
        return False

    def get_combat_portrait(self, grid):
        return None

    def detect_active_character(self, runs, inv_grid, party, acting_slot=None):
        if not party:
            return None
        if acting_slot is not None and 0 <= acting_slot < len(party):
            return party[acting_slot]
        if not runs:
            return None
        by_name = {" ".join(ch["name"].split()).upper(): ch for ch in party if ch.get("name")}
        for r in runs:
            u = " ".join(r["text"].split()).upper()
            if u in by_name:
                return by_name[u]
        return None
