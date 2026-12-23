# -*- coding: utf-8 -*-
"""
2K 建模与破冒规划 数据模块 (v4.1)
- 现代 2K 标准 21 项属性（6 大类：终结、投篮、组织、篮板、防守、体格）
- 公英双显换算（身高 ft/cm、体重 lb/kg、臂展 ft/cm）
- 属性联动底线表（可编辑）、专长学科与专长破冒规则、参考徽章与动作包门槛表
- 所有配置保存在程序同目录 build_data.json，支持自由编辑、导入及实测权重校准
"""
import os
import json

POSITIONS = ["ANY", "PG", "SG", "SF", "PF", "C"]

# 21 项标准属性：(key, 中文名, 分类, 基础下限, 默认权重系数)
ATTRIBUTES = [
    # 终结 (5)
    ("close_shot", "近距离投篮", "终结", 25, 0.72),
    ("driving_layup", "切入上篮", "终结", 25, 0.96),
    ("driving_dunk", "切入扣篮", "终结", 25, 1.24),
    ("standing_dunk", "原地扣篮", "终结", 25, 0.80),
    ("post_control", "背身控制", "终结", 25, 0.72),
    # 投篮 (3)
    ("mid_range", "中投", "投篮", 25, 1.00),
    ("three_point", "三分", "投篮", 25, 1.38),
    ("free_throw", "罚球", "投篮", 25, 0.34),
    # 组织 (3)
    ("pass_accuracy", "传球准确性", "组织", 25, 1.02),
    ("ball_handle", "控球", "组织", 25, 1.28),
    ("speed_with_ball", "运球速度", "组织", 25, 1.22),
    # 篮板 (2)
    ("off_rebound", "进攻篮板", "篮板", 25, 0.88),
    ("def_rebound", "防守篮板", "篮板", 25, 0.96),
    # 防守 (4)
    ("interior_def", "内线防守", "防守", 25, 0.90),
    ("perimeter_def", "外线防守", "防守", 25, 1.22),
    ("steal", "抢断", "防守", 25, 1.14),
    ("block", "盖帽", "防守", 25, 0.96),
    # 体格 (4)
    ("speed", "速度", "体格", 25, 1.18),
    ("agility", "敏捷", "体格", 25, 1.04),
    ("strength", "力量", "体格", 25, 0.88),
    ("vertical", "弹跳", "体格", 25, 0.86),
]

ATTR_MAP = {a[0]: a for a in ATTRIBUTES}
ATTR_KEYS = [a[0] for a in ATTRIBUTES]
ATTR_NAME = {a[0]: a[1] for a in ATTRIBUTES}
ATTR_CAT = {a[0]: a[2] for a in ATTRIBUTES}
CATEGORIES = ["终结", "投篮", "组织", "篮板", "防守", "体格"]

SPECIALIZATION_DISCIPLINES = ["未选择", "终结", "投篮", "组织", "篮板", "防守", "体格"]
BADGE_PREFS = [
    ("off", "Off · 属性点优先"),
    ("normal", "Normal · 兼顾徽章门槛"),
    ("strong", "Strong · 更积极追徽章"),
]

# 2K 属性联动底线规则：(主动项, 被动联动项, 最大允许差值) -> 含义：base[dst] >= base[src] - offset
DEFAULT_LINKS = [
    ["three_point", "mid_range", 10],
    ["three_point", "free_throw", 25],
    ["mid_range", "three_point", 15],
    ["mid_range", "close_shot", 15],
    ["mid_range", "free_throw", 25],
    ["driving_dunk", "driving_layup", 13],
    ["driving_dunk", "close_shot", 20],
    ["driving_dunk", "vertical", 15],
    ["driving_layup", "close_shot", 10],
    ["standing_dunk", "close_shot", 15],
    ["standing_dunk", "vertical", 20],
    ["ball_handle", "pass_accuracy", 25],
    ["ball_handle", "speed_with_ball", 16],
    ["speed_with_ball", "ball_handle", 10],
    ["speed_with_ball", "speed", 8],
    ["speed_with_ball", "agility", 10],
    ["perimeter_def", "agility", 12],
    ["perimeter_def", "speed", 14],
    ["perimeter_def", "steal", 30],
    ["steal", "perimeter_def", 18],
    ["block", "interior_def", 15],
    ["block", "vertical", 15],
    ["interior_def", "strength", 20],
    ["def_rebound", "off_rebound", 20],
    ["def_rebound", "vertical", 20],
    ["off_rebound", "def_rebound", 15],
    ["speed", "agility", 10],
    ["agility", "speed", 10],
]


