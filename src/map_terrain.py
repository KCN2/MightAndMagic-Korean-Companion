"""Outdoor F1 tile styles. Indoor walls are decoded separately."""
import json
from pathlib import Path

from mm1_state import is_outdoor_map
from mm2_state import MM2_OUTDOOR_MAPS, mm2_terrain
from mm3_state import MM3_OUTDOOR_MAPS, surface_map_neighbors_mm3


def is_surface(game, mid):
    if game == "mm1":
        return is_outdoor_map(mid)
    return mid in (MM3_OUTDOOR_MAPS if game == "mm3" else MM2_OUTDOOR_MAPS)


def _style(picture):
    # Reuse MM2's palette and symbols, but not its party skill requirements.
    return (*mm2_terrain(picture)[:3], "")


# WhereAreWe MM1 has directional edges, not a dominant terrain type.
# Green/red/blue groups are taken from the surface sheets' line colors.
_fixes_path = Path(__file__).with_name("mm1_surface_marks.json")
_marks = json.loads(_fixes_path.read_text(encoding="utf-8")) if _fixes_path.exists() else {}
EDGE_COLORS = {"G": "#34583A", "R": "#795C40", "B": "#305784", "-": ""}


def edge_group(mid, value):
    if value == 1 or (value == 2 and mid == 29) or (value == 3 and mid in (22, 23, 24, 28, 33)):
        return "G"
    elif value == 2 or mid in (26, 27, 30, 31):
        return "R"
    return "B"


def mm1_edge_color(mid, idx, side, value):
    group = _marks.get(str(mid), {}).get(str(idx), {}).get(side, edge_group(mid, value))
    return EDGE_COLORS[group]


def _mm1_tile(mid, appearance, idx):
    x, y = idx % 16, idx // 16
    # Hand-marked shoreline exceptions in the A3, A4, B4 and C4 sheets.
    if (mid, idx) in ((16, 13), (16, 30), (17, 84), (17, 85), (17, 86), (17, 223)):
        return _style(10)
    if (mid, idx) in ((21, 130), (21, 134), (25, 65)):
        return ("", "#25382A", None, "")
    # A2's hot valley is marked by 38 heat notes and two lava notes.
    # The area of 0xff cells on the southern coast is water.
    if mid == 15 and 7 <= y <= 13:
        left, right = ((8,10), (7,11), (6,12), (5,14), (6,12), (7,11), (8,10))[y-7]
        if left <= x <= right:
            return ("용암" if idx in (165, 174) else "고열 지대", "#5A2320", None, "")
    if appearance == 0xff:
        if mid in (15, 16, 17, 20, 21, 25):
            return _style(10)
        if mid in (26, 27, 30, 31):
            return _style(9)
        if mid == 33 and not (x < 6 and 5 <= y <= 7):
            return ("점액 지대", "#2F4438", "swamp", "")
    if mid == 29 and appearance in (0xaa, 0xff):
        return _style(11)
    if mid == 25 and appearance == 0x55:
        return _style(29)
    # Additional hatch marks indicate areas of interest, not named terrain.
    mark = _marks.get(str(mid), {}).get(str(idx), {}).get("area")
    color = {"Y": "#50482C", "R": "#492B2B", "K": "#171D25", "S": "#39424C"}.get(mark, "#25382A")
    return ("", color, None, "")


# Coordinate annotations in WhereAreWe's embedded MM3 sheets resolve the
# unclassified white cells and some named locations on generic ground.
_MM3_NOTES = {
    (46,75): 15, (47,51): 28, (47,121): 20, (47,172): 28,
    (48,60): 12, (48,112): 18, (48,180): 16, (49,70): 15,
    (49,158): 15, (49,198): 15, (50,15): 17, (52,133): 16,
    (53,89): 18, (57,90): 16, (58,23): 12, (58,84): 15, (58,136): 15,
    (58,179): 30, (60,117): 15, (60,119): 18, (60,137): 15,
    (61,148): 17, (61,170): 18, (62,0): 20, (62,67): 17,
    (63,105): 20, (64,137): 17,
}


def _mm3_display_id(mid, idx, word):
    special = _MM3_NOTES.get((mid, idx))
    if special is not None:
        return special
    tile = mm3_tile_id(mid, word)
    # The saved map corrects the generic live palette for the southern desert.
    if mid in (51, 52, 55, 56, 60, 64):
        return {11: 27, 22: 5, 21: 29}.get(tile, tile)
    return tile


