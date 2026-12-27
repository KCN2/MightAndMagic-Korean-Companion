"""
mm2_state.py - Might & Magic II Memory State & Static Data Reader.
Offsets verified against MM2.EXE and WhereAreWe.MM2Memory.
"""

import json
import os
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
OFF_PRE_ENCOUNTER = -4082      # uint8
OFF_ACTIVE_EFFECTS = -4075
OFF_CHARACTER_ORDER = -4010    # 8 bytes: active party slot indices
OFF_NUM_CHARS = -3994          # uint8 (1..8)
OFF_NUM_MONSTERS = -3768       # uint8 (>0 during combat)
OFF_INDOOR_FACING = 998        # uint8
OFF_COMBAT_WAITING = 13732     # uint8
OFF_OUTDOOR_FACING = 17927     # uint8
OFF_MAP_APPEARANCE = 17942     # 256 bytes (16x16 walls)
OFF_MAP_ATTRIBUTES = 18198     # 256 bytes (16x16 attributes)
OFF_PARTY_INFO = 27232         # 24 * 130 bytes (roster)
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
    "영웅", "언어학자", "상인", "산악인", "항해사", "길잡이", "소매치기", "병사",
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


def decode_mm2_condition(cond_byte, cur_hp=1):
    if cond_byte == 0:
        return "정상" if cur_hp > 0 else "사망"
    if cond_byte & 0x80:
        return "소멸"
    flags = []
    if cond_byte & 0x40:
        flags.append("사망" if cur_hp <= 0 else "기절")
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
        "condition": decode_mm2_condition(rec[38], cur_hp),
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


_MM2_ACC_KEYWORDS = (
    "RING", "AMULET", "BOOTS", "BELT", "CLOAK", "ROBE", "GAUNTLET",
    "HELM", "CAP", "CROWN", "TIARA", "CHARM", "PENDANT", "SCARAB",
    "BRACELET", "GLOVE", "MEDALLION", "STONE", "ORB", "HORN",
)


def classify_mm2_item(it):
    """Classify an MM2 item dict into MM1_ITEM_TABS categories, or None for BLANK (#0)."""
    iid = it.get("id", 0)
    name_u = it.get("name_en", "").upper()
    if iid == 0 or name_u == "BLANK":
        return None
    if 1 <= iid <= 69:
        return "한손무기"
    if 70 <= iid <= 85:
        return "원거리"
    if 86 <= iid <= 115:
        return "양손무기"
    if 116 <= iid <= 135:
        return "방패" if "SHIELD" in name_u else "방어구"
    if 136 <= iid <= 169:
        return "방어구"
    if 215 <= iid <= 255 or any(k in name_u for k in ("KEY", "PASS", "IDOL", "TICKET", "CARD", "ELEMENTAL", "TALON", "CROWN")):
        return "퀘스트"
    if any(kw in name_u for kw in _MM2_ACC_KEYWORDS):
        return "장신구"
    return "도구/소모"


