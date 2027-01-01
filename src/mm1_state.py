"""
mm1_state.py - Might & Magic 1 Memory State & Static Data Reader.
Offsets verified against MM.EXE (MM.RSM) and WhereAreWe.MM1Memory.
"""

import json
import os
import re
import struct
import sys

MM1_ANCHOR_BYTES = b"NO SPELL POINTS\x00SPELL FAILED\x00"

# Offsets relative to MM1_ANCHOR_BYTES in DOS conventional RAM
OFF_MAP_INDEX = -14944       # uint8 (even 0..108 -> MAZEDATA.DTA index = raw // 2)
OFF_SCR_SEG = -15103         # uint16 (0xA000 for EGA, 0xB800 for CGA)
OFF_SCRB_SEG = -15101        # uint16 (shadow buffer segment)
OFF_NUM_CHARS = 39           # uint8 (1..6)
OFF_SCREEN_STATE = 42        # uint8
OFF_DISPLAY_STATE = 59       # uint8
OFF_COMBAT_FLAGS = 60        # uint8 (WhereAreWe.MM1Memory.CombatFlags)
OFF_CAST_STATE = 67          # uint8
OFF_ENCOUNTER_STATE = 117    # uint8
OFF_INSIDE_OUTSIDE = 81      # uint8
OFF_LOCATION = 159           # 2 bytes: x (0..15), y (0..15)
OFF_FACING = 164             # uint8: 0=N, 1=E, 2=S, 3=W (or bitmask)
OFF_ACTIVE_EFFECTS = 252     # active party spell effects
OFF_MAP_APPEARANCE = 353     # 256 bytes (16x16 walls)
OFF_MAP_ATTRIBUTES = 609     # 256 bytes (16x16 cell attributes)
OFF_PARTY_INFO = 2659        # 6 * 128 bytes (MM1Character)
OFF_ARENKO_STARTED = 36327   # uint8, nonzero after Arenko Guire gives his quest
OFF_GONG_TONES = 36513       # 3 bytes: Clerics of the South gong tones [Loud, Sharp, Mellow]
OFF_TRIVIA_STARTED = 36679   # uint8, 1 once the Trivia Island fee is paid (or the branch pulled)
OFF_MAGIC_SQUARE = 36736     # 9 bytes, polyhedron settings in the Cave of Square Magic

MM1_CLASSES = ["없음", "기사", "성기사", "궁수", "성직자", "마법사", "도적"]
MM1_RACES = ["없음", "인간", "엘프", "드워프", "노움", "하프오크"]
MM1_ALIGNMENTS = ["없음", "선", "중립", "악"]
MM1_SEXES = ["없음", "남성", "여성"]

MM1_MAP_NAMES = [
    ("C-2 소피갈 마을", "C-2, Sorpigal"),
    ("B-3 포트스미스 마을", "B-3, Portsmith"),
    ("D-4 알가리 마을", "D-4, Algary"),
    ("E-1 더스크 마을", "E-1, Dusk"),
    ("B-1 에를리퀸 마을", "B-1, Erliquin"),
    ("C-2 소피갈 던전", "C-2, Sorpigal Dungeon"),
    ("C-2 미친 마법사의 동굴", "C-2, Crazed Wizard Cave"),
    ("B-3 포트스미스 던전", "B-3, Portsmith Dungeon"),
    ("B-1 에를리퀸 던전", "B-1, Erliquin Dungeon"),
    ("E-1 더스크 던전", "E-1, Dusk Dungeon"),
    ("B-3 코린 절벽의 동굴", "B-3, Caves at the Korin Bluffs"),
    ("C-4 화산", "C-4, Volcano"),
    ("D-3 사각 마법의 동굴", "D-3, Cave of Square Magic"),
    ("B-2 메두사의 소굴", "B-2, Medusa Lair"),
    ("A-1 지상", "A-1, Surface"),
    ("A-2 지상", "A-2, Surface"),
    ("A-3 지상", "A-3, Surface"),
    ("A-4 지상", "A-4, Surface"),
    ("B-1 지상", "B-1, Surface"),
    ("B-2 지상", "B-2, Surface"),
    ("B-3 지상", "B-3, Surface"),
    ("B-4 지상", "B-4, Surface"),
    ("C-1 지상", "C-1, Surface"),
    ("C-2 지상", "C-2, Surface"),
    ("C-3 지상", "C-3, Surface"),
    ("C-4 지상", "C-4, Surface"),
    ("D-1 지상", "D-1, Surface"),
    ("D-2 지상", "D-2, Surface"),
    ("D-3 지상", "D-3, Surface"),
    ("D-4 지상", "D-4, Surface"),
    ("E-1 지상", "E-1, Surface"),
    ("E-2 지상", "E-2, Surface"),
    ("E-3 지상", "E-3, Surface"),
    ("E-4 지상", "E-4, Surface"),
    ("A-1 둠 성", "A-1, Castle Doom"),
    ("B-1 블랙리지 북성", "B-1, Castle Blackridge North"),
    ("B-1 블랙리지 남성", "B-1, Castle Blackridge South"),
    ("B-1 고대 마법사의 소굴 1층", "B-1, Ancient Wizard Lair L1"),
    ("B-1 고대 마법사의 소굴 2층", "B-1, Ancient Wizard Lair L2"),
    ("B-2 전사의 요새 1층", "B-2, Warrior's Stronghold L1"),
    ("B-2 전사의 요새 2층", "B-2, Warrior's Stronghold L2"),
    ("B-3 마법의 숲 요새 1층", "B-3, Stronghold in Enchanted Forest L1"),
    ("B-3 마법의 숲 요새 2층", "B-3, Stronghold in Enchanted Forest L2"),
    ("B-3 화이트 울프 성", "B-3, Castle White Wolf"),
    ("E-1 드라가둔 성 1층", "E-1, Castle Dragadune L1"),
    ("E-1 드라가둔 성 2층", "E-1, Castle Dragadune L2"),
    ("E-1 드라가둔 성 3층", "E-1, Castle Dragadune L3"),
    ("E-1 드라가둔 성 4층", "E-1, Castle Dragadune L4"),
    ("영혼의 미궁", "Soul Maze"),
    ("E-3 알라마르 성", "E-3, Castle Alamar"),
    ("E-4 전설의 황금 전당 1층", "E-4, Fabled Building of Gold L1"),
    ("E-4 전설의 황금 전당 2층", "E-4, Fabled Building of Gold L2"),
    ("E-4 전설의 황금 전당 3층", "E-4, Fabled Building of Gold L3"),
    ("E-4 전설의 황금 전당 4층", "E-4, Fabled Building of Gold L4"),
    ("아스트랄 플레인", "Astral Plane"),
]


def decode_condition(cond_byte):
    if cond_byte == 0:
        return "정상"
    if cond_byte == 0xFF:
        return "소멸"
    if (cond_byte & 0xC0) == 0xC0:
        return "사망"
    if (cond_byte & 0xA0) == 0xA0:
        return "석화"
    flags = []
    if cond_byte & 0x40:
        flags.append("기절")
    if cond_byte & 0x20:
        flags.append("마비")
    if cond_byte & 0x10:
        flags.append("중독")
    if cond_byte & 0x08:
        flags.append("질병")
    if cond_byte & 0x04:
        flags.append("침묵")
    if cond_byte & 0x02:
        flags.append("실명")
    if cond_byte & 0x01:
        flags.append("수면")
    return "/".join(flags) if flags else f"상태({cond_byte})"


def is_char_incapacitated(ch):
    """True if character cannot act (Dead, Stone, Eradicated, Unconscious, Paralyzed, Asleep, or HP <= 0)."""
    if not ch:
        return False
    if ch.get("cur_hp", 1) <= 0:
        return True
    cond = ch.get("condition_raw", 0)
    if cond == 0xFF or (cond & 0xC0) == 0xC0 or (cond & 0xA0) == 0xA0:
        return True
    return bool(cond & (0x40 | 0x20 | 0x01))


