"""
mm_dict.py - Shared Korean dictionary & sentence hashing engine for MM1-3.
Follows Wizardry Korean Companion's copyright-safe convention:
  - Short UI/menu/item/spell/monster labels live in mm*_ko_data.json.
  - Multi-word sentences are stored as SHA-1 16-hex-char hashes in mm*_hashed.json
    (including whitespace-stripped `compact` hashes for 40-column wrap matching).
"""

import hashlib
import json
import os
import re
import sys

_NUM_RE = re.compile(r"\b\d+\b")
_WS_RE = re.compile(r"\s+")

_TOWN_KO = {
    "SORPIGAL": "소피갈",
    "PORTSMITH": "포트스미스",
    "ALGARY": "알가리",
    "DUSK": "더스크",
    "ERLIQUIN": "에를리퀸",
}

_COMBAT_VERBS_KO = {
    "ATTACKS": "공격합니다!",
    "FIGHTS": "싸웁니다!",
    "CHARGES": "돌격합니다!",
    "ASSAULTS": "습격합니다!",
    "BATTLES": "교전합니다!",
    "STABS AT": "찌릅니다!",
    "FLAILS AT": "후려칩니다!",
    "LUNGES AT": "돌진합니다!",
    "SWINGS AT": "휘두릅니다!",
    "CHOPS AT": "내려칩니다!",
    "HACKS AT": "벱니다!",
    "THRUSTS AT": "찌릅니다!",
    "SLASHES AT": "베어 넘깁니다!",
    "STRIKES AT": "타격합니다!",
    "THRASHES AT": "난타합니다!",
    "SHOOTS AT": "사격합니다!",
    "RUNS AWAY...": "도망칩니다...",
    "ADVANCES!": "전진합니다!",
    "WAITS FOR AN OPENING.": "빈틈을 노립니다.",
    "IS KILLED": "쓰러졌습니다!",
    "IS TURNED TO STONE": "석화되었습니다!",
    "IS ERADICATED": "소멸했습니다!",
    "WANDERS AIMLESSLY": "정처 없이 헤맵니다.",
    "INFILTRATES THE RANKS!": "대열을 돌파합니다!",
    "IS SLEPT": "잠들었습니다!",
    "IS SCARED": "공포에 질렸습니다!",
    "SHOOTS": "사격합니다!",
    "FAILS TO CAST A SPELL": "주문 시전에 실패했습니다!",
    "TAKES FOOD": "식량을 빼앗습니다!",
    "INFLICTS DISEASE": "질병을 감염시킵니다!",
    "CAUSES PARALYSIS": "마비를 일으킵니다!",
    "INDUCES POISON": "독에 중독시킵니다!",
    "STEALS SOME GEMS": "보석을 훔칩니다!",
    "REDUCES ENDURANCE": "체질을 감소시킵니다!",
    "INDUCES SLEEP": "수면에 빠뜨립니다!",
    "STEALS SOME GOLD": "골드를 훔칩니다!",
    "STEALS SOMETHING": "무언가를 훔칩니다!",
    "CAUSES BLINDNESS": "실명을 일으킵니다!",
    "DRAINS LIFEFORCE": "생명력을 흡수합니다!",
    "CAUSES RAPID AGING": "급속 노화를 일으킵니다!",
    "INDUCES UNCONSCIOUSNESS": "기절시킵니다!",
    "DRAINS MIGHT": "힘을 흡수합니다!",
    "DRAINS ABILITIES": "능력치를 흡수합니다!",
    "STEALS BACKPACK": "배낭을 훔칩니다!",
    "STEALS GOLD AND GEMS": "골드와 보석을 훔칩니다!",
    "DRAINS SPELL POINTS": "주문력을 흡수합니다!",
    "SPRAYS POISON": "독을 뿜습니다!",
    "SPRAYS ACID": "산을 뿜습니다!",
    "GAZES": "응시합니다!",
    "CALLS UPPON THE ELEMENTS": "원소의 힘을 불러냅니다!",
    "COMMANDS ENERGY": "에너지를 조종합니다!",
    "EXPLODE": "폭발합니다!",
    "IS BLINDED": "실명했습니다!",
    "IS SILENCED": "침묵했습니다!",
    "IS DISEASED": "질병에 걸렸습니다!",
    "IS POISONED": "중독되었습니다!",
    "IS PARALYZED": "마비되었습니다!",
    "IS RENDERED UNCONSCIOUS": "기절했습니다!",
    "IS AFFECTED": "효과가 적용되었습니다!",
    "IS NOT AFFECTED!": "효과가 통하지 않았습니다!",
    "IS DISINTEGRATED!": "분해되었습니다!",
    "DIES!": "쓰러졌습니다!",
    "AND GOES DOWN!!!": "쓰러졌습니다!!!",
    "GOES DOWN!!!": "쓰러졌습니다!!!",
    "GOES DOWN!": "쓰러졌습니다!",
    "GOES DOWN": "쓰러졌습니다!",
    "IS MINDLESS": "혼란에 빠졌습니다!",
    "IS HELD": "속박되었습니다!",
    "IS WEBBED": "거미줄에 묶였습니다!",
    "CASTS A SPELL:": "주문을 시전합니다:",
    # MM2 combat verbs & statuses
    "ENGAGES": "맞붙습니다!",
    "BACK STABS": "기습합니다!",
    "CRITICALS": "치명타를 입힙니다!",
    "WAITS FOR OPENING!": "빈틈을 노립니다!",
    "ADDS FRIENDS!": "동료를 불러들입니다!",
    "RUNS AWAY!": "도망칩니다!",
    "COLLAPSES": "쓰러졌습니다!",
    "DIES": "사망했습니다!",
    "TURNS TO STONE": "석화되었습니다!",
    "IS ERADICATED!!": "소멸했습니다!!",
    "IS ERADICATED!": "소멸했습니다!",
    "FALLS ASLEEP": "잠들었습니다!",
    "IS CURSED": "저주에 걸렸습니다!",
    "IS AGED": "나이를 먹었습니다!",
    "IS ASSASSINATED": "암살당했습니다!",
    "IS KILLED!": "처치되었습니다!",
    "LOST GOLD": "골드를 잃었습니다!",
    "LOST GEMS": "보석을 잃었습니다!",
    "LOST ITEM": "아이템을 잃었습니다!",
    "LOST BACKPACK": "배낭을 잃었습니다!",
    "LOST FOOD": "식량을 잃었습니다!",
    "LOST ALL FOOD": "모든 식량을 잃었습니다!",
    "LOST ALL GOLD": "모든 골드를 잃었습니다!",
    "LOST ALL GEMS": "모든 보석을 잃었습니다!",
    "LOST VALUABLES": "귀중품을 잃었습니다!",
    "LOST STATISTICS": "능력치를 잃었습니다!",
    "LOST LEVEL": "레벨을 잃었습니다!",
    "LOST EXPERIENCE": "경험치를 잃었습니다!",
    "LOST SPELL POINTS": "주문력을 잃었습니다!",
    "ITEMS SCRAMBLED": "소지품이 뒤섞였습니다!",
    "CASTS A CURSE": "저주를 시전합니다!",
    "BREATHES FIRE": "화염 브레스를 내뿜습니다!",
    "BREATHES LIGHTNING": "번개 브레스를 내뿜습니다!",
    "BREATHES COLD": "냉기 브레스를 내뿜습니다!",
    "BREATHES ENERGY": "에너지 브레스를 내뿜습니다!",
    "BREATHES GAS": "가스 브레스를 내뿜습니다!",
    "BREATHES ACID": "산성 브레스를 내뿜습니다!",
    "EXPLODES": "폭발합니다!",
    "DRAINS MAGIC": "마력을 흡수합니다!",
    "DRAINS SPELL LEVEL": "주문 레벨을 흡수합니다!",
    "VAPORIZES VALUABLES": "귀중품을 증발시킵니다!",
    "JUGGLES PARTY": "파티 대열을 뒤흔듭니다!",
    "FRENZIES": "광분합니다!",
    "SWARMS": "떼로 몰려듭니다!",
    "AND INVOKES POWER": "그리고 힘을 불러냅니다!",
    "RESISTED!": "저항했습니다!",
}

