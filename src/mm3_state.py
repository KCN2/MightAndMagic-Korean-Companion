"""
mm3_state.py - Might & Magic III: Isles of Terra Memory State & Static Data Reader.
Offsets verified against MM3.CUR and WhereAreWe.MM3Memory / MM3PartyBytes.
"""

import json
import os
import struct
import sys

MM3_ANCHOR_BYTES = b"007%s is not"

# Offsets relative to MM3_ANCHOR_BYTES in DOS conventional RAM (WhereAreWe.MM3Memory)
OFF_PARTY_INFO = 24253          # up to 30 * 303-byte MM3Character records
CHAR_SIZE = 303
OFF_PARTY_BYTES = 36305         # 918 bytes (WhereAreWe.MM3PartyBytes)
SIZE_PARTY_BYTES = 918
OFF_NUM_MONSTERS = 37465        # uint8 (>0 during combat)
OFF_ACTING_CHAR = 42125         # uint8
OFF_ACTING_COMBAT_CHAR = -22986

# Offsets inside MM3PartyBytes (relative to OFF_PARTY_BYTES)
PB_PARTY_COUNT = 0
PB_REAL_PARTY_COUNT = 1
PB_PARTY_MEMBERS = 2            # 8 bytes
PB_FACING = 10
PB_LOC_X = 11
PB_LOC_Y = 12
PB_MAP_INDEX = 13
PB_LEVITATE = 18
PB_AUTOMAP = 19
PB_WIZARD_EYE = 20
PB_WALK_ON_WATER = 21
PB_DAY = 843
PB_YEAR = 844
PB_FOOD = 858
PB_GOLD = 874
PB_GEMS = 878

MM3_CLASSES = [
    "기사", "성기사", "궁수", "성직자", "마법사",
    "도적", "닌자", "야만인", "드루이드", "레인저",
]
MM3_RACES = ["인간", "엘프", "노움", "드워프", "하프오크"]
MM3_ALIGNMENTS = ["선", "중립", "악"]
MM3_SEXES = ["남성", "여성"]

MM3_CONDITION_NAMES = [
    "저주", "실연", "쇠약", "중독", "질병", "광기", "사랑", "취함",
    "수면", "우울", "혼란", "마비", "기절", "사망", "석화", "소멸",
]

MM3_OUTDOOR_MAPS = frozenset(range(41, 65))