def parse_character(rec):
    """Parse a 128-byte MM1Character record."""
    if len(rec) < 128:
        return None
    name = rec[:15].split(b"\x00")[0].decode("ascii", "replace").strip()
    if not name:
        return None
    sex_id = rec[16]
    align_id = rec[17]
    race_id = rec[19]
    cls_id = rec[20]
    exp = struct.unpack_from("<I", rec, 39)[0]
    cur_sp, max_sp = struct.unpack_from("<HH", rec, 43)
    gems = struct.unpack_from("<H", rec, 49)[0]
    cur_hp, max_hp = struct.unpack_from("<HH", rec, 51)
    gold = rec[57] | (rec[58] << 8) | (rec[59] << 16)
    return {
        "name": name,
        "sex": MM1_SEXES[sex_id] if sex_id < len(MM1_SEXES) else str(sex_id),
        "alignment": MM1_ALIGNMENTS[align_id] if align_id < len(MM1_ALIGNMENTS) else str(align_id),
        "race": MM1_RACES[race_id] if race_id < len(MM1_RACES) else str(race_id),
        "class": MM1_CLASSES[cls_id] if cls_id < len(MM1_CLASSES) else str(cls_id),
        "intellect": rec[21],
        "might": rec[23],
        "personality": rec[25],
        "endurance": rec[27],
        "speed": rec[29],
        "accuracy": rec[31],
        "luck": rec[33],
        "level": rec[35],
        "age": rec[37],
        "exp": exp,
        "cur_sp": cur_sp,
        "max_sp": max_sp,
        "spell_level": rec[48] if rec[48] else rec[47],
        "gems": gems,
        "cur_hp": cur_hp,
        "max_hp": max_hp,
        "gold": gold,
        "ac": rec[60],
        "food": rec[62],
        "condition": decode_condition(rec[63]),
        "condition_raw": rec[63],
        "equipped": list(rec[64:70]),
        "backpack": list(rec[70:76]),
        "quest_id": rec[109],
        # Offsets and bit meanings follow WhereAreWe's MM1Character quest fields.
        "courier_flags": rec[112],
        "prisoner_xp": rec[110],
        "prisoner_flags": rec[113],
        "beast_flags": rec[114],
        "sign": rec[116],
        "cleric_flags": rec[123],
        "astral_flags": rec[125],
        # Character flags 10, 8 and 9 correspond to the three quest chains (rewarded),
        # and rec[119], rec[117], rec[118] record completed objectives ready to turn in.
        "quest_masks": (rec[122], rec[120], rec[121]),
        "quest_completed_masks": (rec[119], rec[117], rec[118]),
    }


MM1_LORD_QUESTS = (
    ("아이언피스트 경", (
        "까마귀 숲의 요새 찾기", "킬번 경 찾기", "포트스미스(B-3)의 비밀 밝히기",
        "해적들의 비밀 만 찾기", "졸리 레이븐 호의 난파선 찾기",
        "해적 유령선 아나키스트 호 격파", "까마귀 숲의 요새 정복",
    )),
    ("인스펙트론 영주", (
        "전율의 숲에서 고대 유적 찾기", "블라이스 봉우리 방문 후 보고",
        "사막 상인의 물품 견본 가져오기", "더스크 지하(E-1)에서 오크자르의 성소 찾기",
        "드라가듄(E-1)의 전설의 샘 찾기", "루비의 수수께끼 풀기", "마법의 숲 요새(B-3) 정복",
    )),
    ("해커 영주", (
        "마늘 가져오기", "투구꽃 가져오기", "벨라돈나 가져오기",
        "메두사의 머리 가져오기", "와이번의 눈 가져오기",
        "드래곤의 이빨 가져오기", "오크림의 반지 가져오기",
    )),
)


# Items a lord quest asks for, by quest slot; the game checks the first character's backpack.
MM1_LORD_QUEST_ITEMS = {
    2: ((242, "사막 지도"),), 4: ((250, "해적 지도 A"), (251, "해적 지도 B")), 10: ((241, "선인장 꿀"),),
    15: ((175, "마늘"),), 16: ((176, "투구꽃"),), 17: ((177, "벨라돈나"),), 18: ((246, "메두사의 머리"),),
    19: ((245, "와이번의 눈"),), 20: ((244, "드래곤의 이빨"),), 21: ((247, "오크림의 반지"),),
}


def party_item_ids(party):
    return {i for member in party for i in member["equipped"] + member["backpack"]}


def visible_quest_sections(sections, show_all):
    """Without "show all", leave out finished quests and those that cannot be started yet."""
    if show_all:
        return sections
    kept = ({**sec, "items": [q for q in sec["items"] if q["status"] not in ("done", "idle")]} for sec in sections)
    return [sec for sec in kept if sec["items"]]


def lord_item_hint(member, party_items):
    items = MM1_LORD_QUEST_ITEMS.get(member["quest_id"])
    if not items:
        return ""
    left = [name for item, name in items if item not in party_items]
    if left:
        return f" · 필요: {', '.join(left)}"
    if all(item in member["backpack"] for item, _ in items):
        return " · 아이템 확보 · 이 캐릭터를 선두로 보고"
    return " · 아이템 확보 · 선두 캐릭터 배낭에 넣고 보고"


def lord_quest_log(member, party_items=frozenset()):
    active = "진행 중인 영주 의뢰가 없습니다."
    completed = []
    quest_id = member["quest_id"]
    if quest_id == 255:
        active = "알라마르 왕(가짜)의 의뢰 · 성직자 3-7 '퀘스트 제거'로 해제"
    elif quest_id > 21:
        active = f"미확인 의뢰 (번호 {quest_id})"
    completed_masks = member.get("quest_completed_masks", (0, 0, 0))
    for group, (lord, quests) in enumerate(MM1_LORD_QUESTS):
        mask = member["quest_masks"][group]
        comp_mask = completed_masks[group]
        for index, title in enumerate(quests):
            entry = f"{lord} · {title}"
            if quest_id == group * 7 + index + 1:
                hint = lord_item_hint(member, party_items)
                if (comp_mask & (1 << index)) and "필요:" not in hint:
                    active = entry + hint + " · 목표 달성 · 영주에게 보고"
                else:
                    active = entry + hint
            # Bit 7 survives after the lord restarts a completed chain.
            if mask & ((1 << index) | 0x80):
                completed.append(entry)
    return "\n".join([
        "진행 중", active, "",
        f"완료한 의뢰 ({len(completed)}/21)", *(completed or ["완료한 의뢰가 없습니다."]),
    ])


MM1_PRISONERS = ("드라가둔 성(E-1)", "둠 성(A-1)", "알라마르 성(E-3)", "화이트 울프 성(B-3)", "블랙리지 북성(B-1)", "블랙리지 남성(B-1)")
MM1_BEASTS = ((1, "거대 바다 야수"), (2, "전갈"), (4, "날개 달린 야수"), (8, "암흑 기수"))
MM1_CLERIC_STATS = ("체질", "신앙", "지능", "힘", "명중", "속도", "행운")
MM1_GONG_TONE_NAMES = ("큰 음색", "날카로운 음색", "부드러운 음색")
MM1_SIGNS = ("붉은 토락", "푸른 오그램", "초록 바가르", "노란 림라", "보라 사그란", "주황 울락", "검은 드레시디온", "흰 딜리튬")
MM1_INNER_SANCTUM_ITEMS = ((254, "고로스의 눈"), (236, "산호 열쇠"), (239, "황금 열쇠"), (253, "출입 카드"), (240, "다이아몬드 열쇠"))
MM1_SANCTUM_ENTRY_ITEMS = ((236, "산호 열쇠"), (239, "황금 열쇠"), (240, "다이아몬드 열쇠"), (253, "출입 카드"))