_RE_INN = re.compile(r"^\((\d+)\)\s+INN OF\s+(.+)$")
_RE_VIEW = re.compile(r"^'([A-Z1-6])'-'([A-Z1-6])'\s+TO VIEW$")
_RE_ADD_REM = re.compile(r"^\(CTRL\)-'A'-'([A-Z])'\s+ADD/REMOVE$")
_RE_VIEW_CHAR = re.compile(r"^'([A-Z1-6])'-'([A-Z1-6])'\s+TO VIEW A CHARACTER$")
_RE_TRY_1N = re.compile(r"^WHO WILL TRY '1'-'([1-6])'\??$")
_RE_CAST_ON = re.compile(r"^CAST ON:\s*'1'-'([1-6])'\??$")
_RE_TRADE_WITH = re.compile(r"^TRADE WITH:\s*'1'-'([1-6])'\??$")
_RE_TRAIN_LV = re.compile(r"^TRAINING FOR LEVEL\s+(\d+)$")
_RE_COST_GOLD = re.compile(r"^COST\s+(\d+)\s+GOLD$")
_RE_GOLD_EQ = re.compile(r"^GOLD=\s*(\d+)$")
_RE_NEED_MORE = re.compile(r"^NEED\s+(\d+)\s+MORE$")
_RE_LIGHT_N = re.compile(r"^LIGHT\s*\(?\s*(\d+)\s*\)$")
_RE_STATUE = re.compile(r"^ON THIS STONE STATUE OF\s+(.+)$")
_RE_STAT_KV = re.compile(
    r"^(INT|MGT|PER|END|SPD|ACY|LUC|LCK|LEVEL|LVL|SL|AGE|EXP|SP|HP|AC|GEMS|GOLD|FOOD|NUMBER|DAY|YEAR|FACE|COST)=\s*(.*)$"
)
_RE_SLOT_STAT_KV = re.compile(r"^([1-6])\s+(FOOD|GOLD|GEMS|HP|SP|AC|EXP|LEVEL)=\s*(.*)$")
_RE_COND_KV = re.compile(r"^COND=\s*(.+)$")
_RE_CHAR_HDR = re.compile(
    r"^:\s*(M|F)\s+(GOOD|NEUT|EVIL)\s+(HUMAN|ELF|DWARF|GNOME|H-ORC|HALF-ORC)"
    r"(?:\s+(KNIGHT|PALADIN|ARCHER|CLERIC|SORCERER|ROBBER|NINJA|BARBARIAN)(\+?))?$"  # MM2 adds "+", see _RE_MM2_CHAR_HDR
)
_RE_FIGHT_WHICH = re.compile(r"^FIGHT WHICH 'A'-'([A-Z])'\??$")
_RE_SHOOT_WHICH = re.compile(r"^SHOOT WHICH 'A'-'([A-Z])'\??$")
_RE_CAST_ALPHA = re.compile(r"^CAST ON:\s*'A'-'([A-Z])'\??$")
_RE_EXCHANGE = re.compile(r"^EXCHANGE PLACES WITH \(1-([1-6])\)\??$")
_RE_GIVE_UP = re.compile(r"^GIVE UP ALL YOUR\s+(GOLD|GEMS|FOOD)\s*\(Y/N\)\??$")
_RE_MAGIC_TRAP = re.compile(r"^MAGIC \(([YN])\)\s+TRAP \(([YN])\)$")
_RE_CURRENTLY = re.compile(r"^\(CURRENTLY=\s*(\d+)\)?$")
_RE_MAX_DMG = re.compile(r"^MAXIMUM DAMAGE\s*=\s*(\d+)$")
_RE_SPEED_EQ = re.compile(r"^SPEED\s*=\s*(\d+)$")
_RE_FEET_UNDER = re.compile(r"^(\d+)'\s+UNDER$")
_RE_MON_PLUS = re.compile(r"^MONSTER\s*\+\s*(\d+)$")
_RE_PTY_PLUS = re.compile(r"^PARTY\s*\+\s*(\d+)$")
_RE_ROUND_NUM = re.compile(r"^ROUND #:?\s*(\d+)$")
_RE_OPTIONS_FOR = re.compile(r"^OPTIONS FOR:\s*(.*)$")
_RE_MONSTER_SLOT = re.compile(r"^([+\-*]?)([A-Z]\))\s*([A-Z0-9' -]+?)(?:\.*\s*\(([A-Z]+)\))?$")
_RE_ATTACK_MISS = re.compile(r"^(ONCE|(\d+)\s+TIMES)\s+AND\s+MISSES!?$")
_RE_ATTACK_HIT = re.compile(
    r"^(ONCE|(\d+)\s+TIMES?)\s+AND\s+HITS?(?:\s+(ONCE|(\d+)\s+TIMES?))?\s+FOR\s+(\d+)\s+POINTS?(?:\s+OF\s+DAMAGE)?!?$"
)
_RE_PCT_RESIST = re.compile(r"^(\d+)%\s+RESISTANCE FOR\s+(\d+)\s+GOLD$")
_RE_YOUR_COLOR = re.compile(r"^(.+?),\s*WHAT IS YOUR COLOR\s*\(1-8\)\??$")
_RE_ASTRAL_PROJ = re.compile(r"^ASTRAL PROJECTOR #\s*(\d+)(?:\s*,\s*ZAP!)?$")
_RE_CLERICS_OF = re.compile(r"^WE ARE THE CLERICS OF THE\s+(NORTH|SOUTH|EAST|WEST|N|S|E|W)\.?$")
_RE_DOOR_NUM = re.compile(r"^DOOR NUMBER\s+(\d+)$")
_RE_HERATIO_FULL = re.compile(
    r'^(?:HERATIO HARPER SINGS:\s*)?"?([A-Z]+)\s+IS THE PASSWORD FOR TODAY,\s*LEAVE THE AREA AND CHANGE IT I MAY!"$'
)
_RE_PLUS_STAT = re.compile(
    r"^\+\s*(\d+)?\s*(INTELLECT|MIGHT|PERSONALITY|ENDURANCE|SPEED|ACCURACY|LUCK|EXPERIENCE|EXP|GOLD|GEMS|FOOD)!?$"
)
_RE_QUEST_COMPLETE = re.compile(r"^'?WELL DONE,\s*QUEST COMPLETE!\s*\+(\d+)\s*EXP\.?'?$")
_RE_STAB_DIAL = re.compile(r"^STABILIZATION DIAL #\s*(\d+)\s+SET\s*\(A-Z\)\??$")
_RE_HIGH_COURT = re.compile(r"^HIGH COURT SENTENCE:\s*YEARS=\s*(\d+)$")
_RE_LEVITATION_SAVES = re.compile(r"^(.+?),\s*LEVITATION SAVES YOU!?$")
_RE_ANSWER_DOTS = re.compile(r"^(ANSWER|RESPONSE|WHAT AM I\?)\s*(:>?)(?:\s*(.*))?$")
_RE_PERF_TOTAL = re.compile(r"^(.+?PERFORMANCE TOTAL=)\s*(\d+)$")
_RE_TAKES_DMG = re.compile(r"^(.+?)\s+TAKES\s+(\d+)\s+(?:POINTS?(?:\s+OF\s+DAMAGE)?|PTS?\.?)!?$")
_RE_CASTS_SPELL = re.compile(r"^(.+?)\s+CASTS\s+A\s+SPELL:(?:\s*(.+))?$")
_RE_CASTS = re.compile(r"^(.+?)\s+CASTS\s+(?!A\s+SPELL:)(.+)$")
_RE_BREATHES = re.compile(r"^(.+?)\s+BREATHES\s+(.+)$")
_RE_AND_EFFECT = re.compile(r"^AND\s+(.+)$")
_RE_RECEIVES_ITEM = re.compile(r"^(.+?)\s+RECEIVES\s+(.+)$")
_RE_CHAR_FOUND_RES = re.compile(r"^(.+?)\s+FOUND\s+(\d+)\s+(GEMS|GOLD|FOOD)!?$")
_RE_CHAR_FOUND_ITEM = re.compile(r"^([A-Z].{0,14}?)\s+FOUND\s+(.+)$")
_RE_MARKET_SPECIAL = re.compile(r"^SPECIAL TODAY,\s*ALL YOU CAN EAT!\s*(\d+)\s+GP/EA$")
_RE_CURSED_TO_ATK = re.compile(r"^\*\*\*\s*CURSED\s*-\s*(\d+)\s+TO ATTACKS$")
_RE_BUFF_TO_ATK = re.compile(r"^(BLESS|SHIELD|POWER SHIELD|HEROISM)\s*\+\s*(\d+)\s+TO ATTACKS$")
_RE_NUM_TO_ATK = re.compile(r"^([+-]?\s*\d+)\s+TO ATTACKS$")
_RE_MONSTER_COLON = re.compile(r"^([A-Z0-9' -]+):$")
_RE_HP_AC_PAIR = re.compile(r"^HP\s*=\s*(\d+)\s+AC\s*=\s*(\d+)$")
_RE_ID_BOOL = re.compile(r"^(BONUS ON TOUCH|SPECIAL ABILITY|MAGIC RESISTANCE)\s+([YN])$")
_RE_CREATE_ATTR_TAIL = re.compile(r"^(SPEED|ACCURACY|LUCK)\.+=\s*(\d+)\s+(SELECT A CLASS|\(1-6\)|'ENT' TO RE-ROLL)$")
_RE_VIEW_ALL_ROW = re.compile(r"^([A-Z]\))\s*(.+?)\.+(\(\d+\)L\d+)\s+(KNIGHT|PALADIN|ARCHER|CLERIC|SORCERER|ROBBER|NONE)$")
_RE_HOW_MUCH = re.compile(r"^HOW MUCH:\s*(.*)$")
_RE_FLY_TO = re.compile(r"^FLY TO \(A-E\):\s*(.*)$")
_RE_ONE_FOUR = re.compile(r"^\(1-4\):\s*(.*)$")
_RE_DIR_PROMPT = re.compile(r"^DIRECTION \(N,E,S,W\):\s*(.*)$")
_RE_SQUARES_PROMPT = re.compile(r"^# OF SQUARES \(0-9\):\s*(.*)$")
_RE_EACH_SHARE = re.compile(r"^EACH SHARE IS WORTH\s+(\d+)\s+GOLD!?$")
_RE_FOUND_RES = re.compile(r"^FOUND\s+(\d+)\s+(GEMS|GOLD|FOOD)!?$")
_RE_NUM_RES = re.compile(r"^(\d+)\s+(GEMS|GOLD|FOOD|EXP)!$")
_RE_EXP_PTS = re.compile(r"^(\d+)\s+EXPERIENCE (?:POINTS?|PTS?)\.?$")
_RE_GP_EA = re.compile(r"^(\d+)\s+GP/EA$")
_RE_WELCOME_NAME = re.compile(r"^WELCOME:\s*(.+)$")
_RE_GAINED_STAT = re.compile(r"^YOU GAINED\s+(\d+)\s+(HIT POINTS|SPELL POINTS|EXPERIENCE POINTS)!?$")
_RE_NOW_LEVEL = re.compile(r"^CONGRATULATIONS!\s+YOU ARE NOW LEVEL\s+(\d+)!?$")
_RE_NUM_ATTACKS = re.compile(r"^# OF ATTACKS\s*=\s*(\d+)$")
_RE_HP_AC_EQ = re.compile(r"^(HP|AC)\s*=\s*(\d+)$")
_RE_MAGIC_RES = re.compile(r"^MAGIC RESISTANCE\s*=?\s*(\d+%?)$")
_RE_CURSED_MINUS = re.compile(r"^\*\*\*\s*CURSED\s*-(\d+)\s*(?:\*\*\*)?$")
_RE_SEARCH_RES = re.compile(r"^SEARCH:\s*(.+)$")
_RE_PROT_FROM = re.compile(r"^PROTECTION FROM:\s*(FEAR|COLD|FIRE|POISON|ACID|ELEC|MAGIC)(?:\s+(\+?)\s*(\d+%?))?$")
_RE_PROT_ELEM = re.compile(r"^(FEAR|COLD|FIRE|POISON|ACID|ELEC|MAGIC)\s+(\+?)\s*(\d+%?)$")
_RE_BUFF_PLUS = re.compile(r"^(BLESS|SHIELD|POWER SHIELD|HEROISM)\s*\+\s*(\d+)$")
_RE_LOCATION = re.compile(r"^LOCATION:\s*(.+)$")
_RE_MAP_SECTOR = re.compile(r"^MAP SECTOR:\s*(.+)$")
_RE_COORD_XY = re.compile(r"^(SURFACE|INSIDE):\s*X=\s*(\d+)(?:\s*Y=\s*(\d+))?$")
_RE_FACING_DIR = re.compile(r"^FACING:\s*(NORTH|SOUTH|EAST|WEST|N|S|E|W)$")
_RE_CREATE_ATTR = re.compile(r"^(INTELLECT|MIGHT|PERSONALITY|ENDURANCE|SPEED|ACCURACY|LUCK)\.+=\s*(\d*)$")
_RE_CREATE_PROF = re.compile(r"^(CLASS|RACE|ALGN|SEX)\.+=\s*(.+)$")
_RE_CAST_SPELL_LV = re.compile(r"^CAST SPELL:\s+LEVEL=\s*(.*)$")