MM3_MAP_NAMES = {
    1: ("A-1 분수마을", "A-1, Fountain Head"),
    2: ("A-2 베이워치", "A-2, Baywatch"),
    3: ("B-4 와일다바르", "B-4, Wildabar"),
    4: ("E-2 늪지 마을", "E-2, Swamp Town"),
    5: ("D-3 블리스터링 하이츠", "D-3, Blistering Heights"),
    6: ("A-1 분수마을 동굴", "A-1, Fountain Head Cavern"),
    7: ("A-2 베이워치 동굴", "A-2, Baywatch Cavern"),
    8: ("B-4 와일다바르 동굴", "B-4, Wildabar Cavern"),
    9: ("E-2 늪지 마을 동굴", "E-2, Swamp Town Cavern"),
    10: ("D-3 블리스터링 하이츠 동굴", "D-3, Blistering Heights Cavern"),
    11: ("B-1 사이클롭스 동굴", "B-1, Cyclops Cavern"),
    12: ("B-4 거미 동굴", "B-4, Arachnoid Cavern"),
    13: ("D-1 저주받은 얼음 동굴", "D-1, Cursed Cold Cavern"),
    14: ("F-1 드래곤 동굴", "F-1, Dragon Cavern"),
    15: ("E-4 마법 동굴", "E-4, The Magic Cavern"),
    16: ("A-1 고대 무 사원", "A-1, Ancient Temple of Moo"),
    17: ("B-1 슬리더컬트 요새", "B-1, Slithercult Stronghold"),
    18: ("B-2 공포의 요새", "B-2, Fortress of Fear"),
    19: ("A-3 광기의 전당", "A-3, Halls of Insanity"),
    20: ("B-3 암흑 전사 성채", "B-3, Dark Warrior Keep"),
    21: ("B-3 살육의 대성당", "B-3, Cathedral of Carnage"),
    22: ("F-2 공포의 무덤", "F-2, Tomb of Terror"),
    23: ("F-3 지옥의 미궁", "F-3, The Maze from Hell"),
    24: ("A-2 화이트실드 성", "A-2, Castle Whiteshield"),
    25: ("B-4 블러드레인 성", "B-4, Castle Blood Reign"),
    26: ("E-1 드래곤투스 성", "E-1, Castle Dragontooth"),
    27: ("C-4 그레이윈드 성", "C-4, Castle Greywind"),
    28: ("D-4 블랙윈드 성", "D-4, Castle Blackwind"),
    29: ("A-2 화이트실드 지하감옥", "A-2, Whiteshield Dungeon"),
    30: ("B-4 블러드레인 지하감옥", "B-4, Blood Reign Dungeon"),
    31: ("E-1 드래곤투스 지하감옥", "E-1, Dragontooth Dungeon"),
    32: ("C-4 그레이윈드 지하감옥", "C-4, Greywind Dungeon"),
    33: ("D-4 블랙윈드 지하감옥", "D-4, Blackwind Dungeon"),
    34: ("F-4 알파 엔진 구역", "F-4, Alpha Engine Sector"),
    35: ("F-2 메인 엔진 구역", "F-2, Main Engine Sector"),
    36: ("F-1 베타 엔진 구역", "F-1, Beta Engine Sector"),
    37: ("A-2 후방 창고 구역", "A-2, Aft Storage Sector"),
    38: ("C-2 중앙 제어 구역", "C-2, Central Control Sector"),
    39: ("A-2 전방 창고 구역", "A-2, Forward Storage Sector"),
    40: ("C-2 메인 제어 구역", "C-2, Main Control Sector"),
    41: ("A-1 지상", "A-1, Surface"),
    42: ("A-2 지상", "A-2, Surface"),
    43: ("A-3 지상", "A-3, Surface"),
    44: ("A-4 지상", "A-4, Surface"),
    45: ("B-1 지상", "B-1, Surface"),
    46: ("B-2 지상", "B-2, Surface"),
    47: ("B-3 지상", "B-3, Surface"),
    48: ("B-4 지상", "B-4, Surface"),
    49: ("C-1 지상", "C-1, Surface"),
    50: ("C-2 지상", "C-2, Surface"),
    51: ("C-3 지상", "C-3, Surface"),
    52: ("C-4 지상", "C-4, Surface"),
    53: ("D-1 지상", "D-1, Surface"),
    54: ("D-2 지상", "D-2, Surface"),
    55: ("D-3 지상", "D-3, Surface"),
    56: ("D-4 지상", "D-4, Surface"),
    57: ("E-1 지상", "E-1, Surface"),
    58: ("E-2 지상", "E-2, Surface"),
    59: ("E-3 지상", "E-3, Surface"),
    60: ("E-4 지상", "E-4, Surface"),
    61: ("F-1 지상", "F-1, Surface"),
    62: ("F-2 지상", "F-2, Surface"),
    63: ("F-3 지상", "F-3, Surface"),
    64: ("F-4 지상", "F-4, Surface"),
    105: ("비밀 구역", "It's a Secret"),
    106: ("투기장", "The Arena"),
}

# Verified MM3.CUR quadrant offsets (map_id -> tuple of 1 or 4 832-byte offsets)
_MM3_STATIC_MAP_OFFSETS = {
    1: (24921,), 2: (25753,), 3: (26585,), 4: (27417,), 5: (28249,),
    6: (29081,), 7: (29913,), 8: (30745,), 9: (31577,), 10: (32409,),
    11: (38233, 34073, 34905, 35737),
    12: (39065, 83161, 83993, 88921),
    13: (39897, 85657, 86489, 87321),
    14: (40729, 88153, 88985, 89817),
    15: (41561, 90649, 91481, 92313),
    16: (42393, 93145, 93977, 94809),
    17: (43225, 95641, 96473, 97305),
    18: (44057, 98137, 98969, 99801),
    19: (44889, 100633, 101465, 102297),
    20: (45721, 103129, 103961, 104793),
    21: (46553, 105625, 106457, 107289),
    22: (47385, 108121, 108953, 109785),
    23: (48217, 110617, 111449, 33241),
    24: (49049,), 25: (49881,), 26: (50713,), 27: (51545,), 28: (52377,),
    29: (53209,), 30: (54041,), 31: (54873,), 32: (55705,), 33: (56537,),
    34: (57369,), 35: (58201,), 36: (59033,), 37: (59865,), 38: (60697,),
    39: (61529,), 40: (62361,), 41: (63193,), 42: (64025,), 43: (64857,),
    44: (65689,), 45: (66521,), 46: (67353,), 47: (68185,), 48: (69017,),
    49: (69849,), 50: (70681,), 51: (71513,), 52: (72345,), 53: (73177,),
    54: (74009,), 55: (74841,), 56: (75673,), 57: (76505,), 58: (77337,),
    59: (78169,), 60: (79001,), 61: (79833,), 62: (80665,), 63: (81497,),
    64: (82329,),
    105: (36569,),
    106: (37401,),
}