def courier_objective(flags, astral, sign, party_items=frozenset()):
    if astral & 0x80:
        return "내부 성소 전송 완료 · 게임 클리어"
    if astral & 0x1F == 0x1F:
        need = []
        if not (astral & 0x40):
            need.append("셸템 폭로")
        if party_items and 253 not in party_items:
            need.append("출입 카드")
        tail = f" ({', '.join(need)} 필요)" if need else " · 내부 성소 진입"
        return f"아스트랄 프로젝터 5곳 방문 완료{tail}"
    if astral & 0x1F or (astral & 0x40) or flags & 0x80:
        seen = bin(astral & 0x1F).count("1")
        sheltem = " · 셸템 폭로 완료" if (astral & 0x40) else ""
        tail = f" · 별자리: {MM1_SIGNS[sign & 7]}" if sign else " · C-2 점술가에서 별자리 확인"
        if party_items:
            check_items = MM1_SANCTUM_ENTRY_ITEMS if (astral & 0x40) else MM1_INNER_SANCTUM_ITEMS
            missing = [name for item, name in check_items if item not in party_items]
            tail += f" · 핵심 아이템 미확보: {', '.join(missing)}" if missing else " · 핵심 아이템 확보"
        return f"아스트랄 프로젝터 방문 ({seen}/5){sheltem}{tail}"
    if flags & 0x40:
        return "전사의 요새(B-2) 개 석상 비밀 밝히기"
    if flags & 0x20:
        return "루비 호루라기로 전사의 요새(B-2) 들어가기"
    if flags & 0x18 == 0x18:
        return "두 형제의 단서를 조합해 루비 호루라기 찾기"
    if flags & 0x10:
        return "알가리(D-4)에서 좀의 단서 찾기"
    if flags & 0x08:
        return "포트스미스(B-3)에서 잠의 단서 찾기"
    if flags & 0x04:
        return "포트스미스(B-3)와 알가리(D-4)에서 두 형제 찾기"
    if flags & 0x02:
        return "더스크(E-1)의 텔고란에게 양피지 두루마리 전달"
    return "에를리퀸(B-1)의 마법사 아가르에게 양피지 두루마리 전달"


def prisoner_log(flags, xp=0):
    if flags & 0x80:
        return "완료 · 심판의 저울에 다시 도전 가능"
    left = [name for bit, name in enumerate(MM1_PRISONERS) if not flags & (2 << bit)]
    treated = 6 - len(left)
    good = xp // 32
    bad = max(0, treated - good)
    bad_str = f" · 부적절 {bad}/6" if bad > 0 else ""
    return (f"성의 죄수 처우 ({treated}/6) · 올바른 처우 {good}/6{bad_str}"
            f" · 남은 곳: {', '.join(left) or '없음'} → 심판의 저울")


def beast_log(flags):
    left = [name for bit, name in MM1_BEASTS if not flags & bit]
    if left:
        return f"거대 야수 처치 ({4 - len(left)}/4) · 남은 야수: {', '.join(left)}"
    return "행운의 바퀴 돌리기 (반복 가능)"


def cleric_log(flags, gong_tones=b""):
    if (flags & 0x7F) == 0x7F:
        return "능력치 +4 장소 사용 (7/7) · 완료"
    if not flags & 0x80:
        if gong_tones and len(gong_tones) >= 3 and any(gong_tones[:3]):
            heard = [name for b, name in zip(gong_tones[:3], MM1_GONG_TONE_NAMES) if b]
            left = [name for b, name in zip(gong_tones[:3], MM1_GONG_TONE_NAMES) if not b]
            if left:
                return f"자격 시험 진행 중 ({len(heard)}/3) · 남은 음색: {', '.join(left)} → 징 울린 뒤 보고"
            return "자격 시험 진행 중 (3/3) · 세 음색 모두 청취 · 징 울린 뒤 남쪽 성직자에게 보고"
        return "자격 시험 진행 중 · 세 음색을 듣고 징 울린 뒤 보고"
    left = [name for bit, name in enumerate(MM1_CLERIC_STATS) if not flags & (1 << bit)]
    return f"능력치 +4 장소 사용 ({7 - len(left)}/7) · 남은 능력치: {', '.join(left) or '없음'}"


# Raw map bytes and squares from WhereAreWe MM1Locations; bit 0x80 clears once a square's event is done.
MM1_ARENKO_MAP, MM1_ARENKO_SQUARE = 56, (0, 2)
MM1_ARENKO_TREES = [(x, y) for x in (0, 2, 4) for y in range(5, 16, 2)] + [(6, 15)]
MM1_CRAZED_MAP, MM1_CRAZED_SQUARE = 12, (1, 15)
MM1_CRAZED_ENCOUNTERS = ((0, 12), (10, 11), (7, 10), (6, 9), (4, 8), (6, 7), (10, 6),
                         (9, 5), (15, 4), (14, 3), (3, 2), (11, 1), (14, 0))

MM1_ERLIQUIN_MAP = 8
MM1_ERLIQUIN_TREASURE = ((7, 15), (15, 15), (2, 14), (3, 14), (12, 14), (13, 14), (5, 13), (8, 13),
                         (9, 13), (11, 12), (3, 7), (5, 7), (7, 7), (9, 7), (11, 7), (13, 7), (15, 6),
                         (1, 2), (2, 2), (7, 2), (8, 2), (1, 1), (2, 1), (7, 1), (8, 1), (14, 1))
MM1_SQUARE_MAP = 24
MM1_TRIVIA_MAP = 42
MM1_CLERIC_GONG_MAP = 94
MM1_REJUVENATE_DEFAULT_AGE = 45
MM1_TRIVIA_ANSWERS = ((8, 0), (9, 0), (6, 0), (8, 1), (7, 0))
# Polyhedron N is solved when its byte reads 0xB0+N; MAGIC_SQUARE_ORDER[N-1] is its byte index.
MM1_MAGIC_SQUARE_ORDER = (8, 1, 0, 7, 2, 5, 6, 3, 4)

# 1-based item ids as stored in character inventory bytes (WhereAreWe CurrentPartyHasItem).
MM1_OG_IDOLS = ((248, "흑여왕 우상"), (249, "백여왕 우상"))
MM1_MISC_ITEMS = ((243, "레이저 블래스터"), (252, "썬드라늄"), (171, "밧줄과 갈고리"),
                  (183, "기절 회복약"), (191, "쓰레기 자루"), (200, "언데드 부적"))
MM1_KEY_ITEMS = ((240, "다이아몬드 열쇠"), (237, "청동 열쇠"), (238, "은 열쇠"), (235, "수정 열쇠"),
                 (239, "황금 열쇠"), (236, "산호 열쇠"), (233, "왕의 통행증"),
                 (234, "상인의 통행증"), (242, "사막 지도"))


def item_quest_log(party):
    """Party-wide steps judged by items anyone in the party carries."""
    owned = party_item_ids(party)
    sections = []
    idols = [name for item, name in MM1_OG_IDOLS if item in owned]
    if idols:
        line = ("두 우상을 모았음 · 오그의 질문에 답하기" if len(idols) == 2
                else f"여왕 우상 모으기 (1/2) · 가진 것: {idols[0]}")
        sections.append(f"오그 · 여왕 우상\n{line}")
    keys = [name for item, name in MM1_KEY_ITEMS if item in owned]
    if keys:
        left = [name for item, name in MM1_KEY_ITEMS if item not in owned]
        line = f"열쇠·통행증 모으기 ({len(keys)}/9)" + (f" · 없는 것: {', '.join(left)}" if left else " · 완료")
        sections.append(f"열쇠와 통행증\n{line}")
    misc = [name for item, name in MM1_MISC_ITEMS if item in owned]
    if misc:
        left = [name for item, name in MM1_MISC_ITEMS if item not in owned]
        line = f"기타 퀘스트 아이템 ({len(misc)}/6) · 가진 것: {', '.join(misc)}"
        if left:
            line += f" · 없는 것: {', '.join(left)}"
        sections.append(f"기타 퀘스트 아이템\n{line}")
    return sections