def inches_to_dual(inches):
    ft = int(inches) // 12
    rem = int(inches) % 12
    cm = round(inches * 2.54)
    return f"{ft}'{rem}\" / {cm} cm"


def inches_to_str(inches):
    return inches_to_dual(inches)


def lb_to_dual(lb):
    kg = round(lb * 0.45359237)
    return f"{int(lb)} lb / {kg} kg"


def wingspan_range_for_height(height_in):
    """给定身高对应的合理臂展范围（英寸）"""
    lo = max(69, int(height_in) - 2)
    hi = min(94, int(height_in) + 8)
    return lo, hi


def weight_range_for_height(height_in):
    """给定身高对应的合理体重范围（磅）"""
    dh = int(height_in) - 78
    lo = max(160, 180 + dh * 5)
    hi = min(295, 255 + dh * 6)
    return lo, hi


# 默认参考徽章门槛表（可按 2K27 补丁在 build_data.json 自由修改）
DEFAULT_BADGES = [
    # 投篮
    {"name": "神射手 (Deadeye)", "category": "投篮", "min_h": 69, "max_h": 88, "attr": "three_point",
     "alt_attr": "mid_range", "bronze": 78, "silver": 85, "gold": 93, "hof": 96, "legend": 99},
    {"name": "无限射程 (Limitless Range)", "category": "投篮", "min_h": 69, "max_h": 88, "attr": "three_point",
     "bronze": 83, "silver": 89, "gold": 93, "hof": 96, "legend": 99},
    {"name": "定点开火 (Set Shot / Set & Fire)", "category": "投篮", "min_h": 69, "max_h": 88, "attr": "three_point",
     "alt_attr": "mid_range", "bronze": 75, "silver": 78, "gold": 89, "hof": 95, "legend": 98},
    {"name": "移动投篮手 (Shifty Shooter)", "category": "投篮", "min_h": 69, "max_h": 85, "attr": "three_point",
     "alt_attr": "mid_range", "bronze": 80, "silver": 87, "gold": 91, "hof": 96, "legend": 99},
    {"name": "背身投篮大师 (Post Fade Phenom)", "category": "投篮", "min_h": 69, "max_h": 88, "attr": "mid_range",
     "alt_attr": "post_control", "bronze": 65, "silver": 79, "gold": 87, "hof": 93, "legend": 97},
    {"name": "小打大专家 (Mini Marksman)", "category": "投篮", "min_h": 69, "max_h": 75, "attr": "three_point",
     "alt_attr": "mid_range", "bronze": 78, "silver": 85, "gold": 91, "hof": 95, "legend": 98},
    # 终结
    {"name": "隔扣达人 (Posterizer)", "category": "终结", "min_h": 69, "max_h": 88, "attr": "driving_dunk",
     "bronze": 73, "silver": 87, "gold": 93, "hof": 96, "legend": 99},
    {"name": "空中作业 (Aerial Wizard)", "category": "终结", "min_h": 69, "max_h": 88, "attr": "driving_dunk",
     "alt_attr": "standing_dunk", "bronze": 70, "silver": 80, "gold": 87, "hof": 93, "legend": 97},
    {"name": "对抗上篮手 (Physical Finisher)", "category": "终结", "min_h": 69, "max_h": 88, "attr": "driving_layup",
     "bronze": 70, "silver": 80, "gold": 88, "hof": 93, "legend": 97},
    {"name": "花式上篮手 (Layup Mixmaster)", "category": "终结", "min_h": 69, "max_h": 86, "attr": "driving_layup",
     "bronze": 75, "silver": 85, "gold": 90, "hof": 94, "legend": 98},
    {"name": "抛投高手 (Float Game)", "category": "终结", "min_h": 69, "max_h": 88, "attr": "close_shot",
     "alt_attr": "driving_layup", "bronze": 73, "silver": 84, "gold": 90, "hof": 94, "legend": 98},
    {"name": "内线起飞 (Rise Up)", "category": "终结", "min_h": 76, "max_h": 88, "attr": "standing_dunk",
     "bronze": 72, "silver": 81, "gold": 90, "hof": 95, "legend": 99},
    {"name": "背身对抗高手 (Post Powerhouse)", "category": "终结", "min_h": 75, "max_h": 88, "attr": "post_control",
     "bronze": 65, "silver": 82, "gold": 90, "hof": 95, "legend": 99},
    {"name": "内线上篮高手 (Paint Prodigy)", "category": "终结", "min_h": 69, "max_h": 88, "attr": "close_shot",
     "bronze": 68, "silver": 84, "gold": 92, "hof": 96, "legend": 99},
    # 组织
    {"name": "运球老手 (Handles for Days)", "category": "组织", "min_h": 69, "max_h": 83, "attr": "ball_handle",
     "bronze": 75, "silver": 85, "gold": 91, "hof": 95, "legend": 98},
    {"name": "护球大师 (Unpluckable)", "category": "组织", "min_h": 69, "max_h": 88, "attr": "ball_handle",
     "alt_attr": "post_control", "bronze": 70, "silver": 80, "gold": 92, "hof": 95, "legend": 98},
    {"name": "脚踝杀手 (Ankle Assassin)", "category": "组织", "min_h": 69, "max_h": 83, "attr": "ball_handle",
     "bronze": 75, "silver": 86, "gold": 93, "hof": 96, "legend": 99},
    {"name": "闪电启动 (Lightning Launch)", "category": "组织", "min_h": 69, "max_h": 83, "attr": "speed_with_ball",
     "bronze": 68, "silver": 75, "gold": 86, "hof": 91, "legend": 94},
    {"name": "强力运球 (Strong Handle)", "category": "组织", "min_h": 69, "max_h": 85, "attr": "ball_handle",
     "bronze": 70, "silver": 77, "gold": 84, "hof": 90, "legend": 94},
    {"name": "十美分 (Dimer)", "category": "组织", "min_h": 69, "max_h": 88, "attr": "pass_accuracy",
     "bronze": 65, "silver": 78, "gold": 85, "hof": 92, "legend": 97},
    {"name": "一传大师 (Break Starter)", "category": "组织", "min_h": 69, "max_h": 88, "attr": "pass_accuracy",
     "bronze": 65, "silver": 75, "gold": 87, "hof": 93, "legend": 98},
    {"name": "球场视野 (Versatile Visionary)", "category": "组织", "min_h": 69, "max_h": 88, "attr": "pass_accuracy",
     "bronze": 66, "silver": 82, "gold": 91, "hof": 95, "legend": 99},
    # 防守
    {"name": "死亡缠绕 (On-Ball Menace / Seatbelt)", "category": "防守", "min_h": 69, "max_h": 85, "attr": "perimeter_def",
     "bronze": 74, "silver": 85, "gold": 92, "hof": 96, "legend": 99},
    {"name": "防守干扰 (Challenger)", "category": "防守", "min_h": 69, "max_h": 85, "attr": "perimeter_def",
     "bronze": 71, "silver": 82, "gold": 92, "hof": 95, "legend": 99},
    {"name": "无球跑位杀手 (Off-Ball Pest)", "category": "防守", "min_h": 69, "max_h": 86, "attr": "perimeter_def",
     "bronze": 70, "silver": 80, "gold": 87, "hof": 92, "legend": 97},
    {"name": "挡拆躲闪者 (Pick Dodger)", "category": "防守", "min_h": 69, "max_h": 85, "attr": "perimeter_def",
     "bronze": 74, "silver": 85, "gold": 91, "hof": 95, "legend": 99},
    {"name": "不动如山 (Immovable Enforcer)", "category": "防守", "min_h": 69, "max_h": 88, "attr": "strength",
     "bronze": 73, "silver": 82, "gold": 85, "hof": 91, "legend": 96},
    {"name": "手套 (Glove)", "category": "防守", "min_h": 69, "max_h": 85, "attr": "steal",
     "bronze": 67, "silver": 79, "gold": 91, "hof": 96, "legend": 99},
    {"name": "拦截者 (Interceptor)", "category": "防守", "min_h": 69, "max_h": 88, "attr": "steal",
     "bronze": 60, "silver": 73, "gold": 85, "hof": 94, "legend": 98},
    {"name": "禁区巡逻员 (Paint Patroller)", "category": "防守", "min_h": 76, "max_h": 88, "attr": "block",
     "bronze": 74, "silver": 84, "gold": 93, "hof": 97, "legend": 99},
    {"name": "高飞干扰者 (High-Flying Denier)", "category": "防守", "min_h": 69, "max_h": 88, "attr": "block",
     "bronze": 68, "silver": 78, "gold": 88, "hof": 93, "legend": 97},
    {"name": "背身封防者 (Post Lockdown)", "category": "防守", "min_h": 75, "max_h": 88, "attr": "interior_def",
     "bronze": 74, "silver": 82, "gold": 88, "hof": 94, "legend": 98},
    # 篮板与体格
    {"name": "篮板追逐者 (Rebound Chaser)", "category": "篮板", "min_h": 69, "max_h": 88, "attr": "def_rebound",
     "alt_attr": "off_rebound", "bronze": 60, "silver": 80, "gold": 92, "hof": 96, "legend": 99},
    {"name": "卡位野兽 (Boxout Beast)", "category": "篮板", "min_h": 72, "max_h": 88, "attr": "def_rebound",
     "alt_attr": "off_rebound", "bronze": 60, "silver": 79, "gold": 85, "hof": 94, "legend": 99},
    {"name": "无球跑位 (Slippery Off-Ball)", "category": "体格", "min_h": 69, "max_h": 85, "attr": "speed",
     "alt_attr": "agility", "bronze": 72, "silver": 80, "gold": 87, "hof": 92, "legend": 96},
    {"name": "弹跳大师 (Pogo Stick)", "category": "体格", "min_h": 73, "max_h": 88, "attr": "vertical",
     "bronze": 70, "silver": 78, "gold": 84, "hof": 90, "legend": 95},
]