def surface_map_neighbors_mm3(map_id):
    """Return adjacent MM3 surface map IDs {'N','S','W','E'} for 6x4 grid (41..64)."""
    if not (41 <= map_id <= 64):
        return {}
    col, row = divmod(map_id - 41, 4)
    out = {}
    for direction, dc, dr in (("N", 0, -1), ("S", 0, 1), ("W", -1, 0), ("E", 1, 0)):
        nc, nr = col + dc, row + dr
        if 0 <= nc < 6 and 0 <= nr < 4:
            out[direction] = 41 + nc * 4 + nr
    return out


def decode_mm3_cell_walls(u16_val):
    """Decode MM3 16-bit cell wall nibbles into {'N','E','S','W'} wall types."""
    walls = {}
    for side, shift in (("N", 12), ("E", 8), ("S", 4), ("W", 0)):
        nib = (u16_val >> shift) & 0x0F
        if nib == 0:
            walls[side] = "open"
        elif nib in (4, 12):
            walls[side] = "door"
        elif nib == 13:
            walls[side] = "secret"
        else:
            walls[side] = "wall"
    return walls


def read_mm3_mapdata(mm3_dir):
    """Read all 66 MM3 maps (16x16 and 32x32) from MM3.CUR."""
    cur_path = os.path.join(mm3_dir, "MM3.CUR")
    if not os.path.exists(cur_path):
        return []
    with open(cur_path, "rb") as f:
        cur = f.read()

    maps = []
    for mid in sorted(_MM3_STATIC_MAP_OFFSETS):
        offs = _MM3_STATIC_MAP_OFFSETS[mid]
        size = 32 if len(offs) == 4 else 16
        cells = [0] * (size * size)
        attrs = bytearray(size * size)
        quad_coords = ((0, 0), (16, 0), (0, 16), (16, 16)) if size == 32 else ((0, 0),)
        for qoff, (qx0, qy0) in zip(offs, quad_coords):
            if qoff + 832 > len(cur):
                continue
            q = cur[qoff : qoff + 832]
            for ly in range(16):
                for lx in range(16):
                    li = ly * 16 + lx
                    gi = (qy0 + ly) * size + (qx0 + lx)
                    cells[gi] = struct.unpack_from("<H", q, li * 2)[0]
                    attrs[gi] = q[512 + li]
        name_ko, name_en = MM3_MAP_NAMES.get(mid, (f"지역 {mid}", f"Map {mid}"))
        maps.append({
            "index": mid,
            "name_ko": name_ko,
            "name_en": name_en,
            "size": size,
            "cells": cells,
            "attributes": bytes(attrs),
        })
    return maps


def decode_mm3_condition(cond_bytes, cur_hp=1):
    if len(cond_bytes) < 16:
        return "정상" if cur_hp > 0 else "사망"
    if cond_bytes[15]:
        return "소멸"
    if cond_bytes[14]:
        return "석화"
    if cond_bytes[13] or cur_hp <= 0:
        return "사망"
    flags = [MM3_CONDITION_NAMES[i] for i in range(13) if cond_bytes[i]]
    return "/".join(flags) if flags else "정상"


def is_mm3_char_incapacitated(ch):
    """True if MM3 character cannot act (Asleep, Paralyzed, Unconscious, Dead, Stone, Eradicated, or HP <= 0)."""
    if not ch:
        return False
    if ch.get("cur_hp", 1) <= 0:
        return True
    cb = ch.get("conditions_raw") or ()
    if len(cb) >= 16:
        if cb[8] or any(cb[11:16]):
            return True
    return False