def map_quest_log(snap):
    """Party-wide quests: carried items, plus map progress that only exists while on that map."""
    attrs = snap.get("live_attributes") or b""
    raw = snap.get("raw_map_index")
    done = lambda sq: len(attrs) == 256 and not attrs[sq[1] * 16 + sq[0]] & 0x80
    sections = item_quest_log(snap.get("party") or [])
    if raw == MM1_ARENKO_MAP and snap.get("arenko_started"):
        if done(MM1_ARENKO_SQUARE):
            line = "보상 받음 · 다시 수락 가능"
        else:
            climbed = sum(map(done, MM1_ARENKO_TREES))
            line = f"숲의 나무 오르기 ({climbed}/19)" if climbed < 19 else "아렌코 가이어에게 돌아가기"
        sections.append(f"아렌코 가이어 · 나무 오르기 의뢰\n{line}")
    if raw == MM1_CRAZED_MAP:
        fought = sum(map(done, MM1_CRAZED_ENCOUNTERS))
        if done(MM1_CRAZED_SQUARE):
            line = "완료"
        elif fought < 13:
            line = f"동굴의 적 13무리 처치 ({fought}/13)"
        else:
            line = "미친 마법사에게 돌아가기"
        sections.append(f"미친 마법사 · 동굴 의뢰\n{line}")
    if raw == MM1_ERLIQUIN_MAP:
        stolen = sum(map(done, MM1_ERLIQUIN_TREASURE))
        line = f"마을 보물 훔치기 ({stolen}/26)" if stolen < 26 else "완료"
        sections.append(f"에를리퀸 · 마을 보물\n{line}")
    if raw == MM1_TRIVIA_MAP:
        answered = sum(map(done, MM1_TRIVIA_ANSWERS))
        if not snap.get("trivia_started") and not answered:
            line = "입장료 500골드를 내거나 나뭇가지를 당겨 시작"
        else:
            line = f"질문 5개 맞히기 ({answered}/5)" if answered < 5 else "완료 · 보석 250개"
        sections.append(f"트리비아 섬\n{line}")
    if raw == MM1_SQUARE_MAP:
        square = snap.get("magic_square") or bytes(9)
        left = [str(n) for n, i in enumerate(MM1_MAGIC_SQUARE_ORDER, 1) if square[i] != 0xB0 + n]
        # shortcut: the platinum lever leaves no flag WhereAreWe knows, so 9/9 stops at "pull it".
        line = (f"다면체 맞추기 ({9 - len(left)}/9) · 남은 다면체: {', '.join(left)}"
                if left else "백금 레버 당기기")
        sections.append(f"사각 마법의 동굴 · 마방진\n{line}")
    return sections


def character_quest_log(member, party_sections=(), party_items=frozenset(), gong_tones=b""):
    """MM1 stores every quest flag per character, so each member gets its own log."""
    sections = list(party_sections)
    flags, astral = member["courier_flags"], member["astral_flags"]
    if flags or astral:
        sections.append(f"소피갈 던전 · 전령 의뢰\n{courier_objective(flags, astral, member['sign'], party_items)}")
    sections.append(f"영주 의뢰\n{lord_quest_log(member, party_items)}")
    if member["prisoner_flags"]:
        sections.append(f"마법사 라날루 · 죄수 의뢰\n"
                        f"{prisoner_log(member['prisoner_flags'], member['prisoner_xp'])}")
    if member["cleric_flags"] or (gong_tones and any(gong_tones[:3])):
        sections.append(f"남쪽 성직자 · 능력치 의뢰\n{cleric_log(member['cleric_flags'], gong_tones)}")
    if member["beast_flags"]:
        sections.append(f"행운의 바퀴\n{beast_log(member['beast_flags'])}")
    if member["age"] >= 19:
        sections.append(f"시간이 잊은 땅 · 회춘\n나이 {member['age']} · 모래시계를 돌리면 최대 20살 젊어짐")
    return "\n\n".join(sections)


def _qitem(name, status, badge, detail):
    return {"name": name, "status": status, "badge": badge, "detail": detail}


