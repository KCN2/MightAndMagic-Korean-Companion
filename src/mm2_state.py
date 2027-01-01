"""
mm2_state.py - Might & Magic II Memory State & Static Data Reader.
Offsets verified against MM2.EXE and WhereAreWe.MM2Memory.
"""

import json
import os
import re
import struct
import sys

from mm1_state import (
    BEHAV_ANTI_MAGIC,
    BEHAV_DANGEROUS,
    BEHAV_DARK,
    BEHAV_ENCOUNTER,
    MM1_ITEM_TABS,
    compute_visible_tiles,
    decode_cell_walls,
    decode_facing,
)


def mm2_lzw_decompress(data, max_out=None):
    """Decompress MM2 9..12-bit LSB-first LZW stream (256=clear, 257=EOI, dict@258)."""
    bit_pos = 0
    total_bits = len(data) * 8
    code_size = 9
    next_code = 258
    table = {i: bytes([i]) for i in range(256)}
    out = bytearray()

    def read_code(n):
        nonlocal bit_pos
        if bit_pos + n > total_bits:
            return None
        bi = bit_pos >> 3
        bo = bit_pos & 7
        chunk = int.from_bytes(data[bi : bi + 3], "little")
        bit_pos += n
        return (chunk >> bo) & ((1 << n) - 1)

    prev = None
    while True:
        if max_out is not None and len(out) >= max_out:
            break
        code = read_code(code_size)
        if code is None or code == 257:
            break
        if code == 256:
            code_size = 9
            next_code = 258
            table = {i: bytes([i]) for i in range(256)}
            prev = None
            continue
        if code in table:
            entry = table[code]
        elif code == next_code and prev is not None:
            entry = prev + prev[:1]
        else:
            break
        out.extend(entry)
        if prev is not None and next_code < 4096:
            table[next_code] = prev + entry[:1]
            next_code += 1
            if next_code == (1 << code_size) and code_size < 12:
                code_size += 1
        prev = entry
    return bytes(out)

MM2_ANCHOR_BYTES = b"P-Prot Q-Quick\x00"

# Offsets relative to MM2_ANCHOR_BYTES in DOS conventional RAM (WhereAreWe.MM2Memory)
OFF_MAP_INDEX = -4142          # uint8 (0..59)
OFF_LOCATION = -4141           # 2 bytes: x (0..15), y (0..15)
OFF_IS_OUTSIDE = -4131         # uint8
OFF_CURRENT_DAY = -4108        # uint8
OFF_CURRENT_YEAR = -4088       # uint16
OFF_CURRENT_ERA = -4086        # uint8
OFF_PLAY_MODE = -4082          # uint8 (DS:[0x03CE], 2 = combat)
OFF_FACING_CHAR = -4081        # uint8 ASCII 'N'/'E'/'S'/'W' (DS:[0x03CF])
OFF_ACTIVE_EFFECTS = -4075
OFF_CHARACTER_ORDER = -4010    # 8 bytes: active party slot indices
OFF_NUM_CHARS = -3994          # uint8 (1..8)
OFF_NUM_MONSTERS = -3768       # uint8 (also set before combat, and 0 while it is still ending)
OFF_INDOOR_FACING = 998        # uint8
OFF_COMBAT_WAITING = 13732     # uint8
OFF_OUTDOOR_FACING = 17927     # uint8
OFF_MAP_APPEARANCE = 17942     # 256 bytes (16x16 walls)
OFF_MAP_ATTRIBUTES = 18198     # 256 bytes (16x16 attributes)
OFF_PARTY_INFO = 27232         # 24 * 130 bytes (roster)
# DS:57BA/580E, six slots of the open shop; DS:583E points to the shopper's record
OFF_SHOP_ITEMS, OFF_SHOP_FLAGS, OFF_SHOPPER = 0x57BA - 0x13C0, 0x580E - 0x13C0, 0x583E - 0x13C0
OFF_HIRELING_CHARS = 30352     # 24 * 130 bytes (hirelings)
OFF_FIRST_CHAR_INTERNAL = 32288  # 8 * 130 bytes (active party)
OFF_MONSTER_COMBAT_STATUS = 35782
OFF_MONSTER_HP = 35818
OFF_COMBAT_ACTING_POS = 35858

MM2_CLASSES = ["기사", "성기사", "궁수", "성직자", "마법사", "도적", "닌자", "야만인"]
MM2_RACES = ["인간", "엘프", "드워프", "노움", "하프오크"]
MM2_ALIGNMENTS = ["선", "중립", "악"]
MM2_SEXES = ["남성", "여성"]

MM2_SKILLS = [
    "없음", "무기 달인", "운동선수", "지도제작자", "십자군", "외교관", "도박사", "검투사",
    "영웅", "언어학자", "상인", "등산가", "항해사", "길잡이", "소매치기", "병사",
]

MM2_OUTDOOR_MAPS = frozenset(range(5, 17)) | frozenset(range(33, 41))

MM2_MAP_NAMES = [
    ("C-2 미들게이트 마을", "C-2, Middlegate"),
    ("A-4 아틀란티움 마을", "A-4, Atlantium"),
    ("A-1 툰다라 마을", "A-1, Tundara"),
    ("E-1 불카니아 마을", "E-1, Vulcania"),
    ("E-4 샌드소바 마을", "E-4, Sandsobar"),
    ("A-1 지상", "A-1, Surface"),
    ("B-1 지상", "B-1, Surface"),
    ("C-1 지상", "C-1, Surface"),
    ("D-1 지상", "D-1, Surface"),
    ("A-2 지상", "A-2, Surface"),
    ("B-2 지상", "B-2, Surface"),
    ("C-2 지상", "C-2, Surface"),
    ("A-3 지상", "A-3, Surface"),
    ("B-3 지상", "B-3, Surface"),
    ("C-3 지상", "C-3, Surface"),
    ("A-4 지상", "A-4, Surface"),
    ("B-4 지상", "B-4, Surface"),
    ("C-2 미들게이트 지하", "C-2, Middlegate Cavern"),
    ("A-4 아틀란티움 지하", "A-4, Atlantium Cavern"),
    ("A-1 툰다라 지하", "A-1, Tundara Cavern"),
    ("E-1 불카니아 지하", "E-1, Vulcania Cavern"),
    ("E-4 샌드소바 지하", "E-4, Sandsobar Cavern"),
    ("C-2 코락의 동굴", "C-2, Corak's Cave"),
    ("C-2 사각 호수 동굴", "C-2, Square Lake Cave"),
    ("B-1 얼음 동굴", "B-1, Ice Cavern"),
    ("A-2 사라킨의 광산", "A-2, Sarakin's Mine"),
    ("B-4 머레이의 동굴", "B-4, Murray's Cave"),
    ("C-3 드루이드의 동굴", "C-3, Druid's Cave"),
    ("C-3 금지된 숲 동굴", "C-3, Forbidden Forest Cavern"),
    ("E-1 드래곤의 영지", "E-1, Dragon's Dominion"),
    ("D-4 여명의 동굴", "D-4, Dawn's Cavern"),
    ("E-1 보석공의 동굴", "E-1, Gemmaker's Cave"),
    ("E-3 유목민 균열 동굴", "E-3, Nomadic Rift Cave"),
    ("E-1 지상", "E-1, Surface"),
    ("D-2 지상", "D-2, Surface"),
    ("E-2 지상", "E-2, Surface"),
    ("D-3 지상", "D-3, Surface"),
    ("E-3 지상", "E-3, Surface"),
    ("C-4 지상", "C-4, Surface"),
    ("D-4 지상", "D-4, Surface"),
    ("E-4 지상", "E-4, Surface"),
    ("공기의 차원", "Plane of Air"),
    ("불의 차원", "Plane of Fire"),
    ("땅의 차원", "Plane of Earth"),
    ("물의 차원", "Plane of Water"),
    ("D-4 힐스톤 성 지하 1층", "D-4, Castle Hillstone B1"),
    ("D-4 힐스톤 성 지하 2층", "D-4, Castle Hillstone B2"),
    ("C-1 우드헤이븐 성 지하 1층", "C-1, Castle Woodhaven B1"),
    ("C-1 우드헤이븐 성 지하 2층", "C-1, Castle Woodhaven B2"),
    ("A-2 파인허스트 성 지하 1층", "A-2, Castle Pinehurst B1"),
    ("A-2 파인허스트 성 지하 2층", "A-2, Castle Pinehurst B2"),
    ("D-2 룩수스 왕궁 지하 1층", "D-2, Great Luxus Palace Royale B1"),
    ("D-2 룩수스 왕궁 지하 2층", "D-2, Great Luxus Palace Royale B2"),
    ("B-3 악의 성", "B-3, Castle of Evil"),
    ("B-4 선의 성", "B-4, Castle of Good"),
    ("D-4 힐스톤 성", "D-4, Castle Hillstone"),
    ("C-1 우드헤이븐 성", "C-1, Castle Woodhaven"),
    ("A-2 파인허스트 성", "A-2, Castle Pinehurst"),
    ("D-2 룩수스 왕궁", "D-2, Great Luxus Palace Royale"),
    ("C-2 자브란 성", "C-2, Castle Xabran"),
]