def parse_mm3_character(rec):
    """Parse a 303-byte MM3Character record."""
    if len(rec) < CHAR_SIZE:
        return None
    name = rec[:10].split(b"\x00")[0].decode("ascii", "replace").strip()
    if not name:
        return None
    sex_id = rec[16]
    race_id = rec[17]
    align_id = rec[18]
    cls_id = rec[19]
    cur_hp, cur_sp = struct.unpack_from("<HH", rec, 293)
    exp = struct.unpack_from("<I", rec, 299)[0]
    level = max(1, rec[35] + rec[36])
    cond_bytes = bytes(rec[275:291])
    cls_name = MM3_CLASSES[cls_id] if cls_id < len(MM3_CLASSES) else str(cls_id)
    max_hp = max(cur_hp, level * 10)
    max_sp = max(cur_sp, level * 5)
    return {
        "name": name,
        "sex": MM3_SEXES[sex_id] if sex_id < len(MM3_SEXES) else str(sex_id),
        "race": MM3_RACES[race_id] if race_id < len(MM3_RACES) else str(race_id),
        "alignment": MM3_ALIGNMENTS[align_id] if align_id < len(MM3_ALIGNMENTS) else str(align_id),
        "class": cls_name,
        "might": rec[20] + rec[21],
        "intellect": rec[22] + rec[23],
        "personality": rec[24] + rec[25],
        "endurance": rec[26] + rec[27],
        "speed": rec[28] + rec[29],
        "accuracy": rec[30] + rec[31],
        "luck": rec[32] + rec[33],
        "ac": rec[34],
        "level": level,
        "base_level": rec[35],
        "skills": bytes(rec[39:57]),
        "awards": bytes(rec[57:83]),
        "known_spells": bytes(rec[83:119]),
        "equipped": list(rec[220:239]),
        "backpack": list(rec[220:239]),
        "conditions_raw": cond_bytes,
        "condition": decode_mm3_condition(cond_bytes, cur_hp),
        "town": rec[291],
        "cur_hp": cur_hp,
        "max_hp": max_hp,
        "cur_sp": cur_sp,
        "max_sp": max_sp,
        "exp": exp,
    }


def spell_school_for_mm3_class(cls_name):
    if cls_name in ("마법사", "궁수"):
        return "마법사"
    if cls_name in ("성직자", "성기사"):
        return "성직자"
    if cls_name in ("드루이드", "레인저"):
        return "드루이드"
    return None


def can_cast_mm3_spell(ch, sp, in_combat=None, is_outdoor=None, party_gems=None):
    """True if MM3 character `ch` can cast `sp` right now."""
    when = sp.get("when", "any")
    if in_combat is True and when in ("noncombat", "outdoor_noncombat"):
        return False
    if in_combat is False and when in ("combat", "outdoor_combat"):
        return False
    if is_outdoor is False and when in ("outdoor_combat", "outdoor_noncombat"):
        return False
    if ch is None:
        return True
    if is_mm3_char_incapacitated(ch):
        return False
    if spell_school_for_mm3_class(ch.get("class")) != sp.get("school"):
        return False
    ks = ch.get("known_spells") or b""
    idx = sp.get("internal_index")
    if ks and idx is not None and 0 <= idx < len(ks) and any(ks):
        if ks[idx] == 0:
            return False
    need_sp = sp.get("sp", 0) * max(1, ch.get("level", 1)) if sp.get("per_level") else sp.get("sp", 0)
    if ch.get("cur_sp", 0) < need_sp:
        return False
    if party_gems is not None and party_gems < sp.get("gems", 0):
        return False
    return True