DEFAULT_ANIMATIONS = [
    {"name": "库里跳投基础 (Stephen Curry Base)", "category": "跳投", "min_h": 69, "max_h": 76,
     "reqs": {"three_point": 90}, "note": "小后卫经典快出手"},
    {"name": "卡梅伦·托马斯跳投 (Cam Thomas Base)", "category": "跳投", "min_h": 69, "max_h": 76,
     "reqs": {"three_point": 85}, "note": "6'4 及以下高绿窗"},
    {"name": "麦迪跳投基础 (Tracy McGrady Base)", "category": "跳投", "min_h": 77, "max_h": 81,
     "reqs": {"three_point": 87}, "note": "高后卫 / 锋线热门"},
    {"name": "J.R. 史密斯跳投 (J.R. Smith Base)", "category": "跳投", "min_h": 77, "max_h": 81,
     "reqs": {"three_point": 85}, "note": "中大尺寸平稳节奏"},
    {"name": "乔纳森·艾萨克跳投 (Jonathan Isaac Base)", "category": "跳投", "min_h": 82, "max_h": 88,
     "reqs": {"three_point": 75}, "note": "内线/大锋线低门槛"},
    {"name": "德安吉洛·拉塞尔运球逃脱", "category": "运球", "min_h": 69, "max_h": 79,
     "reqs": {"ball_handle": 85}, "note": "胯下逃脱幅度大"},
    {"name": "哈登原地试探 (James Harden Size-Up)", "category": "运球", "min_h": 69, "max_h": 81,
     "reqs": {"ball_handle": 86}, "note": "招牌炒菜试探"},
    {"name": "加兰运球风格 (Darius Garland Style)", "category": "运球", "min_h": 69, "max_h": 76,
     "reqs": {"speed_with_ball": 86}, "note": "小后卫爆发起步"},
    {"name": "斯科特·亨德森运球风格", "category": "运球", "min_h": 69, "max_h": 81,
     "reqs": {"speed_with_ball": 80}, "note": "高后卫通用爆发"},
    {"name": "专业隔扣包 (Pro Contact Dunks Off Two)", "category": "扣篮", "min_h": 69, "max_h": 88,
     "reqs": {"driving_dunk": 87, "vertical": 75}, "note": "双脚起跳专业隔扣"},
    {"name": "精英隔扣包 (Elite Contact Dunks Off Two)", "category": "扣篮", "min_h": 69, "max_h": 88,
     "reqs": {"driving_dunk": 93, "vertical": 80}, "note": "双脚精英隔扣"},
    {"name": "小个隔扣包 (Small Contact Dunks)", "category": "扣篮", "min_h": 69, "max_h": 76,
     "reqs": {"driving_dunk": 86, "vertical": 85}, "note": "6'4 及以下专属"},
    {"name": "原地大个精英隔扣 (Bigman Contact)", "category": "扣篮", "min_h": 82, "max_h": 88,
     "reqs": {"standing_dunk": 90, "vertical": 75}, "note": "6'10 及以上内线"},
    {"name": "欧文上篮包 (Kyrie Irving Layup)", "category": "上篮", "min_h": 69, "max_h": 76,
     "reqs": {"driving_layup": 90}, "note": "高难度拉杆上篮"},
    {"name": "德罗赞/通用上篮包", "category": "上篮", "min_h": 69, "max_h": 83,
     "reqs": {"driving_layup": 80}, "note": "性价比高"},
    {"name": "哈利伯顿传球风格", "category": "传球", "min_h": 69, "max_h": 88,
     "reqs": {"pass_accuracy": 89}, "note": "传球出手最快"},
]