def decode_mm2_condition(cond_byte):
    if cond_byte == 0:
        return "정상"
    if cond_byte & 0x80:  # MM2.EXE stores 0x81 dead, 0x82 stone, 0xFF eradicated
        return {0x82: "석화", 0xFF: "소멸"}.get(cond_byte, "사망")
    flags = []
    if cond_byte & 0x40:
        flags.append("기절")
    if cond_byte & 0x20:
        flags.append("마비")
    if cond_byte & 0x10:
        flags.append("수면")
    if cond_byte & 0x08:
        flags.append("중독")
    if cond_byte & 0x04:
        flags.append("질병")
    if cond_byte & 0x02:
        flags.append("침묵")
    if cond_byte & 0x01:
        flags.append("저주")
    return "/".join(flags) if flags else f"상태({cond_byte})"


def is_mm2_char_incapacitated(ch):
    """True if MM2 character cannot act (Dead, Eradicated, Unconscious, Paralyzed, Asleep, or HP <= 0)."""
    if not ch:
        return False
    if ch.get("cur_hp", 1) <= 0:
        return True
    cond = ch.get("condition_raw", 0)
    return bool(cond & (0x80 | 0x40 | 0x20 | 0x10))


def parse_mm2_character(rec):
    """Parse a 130-byte MM2Character record."""
    if len(rec) < 130:
        return None
    name = rec[:10].split(b"\x00")[0].decode("ascii", "replace").strip()
    if not name:
        return None
    sex_id = rec[12]
    align_id = rec[13]
    race_id = rec[14]
    cls_id = rec[15]
    cur_sp, max_sp, gems = struct.unpack_from("<HHH", rec, 88)
    cur_hp, max_hp = struct.unpack_from("<HH", rec, 94)
    exp, gold = struct.unpack_from("<II", rec, 98)
    skill_byte = rec[80]
    sk1, sk2 = skill_byte >> 4, skill_byte & 0x0F
    known_spells = int.from_bytes(rec[81:87], "little")
    return {
        "name": name,
        "town": rec[11],
        "sex": MM2_SEXES[sex_id] if sex_id < len(MM2_SEXES) else str(sex_id),
        "alignment": MM2_ALIGNMENTS[align_id] if align_id < len(MM2_ALIGNMENTS) else str(align_id),
        "race": MM2_RACES[race_id] if race_id < len(MM2_RACES) else str(race_id),
        "class": MM2_CLASSES[cls_id] if cls_id < len(MM2_CLASSES) else str(cls_id),
        "might": rec[16],
        "intellect": rec[17],
        "personality": rec[18],
        "speed": rec[19],
        "accuracy": rec[20],
        "luck": rec[21],
        "endurance": rec[39],
        "ac": rec[31],
        "level": rec[32],
        "age": rec[33],
        "spell_level": rec[35],
        "food": rec[37],
        "condition": decode_mm2_condition(rec[38]),
        "condition_raw": rec[38],
        "equipped": list(rec[40:46]),
        "backpack": list(rec[58:64]),
        "skills": (
            MM2_SKILLS[sk1] if sk1 < len(MM2_SKILLS) else str(sk1),
            MM2_SKILLS[sk2] if sk2 < len(MM2_SKILLS) else str(sk2),
        ),
        "known_spells": known_spells,
        "cur_sp": cur_sp,
        "max_sp": max_sp,
        "gems": gems,
        "cur_hp": cur_hp,
        "max_hp": max_hp,
        "exp": exp,
        "gold": gold,
        "awards": bytes(rec[118:130]),
        "skill_ids": (sk1, sk2),
        "cur_might": rec[107],
    }


def read_mm2_mapdata(mm2_dir):
    """Decompress and parse all 60 maps (512 bytes each) from MAP.DAT."""
    path = os.path.join(mm2_dir, "MAP.DAT")
    if not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) < 120:
        return []

    offs = list(struct.unpack_from("<60H", raw, 0)) + [len(raw)]
    maps = []
    events = read_mm2_events(mm2_dir)
    for idx in range(60):
        chunk = raw[offs[idx] : offs[idx + 1]]
        if len(chunk) < 5:
            block = bytes(512)
        else:
            exp = struct.unpack_from("<I", chunk, 0)[0]
            block = mm2_lzw_decompress(chunk[4:], exp)
            if len(block) < 512:
                block = block + bytes(512 - len(block))
        name_ko, name_en = (
            MM2_MAP_NAMES[idx]
            if idx < len(MM2_MAP_NAMES)
            else (f"지역 {idx}", f"Map {idx}")
        )
        maps.append({
            "index": idx,
            "name_ko": name_ko,
            "name_en": name_en,
            "events": events.get(idx, {}),
            "appearance": block[:256],
            "attributes": block[256:512],
        })
    return maps


def usable_by_mm2_text(usable_mask):
    classes = [
        (0x80, "기"),
        (0x40, "성"),
        (0x20, "궁"),
        (0x10, "사"),
        (0x08, "마"),
        (0x04, "도"),
        (0x02, "닌"),
        (0x01, "야"),
    ]
    if (usable_mask & 0xFF) == 0xFF:
        return "전직업"
    cls_str = "".join(lbl for bit, lbl in classes if usable_mask & bit)
    return cls_str if cls_str else "-"