# WhereAreWe 1.1.1 MMMapSquareInfo.SetInfoMM3 compares the two bytes in
# display order. Here the keys use MM3.CUR little-endian words instead.
_MM3_EXACT = {
    0x0130: 12, 0x0970: 12, 0x8978: 12, 0x0AF0: 16, 0x82F8: 16,
    0x03E8: 18, 0x04E8: 18, 0x03D8: 13, 0x0BD8: 13, 0x8358: 20,
}
_MM3_MASKED = {
    0x0000: 3, 0x1000: 2, 0x0031: 26, 0x0050: 4,
    0x0051: 5, 0x0061: 5, 0x0052: 6, 0x0053: 7, 0x0054: 8,
    0x0650: 9, 0x0654: 9, 0x0060: 10, 0x0550: 17, 0x0062: 14,
    0x0063: 19, 0x0075: 22, 0x0076: 21,
    **{v: 15 for v in (0x0730, 0x0750, 0x0752, 0x0753, 0x0754, 0x0760, 0x0761)},
}
_MM3_STYLE = {
    0: ("미확인 지형", "#1F2937", None, ""),
    2: ("얕은 물", "#1B4660", None, ""), 3: _style(10),
    4: _style(0), 5: _style(1), 6: ("성긴 숲", "#23482F", None, ""),
    7: _style(4), 8: _style(11), 9: ("마차", "#705439", None, ""),
    10: ("흙바닥", "#634832", None, ""), 11: ("길", "#25382A", None, ""),
    12: _style(26), 13: ("사원", "#605732", None, ""),
    14: ("관목지", "#4C5526", None, ""), 15: ("오두막", "#57412D", None, ""),
    16: _style(25), 17: ("피라미드", "#6B5F35", None, ""),
    18: ("동굴", "#4A3A32", None, ""), 19: ("작은 숲", "#23482F", "forest", ""),
    20: ("던전", "#413748", None, ""), 21: ("툰드라 숲", "#537571", "forest", ""),
    22: ("툰드라 산", "#4B4F5C", "mountain", ""),
    23: ("용암 바위", "#703930", "mountain", ""), 24: ("용암", "#5A2320", None, ""),
    25: ("늪지 숲", "#2F513B", "forest", ""), 26: ("늪지 산", "#475134", "mountain", ""),
    27: _style(9),
    28: ("묘지", "#413748", None, ""), 29: ("사막 식생", "#566636", "forest", ""),
    30: ("늪지 발굴지", "#2F4438", "swamp", ""),
}


def mm3_tile_id(mid, word):
    if word in _MM3_EXACT:
        return _MM3_EXACT[word]
    code = word & 0x7777
    if code in (0x30, 0x32):
        wetland = mid in (58, 59, 62, 63)
        if code == 0x30:
            return 8 if wetland else 24
        return 25 if wetland else 23
    if code == 0x70:
        return 27 if mid in (60, 64) else 11
    return _MM3_MASKED.get(code, 0)


def _road_arms(mid, cells, idx, find_map):
    x, y = idx % 16, idx // 16
    arms = ""
    for side, dx, dy in (("N", 0, 1), ("E", 1, 0), ("S", 0, -1), ("W", -1, 0)):
        nx, ny, tiles, target = x + dx, y + dy, cells, mid
        if not (0 <= nx < 16 and 0 <= ny < 16):
            target = surface_map_neighbors_mm3(mid).get(side)
            neighbor = find_map(target) if find_map and target else None
            if not neighbor:
                continue
            tiles = neighbor["cells"]
        adjacent = (ny % 16) * 16 + nx % 16
        if _mm3_display_id(target, adjacent, tiles[adjacent]) == 11:
            arms += side
    return arms or None


def _mm3_tile(mid, cells, idx, find_map):
    tile = _mm3_display_id(mid, idx, cells[idx])
    if tile == 3 and mid in (46, 47):
        x, y = idx % 16, idx // 16
        depth = y if mid == 46 else 15 - y
        if depth <= 2 and 2 + depth <= x <= 7 - depth:
            return ("바다", "#1B4660", None, "제단 사용 후 섬이 떠오르는 구역")
    if tile == 11:
        return ("길", "#25382A", _road_arms(mid, cells, idx, find_map), "")
    return _MM3_STYLE[tile]


def surface_tile(game, data, idx, find_map=None):
    """Return the same name, color, drawing and note for hover and canvas."""
    if game == "mm3":
        return _mm3_tile(data["index"], data["cells"], idx, find_map)
    if game == "mm1":
        return _mm1_tile(data["index"], data["appearance"][idx], idx)
    return mm2_terrain(data["appearance"][idx])