def build_quest_sections(member, snap=None, party_items=frozenset(), show_all=False):
    """Build Option A 4-category structured quest log for a character."""
    sections = []
    flags = member["courier_flags"]
    astral = member["astral_flags"]
    sign = member["sign"]

    # 1. ★ 메인 퀘스트
    main_items = []
    if flags == 0 and astral == 0:
        main_items.append(_qitem("1부 · 전령과 개 석상", "ready", "시작 가능", "소피갈 던전(C-2)에서 전령 의뢰 수락"))
    elif not (flags & 0x80) and astral == 0:
        main_items.append(_qitem("1부 · 전령과 개 석상", "active", "진행", courier_objective(flags, 0, 0, party_items)))
    else:
        main_items.append(_qitem("1부 · 전령과 개 석상", "done", "완료", "전사의 요새(B-2) 개 석상 비밀 해금"))

    # 2부: 가짜 알라마르(셸템) 폭로 (astral & 0x40 == EnteredSheltem)
    sheltem_done = bool(astral & (0x40 | 0x80))
    if (flags & 0x80) or astral != 0 or 254 in party_items or show_all:
        if sheltem_done:
            main_items.append(_qitem("2부 · 가짜 알라마르(셸템) 폭로", "done", "완료", "알라마르 성(E-3)에서 가짜 왕(셸템)의 정체 폭로 완료"))
        elif 254 in party_items:
            main_items.append(_qitem("2부 · 가짜 알라마르(셸템) 폭로", "ready", "보고", "고로스의 눈 확보 · 알라마르 성(E-3)에서 가짜 왕 대면"))
        elif (flags & 0x80) or astral != 0:
            main_items.append(_qitem("2부 · 가짜 알라마르(셸템) 폭로", "active", "진행", "둠 성(A-1)에서 진짜 알라마르 왕 구출(고로스의 눈) → 알라마르 성(E-3)"))
        else:
            main_items.append(_qitem("2부 · 가짜 알라마르(셸템) 폭로", "idle", "미시작", "둠 성(A-1)에서 고로스의 눈 획득 → 알라마르 성(E-3) 가짜 왕 폭로"))

    # 3부: 아스트랄 플레인과 내부 성소 (astral & 0x1F == 프로젝터 5곳, astral & 0x80 == FinishedGame)
    if (flags & 0x80) or astral != 0 or sign != 0 or 253 in party_items or show_all:
        if not ((flags & 0x80) or astral != 0 or sign != 0 or 253 in party_items):
            main_items.append(_qitem("3부 · 아스트랄 플레인과 내부 성소", "idle", "미시작", "1·2부 진행 후 아스트랄 프로젝터 5곳 방문 → 내부 성소"))
        elif astral & 0x80:
            main_items.append(_qitem("3부 · 아스트랄 플레인과 내부 성소", "done", "완료", "내부 성소 데이터 수호자 전송 완료 · 게임 클리어"))
        elif (astral & 0x1F) == 0x1F:
            need = []
            if not sheltem_done:
                need.append("2부(셸템 폭로)")
            if party_items and 253 not in party_items:
                need.append("출입 카드")
            if need:
                main_items.append(_qitem("3부 · 아스트랄 플레인과 내부 성소", "active", "진행", f"아스트랄 프로젝터 5/5 완료 · {', '.join(need)} 후 내부 성소 진입"))
            else:
                main_items.append(_qitem("3부 · 아스트랄 플레인과 내부 성소", "ready", "진입", "아스트랄 프로젝터 5/5 · 셸템 폭로 완료 → 내부 성소 진입"))
        else:
            seen = bin(astral & 0x1F).count("1")
            sign_str = f"별자리: {MM1_SIGNS[sign & 7]}" if sign else "C-2 점술가에서 별자리 확인"
            detail = f"아스트랄 프로젝터 {seen}/5 · {sign_str}"
            missing = [name for item, name in MM1_SANCTUM_ENTRY_ITEMS if item not in party_items]
            if party_items:
                detail += f" · 미확보: {', '.join(missing)}" if missing else " · 진입 열쇠·출입 카드 확보"
            main_items.append(_qitem("3부 · 아스트랄 플레인과 내부 성소", "active", "진행", detail))

    sections.append({"key": "main", "title": "★ 메인 퀘스트", "summary": "", "items": main_items})

    # 2. ⚔ 영주 의뢰
    lord_counts = [
        sum(1 for idx in range(7) if member["quest_masks"][g] & ((1 << idx) | 0x80))
        for g in range(3)
    ]
    total_done = sum(lord_counts)
    lord_items = []
    quest_id = member["quest_id"]
    if quest_id == 255:
        lord_items.append(_qitem("알라마르 왕(가짜)의 의뢰", "warn", "해제", "성직자 3-7 '퀘스트 제거'로 해제 필요"))
    elif 1 <= quest_id <= 21:
        group = (quest_id - 1) // 7
        index = (quest_id - 1) % 7
        lord, quests = MM1_LORD_QUESTS[group]
        title = quests[index]
        hint = lord_item_hint(member, party_items)
        comp_mask = member.get("quest_completed_masks", (0, 0, 0))[group]
        is_comp = bool(comp_mask & (1 << index))
        item_ready = "아이템 확보" in hint
        if (is_comp and "필요:" not in hint) or item_ready:
            tail = " · 목표 달성 · 영주에게 보고" if (is_comp and not item_ready) else ""
            lord_items.append(_qitem(f"{lord} ({index + 1}/7)", "ready", "보고", f"{title}{hint}{tail}"))
        else:
            lord_items.append(_qitem(f"{lord} ({index + 1}/7)", "active", "진행", f"{title}{hint}"))
    elif quest_id > 21:
        lord_items.append(_qitem(f"미확인 의뢰 ({quest_id})", "warn", "확인", "알 수 없는 영주 의뢰 번호"))

    if not show_all:
        lord_items.append(_qitem(
            "영주별 진행률",
            "done" if total_done == 21 else "info",
            "완료" if total_done == 21 else "요약",
            f"아이언피스트 {lord_counts[0]}/7 · 인스펙트론 {lord_counts[1]}/7 · 해커 {lord_counts[2]}/7",
        ))
    else:
        for g, (lord, quests) in enumerate(MM1_LORD_QUESTS):
            mask = member["quest_masks"][g]
            done_titles = [t for idx, t in enumerate(quests) if mask & ((1 << idx) | 0x80)]
            cnt = len(done_titles)
            st = "done" if cnt == 7 else ("active" if cnt > 0 else "idle")
            bd = "완료" if cnt == 7 else f"{cnt}/7"
            det = ", ".join(done_titles) if done_titles else "완료한 의뢰 없음"
            lord_items.append(_qitem(lord, st, bd, det))

    sections.append({"key": "lord", "title": "⚔ 영주 의뢰", "summary": f"완료 {total_done}/21", "items": lord_items})

    # 3. ◆ 사이드 퀘스트
    side_items = []
    p_flags = member["prisoner_flags"]
    if p_flags & 0x80:
        side_items.append(_qitem("마법사 라날루 · 죄수 처우", "done", "완료", "완료 · 심판의 저울에 다시 도전 가능"))
    elif p_flags:
        left = [name for bit, name in enumerate(MM1_PRISONERS) if not p_flags & (2 << bit)]
        treated = 6 - len(left)
        good = member["prisoner_xp"] // 32
        bad = max(0, treated - good)
        bad_str = f", 부적절 {bad}/6" if bad > 0 else ""
        if not left:
            side_items.append(_qitem("마법사 라날루 · 죄수 처우", "ready", "보고", f"6/6 처우 완료 (올바름 {good}/6{bad_str}) · 심판의 저울로 이동"))
        else:
            side_items.append(_qitem("마법사 라날루 · 죄수 처우", "active", "진행", f"{treated}/6 (올바름 {good}/6{bad_str}) · 남음: {', '.join(left)}"))
    elif show_all:
        side_items.append(_qitem("마법사 라날루 · 죄수 처우", "idle", "미시작", "6개 성의 죄수 처우 → 심판의 저울"))

    raw = snap.get("raw_map_index") if snap else None
    gong = (snap.get("gong_tones") or b"") if (snap and raw == MM1_CLERIC_GONG_MAP) else b""
    c_flags = member["cleric_flags"]
    if (c_flags & 0x7F) == 0x7F:
        side_items.append(_qitem("남쪽 성직자 · 능력치 +4", "done", "완료", "능력치 +4 장소 7/7 모두 사용 완료"))
    elif c_flags & 0x80:
        left = [name for bit, name in enumerate(MM1_CLERIC_STATS) if not c_flags & (1 << bit)]
        side_items.append(_qitem("남쪽 성직자 · 능력치 +4", "active", "진행", f"능력치 +4 사용 ({7 - len(left)}/7) · 남음: {', '.join(left)}"))
    elif c_flags or (len(gong) >= 3 and any(gong[:3])):
        if len(gong) >= 3 and any(gong[:3]):
            heard = [n for b, n in zip(gong[:3], MM1_GONG_TONE_NAMES) if b]
            left = [n for b, n in zip(gong[:3], MM1_GONG_TONE_NAMES) if not b]
            if not left:
                side_items.append(_qitem("남쪽 성직자 · 능력치 +4", "ready", "보고", "세 음색 모두 청취 (3/3) · 징 울린 뒤 남쪽 성직자에게 보고"))
            else:
                side_items.append(_qitem("남쪽 성직자 · 능력치 +4", "active", "진행", f"자격 시험 ({len(heard)}/3) · 남은 음색: {', '.join(left)}"))
        else:
            side_items.append(_qitem("남쪽 성직자 · 능력치 +4", "active", "진행", "자격 시험 진행 중 · 세 음색을 듣고 징 울린 뒤 보고"))
    elif show_all:
        side_items.append(_qitem("남쪽 성직자 · 능력치 +4", "idle", "미시작", "드라가둔 성 4층(E-1) 세 음색·징 → 능력치 +4 해금"))

    b_flags = member["beast_flags"]
    if (b_flags & 0x0F) == 0x0F:
        side_items.append(_qitem("행운의 바퀴 · 거대 야수", "ready", "완료", "거대 야수 4/4 처치 · 행운의 바퀴 돌리기 (반복 가능)"))
    elif b_flags:
        left = [name for bit, name in MM1_BEASTS if not b_flags & bit]
        side_items.append(_qitem("행운의 바퀴 · 거대 야수", "active", "진행", f"거대 야수 처치 ({4 - len(left)}/4) · 남음: {', '.join(left)}"))
    elif show_all:
        side_items.append(_qitem("행운의 바퀴 · 거대 야수", "idle", "미시작", "거대 야수 4종 처치 → 행운의 바퀴"))

    # Current-map local events
    attrs = (snap.get("live_attributes") or b"") if snap else b""
    done = lambda sq: len(attrs) == 256 and not (attrs[sq[1] * 16 + sq[0]] & 0x80)
    if raw == MM1_ARENKO_MAP and snap.get("arenko_started"):
        if done(MM1_ARENKO_SQUARE):
            side_items.append(_qitem("아렌코 가이어 · 나무 오르기 (D-3 지상)", "done", "완료", "보상 받음 · 다시 수락 가능"))
        else:
            climbed = sum(map(done, MM1_ARENKO_TREES))
            if climbed < 19:
                side_items.append(_qitem("아렌코 가이어 · 나무 오르기 (D-3 지상)", "active", "진행", f"숲의 나무 오르기 ({climbed}/19)"))
            else:
                side_items.append(_qitem("아렌코 가이어 · 나무 오르기 (D-3 지상)", "ready", "보고", "나무 19/19 완료 · 아렌코 가이어에게 보고"))
    elif show_all:
        side_items.append(_qitem("아렌코 가이어 · 나무 오르기 (D-3 지상)", "idle", "지역", "해당 맵 진입 시 진행도 표시"))

    if raw == MM1_CRAZED_MAP:
        fought = sum(map(done, MM1_CRAZED_ENCOUNTERS))
        if done(MM1_CRAZED_SQUARE):
            side_items.append(_qitem("미친 마법사의 동굴 (C-2)", "done", "완료", "보상 수령 완료"))
        elif fought < 13:
            side_items.append(_qitem("미친 마법사의 동굴 (C-2)", "active", "진행", f"동굴의 적 13무리 처치 ({fought}/13)"))
        else:
            side_items.append(_qitem("미친 마법사의 동굴 (C-2)", "ready", "보고", "동굴 적 13/13 처치 · 미친 마법사에게 보고"))
    elif show_all:
        side_items.append(_qitem("미친 마법사의 동굴 (C-2)", "idle", "지역", "해당 맵 진입 시 진행도 표시"))

    if raw == MM1_ERLIQUIN_MAP:
        stolen = sum(map(done, MM1_ERLIQUIN_TREASURE))
        if stolen < 26:
            side_items.append(_qitem("에를리퀸 · 마을 보물 (B-1)", "active", "진행", f"마을 보물 훔치기 ({stolen}/26)"))
        else:
            side_items.append(_qitem("에를리퀸 · 마을 보물 (B-1)", "done", "완료", "마을 보물 26/26 회수 완료"))
    elif show_all:
        side_items.append(_qitem("에를리퀸 · 마을 보물 (B-1)", "idle", "지역", "해당 맵 진입 시 진행도 표시"))

    if raw == MM1_SQUARE_MAP:
        square = snap.get("magic_square") or bytes(9)
        left = [str(n) for n, i in enumerate(MM1_MAGIC_SQUARE_ORDER, 1) if square[i] != 0xB0 + n]
        if left:
            side_items.append(_qitem("사각 마법의 동굴 · 마방진 (D-3)", "active", "진행", f"다면체 맞추기 ({9 - len(left)}/9) · 남음: {', '.join(left)}"))
        else:
            side_items.append(_qitem("사각 마법의 동굴 · 마방진 (D-3)", "ready", "보고", "다면체 9/9 맞춤 · 백금 레버 당기기"))
    elif show_all:
        side_items.append(_qitem("사각 마법의 동굴 · 마방진 (D-3)", "idle", "지역", "해당 맵 진입 시 진행도 표시"))

    if raw == MM1_TRIVIA_MAP:
        answered = sum(map(done, MM1_TRIVIA_ANSWERS))
        if answered >= 5:
            side_items.append(_qitem("트리비아 섬 (B-4 지상)", "done", "완료", "퀴즈 5/5 완료 · 보석 250개"))
        elif not snap.get("trivia_started") and not answered:
            side_items.append(_qitem("트리비아 섬 (B-4 지상)", "ready", "시작 가능", "입장료 500골드를 내거나 나뭇가지를 당겨 시작"))
        else:
            side_items.append(_qitem("트리비아 섬 (B-4 지상)", "active", "진행", f"질문 5개 맞히기 ({answered}/5)"))
    elif show_all:
        side_items.append(_qitem("트리비아 섬 (B-4 지상)", "idle", "지역", "해당 맵 진입 시 진행도 표시"))

    if member["age"] >= MM1_REJUVENATE_DEFAULT_AGE or (show_all and member["age"] >= 19):
        st = "active" if member["age"] >= MM1_REJUVENATE_DEFAULT_AGE else "idle"
        side_items.append(_qitem("시간이 잊은 땅 · 회춘", st, "참고", f"현재 나이 {member['age']}세 · 모래시계를 돌리면 최대 20세 회춘"))

    if side_items:
        sections.append({"key": "side", "title": "◆ 사이드 퀘스트", "summary": f"{len(side_items)}건", "items": side_items})

    # 4. 🔑 수집품 (파티 공용)
    collect_items = []
    keys = [name for item, name in MM1_KEY_ITEMS if item in party_items]
    if keys or show_all:
        left = [name for item, name in MM1_KEY_ITEMS if item not in party_items]
        st = "done" if len(keys) == 9 else ("active" if keys else "idle")
        if keys:
            det = f"보유: {', '.join(keys)}"
            if left and (show_all or len(keys) >= 5):
                det += f" · 미보유: {', '.join(left)}"
        else:
            det = "미보유 (9종)"
        collect_items.append(_qitem("열쇠 · 통행증", st, f"{len(keys)}/9", det))

    idols = [name for item, name in MM1_OG_IDOLS if item in party_items]
    if idols or show_all:
        if len(idols) == 2:
            collect_items.append(_qitem("오그 · 여왕 우상", "ready", "보고", "흑·백 여왕 우상 확보 · 오그의 질문에 답하기"))
        elif len(idols) == 1:
            collect_items.append(_qitem("오그 · 여왕 우상", "active", "1/2", f"보유: {idols[0]}"))
        else:
            collect_items.append(_qitem("오그 · 여왕 우상", "idle", "0/2", "흑여왕 우상 · 백여왕 우상 미보유"))

    misc = [name for item, name in MM1_MISC_ITEMS if item in party_items]
    if misc or show_all:
        left = [name for item, name in MM1_MISC_ITEMS if item not in party_items]
        st = "done" if len(misc) == 6 else ("active" if misc else "idle")
        if misc:
            det = f"보유: {', '.join(misc)}"
            if left and show_all:
                det += f" · 미보유: {', '.join(left)}"
        else:
            det = "미보유 (6종)"
        collect_items.append(_qitem("기타 퀘스트 아이템", st, f"{len(misc)}/6", det))

    if collect_items:
        sections.append({"key": "collect", "title": "🔑 수집품 (파티 공용)", "summary": "", "items": collect_items})

    return sections