class BuildDataStore:
    """加载 / 保存 build_data.json，支持用户自由编辑、导入及本地实测权重校准"""

    def __init__(self, path):
        self.path = path
        self.max_breakers_per_attr = 5
        self.base_budget = 1480.0
        self.breaker_power = 9.5           # 单个破冒器对应的权重推进额度（决定低数值跳幅）
        self.attr_weights = {a[0]: a[4] for a in ATTRIBUTES}
        self.links = []
        self.badges = []
        self.animations = []
        self.load()

    def default_dict(self):
        return {
            "note": "此文件为可编辑建模规则数据，可按 NBA 2K27 实测修改，或用软件内“校准权重”自动更新。",
            "max_breakers_per_attr": 5,
            "base_budget": 1480.0,
            "breaker_power": 9.5,
            "attr_weights": {a[0]: a[4] for a in ATTRIBUTES},
            "links": DEFAULT_LINKS,
            "badges": DEFAULT_BADGES,
            "animations": DEFAULT_ANIMATIONS,
        }

    def load(self):
        if not os.path.exists(self.path):
            self._apply(self.default_dict())
            self.save()
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._apply(data)
        except Exception:
            self._apply(self.default_dict())

    def _apply(self, data):
        d = self.default_dict()
        self.max_breakers_per_attr = int(data.get("max_breakers_per_attr", d["max_breakers_per_attr"]))
        self.base_budget = float(data.get("base_budget", d["base_budget"]))
        self.breaker_power = float(data.get("breaker_power", d["breaker_power"]))
        w = dict(d["attr_weights"])
        if isinstance(data.get("attr_weights"), dict):
            for k, v in data["attr_weights"].items():
                if k in w:
                    w[k] = float(v)
        self.attr_weights = w
        self.links = list(data.get("links", d["links"]))
        self.badges = list(data.get("badges", d["badges"]))
        self.animations = list(data.get("animations", d["animations"]))

    def save(self):
        payload = {
            "note": "此文件为可编辑建模规则数据，可按 NBA 2K27 实测修改，或用软件内“校准权重”自动更新。",
            "max_breakers_per_attr": self.max_breakers_per_attr,
            "base_budget": round(self.base_budget, 2),
            "breaker_power": round(self.breaker_power, 2),
            "attr_weights": {k: round(v, 4) for k, v in self.attr_weights.items()},
            "links": self.links,
            "badges": self.badges,
            "animations": self.animations,
        }
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def import_json(self, file_path):
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self._apply(data)
        self.save()
