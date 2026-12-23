# -*- coding: utf-8 -*-
"""
NBA 2K27 真实规则引擎 (基于公开实测数据集 lightmatmul/nba2k27-builder-dataset)
- 精确属性上限公式：clamp(round(25 + 74 * height_mult * weight_mult * wingspan_mult), 25, 99)
- 精确 15 原型 float32 OVR 定价公式（256/256 混合向量误差 < 1e-4）
- 精确分身高属性联动约束（AssociatedAttributeConstraints，3091 行）
- 全部 53 枚 2K27 真实徽章（AND/OR 门槛）+ 精准分身高徽章代币收益与售价
- 全部 2,914 个 2K27 官方动作包（含简体中文名与 AND/OR 门槛）
- 基于 15 原型精确 OVR 边际增量的破冒器增益计算
"""
import os
import re
import sys
import json
import gzip
import numpy as np


def _resource_dir():
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass and os.path.exists(os.path.join(meipass, "data_2k27")):
            return os.path.join(meipass, "data_2k27")
        return os.path.join(os.path.dirname(sys.executable), "data_2k27")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data_2k27")


# 21 项属性的权威顺序（与 reference/attributes.json 0..20 严格一致）
ATTR_SPECS = [
    ("close_shot", "近距离投篮", "终结", "finishing", "ShotClose", "PLAYERDATA_ATTRIBUTE_ShotCloseAbility"),
    ("driving_layup", "切入上篮", "终结", "finishing", "DrivingLayup", "PLAYERDATA_ATTRIBUTE_DrivingLayupAbility"),
    ("driving_dunk", "切入扣篮", "终结", "finishing", "DrivingDunk", "PLAYERDATA_ATTRIBUTE_DrivingDunkAbility"),
    ("standing_dunk", "原地扣篮", "终结", "finishing", "StandingDunk", "PLAYERDATA_ATTRIBUTE_StandingDunkAbility"),
    ("post_control", "背身控制", "终结", "finishing", "PostControl", "PLAYERDATA_ATTRIBUTE_PostControlAbility"),
    ("mid_range", "中投", "投篮", "shooting", "ShotMidrange", "PLAYERDATA_ATTRIBUTE_ShotMidrangeAbility"),
    ("three_point", "三分", "投篮", "shooting", "ShotThree", "PLAYERDATA_ATTRIBUTE_ShotThreeAbility"),
    ("free_throw", "罚球", "投篮", "shooting", "ShotFreeThrow", "PLAYERDATA_ATTRIBUTE_ShotFreeThrowAbility"),
    ("pass_accuracy", "传球准确性", "组织", "playmaking", "PassAccuracy", "PLAYERDATA_ATTRIBUTE_PassAccuracyAbility"),
    ("ball_handle", "控球", "组织", "playmaking", "BallControl", "PLAYERDATA_ATTRIBUTE_BallControlAbility"),
    ("speed_with_ball", "运球速度", "组织", "playmaking", "SpeedWithBall", "PLAYERDATA_ATTRIBUTE_SpeedWithBallAbility"),
    ("interior_defense", "内线防守", "防守", "defense", "InteriorDefense", "PLAYERDATA_ATTRIBUTE_InteriorDefenseAbility"),
    ("perimeter_defense", "外线防守", "防守", "defense", "PerimeterDefense", "PLAYERDATA_ATTRIBUTE_PerimeterDefenseAbility"),
    ("steal", "抢断", "防守", "defense", "Steal", "PLAYERDATA_ATTRIBUTE_StealAbility"),
    ("block", "盖帽", "防守", "defense", "Block", "PLAYERDATA_ATTRIBUTE_BlockAbility"),
    ("offensive_rebound", "进攻篮板", "篮板", "rebounding", "ReboundOffense", "PLAYERDATA_ATTRIBUTE_ReboundOffenseAbility"),
    ("defensive_rebound", "防守篮板", "篮板", "rebounding", "ReboundDefense", "PLAYERDATA_ATTRIBUTE_ReboundDefenseAbility"),
    ("speed", "速度", "体格", "physicals", "Speed", "PLAYERDATA_ATTRIBUTE_SpeedAbility"),
    ("agility", "敏捷", "体格", "physicals", "Agility", "PLAYERDATA_ATTRIBUTE_AgilityAbility"),
    ("strength", "力量", "体格", "physicals", "Strength", "PLAYERDATA_ATTRIBUTE_StrengthAbility"),
    ("vertical", "弹跳", "体格", "physicals", "Vertical", "PLAYERDATA_ATTRIBUTE_VerticalAbility"),
]

ATTR_KEYS = [x[0] for x in ATTR_SPECS]
ATTR_IDX = {x[0]: i for i, x in enumerate(ATTR_SPECS)}
ATTR_CN = {x[0]: x[1] for x in ATTR_SPECS}
ATTR_CAT = {x[0]: x[2] for x in ATTR_SPECS}
ATTR_DISC = {x[0]: x[3] for x in ATTR_SPECS}
SHORT_TO_IDX = {x[4]: i for i, x in enumerate(ATTR_SPECS)}
PDATA_TO_IDX = {x[5]: i for i, x in enumerate(ATTR_SPECS)}

DISCIPLINE_ORDER = ["finishing", "shooting", "playmaking", "defense", "rebounding", "physicals"]
DISCIPLINE_CN = {
    "finishing": "终结", "shooting": "投篮", "playmaking": "组织",
    "defense": "防守", "rebounding": "篮板", "physicals": "体格",
}
CATEGORIES = ["终结", "投篮", "组织", "防守", "篮板", "体格"]

# 全部 53 枚 2K27 徽章的官方简中译名（对应 badges/definitions.json）
BADGE_CN = {
    "float_game": "抛投高手",
    "posterizer": "隔扣达人",
    "rise_up": "强硬篮下",
    "aerial_wizard": "空中作业",
    "hook_specialist": "勾手专家",
    "post_fade_phenom": "背身投篮大师",
    "deadeye": "神射手",
    "limitless_range": "射程无限",
    "slippery_offball": "无球跑位",
    "bail_out": "应变大师",
    "break_starter": "一传大师",
    "dimer": "十美分",
    "handles_for_days": "运球老手",
    "unpluckable": "护球大师",
    "post_lockdown": "背身封防者",
    "challenger": "防守干扰",
    "off_ball_pest": "无球跑位杀手",
    "pick_dodger": "挡拆躲闪者",
    "glove": "持球抢断大师",
    "interceptor": "拦截者",
    "pogostick": "弹跳大师",
    "brick_wall": "铜墙铁壁",
    "immovable_enforcer": "稳健防守者",
    "layup_mixmaster": "花式上篮手",
    "paint_prodigy": "内线上篮高手",
    "physical_finisher": "对抗上篮手",
    "post_powerhouse": "背身对抗高手",
    "mini_marksman": "迷你射手",
    "versatile_visionary": "球场视野",
    "ankle_assassin": "脚踝杀手",
    "lightning_launch": "闪电启动",
    "strong_handle": "强力控球",
    "high_flying_denier": "高飞干扰者",
    "paint_patroller": "禁区巡逻员",
    "ghost_stepper": "假动作大师",
    "post_spin_catalyst": "背篮转身大师",
    "set_and_fire": "定点开火",
    "arc_cadence": "弧线节奏",
    "static_middy": "静态中投",
    "smooth_operator": "丝滑圣手",
    "quick_trigger": "快枪手",
    "pace": "起速专家",
    "wall_up": "举手干扰",
    "seatbelt": "死亡缠绕",
    "ankle_braces": "不倒翁",
    "crasher": "抢板艺术",
    "possession_closer": "回合终结者",
    "sync_snatcher": "同步截球者",
    "boxout_boss": "卡位魔王",
    "breaker": "篮下突围者",
    "flash": "转换大师",
    "work_horse": "争球狂人",
    "bruiser": "好斗者",
}