_ELEM_KO = {
    "FEAR": "공포", "COLD": "냉기", "FIRE": "화염", "POISON": "독",
    "ACID": "산성", "ELEC": "번개", "MAGIC": "마법",
}
_BUFF_KO = {
    "BLESS": "축복", "SHIELD": "방패", "POWER SHIELD": "파워 실드", "HEROISM": "영웅심",
}
_LOC_KO = {
    "IN TOWN": "마을 안", "IN CASTLE": "성 안", "OUTDOORS": "야외", "UNKNOWN": "알 수 없음",
}
_DIR_KO = {
    "NORTH": "북", "N": "북", "SOUTH": "남", "S": "남",
    "EAST": "동", "E": "동", "WEST": "서", "W": "서",
}
_LONG_STAT_KO = {
    "INTELLECT": "지능", "MIGHT": "힘", "PERSONALITY": "신앙", "ENDURANCE": "체질",
    "SPEED": "속도", "ACCURACY": "명중", "LUCK": "행운",
}
_PROF_KO = {"CLASS": "직업", "RACE": "종족", "ALGN": "성향", "SEX": "성별"}
_SEX_KO = {"MALE": "남성", "FEMALE": "여성"}
_RE_TWO_HOTKEYS = re.compile(r"^('[A-Z0-9#]'\s+[A-Z0-9/()+ -]+?)\s+('[A-Z0-9#]'\s+.+)$")

_MON_SPELL_KO = {
    "A CURSE": "저주",
    "ENERGY BLAST": "에너지 탄",
    "FIRE": "화염",
    "BLINDNESS": "실명",
    "SLEEP": "수면",
    "PARALYZE": "마비",
    "DISPELL": "마법 해제",
    "LIGHTNING BOLT": "번개 화살",
    "STRANGE GAS": "기묘한 가스",
    "EXPLODE": "폭발",
    "FIRE BALL": "화염구",
    "ACID ARROW": "산성 화살",
    "COLD BEAM": "냉기 광선",
    "DANCING SWORD": "춤추는 검",
    "MAGIC DRAIN": "마력 흡수",
    "FINGER OF DEATH": "죽음의 손가락",
    "SUN RAY": "태양 광선",
    "DISINTEGRATION": "분해",
    "LIGHTNING BOLTS": "번개 볼트",
    "FIREBALLS": "화염구",
    "FINGERS OF DEATH": "죽음의 손가락",
    "DISINTEGRATE": "분해",
    "SUPER SHOCK": "초전격",
    "INCINERATE": "소각",
    "IMPLOSION": "내파",
    "INFERNO": "업화",
    "PAIN": "고통",
    "SILENCE": "침묵",
    "PARALYZE": "마비",
}

_BREATH_KO = {
    "POISON": "독",
    "LIGHTNING": "번개",
    "FROST": "냉기",
    "COLD": "냉기",
    "GAS": "가스",
    "SPIKES": "가시",
    "ACID": "산성",
    "FIRE": "화염",
    "ENERGY": "에너지",
    "SWARM": "벌레떼",
}

_MON_STATUS_KO = {
    "WOUNDED": "부상",
    "HURT": "부상",
    "PARALYZE": "마비",
    "PARALYZED": "마비",
    "WEBBED": "거미줄",
    "HELD": "속박",
    "ASLEEP": "수면",
    "ASLP": "수면",
    "MINDLESS": "혼란",
    "MDLS": "혼란",
    "SILENCED": "침묵",
    "SILN": "침묵",
    "BLINDED": "실명",
    "AFRAID": "공포",
    "AFRD": "공포",
    "WEAK": "쇠약",
    "ENCA": "봉인",
    "DEAD": "사망",
}

_STAT_KEY_KO = {
    "INT": "지능", "MGT": "힘", "PER": "신앙", "END": "체질",
    "SPD": "속도", "ACY": "명중", "LUC": "행운", "LCK": "행운",
    "LEVEL": "레벨", "LVL": "레벨", "SL": "주문Lv",
    "AGE": "나이", "EXP": "경험", "SP": "주문", "HP": "체력",
    "AC": "방어", "GEMS": "보석", "GOLD": "골드", "FOOD": "식량",
    "NUMBER": "번호", "DAY": "일", "YEAR": "년", "FACE": "방향", "COST": "비용",
}
_COND_KO = {
    "GOOD": "정상", "FINE": "정상", "DEAD": "사망", "STONE": "석화", "STON": "석화",
    "UNCONSCIOUS": "기절", "UNCON": "기절", "PARALYZED": "마비", "PARA": "마비",
    "POISONED": "중독", "POIS": "중독", "DISEASED": "질병", "DISE": "질병",
    "SILENCED": "침묵", "SILN": "침묵", "BLINDED": "실명", "ASLEEP": "수면",
    "ASLP": "수면", "SLEEP": "수면", "ERADICATED": "소멸", "ERAD": "소멸",
    "CURSED": "저주", "CURS": "저주", "ENCASED": "봉인", "ENCA": "봉인",
    "WEAK": "쇠약", "WEAKENED": "쇠약", "AFRAID": "공포", "AFRD": "공포",
    "FRIGHTENED": "공포", "SLEPT": "수면", "HELD": "속박", "MINDLESS": "혼란",
    "MDLS": "혼란", "CONFUSED": "혼란", "INSANE": "광기", "HURT": "부상",
    "AGED": "노화", "KILLED": "처치됨", "DISINTEGRATED": "분해",
}
_TOUCH_KO = {
    "POISON": "독", "SLEEP": "수면", "DISEASE": "질병", "PARALYZE": "마비",
    "PARALYSIS": "마비", "ACID": "산성", "STONE": "석화", "CURSE": "저주",
    "DRAIN": "흡수", "AGE": "노화", "WEAK": "쇠약", "SILENCE": "침묵",
    "FEAR": "공포", "CONFUSE": "혼란", "KILL": "즉사", "ERADICATE": "소멸",
    "BREAK": "파괴", "STEAL": "절도", "NONE": "없음",
}
_ALIGN_KO = {"GOOD": "선", "NEUT": "중립", "NEUTRAL": "중립", "EVIL": "악"}
_RACE_KO = {"HUMAN": "인간", "ELF": "엘프", "DWARF": "드워프", "GNOME": "노움", "H-ORC": "하프오크", "HALF-ORC": "하프오크"}
_CLASS_KO = {
    "KNIGHT": "기사", "PALADIN": "성기사", "ARCHER": "궁수", "CLERIC": "성직자",
    "SORCERER": "마법사", "ROBBER": "도적", "NINJA": "닌자", "BARBARIAN": "야만인",
    "DRUID": "드루이드", "RANGER": "레인저",
}
_GIVE_KO = {"GOLD": "골드", "GEMS": "보석", "FOOD": "식량"}