MM2_EQUIP_STAT_KO = {
    0: "힘", 1: "지능", 2: "신앙", 3: "속도", 4: "명중", 5: "행운",
    6: "마법저항", 7: "화염저항", 8: "전기저항", 9: "냉기저항", 10: "에너지저항",
    11: "수면저항", 12: "독저항", 13: "산성저항", 14: "도적기술", 15: "방어(AC)",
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
    if is_mm2_char_incapacitated(ch) or (ch.get("condition_raw", 0) & 0x02):
        return False
    if spell_school_for_mm2_class(ch.get("class")) != sp.get("school"):
        return False
    if ch.get("spell_level", 0) < sp.get("level", 1):
        return False
    known_mask = ch.get("known_spells", 0)
    if known_mask:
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
        if 0 <= nr < 4 and 0 <= nc < 5:
            out[direction] = _MM2_SURFACE_GRID[nr][nc]
    return out


def decode_mm2_facing(raw_byte):
    """Decode MM2 facing byte (0xC0/0x30/0x0C/0x03 or 0..3) to 0..3, or -1."""
    val = int(raw_byte)
    d = decode_facing(val)
    if d != -1:
        return d
    if 0 <= val <= 3:
        return val
    return -1


def build_mm2_quest_sections(member, snap=None, party_items=frozenset(), show_all=False, item_names_ko=None):
    """Build Option A 4-category structured quest log for an MM2 character."""
    awards = member.get("awards") or bytes(12)
    b0 = awards[0] if len(awards) > 0 else 0
    b1 = awards[1] if len(awards) > 1 else 0
    b2 = awards[2] if len(awards) > 2 else 0
    guilds = awards[3] if len(awards) > 3 else 0
    advancement = awards[4] if len(awards) > 4 else 0
    q1 = ((awards[5] << 16) | (awards[6] << 8) | awards[7]) if len(awards) >= 8 else 0
    arena = ((awards[8] << 8) | awards[9]) if len(awards) >= 10 else 0
    q2 = ((awards[10] << 8) | awards[11]) if len(awards) >= 12 else 0

    def _entry(name, done, active, done_detail, active_detail, idle_detail):
        if done:
            return {"name": name, "status": "done", "badge": "완료", "detail": done_detail}
        if active:
            return {"name": name, "status": "active", "badge": "진행", "detail": active_detail}
        return {"name": name, "status": "idle", "badge": "미시작", "detail": idle_detail}

    # 1. 메인 퀘스트
    main_items = [
        _entry(
            "코락 · 크론의 위기",
            bool(b2 & 0x80),
            bool(q2 & 0x000A),
            "크론과 4대 원소 차원 봉인 완료",
            "칼론 왕 구출 및 크론의 위기 해결 진행 중",
            "크론과 4대 원소 차원의 봉인 해제 및 셸템 저지",
        ),
        _entry(
            "칼론 왕의 시련",
            bool(q2 & 0x0008),
            bool(q2 & 0x0002),
            "칼론 왕의 의뢰 완료",
            "칼론 왕을 도운 상태 — 의뢰 마무리 필요",
            "원소 차원의 칼론 왕 관련 임무",
        ),
    ]
    sections = [{"key": "main", "title": "★ 메인 퀘스트", "summary": "", "items": main_items}]

    # 2. 왕실 · 직업 승급
    slayer_beasts = sum(1 for m in (0x002000, 0x004000, 0x008000) if q1 & m)
    royal_items = []
    specs_royal = [
        ("라만다 여왕의 의뢰", bool(q2 & 0x0020), bool(q2 & 0x0011),
         "라만다 여왕의 임무 완수", "여왕의 의뢰 진행 중", "아틀란티움 성 라만다 여왕"),
        ("호드올 경의 의뢰", bool(q1 & 0x000800), bool(q1 & 0x000400),
         "호드올 경의 임무 완수", "호드올 경의 수집 임무 진행 중", "기사도의 세 검 수집"),
        ("슬레이어 경의 의뢰", bool(q1 & 0x001000), bool((q1 & 0x000300) or slayer_beasts),
         "슬레이어 경의 임무 완수", f"왕실 괴수 처치 ({slayer_beasts}/3)", "북쪽의 세 왕실 괴수 처치"),
        ("피바디 경의 의뢰", bool(q2 & 0x0200), bool(q2 & 0x0100),
         "피바디 경의 임무 완수", "피바디 경의 의뢰 진행 중", "타임머신 관련 의뢰"),
        ("머레이의 의뢰", bool(q2 & 0x0080), bool(q2 & 0x0040),
         "머레이의 임무 완수", "머레이의 의뢰 진행 중", "머레이의 동굴/나룻배"),
        ("직업 승급 의뢰", bool(guilds & 0x80) or bool(advancement & 0x01), bool(advancement),
         "직업 승급 조건 달성", f"승급 플래그: 0x{advancement:02X}", "각 직업별 상급 전직 퀘스트"),
    ]
    for args in specs_royal:
        ent = _entry(*args)
        if show_all or ent["status"] != "idle":
            royal_items.append(ent)
    if royal_items:
        sections.append({"key": "lord", "title": "⚔ 왕실 · 직업 승급", "summary": "", "items": royal_items})

    # 3. 사이드 · 투기장 · 길드
    side_items = []
    guild_cnt = bin(guilds & 0x3E).count("1")
    arena_cnt = (
        int(bool(arena & 0x0700))
        + int(bool(arena & 0x3800))
        + int(bool(arena & 0x0061))
        + int(bool(arena & 0x000E))
    )
    meal_cnt = bin((b0 | (b1 << 8)) & 0x7FFF).count("1")
    specs_side = [
        ("노르돈의 의뢰", bool(q1 & 0x020000), bool(q1 & 0x010000),
         "노르돈의 의뢰 완료", "노르돈의 의뢰 진행 중", "미들게이트 노르돈"),
        ("노르도나 · 드로그 & 하이론 경", bool(q1 & 0x100000), bool(q1 & 0x0C0000),
         "노르도나의 의뢰 완료", "드로그/하이론 경 구출 진행 중", "노르도나의 구출 의뢰"),
        ("스파즈 트윗 · 돈 · 호르바스 · 흑주교",
         bool((q1 & 0x800000) and (q1 & 0x000020) and (q2 & 0x0400) and (q2 & 0x2000)),
         bool((q1 & 0x800020) or (q2 & 0x2400)),
         "주요 현상수배/구출 목표 모두 완료",
         "일부 목표 달성 (" + ", ".join(
             lbl for flag, lbl in (
                 (q1 & 0x800000, "스파즈 트윗"),
                 (q1 & 0x000020, "돈"),
                 (q2 & 0x0400, "호르바스"),
                 (q2 & 0x2000, "흑주교"),
             ) if flag
         ) + ")",
         "주요 NPC 전투·구출 목표"),
        ("장로 드루이드 · 하트 경", False, bool(q2 & 0x1800),
         "완료", "의뢰 수락 (" + ", ".join(
             lbl for flag, lbl in ((q2 & 0x0800, "장로 드루이드"), (q2 & 0x1000, "하트 경")) if flag
         ) + ")", "드루이드/하트 경 의뢰"),
        ("마법사 길드 가입", guild_cnt == 5, guild_cnt > 0,
         "5개 마을 길드 모두 가입 (5/5)", f"길드 가입 ({guild_cnt}/5)", "5대 마을 마법사 길드"),
        ("투기장 제패", arena_cnt == 4, arena_cnt > 0,
         "녹·황·적·흑 4개 투기장 제패 (4/4)", f"투기장 제패 ({arena_cnt}/4)", "4개 등급 투기장·콜로세움"),
        ("주점 별미 정복", meal_cnt >= 15, meal_cnt > 0,
         "주점 특선 요리 15종 모두 시식 (15/15)", f"특선 요리 시식 ({meal_cnt}/15)", "각 마을 주점 특선 요리"),
    ]
    for args in specs_side:
        ent = _entry(*args)
        if show_all or ent["status"] != "idle":
            side_items.append(ent)
    if side_items:
        sections.append({"key": "side", "title": "◆ 사이드 · 투기장 · 길드", "summary": "", "items": side_items})

    # 4. 수집품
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
        mid = self.hook.read_bytes(self.anchor + 992, 16)
        map_blk = self.hook.read_bytes(self.anchor + OFF_OUTDOOR_FACING, 560)
        party_blk = self.hook.read_bytes(self.anchor + OFF_FIRST_CHAR_INTERNAL, 8 * 130)
        if not low or not map_blk or not party_blk or len(low) < 420:
            return None

        raw_map_idx = low[4160 + OFF_MAP_INDEX]
        map_idx = raw_map_idx if 0 <= raw_map_idx < 60 else -1
        loc_x = low[4160 + OFF_LOCATION]
        loc_y = low[4160 + OFF_LOCATION + 1]
        is_outside_byte = low[4160 + OFF_IS_OUTSIDE]
        num_chars = min(low[4160 + OFF_NUM_CHARS], 8)
        num_monsters = low[4160 + OFF_NUM_MONSTERS]

        is_outdoor = (map_idx in MM2_OUTDOOR_MAPS) if map_idx >= 0 else bool(is_outside_byte)
        if is_outdoor:
            facing = decode_mm2_facing(map_blk[0])
        elif mid and len(mid) >= 7:
            facing = decode_mm2_facing(mid[OFF_INDOOR_FACING - 992])
        else:
            facing = -1

        party = []
        for i in range(num_chars):
            rec = party_blk[i * 130 : (i + 1) * 130]
            ch = parse_mm2_character(rec)
            if ch:
                party.append(ch)

        return {
            "scr_seg": 0xA000,
            "scrb_seg": 0,
            "map_index": map_idx,
            "raw_map_index": raw_map_idx,
            "x": loc_x,
            "y": loc_y,
            "facing": facing,
            "num_chars": num_chars,
            "in_combat": num_monsters > 0,
            "is_outdoor": is_outdoor,
            "party": party,
            "live_appearance": map_blk[OFF_MAP_APPEARANCE - OFF_OUTDOOR_FACING : OFF_MAP_APPEARANCE - OFF_OUTDOOR_FACING + 256],
            "live_attributes": map_blk[OFF_MAP_ATTRIBUTES - OFF_OUTDOOR_FACING : OFF_MAP_ATTRIBUTES - OFF_OUTDOOR_FACING + 256],
        }