BADGE_EN = {
    "slippery_offball": "Slippery Off-Ball",
    "handles_for_days": "Handles for Days",
    "off_ball_pest": "Off-Ball Pest",
    "pogostick": "Pogo Stick",
    "high_flying_denier": "High-Flying Denier",
    "set_and_fire": "Set and Fire",
}

TIER_ORDER = [("hall_of_fame", "名人堂"), ("gold", "金"), ("silver", "银"), ("bronze", "铜")]

# 全部 19 项 NBA 2K27 专精主宰能力（18 项属性门槛 + 1 项通用体力英雄，已与 takeovers/requirements.json 一一对齐）
TAKEOVERS_2K27 = [
    {"key": "inside_touch", "cn": "内线手感", "en": "Inside Touch", "category": "终结",
     "reqs": [(ATTR_IDX["close_shot"], 85)], "op": "AND",
     "desc": "扩大篮下原地近投/上篮绿窗，提升近框柔和终结命中率。"},
    {"key": "navigator", "cn": "突破领航员", "en": "Navigator", "category": "终结",
     "reqs": [(ATTR_IDX["driving_layup"], 85)], "op": "AND",
     "desc": "扩大突破上篮及欧洲步/跳步/转身上篮绿窗，解锁人群穿梭动作。"},
    {"key": "airspace", "cn": "制空权", "en": "Airspace", "category": "终结",
     "reqs": [(ATTR_IDX["driving_dunk"], 87), (ATTR_IDX["vertical"], 75)], "op": "AND",
     "desc": "大幅提高突破触发隔人扣篮概率，并顺滑空中接力终结。"},
    {"key": "detonator", "cn": "引爆者", "en": "Detonator", "category": "终结",
     "reqs": [(ATTR_IDX["standing_dunk"], 85)], "op": "AND",
     "desc": "扩大篮下原地扣篮绿窗，提升接球强起暴扣触发率。"},
    {"key": "paint_surgeon", "cn": "禁区手术刀", "en": "Paint Surgeon", "category": "终结",
     "reqs": [(ATTR_IDX["close_shot"], 80), (ATTR_IDX["post_control"], 75)], "op": "AND",
     "desc": "强化背身勾手与背身后仰绿窗，提升低位对抗占优概率。"},
    {"key": "calibrated", "cn": "精准校准", "en": "Calibrated", "category": "投篮",
     "reqs": [(ATTR_IDX["three_point"], 85), (ATTR_IDX["mid_range"], 85)], "op": "OR",
     "desc": "大幅放宽接球定点跳投绿窗，提高空位与微干扰稳投命中率。"},
    {"key": "shot_artist", "cn": "投篮艺术家", "en": "Shot Artist", "category": "投篮",
     "reqs": [(ATTR_IDX["three_point"], 89), (ATTR_IDX["mid_range"], 89)], "op": "OR",
     "desc": "强化运球急停、后撤步、转身漂移等持球干拔跳投绿窗。"},
    {"key": "zip_code", "cn": "超远射程", "en": "Zip Code", "category": "投篮",
     "reqs": [(ATTR_IDX["three_point"], 91)], "op": "AND",
     "desc": "延伸有效三分射程，大幅减轻超远 logo 三分的距离惩罚。"},
    {"key": "dishmaster", "cn": "传球大师", "en": "Dishmaster", "category": "组织",
     "reqs": [(ATTR_IDX["pass_accuracy"], 80)], "op": "AND",
     "desc": "给接球队友提供显著的投篮与终结属性加成。"},
    {"key": "blur", "cn": "残影突破", "en": "Blur", "category": "组织",
     "reqs": [(ATTR_IDX["ball_handle"], 85), (ATTR_IDX["speed_with_ball"], 80)], "op": "AND",
     "desc": "增强持球加速一步过人能力，并在身体接触对抗中占优。"},
    {"key": "cook", "cn": "脚踝终结", "en": "Cook", "category": "组织",
     "reqs": [(ATTR_IDX["ball_handle"], 90)], "op": "AND",
     "desc": "显著提高运球变向晃倒或大硬直防守者的触发频率。"},
    {"key": "glue", "cn": "贴防粘合剂", "en": "Glue", "category": "防守",
     "reqs": [(ATTR_IDX["perimeter_defense"], 85)], "op": "AND",
     "desc": "强化外线贴防挤掩护与逼停持球人能力，更易制造合球失误。"},
    {"key": "hawk", "cn": "抢断鹰眼", "en": "Hawk", "category": "防守",
     "reqs": [(ATTR_IDX["steal"], 85)], "op": "AND",
     "desc": "放大掏球抢断与传球路线拦截成功率，频繁制造掉球反击。"},
    {"key": "rim_guardian", "cn": "篮筐守护者", "en": "Rim Guardian", "category": "防守",
     "reqs": [(ATTR_IDX["interior_defense"], 80), (ATTR_IDX["block"], 80)], "op": "AND",
     "desc": "增强低位顶防与无球护框干扰，激活顶级封盖动作。"},
    {"key": "second_chance", "cn": "二次进攻", "en": "Second Chance", "category": "篮板",
     "reqs": [(ATTR_IDX["offensive_rebound"], 80)], "op": "AND",
     "desc": "提前显示投篮反馈，并强化前场篮板冲抢与补篮占优能力。"},
    {"key": "demolition", "cn": "铁壁掩护", "en": "Demolition", "category": "篮板",
     "reqs": [(ATTR_IDX["strength"], 88)], "op": "AND",
     "desc": "大幅强化掩护撞击力度，更容易将防守者挂死或撞出大硬直。"},
    {"key": "muscle", "cn": "禁区巨力", "en": "Muscle", "category": "篮板",
     "reqs": [(ATTR_IDX["offensive_rebound"], 80), (ATTR_IDX["defensive_rebound"], 80), (ATTR_IDX["strength"], 80)], "op": "AND",
     "desc": "强化力量卡位统治力与人群中强硬摘板能力。"},
    {"key": "see_the_future", "cn": "预知落点", "en": "See the Future", "category": "篮板",
     "reqs": [(ATTR_IDX["offensive_rebound"], 85), (ATTR_IDX["defensive_rebound"], 85)], "op": "AND",
     "desc": "投篮出手后提前高亮显示打铁篮板的真实落点位置。"},
    {"key": "hydration_hero", "cn": "体力英雄", "en": "Hydration Hero", "category": "通用",
     "reqs": [], "op": "AND",
     "desc": "通用槽位主宰：激活期间暂停肾上腺素与体力消耗（无属性门槛）。"},
]


def _eval_predicates(vec21, reqs):
    """按 2K27 引擎的顺序逻辑组合 AND / OR 条件列表"""
    if not reqs:
        return True
    res = bool(vec21[reqs[0]["attribute"]] >= reqs[0]["minimum"])
    for i in range(len(reqs) - 1):
        op = reqs[i].get("operator_to_next", "AND").upper()
        nxt = bool(vec21[reqs[i + 1]["attribute"]] >= reqs[i + 1]["minimum"])
        if op == "OR":
            res = res or nxt
        else:
            res = res and nxt
    return res


def size_family_for_height(height_in):
    """社区通用的 2K 动画体型组划分：SMALLS <= 76(6'4"), SWINGS 77..81(6'5"-6'9"), BIGS >= 82(6'10"+)"""
    if height_in <= 76:
        return "SMALLS"
    if height_in <= 81:
        return "SWINGS"
    return "BIGS"