# MM2 dynamic patterns
_RE_MM2_CREATE_ATTR = re.compile(r"^([A-G])\s*-\s*(MIGHT|INTELLECT|PERSONALITY|ENDURANCE|SPEED|ACCURACY|LUCK)\.+=\s*(\d*)$")
_RE_MM2_PROF_EQ = re.compile(r"^(CLASS|RACE|ALIGN|SEX)=\s*(.*)$")
_RE_MM2_CHAR_HIRE = re.compile(r"^C=\s*(\d*)\s*/\s*H=\s*(\d*)$")
_RE_MM2_EXCH_STAT = re.compile(r"^EXCHANGE STAT \(([A-GX])\) WITH STAT \(A-G\)\??$")
_RE_MM2_RANGE_PROMPT = re.compile(
    r"^(WHO WILL TRY|EXCHANGE|\*?EXCHANGE|WITH|DISMISS WHOM|WHO WILL BE CLEANSED|A SCALE!\s*WHO WILL STEP ON)\s*\(1\s*-\s*([1-8X])\)\??$"
)
_RE_MM2_ALPHA_PROMPT = re.compile(r"^(WHICH|ON WHICH|FIGHT WHICH|SHOOT WHICH)\s*\(A\s*-\s*([A-Z])\)\??$")
_RE_MM2_N_MORE = re.compile(r"^(?:\+{1,3}\s*)?(\d+)\s+MORE$")
_RE_MM2_NTH_BATTLE = re.compile(r"^(\d+)(?:ST|ND|RD|TH)\s+BATTLE\.?$")
_RE_MM2_VALID_DRIVES = re.compile(r"^VALID DRIVES:\s*A\s*-\s*([A-Z])$")
_RE_MM2_IS_COND = re.compile(
    r"^(.+?)\s+IS\s+(SILENCED|WEAKENED|FRIGHTENED|SLEPT|HELD|MINDLESS|ENCASED|KILLED|DISINTEGRATED)!?$"
)
_RE_MM2_RES_TAKES = re.compile(r"^(.+?)\s+RESISTED AND TAKES\s+(\d+)\s+PTS?\.?!?$" )
_RE_MM2_TIMES_MISS = re.compile(r"^(\d+)\s+TIMES?\s+(?:AND\s+)?MISSED!?$")
_RE_MM2_TIMES_HIT = re.compile(r"^(?:(\d+)\s+TIMES?\s+(?:AND\s+)?)?HIT(?:\s+(\d+)\s+TIMES?)?\s+FOR\s+(\d+)\s+PTS?\.?!?$" )
_RE_MM2_HOLY_BONUS = re.compile(r"^HOLY BONUS\s*\+\s*(\d+)(?:\s+TO ATTACKS!?)?$")
_RE_MM2_CURSED_ATK = re.compile(r"^CURSED\s*-\s*(\d+)(?:\s+TO ATTACKS!?)?$")
_RE_MM2_PCT_STAT = re.compile(r"^(MAGIC|FORCES)\s+(\d+)%$")
_RE_MM2_EACH_SURV_EXP = re.compile(r"^EACH SURVIVOR RECEIVES\s+(\d+)(\s+MORE)?\s+EXPERIENCE (?:POINTS?|PTS?)\.?!?$" )
_RE_MM2_EACH_SHARE = re.compile(
    r"^EACH SHARE\s*=\s*(\d+)\s+(GOLD|GEMS)(?:\s*\+\s*(\d+)\s+(GOLD|GEMS))?!?$"
)
_RE_MM2_CONTENTS_TRAP = re.compile(r"^CONTENTS MAGICAL \((Y|N)(?:ES|O)?\),?\s*HAS TRAP \((Y|N)(?:ES|O)?\)$")
_RE_MM2_YOU_FOUND_A = re.compile(r"^YOU HAVE FOUND A\s+(.+?)[.!]*$")
_RE_MM2_ARENA_WIN = re.compile(r"^WINNER,\s*YOU RECEIVE\s+(\d+)\s+GOLD\.?!?$" )
_RE_MM2_WORTHY_EXP = re.compile(r"^ALL WHO ARE WORTHY HAVE INCREASED THEIR EXPERIENCE BY\s+(\d+)(?:\s+EXPERIENCE POINTS)?[.!]?$")
_MM2_BONUS_ELEMENTS = frozenset(("MAGIC", "FIRE", "ELECTRIC", "COLD", "ENERGY", "SLEEP", "POISON", "ACID"))
# Quest-lord sentences end with a quested item or monster chosen at run time.
_MM2_QUEST_RULES = tuple((re.compile(p), ko) for p, ko in (
    (r"^YOUR PARTY HAS ALREADY BEEN QUESTED TO SEEK OUT THE ([^.!]{2,24})[.!]?$", "일행은 이미 임무를 받았습니다: {} 찾기"),
    (r"^CONGRATULATIONS!\s+YOU HAVE COMPLETED MY QUEST FOR THE ([^.!]{2,24})[.!]?$", "축하합니다! 임무를 완수했습니다: {}"),
    (r"^THE QUEST I HAVE DECIDED UPON FOR YOUR PARTY, IS TO SEEK THE ([^.!]{2,24})[.!]?$", "그대들 일행에게 맡길 임무는 다음을 찾는 것이오: {}"),
    (r"^YOU HAVE DONE EVERYONE A GREAT SERVICE AND YOU SHALL BE REWARDED\.\s+(\d+)\s+EXPERIENCE POINTS!$",
     "모두를 위해 큰 공을 세웠으니 보상을 내리겠소. 경험치 {} 획득!"),
))
_RE_MM2_FEEDING = re.compile(r"^A\)\s*FEEDING FRENZY \(ALL YOU CAN CARRY (\d+)\)$")
_RE_MM2_NEED_GOLD = re.compile(r"^SORRY\s*-\s*YOU NEED\s+(\d+)\s+MORE GOLD\.?$")
_RE_MM2_NEED_EXP = re.compile(r"^YOU NEED\s+(\d+)\s+MORE EXPERIENCE\.?$")
_RE_MM2_TRAIN_LV = re.compile(r"^TRAIN FOR LEVEL\s+(\d+)$")
_RE_MM2_COST_GOLD = re.compile(r"^COST IN GOLD\s*=\s*(\d+|FREE)$")
_RE_MM2_GAINED_HP = re.compile(r"^YOU GAINED\s+(\d+)\s+HIT POINTS(\s+AND NEW SPELLS)?!?$")
_RE_MM2_TEMPLE_HEAL = re.compile(r"^(.+?)\s+(HAS BEEN HEALED|IS HEALTHY)\.?$")
_RE_MM2_CTRL_TOGGLE = re.compile(r"^(1\)\s*SOUNDS|2\)\s*WALK BEEP)\s*/\s*(ON|OFF)$")
_RE_MM2_SLASH_ONOFF = re.compile(r"^/\s*(ON|OFF)$")
_RE_MM2_CTRL_DISP = re.compile(r"^3\)\s*DISPOSITION:\s*(.+)$")
_RE_MM2_CTRL_DELAY = re.compile(r"^4\)\s*DELAY\s+(\d+)$")
_RE_MM2_ID_KV = re.compile(r"^(IDENTIFY|CLASS RATING\(S\)|EQUIPABLE|USE ITEM)\s*-\s*(.+)$")
_RE_MM2_ID_EQ = re.compile(r"^(CHARGES|ARMOR BONUS)\s*=\s*(.+)$")
_RE_MM2_ID_DMG = re.compile(r"^DAMAGE\s*=\s*(\d+-\d+(?:\+\d+)?)$")
_RE_MM2_ID_SPNUM = re.compile(r"^SPELL NUMBER\s+((?:[CS]\s*)?\d+(?:-\d+)?)$")
_RE_MM2_MON_PAREN = re.compile(r"^(UNDEAD|SPECIAL POWER|BONUS ON TOUCH|MAGIC RESISTANCE)\s*\(([^)]+)\)$")
_RE_MM2_RES_LINE = re.compile(r"^(MAGIC|ENERGY|FIRE|SLEEP|ELECTRICITY|POISON|COLD|ACID)\s*-+\s*(\d+%?)?$")
_RE_MM2_CAST_SPELL_LV = re.compile(r"^CAST SPELL LEVEL:\s*(\d+)$")
_RE_MM2_NUMBER_COLON = re.compile(r"^NUMBER:\s*(\d+)$")
_RE_MM2_BATTLES_FULL = re.compile(r"^BATTLES:\s*(\d+)\s+WON\s*/\s*(\d+)\s+LOST\.?$")
_RE_MM2_WON_SLASH = re.compile(r"^(\d+)\s+WON\s*/$")
_RE_MM2_LOST_DOT = re.compile(r"^(\d+)\s+LOST\.?$")
_RE_MM2_GUILD_SPELL = re.compile(r"^(?:([A-F]\)) ?)?SPELL\s+([CS])\s*(\d+\s*-\s*\d+)?( -{3}| \d+)?$")
_RE_MM2_FINAL_SCORE = re.compile(r"^YOUR FINAL SCORE IS\s+(\d+)\.?$")
_RE_MM2_DISK_DRIVE = re.compile(r"^D\s*-\s*DISK\s*(\d+)\s*-\s*DRIVE(?:\s+([A-Z]))?$")
_RE_MM2_CHAR_HDR = re.compile(
    r"^((?:[A-X1-8]\)\s*)?[^:]+?)\s*:\s*(M|F)\s+(GOOD|NEUT|EVIL)\s+"
    r"(HUMAN|ELF|DWARF|GNOME|H-ORC|HALF-ORC)"
    r"(?:\s+(KNIGHT|PALADIN|ARCHER|CLERIC|SORCERER|ROBBER|NINJA|BARBARIAN)(\+?))?$"  # "+": rec[121] bit 0x80
)
_RE_MM2_THIEVERY = re.compile(r"^THIEVERY\s*=?\s*(\d+)%$")
_RE_MM2_TOWN_HDR = re.compile(r"^\(([1-5])\s*-\s*([A-Z]+)\)$")
_RE_MM2_CLS_LV = re.compile(r"^([KPACSRNB])/(\d{1,3})$")
_RE_MM2_PATH = re.compile(r"^PATH:\s*(.+)$")
_RE_MM2_NAME_INPUT = re.compile(r"^NAME:\s*(.+)$")
_RE_MM2_WON_BATTLE = re.compile(r"^YOUR\s+PARTY\s+HAS\s+WON\s+ITS\s+(\d+)(?:ST|ND|RD|TH)\s+BATTLE\.?!?$")
_RE_MM2_COORD_PROMPT = re.compile(r"^([XY])\s*\(\s*0\s*-\s*15\s*\)\s*\??$")
_MM2_TOWN_KO = {
    "MIDDLEGATE": "미들게이트",
    "ATLANTIUM": "아틀란티움",
    "TUNDARA": "툰다라",
    "VULCANIA": "불카니아",
    "SANSOBAR": "샌드소바",
    "SANDSOBAR": "샌드소바",
}
_MM2_CLS_CHAR_KO = {
    "K": "기사", "P": "성기사", "A": "궁수", "C": "성직자",
    "S": "마법사", "R": "도적", "N": "닌자", "B": "야만인",
}
_MM2_CLS_ABBR_KO = {
    "KNI": "기사", "PAL": "성기사", "ARC": "궁수", "CLE": "성직자",
    "SOR": "마법사", "ROB": "도적", "NIN": "닌자", "BAR": "야만인",
}
_RE_MM2_INSERT_DISK = re.compile(r"^INSERT\s+DISK\s+(\d+)\s+IN\s+DRIVE\s+([A-Z])\s+AND\s+(?:PRESS|HIT)\s+ENTER\.?$")
_RE_MM2_HOTKEY_TOK = re.compile(r"^[A-Z0-9]-[A-Z]+$")
_RE_MM3_HITS_FOR = re.compile(r"^(.+?)\s+HITS\s+(.+?)\s+FOR\s+(\d+)\s+POINTS?(?:\s+OF\s+DAMAGE)?!?$")
_RE_MM3_MISSES = re.compile(r"^(.+?)\s+MISSES!?$")

_RE_COMBAT = re.compile(
    r"^(.+?)\s+("
    + "|".join(re.escape(k) for k in sorted(_COMBAT_VERBS_KO, key=len, reverse=True))
    + r")(.*)$"
)
_COMPOUND_BOUNDARY_RE = re.compile(r'(?:[.!?)]+"?|[:;]|\.{2,}|")\s*')