_MM3_BASE_ITEMS = [
    (1, "Long Sword", "한손무기", "전직업", 9, 0, 50),
    (2, "Short Sword", "한손무기", "전직업", 6, 0, 15),
    (3, "Broad Sword", "한손무기", "기사/성기/궁수/도적/레인", 12, 0, 100),
    (4, "Scimitar", "한손무기", "기사/성기/궁수/도적/드루/레인", 10, 0, 80),
    (5, "Cutlass", "한손무기", "기사/성기/궁수/도적/레인", 8, 0, 40),
    (6, "Sabre", "한손무기", "기사/성기/궁수/도적/레인", 8, 0, 60),
    (7, "Club", "한손무기", "전직업", 3, 0, 1),
    (8, "Hand Axe", "한손무기", "기사/성기/궁수/도적/야만/레인", 6, 0, 10),
    (9, "Katana", "한손무기", "기사/닌자", 12, 0, 150),
    (10, "Nunchakas", "한손무기", "닌자", 6, 0, 30),
    (11, "Wakizashi", "한손무기", "기사/닌자", 9, 0, 60),
    (12, "Dagger", "한손무기", "전직업", 4, 0, 8),
    (13, "Mace", "한손무기", "기사/성기/성직/드루", 8, 0, 50),
    (14, "Flail", "한손무기", "기사/성기/성직/드루", 10, 0, 100),
    (15, "Cudgel", "한손무기", "전직업", 6, 0, 15),
    (16, "Maul", "한손무기", "기사/성기/성직/야만", 8, 0, 30),
    (17, "Spear", "한손무기", "기사/성기/궁수/드루/레인", 9, 0, 15),
    (18, "Bardiche", "양손무기", "기사/성기/야만", 16, 0, 200),
    (19, "Glaive", "양손무기", "기사/성기/야만", 12, 0, 80),
    (20, "Halberd", "양손무기", "기사/성기/야만", 18, 0, 250),
    (21, "Pike", "양손무기", "기사/성기/야만", 12, 0, 150),
    (22, "Flamberge", "양손무기", "기사/성기/야만", 20, 0, 400),
    (23, "Trident", "양손무기", "기사/성기/야만", 12, 0, 100),
    (24, "Staff", "양손무기", "전직업", 8, 0, 40),
    (25, "Hammer", "양손무기", "기사/성기/야만", 10, 0, 120),
    (26, "Naginata", "양손무기", "기사/닌자", 15, 0, 300),
    (27, "Battle Axe", "양손무기", "기사/성기/야만", 15, 0, 100),
    (28, "Grand Axe", "양손무기", "기사/야만", 18, 0, 200),
    (29, "Great Axe", "양손무기", "기사/야만", 21, 0, 300),
    (30, "Short Bow", "원거리", "기사/궁수/도적/닌자/레인", 6, 0, 25),
    (31, "Long Bow", "원거리", "기사/궁수/도적/닌자/레인", 10, 0, 100),
    (32, "Crossbow", "원거리", "기사/궁수/도적/닌자/레인", 8, 0, 50),
    (33, "Sling", "원거리", "전직업", 4, 0, 15),
    (34, "Padded Armor", "방어구", "전직업", 0, 2, 20),
    (35, "Leather Armor", "방어구", "성직/드루/도적/궁수/레인", 0, 3, 40),
    (36, "Scale Armor", "방어구", "기사/성기/성직/궁수", 0, 4, 100),
    (37, "Ring Mail", "방어구", "기사/성기/성직/궁수", 0, 5, 200),
    (38, "Chain Mail", "방어구", "기사/성기/성직", 0, 6, 400),
    (39, "Splint Mail", "방어구", "기사/성기", 0, 7, 600),
    (40, "Plate Mail", "방어구", "기사/성기", 0, 8, 1000),
    (41, "Plate Armor", "방어구", "기사/성기", 0, 10, 2000),
    (42, "Shield", "방패", "기사/성기/성직", 0, 4, 100),
    (43, "Helm", "방어구", "전직업", 0, 2, 60),
    (44, "Crown", "장신구", "전직업", 0, 0, 1000),
    (45, "Tiara", "장신구", "전직업", 0, 0, 500),
    (46, "Gauntlets", "방어구", "전직업", 0, 1, 100),
    (47, "Ring", "장신구", "전직업", 0, 0, 100),
    (48, "Boots", "장신구", "전직업", 0, 1, 50),
    (49, "Cloak", "장신구", "전직업", 0, 1, 250),
    (50, "Robes", "방어구", "마법사/성직/드루", 0, 1, 20),
    (51, "Cape", "장신구", "전직업", 0, 1, 200),
    (52, "Belt", "장신구", "전직업", 0, 0, 100),
    (53, "Brooch", "장신구", "전직업", 0, 0, 250),
    (54, "Medal", "장신구", "전직업", 0, 0, 100),
    (55, "Charm", "장신구", "전직업", 0, 0, 50),
    (56, "Cameo", "장신구", "전직업", 0, 0, 300),
    (57, "Scarab", "장신구", "전직업", 0, 0, 400),
    (58, "Pendant", "장신구", "전직업", 0, 0, 500),
    (59, "Necklace", "장신구", "전직업", 0, 0, 1000),
    (60, "Amulet", "장신구", "전직업", 0, 0, 2000),
    (61, "Rod", "도구/소모", "전직업", 0, 0, 50),
    (62, "Jewel", "도구/소모", "전직업", 0, 0, 100),
    (63, "Gem", "도구/소모", "전직업", 0, 0, 500),
    (64, "Box", "도구/소모", "전직업", 0, 0, 10),
    (65, "Orb", "도구/소모", "전직업", 0, 0, 1000),
    (66, "Horn", "도구/소모", "전직업", 0, 0, 200),
    (67, "Coin", "도구/소모", "전직업", 0, 0, 10),
    (68, "Wand", "도구/소모", "전직업", 0, 0, 50),
    (69, "Whistle", "도구/소모", "전직업", 0, 0, 10),
    (70, "Potion", "도구/소모", "전직업", 0, 0, 10),
    (71, "Scroll", "도구/소모", "전직업", 0, 0, 100),
    (72, "Torch", "도구/소모", "전직업", 0, 0, 10),
    (73, "Rope and Hooks", "도구/소모", "전직업", 0, 0, 100),
    (74, "Useless Item", "도구/소모", "전직업", 0, 0, 1),
    (75, "Ancient Artifact of Good", "퀘스트", "전직업", 0, 0, 0),
    (76, "Ancient Artifact of Neutrality", "퀘스트", "전직업", 0, 0, 0),
    (77, "Ancient Artifact of Evil", "퀘스트", "전직업", 0, 0, 0),
    (78, "Jewelry", "도구/소모", "전직업", 0, 0, 1000),
    (79, "Precious Pearl", "퀘스트", "전직업", 0, 0, 0),
    (80, "Egg", "퀘스트", "전직업", 0, 0, 0),
    (81, "Sea Shell", "퀘스트", "전직업", 0, 0, 0),
    (82, "Power Orb", "퀘스트", "전직업", 0, 0, 0),
    (83, "Gold Master Key", "퀘스트", "전직업", 0, 0, 0),
    (84, "Blue Unholy Key", "퀘스트", "전직업", 0, 0, 0),
    (85, "Red Warrior's Key", "퀘스트", "전직업", 0, 0, 0),
    (86, "Green Eyeball Key", "퀘스트", "전직업", 0, 0, 0),
    (87, "Black Terror Key", "퀘스트", "전직업", 0, 0, 0),
    (88, "Yellow Fortress Key", "퀘스트", "전직업", 0, 0, 0),
    (89, "Quatloo Coin", "퀘스트", "전직업", 0, 0, 0),
    (90, "Hologram Sequencing Card 001", "퀘스트", "전직업", 0, 0, 0),
    (91, "Skull", "퀘스트", "전직업", 0, 0, 0),
    (92, "Key Card", "퀘스트", "전직업", 0, 0, 0),
    (93, "Hologram Sequencing Card 002", "퀘스트", "전직업", 0, 0, 0),
    (94, "Hologram Sequencing Card 003", "퀘스트", "전직업", 0, 0, 0),
    (95, "Hologram Sequencing Card 004", "퀘스트", "전직업", 0, 0, 0),
    (96, "Hologram Sequencing Card 005", "퀘스트", "전직업", 0, 0, 0),
    (97, "Hologram Sequencing Card 006", "퀘스트", "전직업", 0, 0, 0),
    (98, "Z Item", "도구/소모", "전직업", 0, 0, 0),
    (99, "A Item", "도구/소모", "전직업", 0, 0, 0),
    (100, "Orb", "퀘스트", "전직업", 0, 0, 0),
    (101, "Laser Blaster", "원거리", "전직업", 25, 0, 0),
    (102, "Chameleon", "도구/소모", "전직업", 0, 0, 0),
    (103, "Beta", "도구/소모", "전직업", 0, 0, 0),
    (104, "Gamma", "도구/소모", "전직업", 0, 0, 0),
    (105, "Delta", "도구/소모", "전직업", 0, 0, 0),
    (106, "Omega", "도구/소모", "전직업", 0, 0, 0),
]