def read_mm2_items(mm2_dir):
    """Parse 256 item records (20 bytes each) from ITEMS.DAT."""
    path = os.path.join(mm2_dir, "ITEMS.DAT")
    if not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        data = f.read()

    items = []
    count = min(256, len(data) // 20)
    for idx in range(count):
        rec = data[idx * 20 : (idx + 1) * 20]
        name = rec[:12].decode("ascii", "replace").rstrip()
        usable = (~rec[13]) & 0xFF
        eq_byte = rec[14]
        use_byte = rec[15]
        damage = rec[16]
        extra = rec[17]
        cost = struct.unpack_from("<H", rec, 18)[0]
        items.append({
            "id": idx,
            "name_en": name,
            "usable_mask": usable,
            "usable_str": usable_by_mm2_text(usable),
            "equip_attr": eq_byte >> 4,
            "equip_bonus": eq_byte & 0x0F,
            "use_byte": use_byte,
            "damage": damage,
            "extra": extra,
            "cost": cost,
        })
    return items


# Last id of each kind, from the game's own equip checks (2CMDS.OVL 0xEAE-0xF3D); keys sit after the bows.
_MM2_ITEM_KINDS = (
    (65, "한손무기"), (91, "양손무기"), (110, "원거리"), (114, "퀘스트"), (126, "방패"), (159, "방어구"),
)
# Worn items, including the two +15 treasures of each class (235-250).
_MM2_ACCESSORY_IDS = {173, 180, 182, 189, 190, 191, 192, 194, 197, 204, 205, 206, *range(235, 251)}
# Passes, tickets, keys and things people or places in the game ask for.
_MM2_QUEST_IDS = {193, *range(208, 215), 218, *range(219, 235), *range(251, 255)}


def classify_mm2_item(it):
    """Classify an MM2 item dict into MM1_ITEM_TABS categories, or None for BLANK (#0)."""
    iid = it.get("id", 0)
    if iid == 0:
        return None
    for last, kind in _MM2_ITEM_KINDS:
        if iid <= last:
            return kind
    if iid in _MM2_ACCESSORY_IDS:
        return "장신구"
    return "퀘스트" if iid in _MM2_QUEST_IDS else "도구/소모"


MM2_EQUIP_STAT_KO = {
    0: "힘", 1: "지능", 2: "신앙", 3: "속도", 4: "명중", 5: "행운",
    6: "마법저항", 7: "화염저항", 8: "전기저항", 9: "냉기저항", 10: "에너지저항",
    11: "수면저항", 12: "독저항", 13: "산성저항", 14: "도적기술", 15: "방어(AC)",
}

MM2_USE_STAT_KO = {
    0: "최대 HP", 1: "힘", 2: "속도", 3: "명중",
    4: "성향", 5: "레벨", 6: "주문레벨", 7: "주문력",
}


def format_mm2_item_special(it, spells=None):
    """Format MM2 equip/use bonus into concise Korean text."""
    parts = []
    ea = it.get("equip_attr", 0)
    eb = it.get("equip_bonus", 0)
    if ea in MM2_EQUIP_STAT_KO and eb:
        parts.append(f"장착: {MM2_EQUIP_STAT_KO[ea]}+{eb}")
    ub = it.get("use_byte", 0)
    if ub & 0x80:
        sp_idx = (ub & 0x7F) - 1
        if spells and 0 <= sp_idx < len(spells):
            sp = spells[sp_idx]
            parts.append(f"사용: {sp['name_ko']}({sp['level']}-{sp['number']})")
        else:
            parts.append(f"사용: 주문#{sp_idx + 1}")
    elif ub:
        stat_ko = MM2_USE_STAT_KO.get((ub & 0x70) >> 4)
        val = ub & 0x0F
        if stat_ko and val:
            parts.append(f"사용: {stat_ko}+{val}")
        else:
            parts.append(f"사용: 효과#{ub}")
    return " / ".join(parts) if parts else "-"


def spell_school_for_mm2_class(cls_name):
    if cls_name in ("마법사", "궁수"):
        return "마법사"
    if cls_name in ("성직자", "성기사"):
        return "성직자"
    return None


_MM2_SPELL_LEVEL_OFFSETS = {
    1: 0, 2: 7, 3: 14, 4: 20, 5: 26, 6: 31, 7: 36, 8: 40, 9: 44,
}


def can_cast_mm2_spell(ch, sp, in_combat=None, is_outdoor=None):
    """True if MM2 character `ch` can cast `sp` right now."""
    when = sp.get("when", "any")
    if in_combat is True and when in ("noncombat", "outdoor_noncombat"):
        return False
    if in_combat is False and when in ("combat", "outdoor_combat"):
        return False
    if is_outdoor is False and when in ("outdoor_combat", "outdoor_noncombat"):
        return False
    if ch is None:
        return True
    if is_mm2_char_incapacitated(ch):
        return False
    if in_combat and ch.get("condition_raw", 0) & 0x02:  # the game checks silence only in combat
        return False
    if spell_school_for_mm2_class(ch.get("class")) != sp.get("school"):
        return False
    if ch.get("spell_level", 0) < sp.get("level", 1):
        return False
    known_mask = ch.get("known_spells")
    if known_mask is not None:
        lv = sp.get("level", 1)
        num = sp.get("number", 1)
        bit = _MM2_SPELL_LEVEL_OFFSETS.get(lv, 0) + (num - 1)
        if not (known_mask & (1 << bit)):
            return False
    need_sp = sp.get("sp", 0) * max(1, ch.get("level", 1)) if sp.get("per_level") else sp.get("sp", 0)
    if ch.get("cur_sp", 0) < need_sp:
        return False
    if ch.get("gems", 0) < sp.get("gems", 0):
        return False
    return True


_MM2_SURFACE_GRID = (
    (5, 6, 7, 8, 33),
    (9, 10, 11, 34, 35),
    (12, 13, 14, 36, 37),
    (15, 16, 38, 39, 40),
)
_MM2_SURFACE_POS = {
    mid: (r, c)
    for r, row in enumerate(_MM2_SURFACE_GRID)
    for c, mid in enumerate(row)
}


def surface_map_neighbors_mm2(index):
    """Return adjacent MM2 surface map indices {'N','S','W','E'} or {} for non-surface."""
    pos = _MM2_SURFACE_POS.get(index)
    if pos is None:
        return {}
    r, c = pos
    out = {}
    for direction, dr, dc in (("N", -1, 0), ("S", 1, 0), ("W", 0, -1), ("E", 0, 1)):
        nr, nc = r + dr, c + dc
        out[direction] = _MM2_SURFACE_GRID[nr % 4][nc % 5]  # the world wraps around (ATTRIB.DAT bytes 5-8)
    return out


# Outdoors the appearance byte is terrain, not walls: its low 5 bits pick the game's own map picture (OUTB.16).
_MM2_NEEDS = {1: "등산가 2명 필요", 3: "길잡이 2명 필요", 4: "항해사가 없으면 길을 잃을 수 있음"}  # MM2.EXE DS:52B2
_MM2_TERRAIN = {  # picture: (name, color, drawing, need)
    0: ("초원", "#25382A", None, None),
    1: ("산", "#4A3A32", "mountain", 1),
    2: ("눈 덮인 산", "#4B4F5C", "mountain", 1),
    3: ("숲", "#23482F", None, None),
    4: ("울창한 숲", "#16301F", "forest", 3),
    5: ("불의 원소 지대", "#5A2320", None, 4),
    6: ("물의 원소 지대", "#1B4660", None, 4),
    7: ("땅의 원소 지대", "#5C3A22", None, 4),
    8: ("바람의 원소 지대", "#4A5C80", None, 4),
    9: ("사막", "#6B5F35", None, 4),
    10: ("바다", "#1B2F5E", None, None),
    11: ("늪", "#2F4438", "swamp", 4),
    12: ("설원", "#66737F", None, 4),
    13: ("눈길", "#66737F", "EW", None),
    14: ("화산", "#5E2F22", "mountain", None),
    15: ("데드 존", "#4C5526", None, None),
    16: ("길", "#25382A", "EW", None), 17: ("길", "#25382A", "NS", None),
    18: ("길", "#25382A", "NW", None), 19: ("길", "#25382A", "SW", None),
    20: ("길", "#25382A", "SE", None), 21: ("길", "#25382A", "NE", None),
    22: ("길", "#25382A", "SWE", None), 23: ("길", "#25382A", "NSE", None),
    24: ("길", "#25382A", "NSW", None),
    25: ("성", "#25382A", None, None), 26: ("마을", "#25382A", None, None),
    27: ("산길", "#4A3A32", "mountain", None),
    28: ("오아시스", "#2F6B62", None, 4),
    29: ("섬", "#2E5F52", None, None),
}


def mm2_terrain(app_byte):
    """(name, color, drawing, travel note) of an outdoor tile."""
    pic = app_byte & 0x1F
    name, color, drawing, need = _MM2_TERRAIN.get(pic, ("", "#1F2937", None, None))
    return name, color, drawing, "물 위를 걷는 마법 필요" if pic == 10 else _MM2_NEEDS.get(need, "")


# Event script commands (2PLAY.OVL 0x2853). Sizes include the opcode; index = opcode (MM2.EXE DS:15E6).
_MM2_OP_SIZE = (0, 2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 3, 3, 2, 2, 1, 2, 2, 13, 11, 1, 4, 3, 3, 5, 5, 3, 2, 2, 2, 2, 7, 7, 4,
                3, 3, 3, 2, 1, 1, 3, 1, 15, 2, 2, 3, 3, 1, 11, 4, 2)
_MM2_OP_HARM = {0x0C, 0x0E, 0x12, 0x13, 0x31}  # teleport, special event, fight, fight, damage
_MM2_OP_STOP = {0x0F, 0x14, 0x29}
# Character byte tested by command 0x15, as an index into "awards" (record bytes 118..129).
_MM2_AWARD = {0x74: 3, 0x75: 4, 0x76: 5, 0x77: 0, 0x78: 1, 0x79: 2, 0x7A: 6, 0x7B: 7, 0x7C: 8, 0x7D: 9, 0x7E: 10, 0x7F: 11}


def _mm2_var_address(var):
    """DS address of a global tested by command 0x17 (2PLAY.OVL 0x1012), or None."""
    return 0x3F6 + var if var < 0x18 else {0x23: 0x3D8, 0x32: 0x3EA, 0x33: 0x3F1}.get(var)


def read_mm2_events(mm2_dir):
    """{map: {"x,y": [script, ...]}} from EVENTSI.DAT (towns and dungeons) and EVENTSO.DAT (outdoors)."""
    out = {}
    for name in ("EVENTSI.DAT", "EVENTSO.DAT"):
        path = os.path.join(mm2_dir, name)
        if not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            raw = f.read()
        first = next((o for o in struct.unpack_from("<80I", raw) if o), 0)
        for idx, off in enumerate(struct.unpack_from(f"<{first // 4}I", raw)):
            if not off or idx >= 60:  # later entries are shared events, not maps
                continue
            data = mm2_lzw_decompress(raw[off + 4:], struct.unpack_from("<I", raw, off)[0])
            pos, cells = 0, []
            while any(data[pos:pos + 3]):
                cells.append((data[pos], data[pos + 1]))
                pos += 3
            pos += 3
            scripts = data[pos + 2:pos + struct.unpack_from("<H", data, pos)[0]].split(b"\xff")
            for cell, number in cells:
                if number < len(scripts):
                    out.setdefault(idx, {}).setdefault(f"{cell & 15},{cell >> 4}", []).append(scripts[number])
    return out


def _mm2_harm_reachable(script, state, default_era=None):
    """Can this script reach a fight, damage or teleport? Tests that state cannot answer go both ways."""
    if script and script[0] != 0x22 and default_era is not None and "era" in state and state["era"] != default_era:
        return False
    todo, done = [(0, None)], set()
    while todo:
        pos, flag = todo.pop()
        if (pos, flag) in done or pos >= len(script):
            continue
        done.add((pos, flag))
        op = script[pos]
        if not 0 < op < len(_MM2_OP_SIZE):
            return True  # not a script we understand: never call it inactive
        if op in _MM2_OP_HARM:
            return True
        if op in _MM2_OP_STOP:
            continue
        after = pos + _MM2_OP_SIZE[op]
        args = script[pos + 1:after]
        if op in (0x10, 0x11):  # skip the next N commands if the last test was true / false
            skipped = after
            for _ in range(args[0]):
                if skipped < len(script):
                    size = _MM2_OP_SIZE[script[skipped]] if script[skipped] < len(_MM2_OP_SIZE) else 0
                    if not size:
                        return True
                    skipped += size
            skip_when = op == 0x10
            if flag is not (not skip_when):
                todo.append((skipped, flag))
            if flag is not skip_when:
                todo.append((after, flag))
            continue
        if op == 0x15:
            _who, field, mask = args
            known = _who == 0 and field in _MM2_AWARD and state.get("awards")
            flag = any(a[_MM2_AWARD[field]] & (mask or 0xFF) for a in state["awards"]) if known else None
        elif op == 0x17:
            address = _mm2_var_address(args[0])
            flag = bool(state["ds"][address - 0x380]) if address and state.get("ds") else None
        elif op == 0x22:
            flag = args[0] <= state["era"] <= args[1] if "era" in state else None
        elif op in (0x09, 0x16, 0x1B, 0x1C, 0x23, 0x24, 0x28, 0x2D, 0x30, 0x32):  # other tests: unknown here
            flag = None
        todo.append((after, flag))
    return False


def mm2_event_state(snap):
    """What event scripts test, from a snapshot. Without one, only the usual era (the 10th century) is assumed."""
    if not snap or not snap.get("ds"):
        return {"era": 9}
    return {"era": snap["ds"][0x3CA - 0x380], "ds": snap["ds"], "awards": [ch["awards"] for ch in snap["party"]]}


def mm2_event_inactive(scripts, state, *, is_outdoor=False, kind="encounter"):
    """True if an event tile cannot trigger right now (e.g. wrong century, or already dealt with)."""
    if not scripts:
        return False
    if is_outdoor:
        default_era = 9
        has_era_gate = any(s and s[0] == 0x22 for s in scripts)
        if not has_era_gate:
            if "era" in state and state["era"] != default_era:
                return True
            if kind not in ("encounter", "trap"):
                return False
            return (any(_mm2_harm_reachable(s, {}) for s in scripts)
                    and not any(_mm2_harm_reachable(s, state, default_era) for s in scripts))
        return (any(_mm2_harm_reachable(s, {}) for s in scripts)
                and not any(_mm2_harm_reachable(s, state, default_era) for s in scripts))
    return (any(_mm2_harm_reachable(s, {}) for s in scripts)
            and not any(_mm2_harm_reachable(s, state) for s in scripts))


_MM2_FACING_ASCII = {
    0x4E: 0, 0x6E: 0,  # 'N' / 'n'
    0x45: 1, 0x65: 1,  # 'E' / 'e'
    0x53: 2, 0x73: 2,  # 'S' / 's'
    0x57: 3, 0x77: 3,  # 'W' / 'w'
}


def decode_mm2_facing(raw_byte):
    """Decode MM2 facing byte (ASCII 'N'/'E'/'S'/'W', 0xC0/0x30/0x0C/0x03, or 0..3) to 0..3, or -1."""
    val = int(raw_byte)
    if val in _MM2_FACING_ASCII:
        return _MM2_FACING_ASCII[val]
    d = decode_facing(val)
    if d != -1:
        return d
    if 0 <= val <= 3:
        return val
    return -1


# Class trial each member must pass for the "+" (EVENTSI/O.DAT scripts that set rec[122] & 1).
_MM2_CLASS_TRIALS = {
    "기사": "B-3 (5,14)에서 공포의 기사 처치",
    "성기사": "금지된 숲 동굴(C-3) (8,8)에서 서리 드래곤 처치",
    "궁수": "B-2 (11,2)에서 윌프리 남작 처치",
    "성직자": "C-1 (10,15)에서 코락의 영혼을 얻어 코락의 동굴(C-2) (7,7) 관으로 가져가기",
    "마법사": "악의 성(B-3) (3,10)의 이브머그와 선의 성(B-4) (12,5)의 예코프를 모두 풀어주기",
    "도적": "다른 직업의 시험에 동행하기",
    "닌자": "여명의 동굴(D-4) (8,9)에서 던 암살",
    "야만인": "C-4 (0,15)에서 잔혹한 브루노 처치",
}

# (item id, name, where to get it)
_MM2_ORB_PARTS = (
    (251, "J-26 플럭서", "파인허스트 성(A-2) (7,6)"),
    (252, "M-27 라디콘", "우드헤이븐 성(C-1) (2,11)"),
    (253, "A-1 토딜러", "룩수스 왕궁(D-2) (0,6)"),
    (254, "N-19 캐피터", "힐스톤 성(D-4) (3,13)"),
)
# (talon id, disc id, element, shrine, disc spot in Castle Xabran)
_MM2_TALONS = (
    (219, 231, "물", "(10,10)", "(15,0)"),
    (220, 232, "공기", "(11,7)", "(15,15)"),
    (221, 233, "불", "(4,4)", "(6,14)"),
    (222, 234, "대지", "(8,8)", "(6,2)"),
)


def _mm2_kalohn_needs(party_items):
    """What the party still has to collect before meeting King Kalohn in the 9th century."""
    lines = []
    if 223 not in party_items:
        parts = [f"{name} — {where}" for iid, name, where in _MM2_ORB_PARTS if iid not in party_items]
        lines += [f"· {p}" for p in parts]
        lines.append("· 원소의 보주 — 여명의 동굴(D-4) (10,15)" + (", 위 부품 필요" if parts else ", 부품 준비됨"))
    for talon, disc, element, shrine, disc_at in _MM2_TALONS:
        if talon in party_items:
            continue
        if disc not in party_items:
            lines.append(f"· {element}의 원반 — 자브란 성(C-2) {disc_at}, 9세기 C-2 (14,8)로 입장")
        lines.append(f"· {element}의 발톱 — {element}의 차원 {shrine}, {element}의 원반 필요")
    return lines


# The two high bits of an item slot's bonus byte: who may wear it (DS:3404, texts at DS:44CE).
_MM2_ITEM_ALIGNMENTS = (None, "악", "선", "중립")
_MM2_ALIGNMENT_WEARER = (None, 2, 0, 1)  # the current alignment (record byte 106) each one asks for


def mm2_item_alignments(roster, shop):
    """Every carried and shop item: {(owner, slot letter, item id, bonus, alignment or None, class, alignment fits)}.
    The shop's owner is ""; its class and alignment are the shopper's."""
    found = set()

    def add(owner, rec, slots, ids, flags):
        found.update((owner, slot, iid, flag & 0x3F, _MM2_ITEM_ALIGNMENTS[flag >> 6], rec[15],
                      not flag >> 6 or rec[106] == _MM2_ALIGNMENT_WEARER[flag >> 6])
                     for slot, iid, flag in zip(slots, ids, flags) if iid)

    for i in range(0, len(roster or b"") - 129, 130):
        rec = roster[i:i + 130]
        owner = " ".join(rec[:10].split(b"\0")[0].decode("ascii", "replace").split()).upper()
        if owner:
            add(owner, rec, "123456", rec[40:46], rec[52:58])
            add(owner, rec, "ABCDEF", rec[58:64], rec[70:76])
    shopper = int.from_bytes(shop[-2:], "little") - (0x13C0 + OFF_PARTY_INFO) if shop else -1
    if 0 <= shopper <= len(roster or b"") - 130 and shopper % 130 == 0:
        add("", roster[shopper:shopper + 130], "ABCDEF", shop[:6], shop[OFF_SHOP_FLAGS - OFF_SHOP_ITEMS:][:6])
    return frozenset(found)


def mm2_item_blocked(item, class_id, fits):
    """Would the game refuse to equip it (2CMDS.OVL 0x9B4)? Things nobody equips, like potions, work for everyone."""
    wearable = (item["equip_attr"], item["equip_bonus"]) != (15, 0)
    return wearable and not (fits and item["usable_mask"] & (0x80 >> class_id))


def _mm2_quest(name, done, done_detail, started, active_detail, can_start, start_detail):
    if done:
        return {"name": name, "status": "done", "badge": "완료", "detail": done_detail}
    if started:
        return {"name": name, "status": "active", "badge": "진행", "detail": active_detail}
    if can_start:
        return {"name": name, "status": "ready", "badge": "시작 가능", "detail": f"시작: {start_detail}"}
    return {"name": name, "status": "idle", "badge": "미시작", "detail": f"시작: {start_detail}"}


def _mm2_skill_holder(party, skill):
    """Name of a member with this skill, as command 0x32 looks for one: anyone in the party who is not dead."""
    return next((ch["name"] for ch in party if ch["condition_raw"] < 0x81 and skill in ch["skill_ids"]), None)


def _mm2_party_bits(party, index):
    """One "awards" byte as most scripts test it (command 0x15 with who = 0): set if any member has the bit."""
    bits = 0
    for ch in party:
        bits |= ch["awards"][index]
    return bits


def _mm2_condition(met, text, missing=""):
    return f"조건: {text} — " + ("충족" + (f" ({met})" if isinstance(met, str) else "") if met else f"미충족{missing}")


def _mm2_crusader(party):
    return _mm2_condition(_mm2_skill_holder(party, 4), "파티에 십자군 기술 보유자",
                          ", 툰다라(A-1) (2,14)에서 250골드에 습득")


def _mm2_queen_ready(member):
    """Has the '+' and has won the black triple crown, now or before the reward was taken."""
    a = member["awards"]
    return bool(a[3] & 0x80 and (a[9] & 0x0E == 0x0E or a[10] & 0x20 or a[11] & 0x10))


def _mm2_arena_line(bits):
    """The arenas still to win. 2BRAIN.OVL 0x20A sets one bit per ticket color and arena."""
    return " · ".join(name for name, won in zip(_MM2_ARENAS, bits) if not won)


_MM2_ARENAS = ("투기장(미들게이트 C-2)", "콜로세움(아틀란티움 A-4)", "몬스터 볼(샌드소바 E-4)")


def _mm2_main_quests(member, advancement, guilds, arena, q2, party_items, party):
    """The main story in play order; every open step says what starts it."""
    not_ready = [ch["name"] for ch in party if not _mm2_queen_ready(ch)]
    plus = bool(guilds & 0x80)
    crowns = 3 if q2 & 0x2010 else bin(arena & 0x0E).count("1")
    q2 = _mm2_party_bits(party, 10) << 8 | _mm2_party_bits(party, 11)
    met_queen, saved_king = bool(q2 & 0x10), bool(q2 & 0x02)
    trial = _MM2_CLASS_TRIALS.get(member.get("class"), "직업별 시험 완수")

    needs = _mm2_kalohn_needs(party_items)
    battle = "타임머신 8번(9세기)으로 가서 C-4 (14,5)에서 원소의 보주와 네 발톱을 칼론 왕에게 주기"
    return [
        _mm2_quest("1. 직업 시험 · 이름 뒤 '+'",
                   plus, "'+' 획득",
                   advancement, "파뷰 산(D-2) (7,0)의 배심원에게 보고" if advancement & 1 else trial,
                   True, f"의뢰를 받을 필요 없이 바로 도전 — {trial}\n"
                         "해당 직업끼리만 가야 하며 도적은 동행 가능. 끝나면 파뷰 산(D-2) (7,0)에 보고"),
        _mm2_quest("2. 검은 삼관왕",
                   crowns == 3, "투기장 · 몬스터 볼 · 콜로세움 승리",
                   crowns, f"검정 {crowns}/3 — {_mm2_arena_line([arena & b for b in (2, 4, 8)])}",
                   True, f"마을 대장간에서 검정 티켓 구입 — {_mm2_arena_line((0, 0, 0))}"),
        _mm2_quest("3. 라만다 여왕 알현",
                   met_queen, "선택받은 자로 임명됨",
                   False, "",
                   not not_ready,
                   "룩수스 왕궁(D-2) (7,13) 왕좌로 가기\n"
                   + _mm2_condition(not not_ready, "고용병을 포함한 파티 전원이 '+'와 검은 삼관왕 보유",
                                    f" ({', '.join(not_ready)})") + "\n"
                   "왕궁 입구는 D-2 (14,14), 성 열쇠가 없으면 경비병과 전투"),
        _mm2_quest("4. 피바디 경의 하인 셔먼",
                   q2 & 0x0200, "파인허스트 성(A-2) (2,5)의 타임머신 사용 가능",
                   q2 & 0x0100, "B-4 (10,1)에서 아마존을 물리친 뒤, 여관에서 셔먼을 고용해 피바디 경에게 데려가기",
                   _mm2_skill_holder(party, 4), "파인허스트 성(A-2) (4,3)의 피바디 경에게 말 걸기\n"
                                                f"{_mm2_crusader(party)}\n성 입구는 A-2 (1,1)"),
        _mm2_quest("5. 칼론 왕과 메가 드래곤",
                   saved_king, "9세기의 칼론 왕을 구함",
                   met_queen, "\n".join([battle] + (["남은 준비물:"] + needs if needs else ["준비물을 모두 갖춤"])),
                   False, "라만다 여왕을 알현하면 시작 (3번), 이동에는 타임머신 필요 (4번)"),
        _mm2_quest("6. 사각 호수의 비밀",
                   q2 & 0x08, "크론을 구함",
                   q2 & 0x20, "사각 호수 동굴(C-2) (10,7)로 들어가 (0,15)에서 셸템 처치\n"
                              "암호 WAFE 입력 후 암호문 풀기",
                   saved_king, "칼론 왕을 구한 뒤 10세기 룩수스 왕궁(D-2) (7,13) 왕좌로 돌아가기"),
    ]


# (item id, name, where to get it)
_MM2_SWORDS = (
    (226, "용맹의 검", "A-2 (11,2)의 산사나이들"),
    (227, "명예의 검", "D-4 (14,11)의 수호자"),
    (228, "고결의 검", "D-1 (0,8)의 사제"),
)
_MM2_ENVOYS = (  # rec[124] bit, name, where it waits
    (0x80, "날개 달린 사절", "D-1 (10,12)"),
    (0x40, "기어다니는 사절", "E-2 (11,6)"),
    (0x20, "미끄러지는 사절", "E-3 (5,6)"),
)
_MM2_GUILDS = (  # rec[121] bit
    (0x02, "미들게이트(C-2) (1,12) 20골드"),
    (0x04, "아틀란티움(A-4) (11,7) 50,000골드"),
    (0x08, "툰다라(A-1) (9,7) 2,000골드"),
    (0x10, "불카니아(E-1) (3,7) 10,000골드"),
    (0x20, "샌드소바(E-4) (0,12) 200골드"),
)


def _mm2_royal_quests(awards, party_items, item_names_ko, party):
    """Quests handed out inside the castles; bits read from 2CAVES.OVL and the event scripts."""
    errand, lord, visit, story = awards[2], awards[6], awards[7], awards[11]
    slayer = lord & 0x01  # which lord gave the running quest
    big = lord & 0x04
    swords = [f"· {n} — {w}" for i, n, w in _MM2_SWORDS if i not in party_items]
    envoys = [f"· {n} — {w}" for bit, n, w in _MM2_ENVOYS if not lord & bit]
    hoardall_at, slayer_at = "우드헤이븐 성(C-1) (9,11)의 호달 경", "힐스톤 성(D-4) (5,2)의 슬레이어 경"
    if slayer:
        errand_now = f"{slayer_at}에게 보고" if lord & 0x02 else "지정한 몬스터를 처치한 뒤 " + slayer_at + "에게 보고"
    else:
        errand_now = f"{(item_names_ko or {}).get(errand, f'아이템 #{errand}')} — {hoardall_at}에게 가져가기"
    # The lords turn the whole party away while anyone in it still has a quest (2CAVES.OVL 0x1122).
    questing = [ch["name"] for ch in party if ch["awards"][2] or ch["awards"][6] & 0x04]
    busy = "\n" + _mm2_condition(not questing, "진행 중인 영주 의뢰가 파티에 없음", f" ({', '.join(questing)})")
    crusader = _mm2_crusader(party)
    free = _mm2_skill_holder(party, 4) and not questing
    hero, hirelings = _mm2_skill_holder(party, 8), [ch["name"] for ch in party if ch.get("roster", 0) >= 24]
    strong = party[0]["cur_might"] >= 40
    return [
        _mm2_quest("호달 경 · 세 자루의 검", lord & 0x08, "경험치 100,000 획득",
                   big and not slayer, "\n".join(["남은 검:"] + swords) if swords else f"{hoardall_at}에게 보고",
                   free, f"{hoardall_at}에게서 D번 의뢰 선택\n{crusader}{busy}\n"
                         "성 입구는 C-1 (3,14)"),
        _mm2_quest("슬레이어 경 · 세 괴수", lord & 0x10, "경험치 1,000,000 획득",
                   big and slayer, "\n".join(["남은 괴수:"] + envoys) if envoys else f"{slayer_at}에게 보고",
                   free, f"{slayer_at}에게서 D번 의뢰 선택\n{crusader}{busy}\n"
                         "성 입구는 D-4 (13,1)"),
        _mm2_quest("영주의 심부름 (반복 가능)", False, "", errand, errand_now,
                   free, f"호달 경은 아이템, 슬레이어 경은 몬스터 처치 — A~C번 의뢰 선택\n{crusader}{busy}"),
        _mm2_quest("머레이 · 던 처치", story & 0x80, "100,000골드 획득",
                   story & 0x40, "머레이의 동굴(B-4) (1,8)로 돌아가 보고" if visit & 0x20
                   else "여명의 동굴(D-4) (8,9)에서 던 처치",
                   hero and strong and not hirelings, "\n".join((
                       "머레이의 동굴(B-4) (1,8)의 머레이에게 말 걸기 (입구 B-4 2,2)",
                       _mm2_condition(hero, "파티에 영웅 기술 보유자"),
                       _mm2_condition(strong, "첫 번째 캐릭터의 힘 40 이상", f" ({party[0]['name']})"),
                       _mm2_condition(not hirelings, "고용병 없음", f" ({', '.join(hirelings)})")))),
    ]


def _mm2_side_quests(awards, party_items, party):
    guilds, town, visit = awards[3], _mm2_party_bits(party, 5), awards[7]
    arena, druid = (awards[8], awards[9]), _mm2_party_bits(party, 10)
    meal_cnt = bin((awards[0] | (awards[1] << 8)) & 0x7FFF).count("1")
    missing_guilds = [f"· {where}" for bit, where in _MM2_GUILDS if not guilds & bit]
    crowns = [
        ([arena[i] & b for b in bits], color, ticket, prize)
        for i, bits, color, ticket, prize in (
            (0, (0x01, 0x02, 0x04), "초록", "초록 열쇠 미들게이트(C-2) (1,8)", "우드헤이븐 성(C-1) (10,6)"),
            (0, (0x08, 0x10, 0x20), "노랑", "노랑 열쇠 샌드소바(E-4) (6,2)", "파인허스트 성(A-2) (13,3)"),
            (1, (0x20, 0x40, 0x01), "빨강", "빨강 열쇠 불카니아(E-1) (0,8)", "힐스톤 성(D-4) (11,4)"),
        )
    ]
    haart_needs = []
    if not town & 0x80:
        haart_needs.append("· 페이저 — 타임머신 6번(7세기) A-1 (11,3)의 스파즈 트윗")
    if 225 not in party_items:
        haart_needs.append("· +7 요대 — 타임머신 7번(8세기) E-2 (5,4)의 롱 원")
    return [
        _mm2_quest("노르돈 · 황금 성배", town & 0x12 and not town & 0x01,  # 0x10 (sons freed) clears 0x02
                   "경험치 2,000 · 매의 눈 주문 획득",
                   town & 0x01, "미들게이트(C-2) (10,2)의 노르돈에게 보고" if 224 in party_items
                   else "미들게이트 지하 동굴(C-2) (0,7)에서 황금 성배 찾기",
                   True, "미들게이트(C-2) (10,2)의 노르돈에게 말 걸기"),
        _mm2_quest("노르돈나 · 납치된 두 아들", town & 0x10, "드로그와 하이론 경 고용 가능",
                   town & 0x0C, "미들게이트(C-2) (1,2)의 노르돈나에게 보고" if town & 0x08
                   else "미들게이트 지하 동굴(C-2) (0,15)에서 드로그와 하이론 경 구출",
                   town & 0x02, "노르돈의 의뢰를 마친 뒤 미들게이트(C-2) (1,2)의 노르돈나에게 말 걸기"),
        _mm2_quest("성 열쇠", 213 in party_items, "성 열쇠 보유 — 네 성과 자브란 성(C-2) 입장 가능",
                   212 in party_items, "철 파딩 동전을 가지고 미들게이트(C-2) (15,15) 펠데카브 분수에 동전 던지기",
                   True, "다섯 마을의 사원에 모두 기부해 철 파딩 동전 받기"),
        # Both rewards clear their own flags, so the game keeps no record of completion.
        _mm2_quest("장로 드루이드 · 호르바스 (반복 가능)", False, "",
                   druid & 0x08, "드루이드의 동굴(C-3) (15,14)의 장로 드루이드에게 보고" if druid & 0x04
                   else "드루이드의 동굴(C-3) (1,5)에서 호르바스 처치",
                   True, "드루이드의 동굴(C-3) (15,14)의 장로 드루이드에게 말 걸기\n"
                         "동굴 입구는 C-3 (1,6). 보상은 신의 개입 주문(C9-1)"),
        _mm2_quest("하트 경 · 가문의 유품 (반복 가능)", False, "",
                   druid & 0x10, "\n".join(["남은 유품:"] + haart_needs) if haart_needs
                   else "B-1 (5,5)의 하트 경에게 보고",
                   True, "B-1 (5,5)의 하트 경에게 말 걸기\n"
                         "유품을 찾으려면 타임머신 필요. 보상은 경험치 250,000 · 50,000골드 · 보석 500개"),
        _mm2_quest("마법사 길드 가입", not missing_guilds, "다섯 마을 모두 가입 (5/5)",
                   len(missing_guilds) < 5, "\n".join([f"가입 {5 - len(missing_guilds)}/5, 남은 곳:"] + missing_guilds),
                   True, "\n".join(["마을마다 가입비를 내고 가입"] + missing_guilds)),
        _mm2_quest("투기장 삼관왕 · 초록 / 노랑 / 빨강 (반복 가능)", False, "",
                   any(any(won) for won, *_ in crowns),
                   "\n".join([f"· {color} {sum(map(bool, won))}/3 — "
                              + (f"{prize} 주교에게 보상 받기, {key}" if all(won) else _mm2_arena_line(won))
                              for won, color, key, prize in crowns]),
                   True, f"마을 대장간에서 초록 · 노랑 · 빨강 티켓 구입 — {_mm2_arena_line((0, 0, 0))}\n"
                         "세 곳을 모두 이기면 성에 갇힌 같은 색 주교를 열쇠로 풀어 보상 받기"),
        _mm2_quest("미식가 · 주점 별미 15종 (반복 가능)", False, "",
                   meal_cnt, "A-3 (7,7)의 미식가에게 보고" if meal_cnt >= 15 else f"특선 요리 {meal_cnt}/15",
                   True, "다섯 마을 주점에서 특선 요리를 종류별로 모두 먹고 A-3 (7,7)의 미식가 방문\n"
                         "캐릭터마다 따로 기록. 보상은 경험치 100,000"),
        _mm2_quest("머레이 휴양섬 유람선 (반복 가능)", False, "",
                   visit & 0x1C, "B-4 (2,3) 온천에서 목욕하면 5년 젊어짐" if visit & 0x10
                   else "유람선에 탑승 중" if visit & 0x08 else "C-3 (7,9)에서 유람선 탑승",
                   True, "미들게이트(C-2) (14,8)의 여행사 조앤에게서 5,000골드에 승선권 구입"),
        _mm2_quest("서커스 우승 준비", visit & 0x02, "140~170일에 B-2 (14,4) 서커스에서 능력치 획득 가능",
                   visit & 0x01, "E-3 (10,12) 연못에서 목욕하기",
                   True, "D-3 (7,13)의 미친 노인에게 큐피 인형 주기\n"
                         "큐피 인형은 우드헤이븐 성(C-1) 물건 더미나 140~170일 B-2 (14,4) 서커스에서 획득"),
    ]


# (first hireling, second or None, how to win them over): roster slots 24+n, unlocked by DS:3F6+n.
# Places follow the event scripts and the game's own list in Castle Xabran's Hireling Hall.
_MM2_HIRELINGS = (
    (0, 1, "노르돈의 의뢰를 마치고 노르돈나의 의뢰를 받아 미들게이트 지하(C-2) (0,15)에서 구출"),
    (2, None, "샌드소바(E-4) 주점 A번 특선 요리를 먹고 샌드소바(E-4) (4,10) 방문"),
    (3, 4, "불카니아(E-1) 주점 B번 특선 요리(튀긴 트롤 간)를 먹고 불카니아(E-1) (4,2)의 전투에서 승리"),
    (5, 6, "아틀란티움(A-4) (0,14)에 갇힌 두 사람 구출"),
    (7, 8, "불카니아 지하(E-1) (1,14)에서 수갑을 풀어 주기"),
    (9, 10, "툰다라(A-1) (15,10) 설인의 식료품 저장고에서 구출"),
    (11, 12, "힐스톤 성(D-4) (8,4)의 두 죄수 풀어 주기"),
    (13, 14, "D-1 (14,1)의 오크 보조르크 일당 처치"),
    (15, 16, "B-4 (10,1)의 아마존 처치"),
    (17, 18, "A-3 (8,1)에서 만나기"),
    (19, 20, "사라킨의 광산(A-2) (7,2)에서 구출"),
    (21, 22, "여명의 동굴(D-4) (4,11)에서 구출"),
    (23, None, "D-3 (1,14)의 리치 군주 처치"),
)
_MM2_INNS = ("미들게이트(C-2)", "아틀란티움(A-4)", "툰다라(A-1)", "불카니아(E-1)", "샌드소바(E-4)")


def _mm2_hireling_section(snap, party):
    """Hirelings to collect. Names, levels and inns are read live, and the unlock flags are party-wide."""
    unlocked, roster = snap["ds"][0x3F6 - 0x380:][:24], snap["hirelings"]
    # First step already done -> what is left. Anyone can take the first step, so no entry is ever "not startable".
    left = {}
    sons = _mm2_party_bits(party, 5)
    if sons & 0x0C:
        left[0] = "미들게이트(C-2) (1,2)의 노르돈나에게 보고" if sons & 0x08 else "미들게이트 지하(C-2) (0,15)에서 구출"
    if _mm2_party_bits(party, 0) & 0x08:
        left[2] = "특선 요리를 먹음 — 샌드소바(E-4) (4,10) 방문"
    if _mm2_party_bits(party, 1) & 0x04:
        left[3] = "특선 요리를 먹음 — 불카니아(E-1) (4,2)의 전투에서 승리"
    items = []
    for first, second, how in _MM2_HIRELINGS:
        pair = [n for n in (first, second) if n is not None and roster[n]]
        if not pair:
            continue
        done = []
        for n in pair:
            ch = roster[n]
            town = (ch["town"] & 0x7F) - 1
            inn = f"{_MM2_INNS[town]} 여관" if 0 <= town < 5 else "여관"
            here = any(member.get("roster") == 24 + n for member in party)
            done.append(f"{ch['name']}: " + ("동행 중" if here else f"{inn}에서 고용"))
        items.append(_mm2_quest(
            " · ".join(f"{roster[n]['name']} ({roster[n]['class']} Lv{roster[n]['level']})" for n in pair),
            all(unlocked[n] for n in pair), "\n".join(done), first in left, left.get(first), True, how))
        items[-1]["detail"] = items[-1]["detail"].replace("시작: ", "방법: ", 1)
    return {"key": "npc", "title": "☻ 고용 NPC (파티 공용)", "items": items,
            "summary": f"해금 {sum(map(bool, unlocked))}/24"}


def build_mm2_quest_sections(member, snap=None, party_items=frozenset(), show_all=False, item_names_ko=None):
    """Build Option A 4-category structured quest log for an MM2 character."""
    awards = member.get("awards") or bytes(12)
    party = (snap or {}).get("party") or [member]
    guilds = awards[3] if len(awards) > 3 else 0
    advancement = awards[4] if len(awards) > 4 else 0
    arena = ((awards[8] << 8) | awards[9]) if len(awards) >= 10 else 0
    q2 = ((awards[10] << 8) | awards[11]) if len(awards) >= 12 else 0

    # 1. 메인 퀘스트
    main_items = _mm2_main_quests(member, advancement, guilds, arena, q2, party_items, party)
    sections = [{"key": "main", "title": "★ 메인 퀘스트", "summary": "", "items": main_items}]

    # 2. 왕실 의뢰, 3. 사이드
    sections += [
        {"key": "lord", "title": "⚔ 왕실 의뢰", "summary": "",
         "items": _mm2_royal_quests(awards, party_items, item_names_ko, party)},
        {"key": "side", "title": "◆ 사이드 · 투기장 · 길드", "summary": "",
         "items": _mm2_side_quests(awards, party_items, party)},
    ]

    # 4. 고용 NPC
    if snap and snap.get("ds") and snap.get("hirelings"):
        sections.append(_mm2_hireling_section(snap, party))

    # 5. 수집품
    quest_ids = sorted(i for i in party_items if i >= 215)
    if quest_ids or show_all:
        if quest_ids:
            names = [item_names_ko.get(i, f"#{i}") if item_names_ko else f"#{i}" for i in quest_ids]
            detail = "보유: " + ", ".join(names)
        else:
            detail = "보유 중인 퀘스트 아이템 없음"
        sections.append({
            "key": "collect",
            "title": "🔑 수집품 (파티 공용)",
            "summary": "",
            "items": [{
                "name": "핵심 퀘스트 아이템",
                "status": "active" if quest_ids else "idle",
                "badge": f"{len(quest_ids)}개",
                "detail": detail,
            }],
        })

    return sections


def load_mm2_map_icons():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, "mm2_map_icons.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class MM2State:
    """Live MM2 state reader over DOSBoxHook."""

    def __init__(self, hook, anchor):
        self.hook = hook
        self.anchor = anchor

    def read_snapshot(self):
        if not self.hook or self.anchor is None:
            return None

        low = self.hook.read_bytes(self.anchor - 4160, 480)
        map_blk = self.hook.read_bytes(self.anchor + OFF_OUTDOOR_FACING, 560)
        roster_blk = self.hook.read_bytes(self.anchor + OFF_PARTY_INFO, 48 * 130)
        if not low or not map_blk or len(low) < 420:
            return None

        raw_map_idx = low[4160 + OFF_MAP_INDEX]
        map_idx = raw_map_idx if 0 <= raw_map_idx < 60 else -1
        loc_x = low[4160 + OFF_LOCATION]
        loc_y = low[4160 + OFF_LOCATION + 1]
        is_outside_byte = low[4160 + OFF_IS_OUTSIDE]
        num_chars = min(low[4160 + OFF_NUM_CHARS], 8)

        is_outdoor = (map_idx in MM2_OUTDOOR_MAPS) if map_idx >= 0 else bool(is_outside_byte)
        facing = decode_mm2_facing(low[4160 + OFF_FACING_CHAR])
        if facing == -1:
            facing = decode_mm2_facing(map_blk[0])

        def _valid_char(ch):
            return (
                ch is not None
                and bool(ch["name"])
                and all(32 <= ord(c) < 127 for c in ch["name"])
                and 1 <= ch["level"] <= 255
                and ch["max_hp"] > 0
            )

        party = []
        if num_chars > 0 and roster_blk and len(roster_blk) >= 130:
            order_u16 = struct.unpack_from("<8H", low, 4160 + OFF_CHARACTER_ORDER)
            for i in range(num_chars):
                ridx = order_u16[i]
                if 0 <= ridx < 48 and (ridx + 1) * 130 <= len(roster_blk):
                    rec = roster_blk[ridx * 130 : (ridx + 1) * 130]
                    ch = parse_mm2_character(rec)
                    if _valid_char(ch):
                        ch["roster"] = ridx
                        party.append(ch)
        if not party and num_chars > 0:
            party_blk = self.hook.read_bytes(self.anchor + OFF_FIRST_CHAR_INTERNAL, 8 * 130)
            if party_blk:
                for i in range(num_chars):
                    rec = party_blk[i * 130 : (i + 1) * 130]
                    ch = parse_mm2_character(rec)
                    if _valid_char(ch):
                        party.append(ch)

        return {
            "scr_seg": 0xA000,
            "scrb_seg": 0,
            "map_index": map_idx,
            "raw_map_index": raw_map_idx,
            "ds": low,  # DS:0380..055F, game globals tested by event scripts
            "x": loc_x,
            "y": loc_y,
            "facing": facing,
            "num_chars": num_chars,
            "in_combat": low[4160 + OFF_PLAY_MODE] == 2,
            "is_outdoor": is_outdoor,
            "party": party,
            "hirelings": [parse_mm2_character(roster_blk[i * 130:(i + 1) * 130]) for i in range(24, 48)]
            if roster_blk and len(roster_blk) >= 48 * 130 else [],
            "item_alignments": mm2_item_alignments(
                roster_blk, self.hook.read_bytes(self.anchor + OFF_SHOP_ITEMS, OFF_SHOPPER - OFF_SHOP_ITEMS + 2)),
            "live_appearance": map_blk[OFF_MAP_APPEARANCE - OFF_OUTDOOR_FACING : OFF_MAP_APPEARANCE - OFF_OUTDOOR_FACING + 256],
            "live_attributes": map_blk[OFF_MAP_ATTRIBUTES - OFF_OUTDOOR_FACING : OFF_MAP_ATTRIBUTES - OFF_OUTDOOR_FACING + 256],
        }