def resource_path(rel_path):
    """Resolve resource path both from source and inside PyInstaller bundle."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)


def normalize_text(text):
    """Collapse whitespace and uppercase for canonical dictionary matching."""
    return _WS_RE.sub(" ", text.strip()).upper()


def compact_text(text):
    """Remove all whitespace and uppercase for 40-column wrap-agnostic matching."""
    return _WS_RE.sub("", text.strip()).upper()


def text_hash(text):
    """First 16 uppercase hex chars of SHA-1 of whitespace-normalized uppercase text."""
    norm = normalize_text(text)
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16].upper()


def compact_hash(text):
    """First 16 uppercase hex chars of SHA-1 of whitespace-stripped uppercase text."""
    comp = compact_text(text)
    return hashlib.sha1(comp.encode("utf-8")).hexdigest()[:16].upper()


def mask_numbers(text):
    """Replace standalone integer tokens with '#' and return (masked_text, list_of_nums)."""
    nums = []

    def _repl(m):
        nums.append(m.group(0))
        return "#"

    masked = _NUM_RE.sub(_repl, normalize_text(text))
    return masked, nums


def apply_numbers(ko_template, nums):
    """Substitute '#' placeholders in ko_template sequentially with captured numbers."""
    if not nums or "#" not in ko_template:
        return ko_template
    it = iter(nums)
    out = []
    for ch in ko_template:
        if ch == "#":
            out.append(next(it, "#"))
        else:
            out.append(ch)
    return "".join(out)


class DictionaryManager:
    """Loads short UI dicts + hashed sentence dicts for a Might & Magic title."""

    def __init__(self, game_id="mm1"):
        self.game_id = game_id
        self.ui = {}
        self.context = {}
        self.items = {}
        self.item_prefixes = {}
        self.item_suffixes = {}
        self.monsters = {}
        self.spells_by_en = {}
        self.spells = []
        self.maps = []
        self.map_hints = {}
        self.map_event_hints = {}
        self.load(game_id)

    def load(self, game_id):
        self.game_id = game_id
        self.map_hints = {}
        self.map_event_hints = {}
        self.verbatim_pairs = set()
        ko_path = resource_path(f"{game_id}_ko_data.json")
        if os.path.exists(ko_path):
            with open(ko_path, encoding="utf-8") as f:
                data = json.load(f)
            self.verbatim_pairs = set(data.get("verbatim_pairs", []))
            self.ui = {normalize_text(k): v for k, v in data.get("ui", {}).items()}
            self.context = {
                ctx: {normalize_text(k): v for k, v in tbl.items()}
                for ctx, tbl in data.get("context", {}).items()
            }
            self.items = {normalize_text(k): v for k, v in data.get("items", {}).items()}
            self.item_prefixes = {normalize_text(k): v for k, v in data.get("item_prefixes", {}).items()}
            self.item_suffixes = {normalize_text(k): v for k, v in data.get("item_suffixes", {}).items()}
            self.monsters = {
                normalize_text(k): v for k, v in data.get("monsters", {}).items()
            }
            self.spells = data.get("spells", [])
            self.spells_by_en = {
                normalize_text(sp["name_en"]): sp["name_ko"]
                for sp in self.spells
                if sp.get("name_en") and sp.get("name_ko")
            }
            self.spells_by_code = {
                ("S" if sp.get("school") == "마법사" else "C", sp["level"], sp["number"]): sp["name_ko"]
                for sp in self.spells
                if sp.get("level") and sp.get("number") and sp.get("name_ko")
            }
            self.maps = data.get("maps", [])
            self.map_hints = data.get("map_hints", {})
        hints_path = resource_path(f"{game_id}_map_event_hints.json")
        if os.path.exists(hints_path):
            with open(hints_path, encoding="utf-8") as f:
                self.map_event_hints = json.load(f)

        self._hashed_path = resource_path(f"{game_id}_hashed.json")
        self._hashed_mtime = None
        self.hashed_exact = {}
        self.hashed_compact = {}
        self.hashed_templates = {}
        self.hashed_walls = {}
        self.reload_hashed_if_changed()

    def reload_hashed_if_changed(self):
        """Refresh the in-memory sentence dictionary after it is regenerated."""
        try:
            hashed_path = self._hashed_path
            if os.stat(hashed_path).st_mtime_ns == self._hashed_mtime:
                return False
            with open(hashed_path, encoding="utf-8") as f:
                mtime = os.fstat(f.fileno()).st_mtime_ns
                hdata = json.load(f)
        except (OSError, ValueError):
            return False
        if not isinstance(hdata, dict):
            return False
        tables = tuple(hdata.get(name, {}) for name in ("exact", "compact", "templates", "walls"))
        if not all(isinstance(table, dict) for table in tables):
            return False
        self.hashed_exact, self.hashed_compact, self.hashed_templates, self.hashed_walls = tables
        self._hashed_mtime = mtime
        return True

    def _match_mm3_procedural_item(self, norm):
        """Translate procedural MM3 items like 'FLAMING STEEL LONG SWORD OF POWER'."""
        if not (self.items and (self.item_prefixes or self.item_suffixes)):
            return None
        s = norm
        suffix_ko = None
        for suf_en in sorted(self.item_suffixes, key=len, reverse=True):
            if s.endswith(" " + suf_en):
                suffix_ko = self.item_suffixes[suf_en]
                s = s[: -len(suf_en) - 1].strip()
                break
        base_ko = None
        for base_en in sorted(self.items, key=len, reverse=True):
            if s == base_en or s.endswith(" " + base_en):
                base_ko = self.items[base_en]
                s = s[: len(s) - len(base_en)].strip()
                break
        if base_ko is None:
            return None
        pfx_ko = []
        if s:
            for tok in s.split():
                if tok not in self.item_prefixes:
                    return None
                pfx_ko.append(self.item_prefixes[tok])
        if not pfx_ko and not suffix_ko:
            return None
        out = " ".join(pfx_ko + [base_ko])
        if suffix_ko:
            out = f"{out} ({suffix_ko})"
        return out

    def _match_dynamic(self, norm, combat=None):
        """Match parameterized MM1 UI and combat lines dynamically."""
        m = _RE_INN.match(norm)
        if m:
            t_en = m.group(2).strip()
            t_ko = _TOWN_KO.get(t_en, t_en)
            return f"({m.group(1)}) {t_ko} 여관"
        m = _RE_VIEW.match(norm)
        if m:
            return f"'{m.group(1)}'-'{m.group(2)}' 보기"
        m = _RE_ADD_REM.match(norm)
        if m:
            return f"(CTRL)-'A'-'{m.group(1)}' 파티 추가/제거"
        m = _RE_VIEW_CHAR.match(norm)
        if m:
            return f"'{m.group(1)}'-'{m.group(2)}' 캐릭터 보기"
        m = _RE_TRY_1N.match(norm)
        if m:
            return f"누가 시도할까요 '1'-'{m.group(1)}'?"
        m = _RE_CAST_ON.match(norm)
        if m:
            return f"시전 대상: '1'-'{m.group(1)}'"
        m = _RE_TRADE_WITH.match(norm)
        if m:
            return f"교환 대상: '1'-'{m.group(1)}'"
        m = _RE_TRAIN_LV.match(norm)
        if m:
            return f"레벨 {m.group(1)} 훈련"
        m = _RE_COST_GOLD.match(norm)
        if m:
            return f"비용 {m.group(1)} 골드"
        m = _RE_GOLD_EQ.match(norm)
        if m:
            return f"골드= {m.group(1)}"
        m = _RE_NEED_MORE.match(norm)
        if m:
            return f"{m.group(1)} 더 필요"
        m = _RE_LIGHT_N.match(norm)
        if m:
            return f"빛 ({m.group(1)})"
        m = _RE_STATUE.match(norm)
        if m:
            who = m.group(1).strip()
            who_ko = self.monsters.get(who, who)
            return f"이 석상({who_ko}) 위의"
        m = _RE_STAT_KV.match(norm)
        if m:
            k = m.group(1)
            k_ko = "힘" if (self.game_id == "mm2" and k == "MGT") else _STAT_KEY_KO[k]
            val = m.group(2).strip()
            if k == "FACE" and val:
                val = _DIR_KO.get(val, val)
            elif k == "COST" and val.endswith("/DAY"):
                val = val[:-4] + "/일"
            return f"{k_ko}={val}" if val else f"{k_ko}="
        m = _RE_SLOT_STAT_KV.match(norm)
        if m:
            k_ko = _STAT_KEY_KO[m.group(2)]
            val = m.group(3).strip()
            return f"{m.group(1)} {k_ko}= {val}" if val else f"{m.group(1)} {k_ko}="
        m = _RE_COND_KV.match(norm)
        if m:
            parts = [p.strip() for p in m.group(1).split(",") if p.strip()]
            ko_parts = [_COND_KO.get(p, p) for p in parts]
            return "상태= " + ",".join(ko_parts)
        m = _RE_CHAR_HDR.match(norm)
        if m:
            sx = "남" if m.group(1) == "M" else "여"
            al = _ALIGN_KO[m.group(2)]
            rc = _RACE_KO[m.group(3)]
            job = m.group(4)
            return f": {sx} {al} {rc}" + (f" {_CLASS_KO[job]}{m.group(5)}" if job else "")
        m = _RE_FIGHT_WHICH.match(norm)
        if m:
            return f"공격 대상 'A'-'{m.group(1)}'?"
        m = _RE_SHOOT_WHICH.match(norm)
        if m:
            return f"사격 대상 'A'-'{m.group(1)}'?"
        m = _RE_CAST_ALPHA.match(norm)
        if m:
            return f"시전 대상: 'A'-'{m.group(1)}'"
        m = _RE_EXCHANGE.match(norm)
        if m:
            return f"자리 교대 대상 (1-{m.group(1)})?"
        m = _RE_GIVE_UP.match(norm)
        if m:
            return f"모든 {_GIVE_KO[m.group(1)]}을(를) 포기하겠습니까 (Y/N)?"
        m = _RE_MAGIC_TRAP.match(norm)
        if m:
            return f"마법 ({m.group(1)})  함정 ({m.group(2)})"
        m = _RE_CURRENTLY.match(norm)
        if m:
            return f"(현재={m.group(1)})"
        m = _RE_MAX_DMG.match(norm)
        if m:
            return f"최대 피해 = {m.group(1)}"
        m = _RE_SPEED_EQ.match(norm)
        if m:
            return f"속도 = {m.group(1)}"
        m = _RE_FEET_UNDER.match(norm)
        if m:
            return f"지하 {m.group(1)}피트"
        m = _RE_MON_PLUS.match(norm)
        if m:
            return f"몬스터 +{m.group(1)}"
        m = _RE_PTY_PLUS.match(norm)
        if m:
            return f"파티 +{m.group(1)}"
        m = _RE_ROUND_NUM.match(norm)
        if m:
            return f"라운드 #{m.group(1)}"
        m = _RE_OPTIONS_FOR.match(norm)
        if m:
            name = m.group(1).strip()
            return f"{name} 행동 선택" if name else "행동 선택:"
        m = _RE_MONSTER_SLOT.match(norm)
        if m:
            name_en = m.group(3).strip()
            mon_ko = self.monsters.get(name_en)
            if mon_ko is not None:
                pfx, slot = m.group(1), m.group(2)
                st = m.group(4)
                if st:
                    st_ko = _MON_STATUS_KO.get(st, st)
                    return f"{pfx}{slot} {mon_ko} ({st_ko})"
                return f"{pfx}{slot} {mon_ko}"
        m = _RE_ATTACK_MISS.match(norm)
        if m:
            cnt = "1" if m.group(1) == "ONCE" else m.group(2)
            return f"{cnt}회 공격 — 빗나갔습니다!"
        m = _RE_ATTACK_HIT.match(norm)
        if m:
            atk_cnt = "1" if m.group(1) == "ONCE" else m.group(2)
            if m.group(3):
                hit_cnt = "1" if m.group(3) == "ONCE" else m.group(4)
                return f"{atk_cnt}회 공격 — {hit_cnt}회 명중, {m.group(5)} 피해!"
            return f"{atk_cnt}회 공격 — {m.group(5)} 피해!"
        m = _RE_CHAR_FOUND_RES.match(norm)
        if m:
            who = m.group(1).strip()
            if not who.endswith("YOU"):
                return f"{who}: {_GIVE_KO[m.group(3)]} {m.group(2)} 발견!"
        m = _RE_CHAR_FOUND_ITEM.match(norm)
        if m:
            who = m.group(1).strip()
            item_en = m.group(2).strip()
            item_ko = self._item_ko(item_en)
            if not who.endswith("YOU") and item_ko is not None:
                return f"{who}: {item_ko} 발견!"
        m = _RE_MARKET_SPECIAL.match(norm)
        if m:
            return f"오늘의 특가, 무제한 식량! 개당 {m.group(1)} 골드"
        m = _RE_CURSED_TO_ATK.match(norm)
        if m:
            return f"*** 저주 -{m.group(1)} (공격)"
        m = _RE_BUFF_TO_ATK.match(norm)
        if m:
            return f"{_BUFF_KO[m.group(1)]} +{m.group(2)} (공격)"
        m = _RE_NUM_TO_ATK.match(norm)
        if m:
            return f"공격 {m.group(1).replace(' ', '')}"
        m = _RE_HP_AC_PAIR.match(norm)
        if m:
            return f"체력 = {m.group(1)}  방어 = {m.group(2)}"
        m = _RE_ID_BOOL.match(norm)
        if m:
            lbl = {
                "BONUS ON TOUCH": "접촉 보너스",
                "SPECIAL ABILITY": "특수 능력",
                "MAGIC RESISTANCE": "마법 저항",
            }[m.group(1)]
            return f"{lbl} {'있음' if m.group(2) == 'Y' else '없음'}"
        m = _RE_CREATE_ATTR_TAIL.match(norm)
        if m:
            tail_map = {
                "SELECT A CLASS": "직업 선택",
                "(1-6)": "(1-6)",
                "'ENT' TO RE-ROLL": "'ENT' 다시 굴림",
            }
            return f"{_LONG_STAT_KO[m.group(1)]}= {m.group(2)}   {tail_map[m.group(3)]}"
        m = _RE_VIEW_ALL_ROW.match(norm)
        if m:
            cls_ko = _CLASS_KO.get(m.group(4), "없음")
            return f"{m.group(1)} {m.group(2).strip()} {m.group(3)} {cls_ko}"
        m = _RE_HOW_MUCH.match(norm)
        if m:
            val = m.group(1).strip()
            return f"얼마나: {val}" if val else "얼마나:"
        m = _RE_FLY_TO.match(norm)
        if m:
            val = m.group(1).strip()
            return f"비행 구역 (A-E): {val}" if val else "비행 구역 (A-E):"
        m = _RE_ONE_FOUR.match(norm)
        if m:
            val = m.group(1).strip()
            return f"번호 (1-4): {val}" if val else "번호 (1-4):"
        m = _RE_DIR_PROMPT.match(norm)
        if m:
            val = m.group(1).strip()
            return f"방향 (N,E,S,W): {val}" if val else "방향 (N,E,S,W):"
        m = _RE_SQUARES_PROMPT.match(norm)
        if m:
            val = m.group(1).strip()
            return f"이동 칸 수 (0-9): {val}" if val else "이동 칸 수 (0-9):"
        m = _RE_MONSTER_COLON.match(norm)
        if m:
            mon_ko = self.monsters.get(m.group(1).strip())
            if mon_ko is not None:
                return f"{mon_ko}:"
        m = _RE_MM2_EACH_SURV_EXP.match(norm)
        if m:
            more = " 추가" if m.group(2) else ""
            return f"생존자 1인당 경험치 {m.group(1)}{more} 획득!"
        m = _RE_RECEIVES_ITEM.match(norm)
        if m:
            who = m.group(1).strip()
            item_en = m.group(2).strip()
            item_ko = self.items.get(item_en, item_en)
            return f"{who}: {item_ko} 획득!"
        m = _RE_EACH_SHARE.match(norm)
        if m:
            return f"1인당 분배금: {m.group(1)} 골드"
        m = _RE_FOUND_RES.match(norm)
        if m:
            return f"{_GIVE_KO[m.group(2)]} {m.group(1)} 발견!"
        m = _RE_NUM_RES.match(norm)
        if m:
            lbl = "경험치" if m.group(2) == "EXP" else _GIVE_KO[m.group(2)]
            return f"{lbl} {m.group(1)}!"
        m = _RE_EXP_PTS.match(norm)
        if m:
            return f"경험치 {m.group(1)} 획득."
        m = _RE_GP_EA.match(norm)
        if m:
            return f"개당 {m.group(1)} 골드"
        m = _RE_WELCOME_NAME.match(norm)
        if m:
            return f"어서 오세요: {m.group(1).strip()}"
        m = _RE_GAINED_STAT.match(norm)
        if m:
            lbl = {"HIT POINTS": "체력(HP)", "SPELL POINTS": "주문력(SP)", "EXPERIENCE POINTS": "경험치"}[m.group(2)]
            return f"{lbl} {m.group(1)}을 얻었습니다!"
        m = _RE_NOW_LEVEL.match(norm)
        if m:
            return f"축하합니다! 레벨 {m.group(1)}이 되었습니다!"
        m = _RE_NUM_ATTACKS.match(norm)
        if m:
            return f"공격 횟수 = {m.group(1)}"
        m = _RE_HP_AC_EQ.match(norm)
        if m:
            return f"{'체력' if m.group(1) == 'HP' else '방어'} = {m.group(2)}"
        m = _RE_MAGIC_RES.match(norm)
        if m:
            return f"마법 저항 {m.group(1)}"
        m = _RE_CURSED_MINUS.match(norm)
        if m:
            return f"*** 저주 -{m.group(1)} ***"
        m = _RE_SEARCH_RES.match(norm)
        if m:
            tail = m.group(1).strip()
            tail_ko = self.ui.get(tail, tail)
            return f"수색: {tail_ko}"
        m = _RE_PROT_FROM.match(norm)
        if m:
            plus = "+" if m.group(2) else ""
            tail = f" {plus}{m.group(3)}" if m.group(3) else ""
            return f"보호 중인 속성: {_ELEM_KO[m.group(1)]}{tail}"
        m = _RE_PROT_ELEM.match(norm)
        if m:
            plus = "+" if m.group(2) else ""
            return f"{_ELEM_KO[m.group(1)]} {plus}{m.group(3)}"
        m = _RE_BUFF_PLUS.match(norm)
        if m:
            return f"{_BUFF_KO[m.group(1)]} +{m.group(2)}"
        m = _RE_LOCATION.match(norm)
        if m:
            loc = m.group(1).strip()
            if loc in _LOC_KO:
                loc_ko = _LOC_KO[loc]
            else:
                mf = _RE_FEET_UNDER.match(loc)
                loc_ko = f"지하 {mf.group(1)}피트" if mf else loc
            return f"위치: {loc_ko}"
        m = _RE_MAP_SECTOR.match(norm)
        if m:
            return f"지도 구역: {m.group(1).strip()}"
        m = _RE_COORD_XY.match(norm)
        if m:
            prefix = "지상" if m.group(1) == "SURFACE" else "실내"
            return f"{prefix}: X={m.group(2)} Y={m.group(3)}" if m.group(3) else f"{prefix}: X={m.group(2)}"
        m = _RE_FACING_DIR.match(norm)
        if m:
            return f"방향: {_DIR_KO[m.group(1)]}"
        m = _RE_CREATE_ATTR.match(norm)
        if m:
            val = m.group(2).strip()
            return f"{_LONG_STAT_KO[m.group(1)]}= {val}" if val else f"{_LONG_STAT_KO[m.group(1)]}="
        m = _RE_CREATE_PROF.match(norm)
        if m:
            k, v = m.group(1), m.group(2).strip()
            val_ko = _CLASS_KO.get(v) or _RACE_KO.get(v) or _ALIGN_KO.get(v) or _SEX_KO.get(v) or v
            return f"{_PROF_KO[k]}= {val_ko}"
        m = _RE_CAST_SPELL_LV.match(norm)
        if m:
            val = m.group(1).strip()
            return f"주문 시전: 레벨= {val}" if val else "주문 시전: 레벨="
        m = _RE_PCT_RESIST.match(norm)
        if m:
            return f"{m.group(2)} 골드에 저항력 {m.group(1)}%"
        m = _RE_YOUR_COLOR.match(norm)
        if m:
            return f"{m.group(1)}, 당신의 색은 무엇입니까 (1-8)?"
        m = _RE_ASTRAL_PROJ.match(norm)
        if m:
            if "ZAP!" in norm:
                return f"아스트랄 투영기 #{m.group(1)}, 찌릿!"
            return f"아스트랄 투영기 #{m.group(1)}"
        m = _RE_CLERICS_OF.match(norm)
        if m:
            return f"우리는 {_DIR_KO[m.group(1)]}쪽의 성직자들입니다."
        m = _RE_DOOR_NUM.match(norm)
        if m:
            return f"문 번호 {m.group(1)}"
        m = _RE_HERATIO_FULL.match(norm)
        if m:
            if norm.startswith("HERATIO HARPER SINGS:"):
                return f'헤라티오 하퍼가 노래합니다: "오늘의 암호는 {m.group(1)}이니, 이 구역을 떠나면 바꿀지도 모르지!"'
            return f'"오늘의 암호는 {m.group(1)}이니, 이 구역을 떠나면 바꿀지도 모르지!"'
        m = _RE_PLUS_STAT.match(norm)
        if m:
            st = m.group(2)
            st_ko = (
                "힘" if (self.game_id == "mm2" and st == "MIGHT")
                else _LONG_STAT_KO.get(st)
                or {"EXPERIENCE": "경험치", "EXP": "경험치", "GOLD": "골드", "GEMS": "보석", "FOOD": "식량"}[st]
            )
            num = m.group(1)
            return f"{st_ko} +{num}" if num else f"{st_ko} +"
        m = _RE_QUEST_COMPLETE.match(norm)
        if m:
            return f"'훌륭하네, 퀘스트 완료! +{m.group(1)} 경험치'"
        m = _RE_STAB_DIAL.match(norm)
        if m:
            return f"안정화 다이얼 #{m.group(1)} 설정 (A-Z)?"
        m = _RE_HIGH_COURT.match(norm)
        if m:
            return f"고등 법원 선고: 징역 {m.group(1)}년"
        m = _RE_LEVITATION_SAVES.match(norm)
        if m:
            return f"{m.group(1)}, 공중 부양이 구해주었습니다!"
        m = _RE_ANSWER_DOTS.match(norm)
        if m:
            lbl, delim, tail = m.group(1), m.group(2), (m.group(3) or "").strip()
            if lbl == "ANSWER":
                head = f"답변{delim}"
            elif lbl == "RESPONSE":
                head = f"응답{delim}"
            else:
                head = f"나는 무엇인가? {delim}"
            return f"{head} {tail}" if tail else head
        m = _RE_PERF_TOTAL.match(norm)
        if m:
            ko = self.lookup(m.group(1))
            if ko is not None:
                return f"{ko} {m.group(2)}"
        m = _RE_MM2_RES_TAKES.match(norm)
        if m:
            actor = m.group(1).strip()
            actor_ko = self.monsters.get(actor, actor)
            return f"{actor_ko}: 저항하여 {m.group(2)} 피해!"
        m = _RE_TAKES_DMG.match(norm)
        if m:
            actor = m.group(1).strip()
            actor_ko = self.monsters.get(actor, actor)
            return f"{actor_ko}: {m.group(2)} 피해!"
        if norm.endswith(" CASTS AND INVOKES POWER!"):  # one of MM2's monster actions, not a spell name
            actor = norm[:-len(" CASTS AND INVOKES POWER!")]
            return f"{self.monsters.get(actor, actor)}: 힘을 불러냅니다!"
        m = _RE_CASTS_SPELL.match(norm)
        if m:
            actor = m.group(1).strip()
            actor_ko = self.monsters.get(actor, actor)
            sp = (m.group(2) or "").rstrip("!., ").strip()
            if not sp:
                return f"{actor_ko}: 주문 시전:"
            sp_ko = _MON_SPELL_KO.get(sp) or self.spells_by_en.get(sp) or self.ui.get(sp) or sp
            return f"{actor_ko}: {sp_ko} 시전!"
        m = _RE_CASTS.match(norm)
        if m:
            actor = m.group(1).strip()
            sp = m.group(2).rstrip("!., ")
            actor_ko = self.monsters.get(actor, actor)
            sp_ko = _MON_SPELL_KO.get(sp) or self.spells_by_en.get(sp) or self.ui.get(sp) or sp
            return f"{actor_ko}: {sp_ko} 시전!"
        m = _RE_BREATHES.match(norm)
        if m:
            actor = m.group(1).strip()
            el = m.group(2).rstrip("!., ")
            actor_ko = self.monsters.get(actor, actor)
            el_ko = _BREATH_KO.get(el, el)
            return f"{actor_ko}: {el_ko} 브레스!"
        m = _RE_AND_EFFECT.match(norm)
        if m:
            eff = m.group(1).strip()
            eff_ko = _COMBAT_VERBS_KO.get(eff) or _COMBAT_VERBS_KO.get(eff.rstrip("!. "))
            if eff_ko is not None:
                return f"그리고 {eff_ko}"
        m = _RE_TWO_HOTKEYS.match(norm)
        if m:
            k1 = self.ui.get(m.group(1).strip())
            k2 = self.ui.get(m.group(2).strip())
            if k1 and k2:
                return f"{k1}  {k2}"
        m = _RE_MM2_CREATE_ATTR.match(norm)
        if m:
            stat = m.group(2)
            stat_ko = "힘" if (self.game_id == "mm2" and stat == "MIGHT") else _LONG_STAT_KO[stat]
            val = m.group(3).strip()
            return f"{m.group(1)} - {stat_ko}= {val}" if val else f"{m.group(1)} - {stat_ko}="
        m = _RE_MM2_PROF_EQ.match(norm)
        if m:
            k, v = m.group(1), m.group(2).strip()
            lbl = {"CLASS": "직업", "RACE": "종족", "ALIGN": "성향", "SEX": "성별"}[k]
            if not v:
                return f"{lbl}="
            v_ko = _CLASS_KO.get(v) or _RACE_KO.get(v) or _ALIGN_KO.get(v) or _SEX_KO.get(v) or v
            return f"{lbl}= {v_ko}"
        m = _RE_MM2_CHAR_HIRE.match(norm)
        if m:
            return f"캐={m.group(1)} / 용={m.group(2)}"
        m = _RE_MM2_EXCH_STAT.match(norm)
        if m:
            return f"능력치 ({m.group(1)})과(와) 교환할 능력치 (A-G)?"
        m = _RE_MM2_RANGE_PROMPT.match(norm)
        if m:
            lbl = {
                "WHO WILL TRY": "누가 시도할까요",
                "EXCHANGE": "자리 교대",
                "*EXCHANGE": "*자리 교대",
                "WITH": "대상",
                "DISMISS WHOM": "누구를 해고할까요",
                "WHO WILL BE CLEANSED": "정화할 대상",
                "A SCALE! WHO WILL STEP ON": "저울! 누가 올라갈까요",
            }[m.group(1).replace("  ", " ")]
            q = "?" if norm.endswith("?") else ""
            return f"{lbl} (1-{m.group(2)}){q}"
        m = _RE_MM2_ALPHA_PROMPT.match(norm)
        if m:
            lbl = {"WHICH": "선택", "ON WHICH": "대상", "FIGHT WHICH": "공격 대상", "SHOOT WHICH": "사격 대상"}[m.group(1)]
            return f"{lbl} (A-{m.group(2)})?"
        m = _RE_MM2_VALID_DRIVES.match(norm)
        if m:
            return f"사용 가능한 드라이브: A - {m.group(1)}"
        if self.game_id == "mm2":
            m = _RE_MM2_IS_COND.match(norm)
            if m:
                actor = m.group(1).strip()
                actor_ko = self.monsters.get(actor, actor)
                cond_ko = _COND_KO[m.group(2)]
                return f"{actor_ko}: {cond_ko}!" if norm.endswith("!") else f"{actor_ko}: {cond_ko}"
        m = _RE_MM2_TIMES_MISS.match(norm)
        if m:
            return f"{m.group(1)}회 공격 — 빗나갔습니다!"
        m = _RE_MM2_TIMES_HIT.match(norm)
        if m:
            atk = m.group(1) or "1"
            if m.group(2):
                return f"{atk}회 공격 — {m.group(2)}회 명중, {m.group(3)} 피해!"
            return f"{atk}회 공격 — {m.group(3)} 피해!"
        m = _RE_MM2_HOLY_BONUS.match(norm)
        if m:
            return f"성스러운 축복 +{m.group(1)}"
        m = _RE_MM2_CURSED_ATK.match(norm)
        if m:
            return f"저주 -{m.group(1)}"
        m = _RE_MM2_PCT_STAT.match(norm)
        if m:
            lbl = "마법" if m.group(1) == "MAGIC" else "힘"
            return f"{lbl} {m.group(2)}%"
        m = _RE_MM2_EACH_SHARE.match(norm)
        if m:
            out = f"1인당 분배: {_GIVE_KO[m.group(2)]} {m.group(1)}"
            if m.group(3):
                out += f" + {_GIVE_KO[m.group(4)]} {m.group(3)}"
            return out
        m = _RE_MM2_CONTENTS_TRAP.match(norm)
        if m:
            return f"마법 ({m.group(1)}), 함정 ({m.group(2)})"
        m = _RE_MM2_YOU_FOUND_A.match(norm)
        if m:
            it_en = m.group(1).strip()
            it_ko = self._item_ko(it_en) or it_en
            return f"발견: {it_ko}!"
        m = _RE_MM2_ARENA_WIN.match(norm)
        if m:
            return f"승리! {m.group(1)} 골드를 획득했습니다."
        m = _RE_MM2_WORTHY_EXP.match(norm)
        if m:
            return f"자격을 갖춘 모든 이의 경험치가 {m.group(1)} 증가했습니다!"
        for rule, ko in _MM2_QUEST_RULES:
            m = rule.match(norm)
            if m:
                name = m.group(1).strip()
                return ko.format(self._item_ko(name) or self.monsters.get(name) or name)
        m = _RE_MM2_FEEDING.match(norm)
        if m:
            return f"A) 실컷 먹기 (식량 {m.group(1)}까지)"
        m = _RE_MM2_NEED_GOLD.match(norm)
        if m:
            return f"죄송하지만 {m.group(1)} 골드가 더 필요합니다."
        m = _RE_MM2_NEED_EXP.match(norm)
        if m:
            return f"경험치 {m.group(1)} 더 필요"
        m = _RE_MM2_TRAIN_LV.match(norm)
        if m:
            return f"레벨 {m.group(1)} 훈련"
        m = _RE_MM2_COST_GOLD.match(norm)
        if m:
            v_ko = "무료" if m.group(1) == "FREE" else f"{m.group(1)} 골드"
            return f"비용 = {v_ko}"
        m = _RE_MM2_GAINED_HP.match(norm)
        if m:
            sp_tail = " 및 새 주문 습득!" if m.group(2) else " 획득!"
            return f"체력(HP) {m.group(1)}{sp_tail}"
        m = _RE_MM2_TEMPLE_HEAL.match(norm)
        if m:
            who = m.group(1).strip()
            return f"{who}: 치유되었습니다." if m.group(2) == "HAS BEEN HEALED" else f"{who}: 건강합니다."
        m = _RE_MM2_CTRL_TOGGLE.match(norm)
        if m:
            lbl = "1) 효과음" if m.group(1).startswith("1)") else "2) 이동음"
            return f"{lbl} / {'켜기' if m.group(2) == 'ON' else '끄기'}"
        m = _RE_MM2_SLASH_ONOFF.match(norm)
        if m:
            return f"/ {'켜기' if m.group(1) == 'ON' else '끄기'}"
        m = _RE_MM2_CTRL_DISP.match(norm)
        if m:
            d_val = m.group(1).strip()
            d_ko = self.ui.get(d_val, d_val)
            return f"3) 성향: {d_ko}"
        m = _RE_MM2_CTRL_DELAY.match(norm)
        if m:
            return f"4) 지연 속도 {m.group(1)}"
        m = _RE_MM2_ID_KV.match(norm)
        if m:
            key = m.group(1)
            lbl = {"IDENTIFY": "감정", "CLASS RATING(S)": "장착 직업", "EQUIPABLE": "장착 가능", "USE ITEM": "사용 효과"}[key]
            val = m.group(2).strip()
            if key == "IDENTIFY":
                val_ko = self._item_ko(val) or self.items.get(val) or self.ui.get(val) or val
            elif key == "CLASS RATING(S)":
                if val == "( CLASSLESS )":
                    val_ko = "( 제한 없음 )"
                else:
                    codes = [c.strip() for c in val.split(",") if c.strip()]
                    if codes and all(c in _MM2_CLS_CHAR_KO for c in codes):
                        sep = ", " if len(codes) <= 4 else ","
                        val_ko = sep.join(_MM2_CLS_CHAR_KO[c] for c in codes)
                    else:
                        val_ko = self.ui.get(val) or val
            else:
                val_ko = self.ui.get(val) or self.spells_by_en.get(val) or self._item_ko(val) or val
            return f"{lbl} - {val_ko}"
        m = _RE_MM2_ID_EQ.match(norm)
        if m:
            lbl = "충전 횟수" if m.group(1) == "CHARGES" else "방어 보너스"
            return f"{lbl} = {m.group(2).strip()}"
        m = _RE_MM2_ID_DMG.match(norm)
        if m:
            return f"피해량 = {m.group(1)}"
        m = _RE_MM2_ID_SPNUM.match(norm)
        if m:
            ms = re.fullmatch(r"([CS])\s*(\d+)-(\d+)", m.group(1))
            if ms:
                school_ch, lv, num = ms.group(1), int(ms.group(2)), int(ms.group(3))
                sp_ko = self.spells_by_code.get((school_ch, lv, num))
                school_ko = "마법사" if school_ch == "S" else "성직자"
                if sp_ko:
                    return f"{school_ko} {lv}-{num} ({sp_ko})"
            return f"주문 번호 {m.group(1)}"
        m = _RE_MM2_MON_PAREN.match(norm)
        if m:
            lbl = {
                "UNDEAD": "언데드",
                "SPECIAL POWER": "특수 능력",
                "BONUS ON TOUCH": "접촉 보너스",
                "MAGIC RESISTANCE": "마법 저항",
            }[m.group(1)]
            val = m.group(2).strip()
            val_ko = (
                {"Y": "있음", "N": "없음", "YES": "있음", "NO": "없음"}.get(val)
                or _TOUCH_KO.get(val)
                or self.ui.get(val, val)
            )
            return f"{lbl} ({val_ko})"
        m = _RE_MM2_RES_LINE.match(norm)
        if m:
            lbl = {
                "MAGIC": "마법", "ENERGY": "에너지", "FIRE": "화염", "SLEEP": "수면",
                "ELECTRICITY": "전기", "POISON": "독", "COLD": "냉기", "ACID": "산성",
            }[m.group(1)]
            tail = f" {m.group(2)}" if m.group(2) else ""
            return f"{lbl} 저항{tail}"
        if self.game_id == "mm2":
            cast = re.fullmatch(r"CAST SPELL LEVEL\s*[:=]\s*([1-9])\s*NUMBER\s*[:=]\s*(\d*)", norm)
            if cast:
                return f"시전 주문 레벨: {cast[1]}  번호: {cast[2]}".rstrip()
            swap = re.fullmatch(r"EXCHANGE STAT \(([A-G])\) WITH STAT \( REROLL", norm)
            if swap:
                return f"능력치 ({swap[1]}) 교환 / 다시 굴리기"
        m = _RE_MM2_CAST_SPELL_LV.match(norm)
        if m:
            return f"시전 주문 레벨: {m.group(1)}"
        m = _RE_MM2_NUMBER_COLON.match(norm)
        if m:
            return f"번호: {m.group(1)}"
        m = _RE_MM2_BATTLES_FULL.match(norm)
        if m:
            return f"전투: {m.group(1)}승 / {m.group(2)}패"
        m = _RE_MM2_WON_SLASH.match(norm)
        if m:
            return f"{m.group(1)}승 /"
        m = _RE_MM2_LOST_DOT.match(norm)
        if m:
            return f"{m.group(1)}패"
        if self.game_id == "mm2":
            m = _RE_MM2_GUILD_SPELL.match(norm)
            if m:
                # The spell number starts 12 columns after "D)", so the school stays the game's own letter.
                code = m.group(3).replace(" ", "") if m.group(3) else ""
                return " ".join(filter(None, (m.group(1), "주문", m.group(2), code, (m.group(4) or "").strip())))
        m = _RE_MM2_FINAL_SCORE.match(norm)
        if m:
            return f"최종 점수: {m.group(1)}"
        m = _RE_MM2_DISK_DRIVE.match(norm)
        if m:
            drv = m.group(2)
            return f"D - 디스크 {m.group(1)} - 드라이브 {drv}" if drv else f"D - 디스크 {m.group(1)} - 드라이브"
        m = _RE_MM2_CHAR_HDR.match(norm)
        if m:
            sx = "남" if m.group(2) == "M" else "여"
            al = _ALIGN_KO[m.group(3)]
            rc = _RACE_KO[m.group(4)]
            job = m.group(5)
            return f"{m.group(1).strip()}: {sx} {al} {rc}" + (f" {_CLASS_KO[job]}{m.group(6)}" if job else "")
        m = _RE_MM2_THIEVERY.match(norm)
        if m:
            return f"도적기술 {m.group(1)}%"
        m = _RE_MM2_TOWN_HDR.match(norm)
        if m and m.group(2) in _MM2_TOWN_KO:
            return f"({m.group(1)}-{_MM2_TOWN_KO[m.group(2)]})"
        m = _RE_MM2_CLS_LV.match(norm)
        if m:
            return f"{_MM2_CLS_CHAR_KO[m.group(1)]}/{m.group(2)}"
        m = _RE_MM2_PATH.match(norm)
        if m:
            return f"경로: {m.group(1).strip()}"
        m = _RE_MM2_NAME_INPUT.match(norm)
        if m:
            return f"이름: {m.group(1).strip()}"
        m = _RE_MM2_N_MORE.match(norm)
        if m:
            return f"외 {m.group(1)}마리"
        if self.game_id == "mm2":  # monsters past the 10th: "+11 Hunchbacks", or "Hunchbacks" under "+ 11 more"
            m = re.fullmatch(r"(?:\+\s*(\d+)\s+)?(\S.*)", norm)
            mon = m and (self.monsters.get(m[2]) or (m[2].endswith("S") and self.monsters.get(m[2][:-1])))
            if mon:
                return f"+{m[1]} {mon}" if m[1] else mon
        m = _RE_MM2_NTH_BATTLE.match(norm)
        if m:
            return f"{m.group(1)}번째 전투"
        m = _RE_MM2_WON_BATTLE.match(norm)
        if m:
            return f"일행이 {m.group(1)}번째 전투에서 승리했습니다!"
        m = _RE_MM2_COORD_PROMPT.match(norm)
        if m:
            return f"{m.group(1)} 좌표 (0-15)?"
        m = _RE_MM2_INSERT_DISK.match(norm)
        if m:
            return f"드라이브 {m.group(2)}에 디스크 {m.group(1)}을(를) 넣고 ENTER를 누르세요"

        # Multi-token single-space hotkey sequences (e.g. 'Options: A-Attack B-Bribe H-Hide R-Run')
        toks = norm.split()
        if len(toks) >= 2:
            pfx_ko = []
            start_idx = 0
            if toks[0] in ("OPTIONS:", "BRIBE") and (toks[0] == "OPTIONS:" or (len(toks) >= 3 and toks[1] == "WITH:")):
                if toks[0] == "OPTIONS:":
                    pfx_ko.append(self.ui.get("OPTIONS:", "선택:"))
                    start_idx = 1
                else:
                    pfx_ko.append(self.ui.get("BRIBE WITH:", "뇌물 선택:"))
                    start_idx = 2
            rest_toks = toks[start_idx:]
            if len(rest_toks) >= 2 and all(_RE_MM2_HOTKEY_TOK.match(t) and t in self.ui for t in rest_toks):
                return " ".join(pfx_ko + [self.ui[t] for t in rest_toks])

        if self.game_id == "mm3":
            proc = self._match_mm3_procedural_item(norm)
            if proc is not None:
                return proc
            m = _RE_MM3_HITS_FOR.match(norm)
            if m:
                atk = self.monsters.get(m.group(1).strip(), m.group(1).strip())
                tgt = self.monsters.get(m.group(2).strip(), m.group(2).strip())
                return f"{atk}: {tgt}에게 {m.group(3)} 피해!"
            m = _RE_MM3_MISSES.match(norm)
            if m:
                atk = self.monsters.get(m.group(1).strip(), m.group(1).strip())
                return f"{atk}: 빗나갔습니다!"

        m = _RE_COMBAT.match(norm)
        if m:
            actor = m.group(1).strip()
            verb = m.group(2)
            tail = m.group(3).strip().rstrip("!. ")
            if self.game_id in ("mm1", "mm2") and combat is not True and tail and actor not in self.monsters and tail not in self.monsters:
                return None
            actor_ko = self.monsters.get(actor, actor)
            verb_ko = _COMBAT_VERBS_KO[verb]
            if tail:
                tail_ko = self.monsters.get(tail, tail)
                return f"{actor_ko}: {tail_ko} {verb_ko}"
            return f"{actor_ko}: {verb_ko}"
        return None

    def lookup_sentence(self, text):
        """Only curated whole sentences, never a generated combat or numeric match."""
        return self.hashed_exact.get(text_hash(text)) or self.hashed_compact.get(compact_hash(text))

    def _lookup_curated_part(self, norm_part):
        ko = self.lookup_sentence(norm_part)
        if ko is not None:
            return ko
        if len(norm_part) >= 5 and any(c in norm_part for c in ".!?:"):
            return self.ui.get(norm_part)
        return None

    def lookup_compound_sentence(self, text, max_parts=3):
        """Resolve runtime puts(A)+puts(B)[+puts(C)] glued paragraphs from curated sentence parts."""
        direct = self.lookup_sentence(text)
        if direct is not None:
            return direct
        norm = normalize_text(text)
        if len(norm) < 16 or max_parts < 2:
            return None
        split_positions = [
            m.end() for m in _COMPOUND_BOUNDARY_RE.finditer(norm)
            if 4 <= m.end() <= len(norm) - 4
        ]
        if not split_positions or len(split_positions) > 16:
            return None

        def _solve(sub, depth):
            ko = self._lookup_curated_part(sub)
            if ko is not None:
                return ko
            if depth <= 1:
                return None
            for m in _COMPOUND_BOUNDARY_RE.finditer(sub):
                pos = m.end()
                if pos < 4 or pos > len(sub) - 4:
                    continue
                left = sub[:pos].strip()
                right = sub[pos:].strip()
                if not left or not right:
                    continue
                ko_l = self._lookup_curated_part(left)
                if ko_l is None:
                    continue
                ko_r = _solve(right, depth - 1)
                if ko_r is not None:
                    return f"{ko_l} {ko_r}"
            return None

        return _solve(norm, max_parts)

    def _item_ko(self, name):
        """Item name, with or without the bonus printed after it ('SILVER SHLD +1', 'MIGHT+5')."""
        if name in self.items:
            return self.items[name]
        m = re.match(r"^(.*[A-Z)])\s*\+\s*(\d{1,3})$", name)
        ko = m and (self.items.get(m.group(1)) or self.ui.get(m.group(1)))
        if m and not ko and m.group(1) in _MM2_BONUS_ELEMENTS:
            ko = self.lookup(m.group(1))
        return f"{ko} +{m.group(2)}" if ko else None

    def lookup(self, text, ctx=None, *, combat=None):
        """Translate a single line or joined paragraph; return Korean string or None."""
        norm = normalize_text(text)
        if not norm:
            return None

        if ctx == "spellbook" and norm in self.spells_by_en:
            return self.spells_by_en[norm]
        if ctx == "roster" and norm in _MM2_CLS_ABBR_KO:
            return _MM2_CLS_ABBR_KO[norm]
        if ctx == "controls" and norm in ("ON", "4) DELAY"):
            return "켜기" if norm == "ON" else "4) 지연 속도"
        if ctx == "quickref_cond":
            parts = [p.strip() for p in norm.replace(",", " ").split() if p.strip()]
            if parts and all(p in _COND_KO for p in parts):
                return ",".join(_COND_KO[p] for p in parts)

        # 1. Context-specific short UI match
        if ctx and ctx in self.context:
            val = self.context[ctx].get(norm)
            if val is not None:
                return val

        # 2. Exact short UI / item / monster / spell match
        for table in (self.ui, self.items, self.monsters, self.spells_by_en):
            val = table.get(norm)
            if val is not None:
                return val
        val = self._item_ko(norm)
        if val is not None:
            return val

        # 3. Exact hashed sentence match + compact wrap-agnostic hash match
        val = self.hashed_exact.get(text_hash(norm))
        if val is not None:
            return val
        val = self.hashed_compact.get(compact_hash(norm))
        if val is not None:
            return val

        # 4. Number-templated match (#) in UI or hashed templates
        masked, nums = mask_numbers(norm)
        if nums:
            val = self.ui.get(masked)
            if val is not None:
                return apply_numbers(val, nums)
            val = self.hashed_templates.get(text_hash(masked))
            if val is not None:
                return apply_numbers(val, nums)
            val = self.hashed_templates.get(compact_hash(masked))
            if val is not None:
                return apply_numbers(val, nums)

        # 5. Dynamic regex rules (Inn title, 'A'-'F', combat verbs, etc.)
        dyn = self._match_dynamic(norm, combat)
        if dyn is not None:
            return dyn

        # 5b. Compound curated sentence fallback (single-line glued puts(A)+puts(B))
        comp = self.lookup_compound_sentence(norm)
        if comp is not None:
            return comp

        # 6. Trailing punctuation fallback (e.g., tavern rumors ending with '!')
        if norm.endswith(("!", ".")):
            base = norm.rstrip("!. ")
            if base and base != norm:
                val = self.ui.get(base)
                if val is not None:
                    return val
                val = self.hashed_exact.get(text_hash(base))
                if val is not None:
                    return val
                val = self.hashed_compact.get(compact_hash(base))
                if val is not None:
                    return val

        return None