# MM1MapBehavior bit flags (second 256 bytes of each map in MAZEDATA.DTA)
BEHAV_WEST_SOLID = 0x01
BEHAV_ANTI_MAGIC = 0x02
BEHAV_SOUTH_SOLID = 0x04
BEHAV_DANGEROUS = 0x08
BEHAV_EAST_SOLID = 0x10
BEHAV_DARK = 0x20
BEHAV_NORTH_SOLID = 0x40
BEHAV_ENCOUNTER = 0x80

# These maps select WALLPIX entries 6 or 15 for appearance value 3.
# Both entries are grates. Other maps use different artwork for the same value.
_MM1_GRATE_MAPS = frozenset((*range(5, 13), *range(37, 43), 46, 47, *range(50, 55)))


def decode_wall_byte(b):
    """Return the four directional appearances, which select artwork per map."""
    return (
        (b >> 6) & 3,
        (b >> 4) & 3,
        (b >> 2) & 3,
        b & 3,
    )


def classify_wall(app_val, is_solid):
    """Classify an MM1 edge from Appearance (0..3) and Behavior solid bit."""
    if app_val == 0:
        return "invisible" if is_solid else "open"
    if app_val == 2:
        return "locked_door" if is_solid else "door"
    # app_val in (1, 3): 1=plain wall, 3=torch-decorated wall
    return "wall" if is_solid else "secret"


def decode_cell_walls(app_byte, behav_byte, map_index=None):
    """Return {'N', 'E', 'S', 'W'} wall types using Appearance + Behavior solid bits."""
    grate_map = map_index in _MM1_GRATE_MAPS
    walls = {}
    for side, appearance, solid_bit in zip(
        "NESW", decode_wall_byte(app_byte),
        (BEHAV_NORTH_SOLID, BEHAV_EAST_SOLID, BEHAV_SOUTH_SOLID, BEHAV_WEST_SOLID),
    ):
        solid = bool(behav_byte & solid_bit)
        if grate_map and appearance == 3:
            walls[side] = "grate" if solid else "passable_grate"
        else:
            walls[side] = classify_wall(appearance, solid)
    return walls


_DIR_DELTAS = {0: (0, 1), 1: (1, 0), 2: (0, -1), 3: (-1, 0)}
_DIR_APP_IDX = {0: 0, 1: 1, 2: 2, 3: 3}