_MM3_ITEM_CAT = {row[0]: row[2] for row in _MM3_BASE_ITEMS}


def read_mm3_items(_mm3_dir=None):
    return [
        {
            "id": iid,
            "name_en": name_en,
            "usable_str": usable,
            "damage": dmg,
            "ac": ac,
            "cost": cost,
        }
        for iid, name_en, _cat, usable, dmg, ac, cost in _MM3_BASE_ITEMS
    ]


def classify_mm3_item(it):
    return _MM3_ITEM_CAT.get(it.get("id", 0), "도구/소모")


def format_mm3_item_special(it, _spells=None):
    cat = classify_mm3_item(it)
    if cat == "퀘스트":
        return "퀘스트 핵심 아이템"
    return "-"


def build_mm3_quest_sections(member, snap=None, party_items=frozenset(), show_all=False, item_names_ko=None):
    """Build Option A 4-category structured quest log from 24 MM3AwardIndex bytes (awards[0..23])."""
    aw = member.get("awards") or bytes(26)
    def _aw(i):
        return aw[i] if i < len(aw) else 0

    def _entry(name, done, active, done_detail, active_detail, idle_detail):
        if done:
            return {"name": name, "status": "done", "badge": "완료", "detail": done_detail}
        if active:
            return {"name": name, "status": "active", "badge": "진행", "detail": active_detail}
        return {"name": name, "status": "idle", "badge": "미시작", "detail": idle_detail}

    orbs = _aw(7) + _aw(8) + _aw(9)
    main_items = [
        _entry("궁극의 힘의 구슬 전달", orbs > 0 and _aw(10) > 0, orbs > 0,
               f"구슬 전달 완료 (선:{_aw(7)} 악:{_aw(8)} 중립:{_aw(9)})",
               f"왕들에게 구슬 전달 중 (광신도:{_aw(7)} 악당:{_aw(8)} 혼란:{_aw(9)})",
               "테라 섬 왕들에게 궁극의 힘의 구슬 전달"),
        _entry("성향의 챔피언 & 궁극의 모험가", _aw(23) > 0, _aw(10) > 0,
               "궁극의 모험가 칭호 획득 (엔딩 조건)",
               "성향의 챔피언 달성",
               "메인 제어 구역(C-2) 진입 및 테라 섬의 비밀 해명"),
        _entry("분수마을 구원 & 힘의 축복", _aw(5) > 0 and _aw(6) > 0, _aw(5) > 0 or _aw(6) > 0,
               "분수마을(A-1) 해방 및 힘의 축복 수여",
               "분수마을(A-1) 구원 또는 힘의 축복 일부 달성",
               "분수마을 동굴(A-1) 및 힘의 신전"),
    ]
    for item in main_items:
        if item["status"] == "idle":
            item["status"] = "info"  # nothing in the save tells whether these can be started, so never hide them
    sections = [{"key": "main", "title": "★ 메인 퀘스트", "summary": "", "items": main_items}]

    # 2. 유물 · 성주 의뢰
    art_cnt = _aw(11) + _aw(12) + _aw(13)
    royal_specs = [
        ("고대 유물 회수", art_cnt >= 5, art_cnt > 0,
         f"선/악/중립 유물 회수 ({art_cnt}점)", f"회수한 유물: 선 {_aw(11)} · 악 {_aw(12)} · 중립 {_aw(13)}",
         "각 성주에게 고대 유물 반환"),
        ("그레이윈드 · 블랙윈드 해방", _aw(16) > 0 and _aw(17) > 0, _aw(16) > 0 or _aw(17) > 0,
         "두 성주 모두 해방", "일부 성주 해방 완료", "그레이윈드 성(C-4) · 블랙윈드 성(D-4)"),
        ("트루베리 공주 구출", _aw(20) > 0, False,
         "트루베리 공주 구출 완료", "", "공포의 요새(B-2)/지옥의 미궁(F-3) 관련 구출"),
    ]
    royal_items = [e for args in royal_specs for e in [_entry(*args)] if show_all or e["status"] != "idle"]
    if royal_items:
        sections.append({"key": "lord", "title": "⚔ 유물 · 성주 의뢰", "summary": "", "items": royal_items})

    # 3. 사이드 · 길드 · 투기장
    guilds = sum(1 for i in range(5) if _aw(i) > 0)
    side_specs = [
        ("5대 마법사 길드 가입", guilds == 5, guilds > 0,
         "5개 길드 모두 가입 (5/5)", f"길드 가입 ({guilds}/5)",
         "까마귀·앨버트로스·매·말똥가리·독수리 길드"),
        ("아테아의 조개껍데기", _aw(14) > 0, False, f"아테아에게 조개껍데기 전달 ({_aw(14)}개)", "", "요정 아테아"),
        ("그리스 형제 · 크라니온 해골 · 이카루스", _aw(15) > 0 and _aw(18) > 0 and _aw(19) > 0,
         _aw(15) > 0 or _aw(18) > 0 or _aw(19) > 0,
         "세 NPC 의뢰 모두 완료",
         f"그리스({_aw(15)}) · 해골({_aw(18)}) · 이카루스({_aw(19)})",
         "그리스 형제/크라니온/이카루스"),
        ("투기장 & 해적 여왕의 진주", _aw(21) > 0 and _aw(22) > 0, _aw(21) > 0 or _aw(22) > 0,
         f"투기장 {_aw(21)}승 · 진주 {_aw(22)}개 전달",
         f"투기장 {_aw(21)}승 · 진주 {_aw(22)}개",
         "투기장 도전 및 해적 여왕"),
    ]
    side_items = [e for args in side_specs for e in [_entry(*args)] if show_all or e["status"] != "idle"]
    if side_items:
        sections.append({"key": "side", "title": "◆ 사이드 · 길드 · 투기장", "summary": "", "items": side_items})

    # 4. 수집품
    quest_ids = sorted(i for i in party_items if i >= 75)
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