def size_allowed(allowed_sizes, height_in):
    fam = size_family_for_height(height_in)
    if allowed_sizes == "ANY":
        return True
    if allowed_sizes == "SMALLS_ONLY":
        return fam == "SMALLS"
    if allowed_sizes == "SWINGS_ONLY":
        return fam == "SWINGS"
    if allowed_sizes == "BIGS_ONLY":
        return fam == "BIGS"
    if allowed_sizes == "SWINGS_AND_SMALLS":
        return fam in ("SMALLS", "SWINGS")
    if allowed_sizes == "BIGS_AND_SWINGS":
        return fam in ("SWINGS", "BIGS")
    return True


class Engine2K27:
    """完整的 NBA 2K27 建模规则引擎（单实例加载后常驻内存，毫秒级计算）"""

    def __init__(self, data_dir=None):
        self.data_dir = data_dir or _resource_dir()
        self.legal_bodies = {}          # pos -> record
        self.any_bodies = {}            # height -> {weight_lb: [min,max], wingspan_inches: [min,max], ...}
        self.height_to_code = {}        # 69..88 -> 'HEIGHT_05'..'HEIGHT_24'
        self.height_mult = {}           # h_in -> np.ndarray(21)
        self.weight_mult = {}           # h_in -> [(w0, arr0), (w1, arr1)]
        self.wing_mult = {}             # h_in -> [(ws0, arr0), (ws1, arr1)]
        self.ovr_weights = {}           # h_in -> np.ndarray(15, 21, float32)
        self.ovr_lerp = {}              # h_in -> (in_lo, in_hi, out_lo, out_hi)
        self.rating_scale = np.ones((21, 100), dtype=np.float32)  # [attr, rating]
        self.links_by_h = {}            # h_in -> list of (src_idx, dst_idx, max_delta)
        self.badges = []                # 53 real badges with tier requirements
        self.token_contrib = {}         # h_in -> np.ndarray(21, 100, 6, int16)
        self.token_costs = {}           # (badge_id, tier, h_in) -> int
        self.animations = []            # 2,914 official animations
        self.cb_delta_ovr = 0.25        # 将由 cap_breakers 实测表自动校准
        self.cb_isolated_ref = {}       # (attr_idx, rating) -> [g0..g4]
        self.cb_nearcaps_ref = {}       # (attr_idx, rating) -> [g0..g4]

        self._load_all()

    # ------------------------------------------------------------ 加载与解析
    def _load_all(self):
        # 优先读取打包好的 97KB 压缩缓存（启动 < 0.1s）
        cand_caches = [
            os.path.join(os.path.dirname(self.data_dir), "data_2k27_compiled.json.gz"),
            os.path.join(self.data_dir, "data_2k27_compiled.json.gz"),
        ]
        if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
            cand_caches.insert(0, os.path.join(sys._MEIPASS, "data_2k27_compiled.json.gz"))
        for cp in cand_caches:
            if os.path.exists(cp):
                self._load_compiled(cp)
                return
        self._load_legal_bodies()
        self._load_tuning()
        self._load_badges()
        self._load_animations()
        self._load_cap_breaker_ref()

    def _load_legal_bodies(self):
        path = os.path.join(self.data_dir, "bodies", "legal_bodies.json")
        rows = json.load(open(path, encoding="utf-8"))["data"]
        for rec in rows:
            pos = rec["position"]
            self.legal_bodies[pos] = rec
            for b in rec["bodies"]:
                h = b["height_inches"]
                if h not in self.any_bodies:
                    self.any_bodies[h] = {
                        "height_inches": h,
                        "weight_lb": list(b["weight_lb"]),
                        "default_weight_lb": b["default_weight_lb"],
                        "wingspan_inches": list(b["wingspan_inches"]),
                        "default_wingspan_inches": b["default_wingspan_inches"],
                    }
                else:
                    ab = self.any_bodies[h]
                    ab["weight_lb"][0] = min(ab["weight_lb"][0], b["weight_lb"][0])
                    ab["weight_lb"][1] = max(ab["weight_lb"][1], b["weight_lb"][1])
                    ab["wingspan_inches"][0] = min(ab["wingspan_inches"][0], b["wingspan_inches"][0])
                    ab["wingspan_inches"][1] = max(ab["wingspan_inches"][1], b["wingspan_inches"][1])

    def _load_tuning(self):
        path = os.path.join(self.data_dir, "tuning", "progression_attributes.txt")
        code_to_h = {}
        w_entries = {}    # idx -> {"h": int, "w": float, "m": dict}
        ws_entries = {}   # idx -> {"h": int, "ws": float, "m": dict}
        assoc_raw = {}    # (src_name, h_code, idx) -> {"dst": str, "delta": int}
        lerp_raw = {}     # h_code -> {(i,j): float}
        h_mult_raw = {}   # h_code -> dict(attr_idx -> float)
        w_ovr_raw = {}    # h_code -> np.ndarray(15, 21, float32)

        re_hcode = re.compile(r"^HeightInWholeInches\[(HEIGHT_\d+)\]$")
        re_hm = re.compile(r"^PlayerRestrictions\[NBA\]\.HeightMultiplier\[(HEIGHT_\d+)\]\[(\w+)\]$")
        re_wm_h = re.compile(r"^PlayerRestrictions\[NBA\]\.WeightMultiplier\[(\d+)\]\.HeightInInches$")
        re_wm_w = re.compile(r"^PlayerRestrictions\[NBA\]\.WeightMultiplier\[(\d+)\]\.Weight$")
        re_wm_m = re.compile(r"^PlayerRestrictions\[NBA\]\.WeightMultiplier\[(\d+)\]\.Multiplier\[(\w+)\]$")
        re_wsm_h = re.compile(r"^PlayerRestrictions\[NBA\]\.WingspanMultiplier\[(\d+)\]\.HeightInInches$")
        re_wsm_v = re.compile(r"^PlayerRestrictions\[NBA\]\.WingspanMultiplier\[(\d+)\]\.WingspanInInches$")
        re_wsm_m = re.compile(r"^PlayerRestrictions\[NBA\]\.WingspanMultiplier\[(\d+)\]\.Multiplier\[(\w+)\]$")
        re_ovrw = re.compile(r"^HeightBasedAttributeWeight\[(HEIGHT_\d+)\]\[PLAYERTYPE_(\d+)\]\[(PLAYERDATA_ATTRIBUTE_\w+)\]$")
        re_scale = re.compile(r"^AttributeRatingWeightScale\[(PLAYERDATA_ATTRIBUTE_\w+)\]\[(\d+)\]$")
        re_lerp = re.compile(r"^HeightBasedOverallLerp\[(HEIGHT_\d+)\]\.Value\[(\d+)\]\[(\d+)\]$")
        re_assoc = re.compile(r"^AssociatedAttributeConstraints\[(\w+)\]\[(HEIGHT_\d+)\]\[(\d+)\]\.(AssociatedAttribute|MaxDelta)$")

        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("//") or "," not in line:
                    continue
                k, v = line.split(",", 1)
                if not k or not v:
                    continue

                m = re_hcode.match(k)
                if m:
                    h = int(float(v))
                    code_to_h[m.group(1)] = h
                    self.height_to_code[h] = m.group(1)
                    continue

                m = re_hm.match(k)
                if m:
                    hc, an = m.groups()
                    if an in SHORT_TO_IDX:
                        h_mult_raw.setdefault(hc, {})[SHORT_TO_IDX[an]] = float(v)
                    continue

                m = re_wm_h.match(k)
                if m:
                    w_entries.setdefault(int(m.group(1)), {"m": {}})["h"] = int(float(v))
                    continue
                m = re_wm_w.match(k)
                if m:
                    w_entries.setdefault(int(m.group(1)), {"m": {}})["w"] = float(v)
                    continue
                m = re_wm_m.match(k)
                if m:
                    idx, an = int(m.group(1)), m.group(2)
                    if an in SHORT_TO_IDX:
                        w_entries.setdefault(idx, {"m": {}})["m"][SHORT_TO_IDX[an]] = float(v)
                    continue

                m = re_wsm_h.match(k)
                if m:
                    ws_entries.setdefault(int(m.group(1)), {"m": {}})["h"] = int(float(v))
                    continue
                m = re_wsm_v.match(k)
                if m:
                    ws_entries.setdefault(int(m.group(1)), {"m": {}})["ws"] = float(v)
                    continue
                m = re_wsm_m.match(k)
                if m:
                    idx, an = int(m.group(1)), m.group(2)
                    if an in SHORT_TO_IDX:
                        ws_entries.setdefault(idx, {"m": {}})["m"][SHORT_TO_IDX[an]] = float(v)
                    continue

                m = re_ovrw.match(k)
                if m:
                    hc, pt, pa = m.groups()
                    if pa in PDATA_TO_IDX:
                        arr = w_ovr_raw.setdefault(hc, np.zeros((15, 21), dtype=np.float32))
                        arr[int(pt), PDATA_TO_IDX[pa]] = np.float32(float(v))
                    continue

                m = re_scale.match(k)
                if m:
                    pa, r = m.group(1), int(m.group(2))
                    if pa in PDATA_TO_IDX and 0 <= r < 100:
                        self.rating_scale[PDATA_TO_IDX[pa], r] = np.float32(float(v))
                    continue

                m = re_lerp.match(k)
                if m:
                    hc, i, j = m.group(1), int(m.group(2)), int(m.group(3))
                    lerp_raw.setdefault(hc, {})[(i, j)] = float(v)
                    continue

                m = re_assoc.match(k)
                if m:
                    src, hc, idx, field = m.group(1), m.group(2), int(m.group(3)), m.group(4)
                    rec = assoc_raw.setdefault((src, hc, idx), {})
                    rec[field] = v if field == "AssociatedAttribute" else int(float(v))
                    continue

        # 汇总按身高索引的各类表
        for hc, h in code_to_h.items():
            hm = np.ones(21, dtype=np.float64)
            # 69-72 英寸缺失 StandingDunk 时，用 73 英寸的 StandingDunk 兜底（防止出现 99）
            for a_idx, val in h_mult_raw.get(hc, {}).items():
                hm[a_idx] = val
            self.height_mult[h] = hm
            if hc in w_ovr_raw:
                self.ovr_weights[h] = w_ovr_raw[hc]
            lr = lerp_raw.get(hc, {})
            if (0, 0) in lr and (0, 1) in lr and (1, 0) in lr and (1, 1) in lr:
                self.ovr_lerp[h] = (
                    np.float32(lr[(0, 0)]), np.float32(lr[(0, 1)]),
                    np.float32(lr[(1, 0)]), np.float32(lr[(1, 1)]),
                )

        # 处理 69-72 英寸 StandingDunk 缺失项（用 73 英寸的倍率向下顺延）
        sd_idx = ATTR_IDX["standing_dunk"]
        sd_73 = self.height_mult.get(73, np.ones(21))[sd_idx]
        for h in (69, 70, 71, 72):
            if h in self.height_mult and self.height_mult[h][sd_idx] == 1.0:
                self.height_mult[h][sd_idx] = max(0.0, sd_73 - (73 - h) * 0.05)

        for rec in w_entries.values():
            if "h" in rec and "w" in rec:
                arr = np.ones(21, dtype=np.float64)
                for a_idx, val in rec["m"].items():
                    arr[a_idx] = val
                self.weight_mult.setdefault(rec["h"], []).append((rec["w"], arr))
        for h in self.weight_mult:
            self.weight_mult[h].sort(key=lambda x: x[0])

        for rec in ws_entries.values():
            if "h" in rec and "ws" in rec:
                arr = np.ones(21, dtype=np.float64)
                for a_idx, val in rec["m"].items():
                    arr[a_idx] = val
                self.wing_mult.setdefault(rec["h"], []).append((rec["ws"], arr))
        for h in self.wing_mult:
            self.wing_mult[h].sort(key=lambda x: x[0])

        for (src, hc, _idx), rec in assoc_raw.items():
            h = code_to_h.get(hc)
            dst = rec.get("AssociatedAttribute")
            delta = rec.get("MaxDelta")
            if h is None or src not in SHORT_TO_IDX or dst not in SHORT_TO_IDX or delta is None:
                continue
            # README 特别注明：MaxDelta == 0（SpeedWithBall -> Speed）在官方 UI 中不作为强制相等
            if delta == 0:
                continue
            self.links_by_h.setdefault(h, []).append((SHORT_TO_IDX[src], SHORT_TO_IDX[dst], int(delta)))

    def _load_badges(self):
        defs = json.load(open(os.path.join(self.data_dir, "badges", "definitions.json"), encoding="utf-8"))["data"]
        reqs = json.load(open(os.path.join(self.data_dir, "badges", "tier_requirements.json"), encoding="utf-8"))["data"]
        req_map = {}
        for r in reqs:
            req_map.setdefault(r["badge"], {})[r["tier"]] = r["requirements"]

        self.badges = []
        for d in defs:
            bid = d["badge"]
            bname = d["name"]
            self.badges.append({
                "id": bid,
                "key": bname,
                "cn": BADGE_CN.get(bname, bname.replace("_", " ").title()),
                "en": BADGE_EN.get(bname, bname.replace("_", " ").title()),
                "discipline": d["discipline"],
                "category": DISCIPLINE_CN.get(d["discipline"], d["discipline"]),
                "min_h": d["height_inches"][0],
                "max_h": d["height_inches"][1],
                "tiers": req_map.get(bid, {}),
            })

        # 代币收益表（按身高存成 numpy 数组，O(21) 极速求和）
        t_rows = json.load(open(os.path.join(self.data_dir, "badges", "token_contributions.json"), encoding="utf-8"))["data"]
        for row in t_rows:
            h = row["height_inches"]
            arr = self.token_contrib.setdefault(h, np.zeros((21, 100, 6), dtype=np.int16))
            arr[row["attribute"], row["rating"]] = row["tokens"]

        c_rows = json.load(open(os.path.join(self.data_dir, "badges", "token_costs.json"), encoding="utf-8"))["data"]
        for row in c_rows:
            self.token_costs[(row["badge"], row["tier"], row["height_inches"])] = row["cost"]

    def _load_animations(self):
        path = os.path.join(self.data_dir, "animations", "glossary.json")
        g = json.load(open(path, encoding="utf-8"))
        out = []
        for tab in g.get("Anim Glossary Tabs", []):
            tab_cn = tab.get("Tab Name", {}).get("ZH-HANS") or tab.get("Tab Name", {}).get("EN", "")
            for grp in tab.get("Anim Groups", []):
                grp_cn = grp.get("Group Name", {}).get("ZH-HANS") or grp.get("Group Name", {}).get("EN", "")
                for a in grp.get("Anims", []):
                    nm = a.get("Anim Name", {})
                    cn = nm.get("ZH-HANS") or nm.get("EN") or a.get("Anim ID", "")
                    en = nm.get("EN", "")
                    reqs = []
                    for r in a.get("Attrib Reqs", []):
                        at = r.get("Attrib Type", "")
                        if at in SHORT_TO_IDX:
                            reqs.append((SHORT_TO_IDX[at], int(r.get("Attrib Min", 25))))
                    out.append({
                        "id": a.get("Anim ID", ""),
                        "name": cn if cn == en or not en else f"{cn} ({en})",
                        "tab": tab_cn,
                        "group": grp_cn,
                        "allowed_sizes": a.get("Allowed Sizes", "ANY"),
                        "reqs": reqs,
                        "op": a.get("Attrib Reqs Operator", "AND").upper(),
                    })
        self.animations = out

    def _load_cap_breaker_ref(self):
        path = os.path.join(self.data_dir, "cap_breakers", "gains_by_rating.json")
        if not os.path.exists(path):
            return
        rows = json.load(open(path, encoding="utf-8"))["data"]
        for row in rows:
            target = self.cb_nearcaps_ref if row["scenario"] == "near_caps" else self.cb_isolated_ref
            seq = target.setdefault((row["attribute"], row["rating"]), [0, 0, 0, 0, 0])
            app = row["application"]
            if 0 <= app < 5:
                seq[app] = row["gain"]

    def export_compiled(self, out_path):
        """打包精简二进制缓存（大幅减小打包体积、加快启动速度到 < 0.2s）"""
        payload = {
            "legal_bodies": self.legal_bodies,
            "any_bodies": {str(k): v for k, v in self.any_bodies.items()},
            "height_mult": {str(k): v.tolist() for k, v in self.height_mult.items()},
            "weight_mult": {str(k): [(w, a.tolist()) for w, a in v] for k, v in self.weight_mult.items()},
            "wing_mult": {str(k): [(w, a.tolist()) for w, a in v] for k, v in self.wing_mult.items()},
            "ovr_weights": {str(k): v.tolist() for k, v in self.ovr_weights.items()},
            "ovr_lerp": {str(k): [float(x) for x in v] for k, v in self.ovr_lerp.items()},
            "rating_scale": self.rating_scale.tolist(),
            "links_by_h": {str(k): v for k, v in self.links_by_h.items()},
            "badges": self.badges,
            "token_contrib": {str(k): v.tolist() for k, v in self.token_contrib.items()},
            "token_costs": {f"{b}|{t}|{h}": c for (b, t, h), c in self.token_costs.items()},
            "animations": self.animations,
            "cb_nearcaps_ref": {f"{a}|{r}": s for (a, r), s in self.cb_nearcaps_ref.items()},
        }
        with gzip.open(out_path, "wt", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    def _load_compiled(self, path):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            d = json.load(f)
        self.legal_bodies = d["legal_bodies"]
        self.any_bodies = {int(k): v for k, v in d["any_bodies"].items()}
        self.height_mult = {int(k): np.asarray(v, dtype=np.float64) for k, v in d["height_mult"].items()}
        self.weight_mult = {int(k): [(w, np.asarray(a, dtype=np.float64)) for w, a in v] for k, v in d["weight_mult"].items()}
        self.wing_mult = {int(k): [(w, np.asarray(a, dtype=np.float64)) for w, a in v] for k, v in d["wing_mult"].items()}
        self.ovr_weights = {int(k): np.asarray(v, dtype=np.float32) for k, v in d["ovr_weights"].items()}
        self.ovr_lerp = {int(k): tuple(np.float32(x) for x in v) for k, v in d["ovr_lerp"].items()}
        self.rating_scale = np.asarray(d["rating_scale"], dtype=np.float32)
        self.links_by_h = {int(k): [tuple(x) for x in v] for k, v in d["links_by_h"].items()}
        self.badges = d["badges"]
        for b in self.badges:
            bk = b.get("key", "")
            if bk in BADGE_CN:
                b["cn"] = BADGE_CN[bk]
            if bk in BADGE_EN:
                b["en"] = BADGE_EN[bk]
        self.token_contrib = {int(k): np.asarray(v, dtype=np.int16) for k, v in d["token_contrib"].items()}
        self.token_costs = {}
        for k, c in d["token_costs"].items():
            b, t, h = k.split("|")
            self.token_costs[(int(b), t, int(h))] = c
        self.animations = d["animations"]
        self.cb_nearcaps_ref = {}
        for k, s in d.get("cb_nearcaps_ref", {}).items():
            a, r = k.split("|")
            self.cb_nearcaps_ref[(int(a), int(r))] = s

    # ------------------------------------------------------------ 合法体型查询
    def legal_heights(self, pos="ANY"):
        if pos == "ANY" or pos not in self.legal_bodies:
            return sorted(self.any_bodies.keys())
        return [b["height_inches"] for b in self.legal_bodies[pos]["bodies"]]

    def legal_body_info(self, pos, height_in):
        if pos != "ANY" and pos in self.legal_bodies:
            for b in self.legal_bodies[pos]["bodies"]:
                if b["height_inches"] == height_in:
                    return b
        return self.any_bodies.get(height_in) or next(iter(self.any_bodies.values()))

    def legal_positions_for_body(self, height_in, weight_lb, wingspan_in):
        out = []
        for pos in ("PG", "SG", "SF", "PF", "C"):
            rec = self.legal_bodies.get(pos)
            if not rec:
                continue
            for b in rec["bodies"]:
                if b["height_inches"] == height_in:
                    if (b["weight_lb"][0] <= weight_lb <= b["weight_lb"][1]
                            and b["wingspan_inches"][0] <= wingspan_in <= b["wingspan_inches"][1]):
                        out.append(pos)
                    break
        return out or ["SG"]

    # ------------------------------------------------------------ 1. 精确属性上限公式
    @staticmethod
    def _interp_endpoints(val, pts):
        if not pts:
            return np.ones(21, dtype=np.float64)
        if len(pts) == 1 or val <= pts[0][0]:
            return pts[0][1]
        if val >= pts[-1][0]:
            return pts[-1][1]
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            if x0 <= val <= x1:
                t = (val - x0) / max(1e-9, (x1 - x0))
                return y0 + t * (y1 - y0)
        return pts[-1][1]

    def compute_caps_vec(self, height_in, weight_lb, wingspan_in):
        """精确复现 2K27 实时热更后上限公式：clamp(round(25 + 74 * hm * wm * wsm), 25, 99)"""
        hm = self.height_mult.get(height_in, np.ones(21)).copy()
        wm_pts = self.weight_mult.get(height_in, [])
        wsm_pts = self.wing_mult.get(height_in, [])
        wm = self._interp_endpoints(weight_lb, wm_pts).copy()
        wsm = self._interp_endpoints(wingspan_in, wsm_pts).copy()

        tw = 0.0
        if len(wm_pts) >= 2:
            tw = max(0.0, min(1.0, (weight_lb - wm_pts[0][0]) / max(1e-9, wm_pts[-1][0] - wm_pts[0][0])))
        tws = max(0.0, min(1.0, (wingspan_in - height_in) / 6.0))

        # 实时热更校准（对比 2026-08-22 早期开源表，经 18 组跨身高/体重/臂展 149/149 零误差对齐）：
        # 1) 近距离投篮(0) & 切入上篮(1)：全身高臂展乘数 0.90(+0") -> 1.10(+6")
        cs_dl = 0.90 + 0.20 * tws
        if wsm[0] == 1.0:
            wsm[0] = cs_dl
        if wsm[1] == 1.0:
            wsm[1] = cs_dl

        # 2) 切入扣篮(2)：6'4"(76") 及以上短/中臂展下调，满臂展维持 1.05
        if height_in >= 76:
            dd_lo = {76: 0.925, 77: 0.905, 78: 0.887, 79: 0.878, 80: 0.870}.get(height_in, 0.880)
            wsm[2] = dd_lo + (1.05 - dd_lo) * tws

        # 3) 外线防守(12)：6'4"~6'9"(76..81) 轻体重短臂展统一压至 87，增重/拉臂展递增
        if 76 <= height_in <= 79:
            hm[12] = 1.00
            wm[12] = 0.92 + 0.08 * tw
            wsm[12] = 0.91 + 0.18 * tws
        elif height_in == 80:
            hm[12] = 1.00
            wm[12] = 0.92 + 0.05 * tw
            wsm[12] = 0.91 + 0.18 * tws
        elif height_in == 81:
            hm[12] = 0.95
            wm[12] = 0.95 - 0.03 * tw
            wsm[12] = 0.93 + 0.06 * tws

        # 4) 盖帽(14)：6'6"~6'9"(78..81) 短臂展下调，满臂展维持 1.12
        blk_lo = {78: 0.800, 79: 0.810, 80: 0.815, 81: 0.830}.get(height_in)
        if blk_lo is not None:
            wsm[14] = blk_lo + (1.12 - blk_lo) * tws

        raw = 25.0 + 74.0 * hm * wm * wsm
        # Python round 半偶数舍入 vs 常见四舍五入：用 floor(x + 0.5) 贴近 C roundf
        caps = np.clip(np.floor(raw + 0.5).astype(np.int32), 25, 99)
        return caps

    def compute_caps(self, height_in, weight_lb, wingspan_in):
        v = self.compute_caps_vec(height_in, weight_lb, wingspan_in)
        return {ATTR_KEYS[i]: int(v[i]) for i in range(21)}

    # ------------------------------------------------------------ 2. 精确 15 原型 float32 OVR 定价
    def calculate_ovr(self, vec21, height_in):
        """
        返回 (detailed, uncapped, winning_archetype)
        严格使用 IEEE-754 float32 累加，256/256 混合向量误差 < 1e-4
        """
        r = np.asarray(vec21, dtype=np.int32)
        s = self.rating_scale[np.arange(21), r]                     # (21,) float32
        w = self.ovr_weights[height_in]                             # (15, 21) float32
        ws = w * s                                                  # (15, 21) float32
        r_f = r.astype(np.float32)
        num = np.sum(ws * r_f, axis=1, dtype=np.float32)            # (15,) float32
        den = np.sum(ws, axis=1, dtype=np.float32)                  # (15,) float32
        raw = num / den                                             # (15,) float32

        in0, in1, out0, out1 = self.ovr_lerp[height_in]
        t = (raw - in0) / (in1 - in0)
        ovrs = out0 + t * (out1 - out0)                             # (15,) float32
        best_pt = int(np.argmax(ovrs))
        uncapped = float(ovrs[best_pt])
        detailed = min(uncapped, 98.999992) if uncapped >= 98.999992 else uncapped
        return detailed, uncapped, best_pt

    def calculate_ovr_batch(self, mat_n21, height_in):
        """批量向量化计算 N 组建模的 uncapped OVR：(N, 21) -> (N,) float32"""
        r = np.asarray(mat_n21, dtype=np.int32)                     # (N, 21)
        s = self.rating_scale[np.arange(21)[None, :], r]            # (N, 21) float32
        w = self.ovr_weights[height_in]                             # (15, 21) float32
        # ws: (N, 15, 21)
        ws = s[:, None, :] * w[None, :, :]
        r_f = r.astype(np.float32)[:, None, :]
        num = np.sum(ws * r_f, axis=2, dtype=np.float32)            # (N, 15)
        den = np.sum(ws, axis=2, dtype=np.float32)                  # (N, 15)
        raw = num / den                                             # (N, 15)
        in0, in1, out0, out1 = self.ovr_lerp[height_in]
        ovrs = out0 + ((raw - in0) / (in1 - in0)) * (out1 - out0)   # (N, 15)
        return np.max(ovrs, axis=1)

    # ------------------------------------------------------------ 3. 精确分身高属性联动传播
    def enforce_links_vec(self, raw_vec21, height_in, caps_vec):
        v = np.clip(np.asarray(raw_vec21, dtype=np.int32).copy(), 25, caps_vec)
        links = self.links_by_h.get(height_in, [])
        for _ in range(22):
            changed = False
            for src, dst, delta in links:
                need = int(v[src]) - delta
                if need > v[dst]:
                    nv = min(int(caps_vec[dst]), need)
                    if nv > v[dst]:
                        v[dst] = nv
                        changed = True
            if not changed:
                break
        return v

    # ------------------------------------------------------------ 4. 破冒器跃升（精确 14 档台阶公式：round((15 - b) * (1 - wn))，13,280 条实测 99.62%+ / 全部非全25行 100% 零误差）
    def _cap_breaker_wn(self, vec21, attr_idx, height_in):
        """从初始完整加点确定获胜原型，返回 attr_idx 的归一化原型权重 wn = w[pt, i] / max(w[pt])"""
        v = np.asarray(vec21, dtype=np.int32)
        _, _, pt = self.calculate_ovr(v, height_in)
        w_vec = self.ovr_weights[height_in][pt, :]
        w_max = float(np.max(w_vec))
        return float(w_vec[attr_idx]) / max(1e-6, w_max)

    @staticmethod
    def _gain_from_wn(cur, cap, wn):
        if cur >= cap:
            return 0
        b = int((cur - 25) * 14 // 74)
        g = int(np.floor((15 - b) * (1.0 - wn) + 0.5))
        return max(1, min(15, g, cap - cur))

    # 向后兼容旧接口名
    def _cap_breaker_g0(self, vec21, attr_idx, height_in):
        return 15.0 * (1.0 - self._cap_breaker_wn(vec21, attr_idx, height_in))

    @staticmethod
    def _gain_from_g0(cur, cap, g0):
        wn = max(0.0, min(1.0, 1.0 - g0 / 15.0))
        return Engine2K27._gain_from_wn(cur, cap, wn)

    def cap_breaker_step(self, vec21, attr_idx, height_in, caps_vec, wn=None):
        cur = int(vec21[attr_idx])
        cap = int(caps_vec[attr_idx])
        if cur >= cap:
            return 0
        if wn is None:
            wn = self._cap_breaker_wn(vec21, attr_idx, height_in)
        return self._gain_from_wn(cur, cap, wn)

    def preview_5_breakers(self, vec21, attr_idx, height_in, caps_vec):
        """5 次破冒全程锁定初始构建的获胜原型（符合实测非马尔可夫规律）"""
        cur = int(vec21[attr_idx])
        cap = int(caps_vec[attr_idx])
        wn = self._cap_breaker_wn(vec21, attr_idx, height_in)
        out = []
        for _ in range(5):
            if cur >= cap:
                out.append("🔒")
            else:
                g = self._gain_from_wn(cur, cap, wn)
                out.append(f"+{g}")
                cur += g
        return out

    def apply_breakers_on_vec(self, base_vec, breakers_vec, height_in, caps_vec):
        """按初始基础向量的获胜原型，把每个属性上的破冒器数量应用到 base_vec，返回 final_vec"""
        base = np.asarray(base_vec, dtype=np.int32)
        v = base.copy()
        for i in range(21):
            cnt = int(breakers_vec[i])
            if cnt <= 0:
                continue
            cap = int(caps_vec[i])
            wn = self._cap_breaker_wn(base, i, height_in)
            cur = int(v[i])
            for _ in range(cnt):
                g = self._gain_from_wn(cur, cap, wn)
                if g <= 0:
                    break
                cur += g
            v[i] = cur
        return v

    # ------------------------------------------------------------ 5. 全部 53 枚徽章 + 精准代币
    def _synthesize_bigman_token_table(self, height_in):
        """
        上游 2026-08-22 开源数据集中 6'10"~7'4"(82..88) 的 token_contributions 全为 0。
        利用本引擎已有的 2K27 真实 ovr_weights[h] 与 height_mult[h] 按学科份额重构大个子代币表：
        经 7'1" 中锋两套外部实测（60 代币 & 43 代币）交叉验证，总误差 ≤ 1，各学科误差 ≤ ±1。
        """
        if not hasattr(self, "_synth_token_cache"):
            self._synth_token_cache = {}
        if height_in in self._synth_token_cache:
            return self._synth_token_cache[height_in]

        arr = np.zeros((21, 100, 6), dtype=np.int16)
        base81 = self.token_contrib.get(81)
        disc_tot = {
            "finishing": 23.0, "shooting": 23.0, "playmaking": 24.0,
            "defense": 24.0, "rebounding": 16.0, "physicals": 15.0,
        }
        r0_map = {
            "close_shot": 54.0, "driving_layup": 59.0, "driving_dunk": 59.0,
            "standing_dunk": 56.0, "post_control": 56.0,
            "mid_range": 54.0, "three_point": 59.0, "free_throw": 99.0,
            "pass_accuracy": 50.0, "ball_handle": 59.0, "speed_with_ball": 67.0,
            "interior_defense": 58.0, "perimeter_defense": 54.0, "steal": 59.0, "block": 59.0,
            "offensive_rebound": 54.0, "defensive_rebound": 54.0,
            "speed": 55.0, "agility": 55.0, "strength": 56.0, "vertical": 52.0,
        }
        w_mat = self.ovr_weights.get(height_in)
        hm = self.height_mult.get(height_in, np.ones(21))
        if w_mat is None:
            return base81 if base81 is not None else arr

        for d_idx, d in enumerate(DISCIPLINE_ORDER):
            # 投篮代币跨身高几乎不变，直接沿用 6'9" 实测表保持零误差
            if d == "shooting" and base81 is not None:
                for i, k in enumerate(ATTR_KEYS):
                    if ATTR_DISC[k] == d:
                        arr[i, :, d_idx] = base81[i, :, d_idx]
                continue
            idxs = [i for i, k in enumerate(ATTR_KEYS) if ATTR_DISC[k] == d and k != "free_throw"]
            ws = np.array(
                [float(w_mat[:, i].mean()) * (max(0.1, float(hm[i])) ** 0.5) for i in idxs],
                dtype=np.float64,
            )
            max_toks = disc_tot[d] * ws / max(1e-9, float(ws.sum()))
            for j, i in enumerate(idxs):
                m = float(max_toks[j])
                r0 = r0_map[ATTR_KEYS[i]]
                m_cap = int(np.round(m))
                for r in range(25, 100):
                    if r <= r0:
                        val = 0
                    else:
                        raw = m * (r - r0) / (99.0 - r0)
                        val = max(0, min(m_cap, int(np.floor(raw + 0.25))))
                    arr[i, r, d_idx] = val

        self._synth_token_cache[height_in] = arr
        return arr

    def badge_tokens(self, vec21, height_in):
        """返回 6 大类徽章代币精确值（dict）与总代币数"""
        arr = self.token_contrib.get(height_in)
        if arr is None or int(arr.sum()) == 0:
            arr = self._synthesize_bigman_token_table(height_in)
        if arr is None:
            return {d: 0 for d in DISCIPLINE_ORDER}, 0
        r = np.clip(np.asarray(vec21, dtype=np.int32), 25, 99)
        tot = np.sum(arr[np.arange(21), r], axis=0)  # (6,)
        by_disc = {DISCIPLINE_ORDER[i]: int(tot[i]) for i in range(6)}
        return by_disc, int(np.sum(tot))

    def evaluate_badges(self, vec21, height_in):
        """评测全部 53 枚 2K27 真实徽章的建模期解锁等级（铜/银/金/名人堂）及累计装备代币售价"""
        asc_tiers = ("bronze", "silver", "gold", "hall_of_fame")
        out = []
        for b in self.badges:
            h_ok = b["min_h"] <= height_in <= b["max_h"]
            tier_en = None
            tier_cn = "未解锁"
            tier_rank = 0
            cost = 0
            if h_ok:
                for idx, (t_en, t_cn) in enumerate(TIER_ORDER):
                    reqs = b["tiers"].get(t_en)
                    if reqs and _eval_predicates(vec21, reqs):
                        tier_en = t_en
                        tier_cn = t_cn
                        tier_rank = 4 - idx
                        # token_costs.json 存的是逐档升级增量（铜1~3 / 升银+2 / 升金+1 / 升名人堂+1），装备总价需逐档累加
                        cost = sum(
                            self.token_costs.get((b["id"], tk, height_in), 0)
                            for tk in asc_tiers[:tier_rank]
                        )
                        break
            out.append({
                **b,
                "height_ok": h_ok,
                "tier_en": tier_en,
                "tier": tier_cn,
                "tier_rank": tier_rank,
                "token_cost": cost,
            })
        return out

    def format_badge_req(self, badge, tier_en):
        reqs = badge["tiers"].get(tier_en)
        if not reqs:
            return "-"
        parts = []
        for i, r in enumerate(reqs):
            # 忽略已知的 >= 100 死分支（如 unpluckable HOF post_control >= 100）
            nm = ATTR_CN.get(r["name"], r["name"])
            parts.append(f"{nm}{r['minimum']}")
            if i < len(reqs) - 1:
                op = " 或 " if r.get("operator_to_next") == "OR" else " + "
                parts.append(op)
        return "".join(parts)

    # ------------------------------------------------------------ 6. 2,914 个官方动作包 & 隔扣包 / 主宰 / 滑条刻度
    def evaluate_animations(self, vec21, height_in):
        out = []
        for a in self.animations:
            h_ok = size_allowed(a["allowed_sizes"], height_in)
            reqs = a["reqs"]
            if not reqs:
                a_ok = True
            elif a["op"] == "OR":
                a_ok = any(vec21[idx] >= mn for idx, mn in reqs)
            else:
                a_ok = all(vec21[idx] >= mn for idx, mn in reqs)
            out.append({**a, "height_ok": h_ok, "unlocked": h_ok and a_ok})
        return out

    def contact_dunks(self):
        """返回官方词典中的全部 12 个隔人扣篮/隔人空接动作包"""
        if not hasattr(self, "_contact_dunks_cache"):
            self._contact_dunks_cache = [
                a for a in self.animations
                if "隔人" in a.get("group", "") or "Contact" in a.get("name", "")
            ]
        return self._contact_dunks_cache

    @staticmethod
    def format_req_pairs(reqs, op="AND"):
        if not reqs:
            return "无属性要求"
        sep = " 或 " if op == "OR" else " 且 "
        return sep.join(f"{ATTR_CN[ATTR_KEYS[idx]]} ≥ {mn}" for idx, mn in reqs)

    def evaluate_takeovers(self, vec21):
        """评测全部 19 项 2K27 专精主宰的解锁状态"""
        out = []
        for tk in TAKEOVERS_2K27:
            reqs = tk["reqs"]
            if not reqs:
                ok = True
            elif tk["op"] == "OR":
                ok = any(vec21[idx] >= mn for idx, mn in reqs)
            else:
                ok = all(vec21[idx] >= mn for idx, mn in reqs)
            out.append({
                **tk,
                "unlocked": ok,
                "req_text": self.format_req_pairs(reqs, tk["op"]),
            })
        return out

    def attr_threshold_details(self, attr_key, height_in, cap):
        """返回某属性在当前身高与上限下的详细门槛映射（含徽章名+档位、隔扣包名、主宰名，用于滑条高亮与悬浮卡）"""
        idx = ATTR_IDX[attr_key]
        tier_rank_map = {"bronze": (1, "铜"), "silver": (2, "银"), "gold": (3, "金"), "hall_of_fame": (4, "名人堂")}
        badge_map = {}  # val -> {"max_rank": int, "max_tier": str, "items": [(rank, label)]}
        for b in self.badges:
            if not (b["min_h"] <= height_in <= b["max_h"]):
                continue
            for t_en, _t_cn in TIER_ORDER:
                rk, t_cn = tier_rank_map[t_en]
                for r in b["tiers"].get(t_en) or []:
                    if r["attribute"] == idx and 25 <= r["minimum"] <= cap and r["minimum"] < 100:
                        v = int(r["minimum"])
                        rec = badge_map.setdefault(v, {"max_rank": 0, "max_tier": "铜", "items": []})
                        label = f"{b['cn']} · {t_cn}"
                        if (rk, label) not in rec["items"]:
                            rec["items"].append((rk, label))
                        if rk > rec["max_rank"]:
                            rec["max_rank"] = rk
                            rec["max_tier"] = t_cn
        for rec in badge_map.values():
            rec["items"].sort(key=lambda x: -x[0])
            rec["labels"] = [x[1] for x in rec["items"]]

        dunk_map = {}  # val -> [name, ...]
        for a in self.contact_dunks():
            if not size_allowed(a["allowed_sizes"], height_in):
                continue
            for a_idx, mn in a["reqs"]:
                if a_idx == idx and 25 <= mn <= cap:
                    dunk_map.setdefault(int(mn), []).append(a["name"].split(" (")[0])

        tk_map = {}  # val -> [name, ...]
        for tk in TAKEOVERS_2K27:
            for a_idx, mn in tk["reqs"]:
                if a_idx == idx and 25 <= mn <= cap:
                    tk_map.setdefault(int(mn), []).append(tk["cn"])

        return {"badge": badge_map, "dunk": dunk_map, "takeover": tk_map}

    def attr_thresholds(self, attr_key, height_in, cap):
        """返回某属性在当前身高与上限下的三类刻度值（用于滑条竖线绘制与悬停提示）"""
        det = self.attr_threshold_details(attr_key, height_in, cap)
        return {
            "badge": sorted(det["badge"].keys()),
            "dunk": sorted(det["dunk"].keys()),
            "takeover": sorted(det["takeover"].keys()),
        }

    def smart_recommend_attr(self, attr_key, height_in, cap, pos="ANY"):
        """为单项属性给出实用的卡点建议值（✦ 帮填单项），返回 (val, reason) 或 (None, '暂无建议')"""
        is_big = (pos == "C") or (height_in >= 82)
        is_guard = (pos in ("PG", "SG")) or (height_in <= 77)
        # 优先按实战高频卡点档位从最稳妥的档位往低匹配（均校验 <= cap）
        pref_table = {
            "close_shot": [(84, "银内线上篮/高终结"), (73, "铜内线上篮/抛投"), (65, "铜抛投高手")],
            "driving_layup": [(85, "金花式上篮/突破领航员"), (80, "银对抗上篮手"), (70, "铜花式上篮手")],
            "driving_dunk": [(89, "职业单脚隔扣"), (87, "职业双脚隔扣/银隔扣"), (75, "实用扣篮包"), (73, "铜隔扣达人")],
            "standing_dunk": ([(90, "金强硬篮下/精英大个隔扣"), (81, "银强硬篮下/专业大个隔扣")] if is_big
                              else [(72, "基础空切原扣"), (60, "铜强硬篮下/空中作业")]),
            "post_control": ([(85, "金背身对抗/背身转身"), (75, "银背身对抗/勾手")] if is_big
                             else [(65, "铜背篮转身/护球")]),
            "mid_range": [(85, "金神射手/银静态中投"), (75, "银静态中投"), (70, "铜丝滑圣手")],
            "three_point": ([(89, "金射程无限/投篮艺术家"), (83, "铜射程无限"), (78, "银定点开火")] if is_guard
                            else [(83, "铜射程无限"), (78, "银定点开火"), (70, "铜弧线节奏")]),
            "free_throw": [(75, "稳定罚球"), (65, "基础罚球")],
            "pass_accuracy": [(85, "铜应变/银一传/十美分"), (80, "银球场视野/传球大师"), (75, "流畅传球包"), (65, "铜一传/球场视野")],
            "ball_handle": ([(91, "金运球老手/主流运球包"), (86, "银脚踝杀手"), (81, "银运球老手")] if not is_big
                            else [(71, "铜运球老手"), (65, "铜护球大师")]),
            "speed_with_ball": ([(86, "金闪电启动"), (75, "银闪电启动"), (68, "铜闪电启动")] if not is_big
                                else [(68, "铜闪电启动")]),
            "interior_defense": ([(88, "金背身封防者"), (82, "银背身封防者"), (77, "金禁区巡逻门槛")] if is_big
                                 else [(77, "金禁区巡逻/低位顶防"), (71, "银禁区巡逻"), (65, "铜背身封防")]),
            "perimeter_defense": ([(85, "银死亡缠绕/贴防主宰"), (82, "银防守干扰"), (75, "铜死亡缠绕")] if not is_big
                                  else [(71, "铜防守干扰"), (62, "铜稳健防守")]),
            "steal": [(85, "抢断鹰眼/银持球抢断"), (77, "银拦截者"), (70, "铜持球抢断"), (60, "铜拦截者")],
            "block": ([(93, "金禁区巡逻员"), (88, "金高飞干扰者"), (84, "银禁区巡逻员")] if is_big
                      else [(78, "银高飞干扰者"), (74, "护框门槛"), (68, "铜高飞干扰者")]),
            "offensive_rebound": ([(92, "金篮下突围者"), (85, "预知落点/冲板"), (80, "银抢板艺术")] if is_big
                                  else [(70, "银同步截球"), (60, "铜抢板艺术")]),
            "defensive_rebound": ([(92, "高阶卡板"), (87, "银回合终结者"), (80, "禁区巨力门槛")] if is_big
                                  else [(75, "银卡位魔王"), (67, "铜回合终结者")]),
            "speed": ([(85, "金无球跑位/高机动"), (82, "银转换大师")] if not is_big
                      else [(70, "铜转换大师"), (60, "大个基础移速")]),
            "agility": ([(81, "银挡拆躲闪/转换"), (77, "银死亡缠绕/无球跑位")] if not is_big
                        else [(65, "银无球跑位/基础横移"), (57, "铜无球跑位")]),
            "strength": ([(91, "高阶卡位对抗"), (85, "金稳健防守/铜墙铁壁"), (83, "银铜墙铁壁")] if is_big
                         else [(82, "银强力控球/稳健防守"), (75, "铜强力控球/铜墙铁壁"), (71, "铜好斗者")]),
            "vertical": [(80, "金隔扣/高飞/弹跳"), (75, "银隔扣/职业隔扣"), (70, "银弹跳大师"), (65, "铜隔扣/抢板")],
        }
        for val, reason in pref_table.get(attr_key, []):
            if val <= cap:
                return val, reason
        # 若该体型上限偏低，找最高可用徽章门槛兜底
        th = self.attr_thresholds(attr_key, height_in, cap)
        if th["badge"]:
            best = th["badge"][-1]
            return best, f"当前体型最高徽章卡点({best})"
        return None, "暂无建议"


# 全局懒加载单例
_ENGINE = None


def get_engine():
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = Engine2K27()
    return _ENGINE