def _edge_blocks_sight(mdata, cx, cy, direction):
    """True if sight cannot pass from (cx, cy) one step in `direction` (0=N,1=E,2=S,3=W)."""
    dx, dy = _DIR_DELTAS[direction]
    nx, ny = cx + dx, cy + dy
    if not (0 <= nx < 16 and 0 <= ny < 16):
        return True
    app = mdata["appearance"]
    c_walls = decode_wall_byte(app[cy * 16 + cx])
    if c_walls[_DIR_APP_IDX[direction]] != 0:
        return True
    n_walls = decode_wall_byte(app[ny * 16 + nx])
    opp = (direction + 2) % 4
    if n_walls[_DIR_APP_IDX[opp]] != 0:
        return True
    return False


def compute_visible_tiles(mdata, x, y, facing, max_dist=3):
    """Compute wall-blocked visible (x, y) coordinates from party position & facing."""
    if not (0 <= x < 16 and 0 <= y < 16):
        return set()
    vis = {(x, y)}
    if not mdata:
        return vis

    attr = mdata["attributes"]
    if facing not in (0, 1, 2, 3):
        for d, (dx, dy) in _DIR_DELTAS.items():
            if not _edge_blocks_sight(mdata, x, y, d):
                vis.add((x + dx, y + dy))
        return vis

    dist_limit = 1 if (attr[y * 16 + x] & BEHAV_DARK) else max_dist
    cx, cy = x, y
    left_d = (facing - 1) % 4
    right_d = (facing + 1) % 4

    for step in range(dist_limit + 1):
        vis.add((cx, cy))
        for sd in (left_d, right_d):
            if not _edge_blocks_sight(mdata, cx, cy, sd):
                sdx, sdy = _DIR_DELTAS[sd]
                vis.add((cx + sdx, cy + sdy))
        if step == dist_limit or _edge_blocks_sight(mdata, cx, cy, facing):
            break
        dx, dy = _DIR_DELTAS[facing]
        cx, cy = cx + dx, cy + dy
        vis.add((cx, cy))
        if attr[cy * 16 + cx] & BEHAV_DARK:
            break

    return vis


def read_mm1_mazedata(mm1_dir):
    """Parse all 55 maps (512 bytes each) from MAZEDATA.DTA."""
    path = os.path.join(mm1_dir, "MAZEDATA.DTA")
    if not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        data = f.read()

    maps = []
    count = len(data) // 512
    for idx in range(count):
        block = data[idx * 512 : (idx + 1) * 512]
        app = block[:256]
        attr = block[256:512]
        name_ko, name_en = (
            MM1_MAP_NAMES[idx]
            if idx < len(MM1_MAP_NAMES)
            else (f"지역 {idx}", f"Map {idx}")
        )
        maps.append(
            {
                "index": idx,
                "name_ko": name_ko,
                "name_en": name_en,
                "appearance": app,
                "attributes": attr,
            }
        )
    return maps


def usable_by_text(usable_mask):
    """Format MM1UsableByFlags into concise Korean class/alignment string."""
    classes = [
        (0x20, "기"),  # Knight
        (0x10, "성"),  # Paladin
        (0x08, "궁"),  # Archer
        (0x04, "사"),  # Cleric
        (0x02, "마"),  # Sorcerer
        (0x01, "도"),  # Robber
    ]
    cls_str = "".join(lbl for bit, lbl in classes if usable_mask & bit)
    if (usable_mask & 0x3F) == 0x3F:
        cls_str = "전직업"
    elif not cls_str:
        cls_str = "-"
    al = []
    if usable_mask & 0x80:
        al.append("선")
    if usable_mask & 0x40:
        al.append("악")
    if len(al) == 2:
        al_str = ""
    elif len(al) == 1:
        al_str = f" ({al[0]})"
    else:
        al_str = " (중립)" if (usable_mask & 0x3F) else ""
    return cls_str + al_str


def read_mm1_items(mm1_dir):
    """Parse 256 item records (24 bytes each) from MM.EXE @0x19B2A."""
    exe_path = os.path.join(mm1_dir, "MM.EXE")
    if not os.path.exists(exe_path):
        return []
    with open(exe_path, "rb") as f:
        data = f.read()

    base = 0x19B2A
    if len(data) < base + 256 * 24:
        return []

    items = []
    for idx in range(256):
        rec = data[base + idx * 24 : base + (idx + 1) * 24]
        name = rec[:14].decode("ascii", "replace").rstrip()
        disablement = rec[14]
        usable = (~disablement) & 0xFF
        equip_attr = rec[15]
        equip_bonus = rec[16]
        use_attr = rec[17]
        use_bonus = rec[18]
        charges = rec[19]
        cost = struct.unpack(">H", rec[20:22])[0]
        damage = rec[22]
        extra = rec[23]  # Armor/shield AC or weapon bonus, depending on the item category.
        items.append(
            {
                "id": idx + 1,
                "name_en": name,
                "usable_mask": usable,
                "usable_str": usable_by_text(usable),
                "equip_attr": equip_attr,
                "equip_bonus": equip_bonus,
                "use_attr": use_attr,
                "use_bonus": use_bonus,
                "charges": charges,
                "cost": cost,
                "damage": damage,
                "extra": extra,
            }
        )
    return items


MM1_ITEM_EQUIP_ATTR_KO = {
    16: "성별", 19: "종족", 21: "지능", 23: "힘", 25: "신앙",
    27: "체질", 29: "속도", 31: "명중", 33: "행운", 37: "나이",
    60: "방어(AC)", 88: "마법저항", 90: "화염저항", 92: "냉기저항",
    94: "전기저항", 96: "산성저항", 98: "공포저항", 100: "독저항",
    102: "수면저항", 108: "도적기술",
}
MM1_ITEM_USE_ATTR_KO = {
    24: "힘", 30: "속도", 32: "명중", 34: "행운", 36: "레벨",
    37: "나이", 43: "주문력(SP)", 48: "주문레벨", 49: "보석",
    58: "골드", 62: "식량", 89: "마법저항", 99: "공포저항",
}


def format_mm1_item_special(it, spells=None):
    """Format equip/use special abilities (plus curse/charges) into concise Korean text."""
    parts = []
    ea = it.get("equip_attr", 0)
    eb = it.get("equip_bonus", 0)
    if ea == 255:
        parts.append("저주")
    elif ea in MM1_ITEM_EQUIP_ATTR_KO and eb:
        parts.append(f"장착: {MM1_ITEM_EQUIP_ATTR_KO[ea]}+{eb}")

    ua = it.get("use_attr", 0)
    ub = it.get("use_bonus", 0)
    chg = it.get("charges", 0)
    chg_txt = f" [{chg}회]" if chg else ""
    if ua == 255:
        if spells and 0 <= ub < len(spells):
            sp = spells[ub]
            parts.append(f"사용: {sp['name_ko']}({sp['level']}-{sp['number']}){chg_txt}")
        else:
            parts.append(f"사용: 주문#{ub}{chg_txt}")
    elif ua in MM1_ITEM_USE_ATTR_KO and ub:
        if ua == 58:
            parts.append(f"사용: 골드+{ub * 256}{chg_txt}")
        else:
            parts.append(f"사용: {MM1_ITEM_USE_ATTR_KO[ua]}+{ub}{chg_txt}")

    return " / ".join(parts) if parts else "-"


MM1_ITEM_TABS = [
    "전체",
    "한손무기",
    "양손무기",
    "원거리",
    "방어구",
    "방패",
    "장신구",
    "도구/소모",
    "퀘스트",
]
_ACC_KEYWORDS = (
    "RING", "AMULET", "BOOTS", "BELT", "CLOAK", "ROBE", "GAUNTLET",
    "HELM", "VEST", "COLLAR", "SCARAB", "BEADS", "CHARM", "PENDANT",
    "TOOLS", "CARPET",
)