def load_mm3_map_icons():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, "mm3_map_icons.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class MM3State:
    """Live MM3 state reader over DOSBoxHook."""

    def __init__(self, hook, anchor):
        self.hook = hook
        self.anchor = anchor

    def read_snapshot(self):
        if not self.hook or self.anchor is None:
            return None

        pb = self.hook.read_bytes(self.anchor + OFF_PARTY_BYTES, SIZE_PARTY_BYTES)
        roster = self.hook.read_bytes(self.anchor + OFF_PARTY_INFO, 30 * CHAR_SIZE)
        mon_blk = self.hook.read_bytes(self.anchor + OFF_NUM_MONSTERS, 4)
        act_blk = self.hook.read_bytes(self.anchor + OFF_ACTING_CHAR, 2)
        if not pb or not roster or len(pb) < SIZE_PARTY_BYTES:
            return None

        party_count = min(pb[PB_PARTY_COUNT], 8)
        facing_raw = pb[PB_FACING]
        facing = facing_raw if 0 <= facing_raw <= 3 else -1
        loc_x = pb[PB_LOC_X]
        loc_y = pb[PB_LOC_Y]
        map_idx = pb[PB_MAP_INDEX]
        num_monsters = mon_blk[0] if mon_blk else 0
        acting_slot = act_blk[0] if act_blk else None
        gems = struct.unpack_from("<I", pb, PB_GEMS)[0]

        party = []
        for slot_i in range(party_count):
            r_idx = pb[PB_PARTY_MEMBERS + slot_i]
            if r_idx < 30:
                rec = roster[r_idx * CHAR_SIZE : (r_idx + 1) * CHAR_SIZE]
                ch = parse_mm3_character(rec)
                if ch:
                    party.append(ch)

        return {
            "scr_seg": 0xA000,
            "scrb_seg": 0,
            "map_index": map_idx,
            "raw_map_index": map_idx,
            "x": loc_x,
            "y": loc_y,
            "facing": facing,
            "num_chars": len(party),
            "in_combat": num_monsters > 0,
            "is_outdoor": map_idx in MM3_OUTDOOR_MAPS,
            "acting_slot": acting_slot,
            "party_gems": gems,
            "party": party,
        }