def classify_mm1_item(it):
    """Classify an MM1 item dict into a Korean item-catalog tab, or None for dummy ID 256."""
    iid = it.get("id", 0)
    if 1 <= iid <= 60:
        return "한손무기"
    if 61 <= iid <= 85:
        return "원거리"
    if 86 <= iid <= 120:
        return "양손무기"
    if 121 <= iid <= 155:
        return "방어구"
    if 156 <= iid <= 170:
        return "방패"
    if 231 <= iid <= 254:
        return "퀘스트"
    if 171 <= iid <= 255:
        name_u = it.get("name_en", "").upper()
        if not set(re.findall(r"[A-Z]+", name_u)).isdisjoint(_ACC_KEYWORDS):  # whole words: CURING is no RING
            return "장신구"
        return "도구/소모"
    return None


def spell_school_for_class(cls_name):
    """Return '마법사' (Sorcerer/Archer), '성직자' (Cleric/Paladin), or None."""
    if cls_name in ("마법사", "궁수"):
        return "마법사"
    if cls_name in ("성직자", "성기사"):
        return "성직자"
    return None


def can_cast_spell(ch, sp, in_combat=None, is_outdoor=None):
    """True if character `ch` can cast `sp` right now (or if `ch` is None)."""
    when = sp.get("when", "any")
    if in_combat is True and when in ("noncombat", "outdoor_noncombat"):
        return False
    if in_combat is False and when in ("combat", "outdoor_combat"):
        return False
    if is_outdoor is False and when in ("outdoor_combat", "outdoor_noncombat"):
        return False
    if ch is None:
        return True
    if is_char_incapacitated(ch) or (ch.get("condition_raw", 0) & 0x04):
        return False
    if spell_school_for_class(ch.get("class")) != sp.get("school"):
        return False
    if ch.get("spell_level", 0) < sp.get("level", 1):
        return False
    need_sp = sp.get("sp", 0) * max(1, ch.get("level", 1)) if sp.get("per_level") else sp.get("sp", 0)
    if ch.get("cur_sp", 0) < need_sp:
        return False
    if ch.get("gems", 0) < sp.get("gems", 0):
        return False
    return True


MM1_COMBAT_FLAG_VALUES = frozenset((0x18, 0x1E, 0x30, 0x36, 0x37, 0x38, 0x39))


def is_in_combat_flag(combat_flags):
    """True if MM1 CombatFlags byte (anchor + 60) indicates active combat."""
    return int(combat_flags) in MM1_COMBAT_FLAG_VALUES


def is_outdoor_map(map_index):
    """True if MAZEDATA map_index (0..54) is an outdoor Surface map (14..33)."""
    return 14 <= int(map_index) <= 33


FACING_BYTE_TO_DIR = {0xC0: 0, 0x30: 1, 0x0C: 2, 0x03: 3, 0: 0, 1: 1, 2: 2, 3: 3}


def decode_facing(raw_byte):
    """Decode MM1 facing byte (0xC0=N, 0x30=E, 0x0C=S, 0x03=W) to 0..3, or -1."""
    return FACING_BYTE_TO_DIR.get(int(raw_byte), -1)


def decode_map_index(raw_byte):
    """Decode MM1 raw map sector byte (even 0..108, per WhereAreWe.MM1Map) to MAZEDATA.DTA index 0..54."""
    val = int(raw_byte)
    if 0 <= val <= 108 and (val & 1) == 0:
        return val // 2
    return -1


class MM1State:
    """Live MM1 state reader over DOSBoxHook."""

    def __init__(self, hook, anchor):
        self.hook = hook
        self.anchor = anchor

    def read_snapshot(self):
        """Read current party, location, map index, and video segment info."""
        if not self.hook or self.anchor is None:
            return None

        # Read prefix (around -15104..+700) in two compact reads
        low = self.hook.read_bytes(self.anchor - 15104, 200)
        core = self.hook.read_bytes(self.anchor, 3500)
        if not low or not core or len(low) < 200 or len(core) < 3427:
            return None

        scr_seg = struct.unpack_from("<H", low, 1)[0]   # anchor - 15103
        scrb_seg = struct.unpack_from("<H", low, 3)[0]  # anchor - 15101
        raw_map_idx = low[160]                          # anchor - 14944
        map_idx = decode_map_index(raw_map_idx)

        num_chars = min(core[OFF_NUM_CHARS], 6)
        screen_state = core[OFF_SCREEN_STATE]
        display_state = core[OFF_DISPLAY_STATE]
        combat_flags = core[OFF_COMBAT_FLAGS]
        inside_outside = core[OFF_INSIDE_OUTSIDE]
        loc_x = core[OFF_LOCATION]
        loc_y = core[OFF_LOCATION + 1]
        facing_raw = core[OFF_FACING]
        facing = decode_facing(facing_raw)

        quest_len = OFF_MAGIC_SQUARE + 9 - OFF_ARENKO_STARTED
        quest = self.hook.read_bytes(self.anchor + OFF_ARENKO_STARTED, quest_len) or b""
        if len(quest) < quest_len:
            quest = bytes(quest_len)

        party = []
        for i in range(num_chars):
            start = OFF_PARTY_INFO + i * 128
            ch = parse_character(core[start : start + 128])
            if ch:
                party.append(ch)

        gong_off = OFF_GONG_TONES - OFF_ARENKO_STARTED
        return {
            "scr_seg": scr_seg,
            "scrb_seg": scrb_seg,
            "map_index": map_idx,
            "raw_map_index": raw_map_idx,
            "x": loc_x,
            "y": loc_y,
            "facing": facing,
            "facing_raw": facing_raw,
            "num_chars": num_chars,
            "screen_state": screen_state,
            "display_state": display_state,
            "combat_flags": combat_flags,
            "in_combat": is_in_combat_flag(combat_flags),
            "is_outdoor": is_outdoor_map(map_idx) if 0 <= map_idx < 55 else None,
            "inside_outside": inside_outside,
            "party": party,
            "arenko_started": (raw_map_idx == MM1_ARENKO_MAP) and bool(quest[0]),
            "gong_tones": quest[gong_off : gong_off + 3] if raw_map_idx == MM1_CLERIC_GONG_MAP else b"\x00\x00\x00",
            "trivia_started": (raw_map_idx == MM1_TRIVIA_MAP) and (quest[OFF_TRIVIA_STARTED - OFF_ARENKO_STARTED] == 1),
            "magic_square": quest[-9:] if raw_map_idx == MM1_SQUARE_MAP else bytes(9),
            "live_appearance": core[OFF_MAP_APPEARANCE : OFF_MAP_APPEARANCE + 256],
            "live_attributes": core[OFF_MAP_ATTRIBUTES : OFF_MAP_ATTRIBUTES + 256],
        }


def surface_map_neighbors(index):
    if not 14 <= index <= 33:
        return {}
    x, y = divmod(index - 14, 4)
    return {
        direction: 14 + 4 * (x + dx) + y + dy
        for direction, dx, dy in (("N", 0, -1), ("S", 0, 1), ("W", -1, 0), ("E", 1, 0))
        if 0 <= x + dx < 5 and 0 <= y + dy < 4
    }


MM1_ICON_LABELS = {
    "inn": "여관",
    "blacksmith": "장비 상점",
    "market": "식료품점",
    "tavern": "주점",
    "temple": "사원",
    "training": "훈련소",
    "stairs_up": "올라가는 계단",
    "stairs_down": "내려가는 계단",
    "exit": "출구/입구",
    "castle_entrance": "성·요새 입구",
    "town_entrance": "마을 입구",
    "cave_entrance": "동굴·던전 입구",
    "portal": "포탈/이동",
    "statue": "석상",
    "fountain": "샘/일시 강화",
    "chest": "보물",
    "trap": "함정/피해",
    "debuff": "디버프/상태이상",
    "spinner": "회전함정",
    "encounter": "고정 적 조우",
    "sign": "표지판",
    "stat": "능력치 상승",
    "learn": "주문·기술",
    "quest": "인물·의뢰",
    "device": "장치·암호",
    "minor": "주변 묘사",
    "npc": "기타 이벤트",
}


def load_mm1_map_icons():
    """Load copyright-safe MM1 map event icon categories from mm1_map_icons.json."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, "mm1_map_icons.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)
