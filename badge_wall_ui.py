# -*- coding: utf-8 -*-
"""
NBA 2K27 金属质感徽章墙组件 (BadgeWallWidget)
- 严格对齐 2K 游戏 / 网站同款展示效果：
  · 顶部可折叠标题「▾ 可达徽章 · X 枚」
  · 按 6 大学科水平分区（左栏学科名+枚数，右栏自适应流式卡片网格）
  · 铜 / 银 / 金 / 名人堂 4 档专属卡片背景、发光边框与金属五边形盾徽
  · 内置全部 53 枚 2K27 徽章独立高辨识度矢量图标（纯 QPainter，零额外依赖）
  · 同时支持外部热加载 badge_icons/ 目录下的自定义 PNG/WEBP/JPG 图标（按 key / 英文名 / 中文名自动匹配）
"""
import os
import sys
import math
from PySide6 import QtCore, QtGui, QtWidgets

from engine_2k27 import CATEGORIES, TIER_ORDER


CAT_COLORS = {
    "终结": "#60a5fa",
    "投篮": "#34d399",
    "组织": "#f59e0b",
    "防守": "#f87171",
    "篮板": "#a855f7",
    "体格": "#e5c99b",
}

# 4 档等级视觉配色方案（严格对齐参考图深色玻璃+金属卡片质感）
TIER_STYLES = {
    "铜": {
        "bg1": "#171f2e", "bg2": "#131926",
        "border": "#2a3548", "border_hover": "#a86b3a",
        "title": "#e2e8f0", "sub": "#8392a8", "tier": "#d98a54",
        "shield_fill1": "#3b2414", "shield_fill2": "#1f130b",
        "shield_rim1": "#e8a870", "shield_rim2": "#995726",
        "glyph": "#f5cba3",
    },
    "银": {
        "bg1": "#1b2537", "bg2": "#151d2c",
        "border": "#36465e", "border_hover": "#94a3b8",
        "title": "#f1f5f9", "sub": "#94a3b8", "tier": "#cbd5e1",
        "shield_fill1": "#334155", "shield_fill2": "#172030",
        "shield_rim1": "#f1f5f9", "shield_rim2": "#7b8ca3",
        "glyph": "#f8fafc",
    },
    "金": {
        "bg1": "#463612", "bg2": "#2c210b",
        "border": "#8c691c", "border_hover": "#facc15",
        "title": "#fef3c7", "sub": "#d4b46a", "tier": "#facc15",
        "shield_fill1": "#5c420e", "shield_fill2": "#2b1d05",
        "shield_rim1": "#fde047", "shield_rim2": "#b57c10",
        "glyph": "#fef08a",
    },
    "名人堂": {
        "bg1": "#3d184f", "bg2": "#260f32",
        "border": "#7f32a3", "border_hover": "#d8b4fe",
        "title": "#f5e8ff", "sub": "#c49cd8", "tier": "#e9d5ff",
        "shield_fill1": "#521b6b", "shield_fill2": "#250a33",
        "shield_rim1": "#f0abfc", "shield_rim2": "#8b2fc9",
        "glyph": "#fae8ff",
    },
}


# ---------------------------------------------------------------- 外部自定义 4 档原图热加载缓存
_CUSTOM_ICON_CACHE = {}
_CUSTOM_ICON_INDEX = None
_QICON_CACHE = {}

_TIER_ALIASES = {
    "铜": ("bronze", "brz", "铜", "1"),
    "银": ("silver", "slv", "银", "2"),
    "金": ("gold", "gld", "金", "3"),
    "名人堂": ("halloffame", "hall_of_fame", "hall-of-fame", "hof", "purple", "名人堂", "4"),
}


def primary_badge_icon_dir():
    """返回用户放置游戏原图的首选目录（打包后在 ShotTimer.exe 同级 badge_icons\\）"""
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), "badge_icons")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "badge_icons")


def _badge_icon_search_dirs():
    dirs = [primary_badge_icon_dir()]
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            dirs.append(os.path.join(meipass, "badge_icons"))
    base_dir = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(base_dir, "badge_icons"), os.path.join(base_dir, "data_2k27", "badge_icons")):
        if d not in dirs:
            dirs.append(d)
    return dirs


def _norm_icon_name(s):
    return "".join(ch for ch in (s or "").lower() if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")


def _detect_tier_from_token(tok):
    nt = _norm_icon_name(tok)
    if not nt:
        return None
    for tcn, aliases in _TIER_ALIASES.items():
        for a in aliases:
            if nt == _norm_icon_name(a):
                return tcn
    return None


def _split_stem_tier(stem, folder_tier=None):
    """解析文件名里的徽章名与等级，支持 posterizer_hof / gold_posterizer / 无球跑位杀手_名人堂 / 子目录分档"""
    if folder_tier:
        return _norm_icon_name(stem), folder_tier
    low = stem.strip()
    # 先尝试按分隔符拆后缀或前缀
    for sep in ("_", "-", " ", "."):
        if sep in low:
            parts = [p for p in low.split(sep) if p]
            if len(parts) >= 2:
                # 检查尾 1~3 段（如 hall_of_fame）
                for k in (3, 2, 1):
                    if len(parts) > k:
                        t = _detect_tier_from_token("_".join(parts[-k:]))
                        if t:
                            return _norm_icon_name("".join(parts[:-k])), t
                # 检查首 1~3 段（如 gold_posterizer / hof_posterizer）
                for k in (3, 2, 1):
                    if len(parts) > k:
                        t = _detect_tier_from_token("_".join(parts[:k]))
                        if t:
                            return _norm_icon_name("".join(parts[k:])), t
    # 无分隔符时尝试识别中文后缀（如 隔扣达人名人堂 / 隔扣达人金）
    for tcn in ("名人堂", "铜", "银", "金"):
        if low.endswith(tcn) and len(low) > len(tcn):
            return _norm_icon_name(low[:-len(tcn)]), tcn
    return _norm_icon_name(low), None


def _build_custom_icon_index():
    """扫描 badge_icons/ 及子目录，建立 (norm_name, tier_cn_or_None) -> filepath 索引"""
    global _CUSTOM_ICON_INDEX
    idx = {}
    exts = (".png", ".webp", ".jpg", ".jpeg")
    for root_d in _badge_icon_search_dirs():
        if not os.path.isdir(root_d):
            continue
        try:
            for cur_dir, _subdirs, files in os.walk(root_d):
                rel = os.path.relpath(cur_dir, root_d)
                folder_tier = None
                if rel != ".":
                    for seg in rel.replace("\\", "/").split("/"):
                        t = _detect_tier_from_token(seg)
                        if t:
                            folder_tier = t
                            break
                for fn in files:
                    if not fn.lower().endswith(exts):
                        continue
                    stem = os.path.splitext(fn)[0]
                    norm_name, tier_cn = _split_stem_tier(stem, folder_tier=folder_tier)
                    if not norm_name:
                        continue
                    fp = os.path.join(cur_dir, fn)
                    key_pair = (norm_name, tier_cn)
                    if key_pair not in idx:
                        idx[key_pair] = fp
        except OSError:
            pass
    _CUSTOM_ICON_INDEX = idx
    return idx


def reload_custom_icons():
    """清空图标缓存并重新扫描 badge_icons/（放入新原图后免重启即时生效）"""
    global _CUSTOM_ICON_INDEX
    _CUSTOM_ICON_CACHE.clear()
    _QICON_CACHE.clear()
    _CUSTOM_ICON_INDEX = None
    idx = _build_custom_icon_index()
    return len(idx)


def ensure_icon_dir_with_guide(engine):
    """创建 badge_icons/（含 4 档子目录）及 53 枚徽章文件名对照说明"""
    root = primary_badge_icon_dir()
    os.makedirs(root, exist_ok=True)
    for sub in ("bronze", "silver", "gold", "hall_of_fame"):
        os.makedirs(os.path.join(root, sub), exist_ok=True)
    guide_path = os.path.join(root, "图标命名对照.txt")
    lines = [
        "NBA 2K27 徽章原图外置热加载说明",
        "==================================================",
        "把你本地的 2K27 游戏原版 PNG/WEBP 图标放进本目录，点击软件右上角「刷新图标」即可立刻生效（免重打包、免重启）！",
        "",
        "支持 3 种命名/摆放方式（任选其一，英文 key / 英文名 / 中文名均可自动匹配）：",
        "  方式 1（最推荐 · 按 4 档子目录放原图）：",
        "    badge_icons\\bronze\\off_ball_pest.png",
        "    badge_icons\\silver\\off_ball_pest.png",
        "    badge_icons\\gold\\off_ball_pest.png",
        "    badge_icons\\hall_of_fame\\off_ball_pest.png",
        "  方式 2（平铺带等级后缀）：",
        "    off_ball_pest_bronze.png / off_ball_pest_silver.png / off_ball_pest_gold.png / off_ball_pest_hof.png",
        "    或中文：无球跑位杀手_名人堂.png / 隔扣达人_金.png",
        "  方式 3（每枚只放 1 张通用图）：",
        "    off_ball_pest.png 或 隔扣达人.png",
        "",
        "全部 53 枚 2K27 徽章对照表（key | 中文名 | 英文名）：",
        "--------------------------------------------------",
    ]
    for b in engine.badges:
        lines.append(f"  {b['key']:22s} | {b['cn']:8s} | {b['en']}")
    try:
        with open(guide_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass
    return root


def get_custom_badge_pixmap(badge_key, tier_cn="", cn_name="", en_name=""):
    """优先按 (徽章, 当前等级) 精确匹配游戏 4 档原图，再回退通用单图"""
    global _CUSTOM_ICON_INDEX
    if _CUSTOM_ICON_INDEX is None:
        _build_custom_icon_index()
    if not _CUSTOM_ICON_INDEX:
        return None
    ck = (badge_key, tier_cn)
    if ck in _CUSTOM_ICON_CACHE:
        return _CUSTOM_ICON_CACHE[ck]
    cands = [_norm_icon_name(x) for x in (badge_key, en_name, cn_name) if x]
    # 1) 先找对应等级的 4 档原图
    for norm in cands:
        fp = _CUSTOM_ICON_INDEX.get((norm, tier_cn))
        if fp:
            pm = QtGui.QPixmap(fp)
            if not pm.isNull():
                _CUSTOM_ICON_CACHE[ck] = pm
                return pm
    # 2) 再找不分等级的单张图
    for norm in cands:
        fp = _CUSTOM_ICON_INDEX.get((norm, None))
        if fp:
            pm = QtGui.QPixmap(fp)
            if not pm.isNull():
                _CUSTOM_ICON_CACHE[ck] = pm
                return pm
    _CUSTOM_ICON_CACHE[ck] = None
    return None


def render_badge_pixmap(badge_key, tier_cn, cn_name="", en_name="", w=26, h=30):
    """生成指定尺寸徽章图标 QPixmap（优先游戏 4 档原图，回退内置金属五边形矢量盾徽）"""
    pm_custom = get_custom_badge_pixmap(badge_key, tier_cn, cn_name, en_name)
    if pm_custom is not None and not pm_custom.isNull():
        return pm_custom.scaled(w, h, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
    st = TIER_STYLES.get(tier_cn, TIER_STYLES["铜"])
    out = QtGui.QPixmap(w, h)
    out.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(out)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    sx, sy, sw, sh = 1.0, 1.0, float(w - 2), float(h - 2)
    shield = QtGui.QPolygonF([
        QtCore.QPointF(sx + 2.5, sy),
        QtCore.QPointF(sx + sw - 2.5, sy),
        QtCore.QPointF(sx + sw, sy + 2.5),
        QtCore.QPointF(sx + sw, sy + sh * 0.64),
        QtCore.QPointF(sx + sw * 0.5, sy + sh),
        QtCore.QPointF(sx, sy + sh * 0.64),
        QtCore.QPointF(sx, sy + 2.5),
    ])
    sgrad = QtGui.QLinearGradient(sx, sy, sx, sy + sh)
    sgrad.setColorAt(0.0, QtGui.QColor(st["shield_fill1"]))
    sgrad.setColorAt(1.0, QtGui.QColor(st["shield_fill2"]))
    rgrad = QtGui.QLinearGradient(sx, sy, sx, sy + sh)
    rgrad.setColorAt(0.0, QtGui.QColor(st["shield_rim1"]))
    rgrad.setColorAt(1.0, QtGui.QColor(st["shield_rim2"]))
    p.setBrush(sgrad)
    p.setPen(QtGui.QPen(QtGui.QBrush(rgrad), 1.5))
    p.drawPolygon(shield)
    icon_rect = QtCore.QRectF(sx + 4.0, sy + 4.5, sw - 8.0, sh - 11.0)
    _draw_badge_glyph(p, badge_key, icon_rect, st["glyph"])
    p.end()
    return out


def get_badge_qicon(badge_key, tier_cn, cn_name="", en_name="", size=22):
    ck = (badge_key, tier_cn, size)
    if ck not in _QICON_CACHE:
        pm = render_badge_pixmap(badge_key, tier_cn, cn_name, en_name, w=size, h=int(size * 1.15))
        _QICON_CACHE[ck] = QtGui.QIcon(pm)
    return _QICON_CACHE[ck]


# ---------------------------------------------------------------- 53 枚 2K27 徽章专属矢量盾徽绘制
def _draw_badge_glyph(p, key, rect, color):
    """在标准 rect (约 16x16) 内为全部 53 枚 NBA 2K27 徽章绘制高辨识度专属矢量图标"""
    p.save()
    cx, cy = rect.center().x(), rect.center().y()
    w, h = rect.width(), rect.height()
    r = min(w, h) * 0.44

    # 归一化坐标转换: 0..24 -> rect
    def pt(nx, ny):
        return QtCore.QPointF(rect.left() + (nx / 24.0) * w, rect.top() + (ny / 24.0) * h)

    def poly(pts):
        return QtGui.QPolygonF([pt(x, y) for x, y in pts])

    pen = QtGui.QPen(QtGui.QColor(color), max(1.35, w * 0.085))
    pen.setCapStyle(QtCore.Qt.RoundCap)
    pen.setJoinStyle(QtCore.Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(QtCore.Qt.NoBrush)
    fill = QtGui.QBrush(QtGui.QColor(color))

    # ---- 终结 Finishing (11) ----
    if key == "float_game":
        # 高弧线抛投 + 篮筐
        path = QtGui.QPainterPath(pt(4, 18))
        path.quadTo(pt(11, 2), pt(18, 12))
        p.drawPath(path)
        p.drawLine(pt(15, 16), pt(21, 16))
        p.setBrush(fill)
        p.drawEllipse(pt(11, 8), w * 0.11, w * 0.11)
    elif key == "posterizer":
        # 暴扣篮筐 + 向下闪电冲击
        p.drawLine(pt(5, 15), pt(19, 15))
        p.drawLine(pt(7, 15), pt(9, 21))
        p.drawLine(pt(17, 15), pt(15, 21))
        p.drawLine(pt(12, 3), pt(12, 13))
        p.drawPolyline(poly([(8, 9), (12, 13.5), (16, 9)]))
        p.setBrush(fill)
        p.drawEllipse(pt(12, 5.5), w * 0.12, w * 0.12)
    elif key == "rise_up":
        # 双层向上强起箭头 + 篮筐
        p.drawLine(pt(6, 5), pt(18, 5))
        p.drawPolyline(poly([(6, 14), (12, 8), (18, 14)]))
        p.drawPolyline(poly([(6, 20), (12, 14), (18, 20)]))
    elif key == "aerial_wizard":
        # 空接双弧线 + 空中星芒球
        path = QtGui.QPainterPath(pt(3, 19))
        path.quadTo(pt(12, 2), pt(21, 11))
        p.drawPath(path)
        p.setBrush(fill)
        p.drawPolygon(poly([(16, 4), (17.5, 7.5), (21, 8.5), (17.5, 9.5), (16, 13), (14.5, 9.5), (11, 8.5), (14.5, 7.5)]))
    elif key == "hook_specialist":
        # 天勾大弧线 + 球
        path = QtGui.QPainterPath(pt(6, 20))
        path.cubicTo(pt(4, 7), pt(14, 3), pt(19, 10))
        p.drawPath(path)
        p.setBrush(fill)
        p.drawEllipse(pt(18.5, 11), w * 0.12, w * 0.12)
    elif key == "layup_mixmaster":
        # 欧洲步 S 形穿梭上篮
        path = QtGui.QPainterPath(pt(5, 20))
        path.cubicTo(pt(17, 17), pt(5, 10), pt(18, 5))
        p.drawPath(path)
        p.drawPolyline(poly([(14, 4), (19, 4.5), (17.5, 9)]))
    elif key == "paint_prodigy":
        # 禁区梯形 + 球
        p.drawPolygon(poly([(5, 20), (8, 6), (16, 6), (19, 20)]))
        p.setBrush(fill)
        p.drawEllipse(pt(12, 12), w * 0.13, w * 0.13)
    elif key == "physical_finisher":
        # 强硬对抗撞击菱形 + 突破箭
        p.drawPolygon(poly([(12, 3), (20, 12), (12, 21), (4, 12)]))
        p.drawLine(pt(8, 12), pt(16, 12))
        p.drawPolyline(poly([(13, 8.5), (16.5, 12), (13, 15.5)]))
    elif key == "post_powerhouse":
        # 重装盾肩 + 顶推双箭
        p.drawPolygon(poly([(4, 16), (8, 8), (16, 8), (20, 16), (12, 21)]))
        p.drawLine(pt(12, 4), pt(12, 13))
    elif key == "ghost_stepper":
        # 经典幽灵剪影（对齐参考图假动作大师）
        path = QtGui.QPainterPath(pt(6, 20))
        path.lineTo(pt(6, 11))
        path.quadTo(pt(6, 4), pt(12, 4))
        path.quadTo(pt(18, 4), pt(18, 11))
        path.lineTo(pt(18, 20))
        path.lineTo(pt(15, 17.5))
        path.lineTo(pt(12, 20))
        path.lineTo(pt(9, 17.5))
        path.closeSubpath()
        p.setBrush(fill)
        p.drawPath(path)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor("#1a1a24"))
        p.drawEllipse(pt(9.8, 10.2), w * 0.06, w * 0.07)
        p.drawEllipse(pt(14.2, 10.2), w * 0.06, w * 0.07)
    elif key == "post_spin_catalyst":
        # 270 度回旋转身箭头
        p.drawArc(QtCore.QRectF(pt(5, 5), pt(19, 19)), 30 * 16, 270 * 16)
        p.drawPolyline(poly([(16, 5), (20, 8), (16, 11)]))

    # ---- 投篮 Shooting (9) ----
    elif key == "post_fade_phenom":
        # 后仰抛物线 + 球
        path = QtGui.QPainterPath(pt(19, 19))
        path.quadTo(pt(13, 4), pt(5, 8))
        p.drawPath(path)
        p.setBrush(fill)
        p.drawEllipse(pt(6, 8), w * 0.11, w * 0.11)
        p.drawLine(pt(14, 19), pt(20, 19))
    elif key == "deadeye":
        # 狙击手准星
        p.drawEllipse(QtCore.QPointF(cx, cy), r * 0.82, r * 0.82)
        p.drawLine(pt(12, 3), pt(12, 7.5))
        p.drawLine(pt(12, 16.5), pt(12, 21))
        p.drawLine(pt(3, 12), pt(7.5, 12))
        p.drawLine(pt(16.5, 12), pt(21, 12))
        p.setBrush(fill)
        p.drawEllipse(QtCore.QPointF(cx, cy), w * 0.08, w * 0.08)
    elif key == "limitless_range":
        # 超远三分弧 + 无限射程波纹
        p.drawArc(QtCore.QRectF(pt(2, 9), pt(22, 28)), 25 * 16, 130 * 16)
        p.drawArc(QtCore.QRectF(pt(5, 5), pt(19, 19)), 30 * 16, 120 * 16)
        p.setBrush(fill)
        p.drawEllipse(pt(12, 17), w * 0.11, w * 0.11)
    elif key == "mini_marksman":
        # 小个射手准心 + 上升箭
        p.drawEllipse(QtCore.QPointF(cx, cy + h * 0.05), r * 0.65, r * 0.65)
        p.drawLine(pt(12, 3), pt(12, 14))
        p.drawPolyline(poly([(9, 6), (12, 3), (15, 6)]))
    elif key == "set_and_fire":
        # 火焰/点火靶心
        path = QtGui.QPainterPath(pt(12, 3))
        path.cubicTo(pt(19, 9), pt(19, 19), pt(12, 20.5))
        path.cubicTo(pt(5, 19), pt(5, 9), pt(12, 3))
        p.drawPath(path)
        p.setBrush(fill)
        p.drawEllipse(pt(12, 14.5), w * 0.11, w * 0.11)
    elif key == "arc_cadence":
        # 丝滑彩虹投篮弧 + 节奏点
        path = QtGui.QPainterPath(pt(3, 18))
        path.quadTo(pt(12, 2), pt(21, 18))
        p.drawPath(path)
        p.setBrush(fill)
        for nx, ny in ((7, 12), (12, 9.5), (17, 12)):
            p.drawEllipse(pt(nx, ny), w * 0.07, w * 0.07)
    elif key == "static_middy":
        # 中投半圆 + 定点中心
        p.drawLine(pt(4, 18), pt(20, 18))
        p.drawArc(QtCore.QRectF(pt(4, 7), pt(20, 23)), 0, 180 * 16)
        p.setBrush(fill)
        p.drawEllipse(pt(12, 14), w * 0.11, w * 0.11)
    elif key == "smooth_operator":
        # 双丝带波浪
        path1 = QtGui.QPainterPath(pt(4, 10))
        path1.cubicTo(pt(9, 4), pt(15, 16), pt(20, 10))
        path2 = QtGui.QPainterPath(pt(4, 16))
        path2.cubicTo(pt(9, 10), pt(15, 22), pt(20, 16))
        p.drawPath(path1)
        p.drawPath(path2)
    elif key == "quick_trigger":
        # 快枪手闪电扳机
        p.setBrush(fill)
        p.drawPolygon(poly([(13, 3), (6, 13), (11.5, 13), (10, 21), (18, 10.5), (12.5, 10.5)]))

    # ---- 组织 Playmaking (10) ----
    elif key == "bail_out":
        # 空中降落伞分球
        p.drawArc(QtCore.QRectF(pt(4, 4), pt(20, 16)), 0, 180 * 16)
        p.drawLine(pt(5, 10), pt(12, 18))
        p.drawLine(pt(19, 10), pt(12, 18))
        p.setBrush(fill)
        p.drawEllipse(pt(12, 19), w * 0.1, w * 0.1)
    elif key == "break_starter":
        # 长传快攻双折箭
        p.drawLine(pt(4, 18), pt(20, 6))
        p.drawPolyline(poly([(13, 5.5), (20, 6), (18.5, 12.5)]))
        p.drawLine(pt(4, 12), pt(10, 8))
    elif key == "dimer":
        # 十美分硬币 + 十字星光
        p.drawEllipse(QtCore.QPointF(cx, cy), r * 0.85, r * 0.85)
        p.drawLine(pt(12, 7.5), pt(12, 16.5))
        p.drawLine(pt(8, 12), pt(16, 12))
    elif key == "handles_for_days":
        # 篮球 + 运球节奏双弧
        p.drawEllipse(QtCore.QPointF(cx, cy - h * 0.06), r * 0.56, r * 0.56)
        p.drawLine(pt(5, 19), pt(19, 19))
        p.drawArc(QtCore.QRectF(pt(4, 5), pt(20, 18)), 200 * 16, 140 * 16)
    elif key == "unpluckable":
        # 锁盾护球
        p.drawArc(QtCore.QRectF(pt(7, 4), pt(17, 14)), 0, 180 * 16)
        p.drawRoundedRect(QtCore.QRectF(pt(5.5, 10), pt(18.5, 20)), 2, 2)
        p.setBrush(fill)
        p.drawEllipse(pt(12, 15), w * 0.09, w * 0.09)
    elif key == "versatile_visionary":
        # 球场视野大眼睛（对齐参考图）
        path = QtGui.QPainterPath(pt(3, 12))
        path.quadTo(pt(12, 4), pt(21, 12))
        path.quadTo(pt(12, 20), pt(3, 12))
        p.drawPath(path)
        p.setBrush(fill)
        p.drawEllipse(QtCore.QPointF(cx, cy), r * 0.34, r * 0.34)
    elif key == "ankle_assassin":
        # 晃倒锯齿闪电 + 交叉
        p.drawPolyline(poly([(5, 6), (11, 12), (7, 14), (17, 20)]))
        p.drawPolyline(poly([(18, 6), (13, 11)]))
    elif key == "lightning_launch":
        # 经典大闪电（对齐参考图闪电启动）
        p.setBrush(fill)
        p.drawPolygon(poly([(14, 2.5), (5.5, 13), (11.5, 13), (9.5, 21.5), (18.5, 10.5), (12.5, 10.5)]))
    elif key == "strong_handle":
        # 强力控球：六边形护甲+球
        p.drawPolygon(poly([(12, 3), (19.5, 7.5), (19.5, 16.5), (12, 21), (4.5, 16.5), (4.5, 7.5)]))
        p.setBrush(fill)
        p.drawEllipse(QtCore.QPointF(cx, cy), r * 0.32, r * 0.32)
    elif key == "pace":
        # 起速双快进箭头（>>）
        p.drawPolyline(poly([(5, 6), (11.5, 12), (5, 18)]))
        p.drawPolyline(poly([(12.5, 6), (19, 12), (12.5, 18)]))

    # ---- 防守 Defense (12) ----
    elif key == "post_lockdown":
        # 背身锁头
        p.drawArc(QtCore.QRectF(pt(7.5, 4), pt(16.5, 13)), 0, 180 * 16)
        p.setBrush(fill)
        p.drawRoundedRect(QtCore.QRectF(pt(5.5, 10), pt(18.5, 20)), 2, 2)
    elif key == "challenger":
        # 举手扑防干扰射线
        p.drawLine(pt(12, 20), pt(12, 9))
        p.drawLine(pt(12, 13), pt(6, 7))
        p.drawLine(pt(12, 13), pt(18, 7))
        p.drawArc(QtCore.QRectF(pt(5, 3), pt(19, 14)), 20 * 16, 140 * 16)
    elif key == "off_ball_pest":
        # 贴身缠绕双环
        p.drawEllipse(pt(9.5, 12), r * 0.52, r * 0.52)
        p.drawEllipse(pt(14.5, 12), r * 0.52, r * 0.52)
    elif key == "pick_dodger":
        # 绕掩护曲线避障
        p.setBrush(fill)
        p.drawRect(QtCore.QRectF(pt(9.5, 9), pt(14.5, 16)))
        p.setBrush(QtCore.Qt.NoBrush)
        path = QtGui.QPainterPath(pt(4, 18))
        path.cubicTo(pt(4, 4), pt(20, 4), pt(20, 17))
        p.drawPath(path)
        p.drawPolyline(poly([(17, 14.5), (20, 18), (22, 14)]))
    elif key == "glove":
        # 抢断手掌轮廓
        p.drawRoundedRect(QtCore.QRectF(pt(7, 11), pt(17, 20)), 2.5, 2.5)
        for nx, top_y in ((8, 5), (10.7, 3.8), (13.3, 4.2), (16, 6)):
            p.drawLine(pt(nx, 11), pt(nx, top_y))
    elif key == "interceptor":
        # 截断传球斜切箭
        p.drawLine(pt(4, 18), pt(20, 6))
        p.drawLine(pt(7, 5), pt(17, 19))
        p.setBrush(fill)
        p.drawEllipse(QtCore.QPointF(cx, cy), w * 0.1, w * 0.1)
    elif key == "immovable_enforcer":
        # 船锚稳如磐石
        p.drawLine(pt(12, 5), pt(12, 19))
        p.drawLine(pt(7, 9), pt(17, 9))
        p.drawArc(QtCore.QRectF(pt(5, 11), pt(19, 20)), 180 * 16, 180 * 16)
    elif key == "high_flying_denier":
        # 展翅追帽大翅膀
        p.drawPolyline(poly([(3, 9), (9, 14), (12, 8), (15, 14), (21, 9)]))
        p.drawPolyline(poly([(5, 15), (12, 20), (19, 15)]))
    elif key == "paint_patroller":
        # 禁区警徽五星盾
        p.drawPolygon(poly([(12, 3.5), (14.5, 9), (20.5, 9.5), (16, 13.5), (17.5, 19.5), (12, 16.2), (6.5, 19.5), (8, 13.5), (3.5, 9.5), (9.5, 9)]))
    elif key == "wall_up":
        # 垂直竖墙双臂
        p.drawLine(pt(8, 5), pt(8, 19))
        p.drawLine(pt(16, 5), pt(16, 19))
        p.drawLine(pt(5, 19), pt(19, 19))
        p.drawLine(pt(8, 12), pt(16, 12))
    elif key == "seatbelt":
        # 安全带斜扣（对齐参考图死亡缠绕）
        p.drawRoundedRect(QtCore.QRectF(pt(4.5, 4.5), pt(19.5, 19.5)), 2.5, 2.5)
        p.drawLine(pt(5.5, 18.5), pt(18.5, 5.5))
        p.setBrush(fill)
        p.drawRect(QtCore.QRectF(pt(10, 10), pt(14, 14)))
    elif key == "ankle_braces":
        # 护踝支撑底座
        p.drawPolyline(poly([(9, 4), (9, 15), (18, 15), (18, 19), (6, 19), (6, 11)]))
        p.drawLine(pt(9, 10), pt(14, 10))

    # ---- 篮板 Rebounding (5) ----
    elif key == "crasher":
        # 冲板双爪抓球
        p.drawLine(pt(6, 5), pt(18, 5))
        p.drawPolyline(poly([(6, 11), (12, 17), (18, 11)]))
        p.setBrush(fill)
        p.drawEllipse(pt(12, 11), w * 0.12, w * 0.12)
    elif key == "possession_closer":
        # 闭合双括弧锁死篮板
        p.drawArc(QtCore.QRectF(pt(4, 4), pt(20, 20)), 120 * 16, 120 * 16)
        p.drawArc(QtCore.QRectF(pt(4, 4), pt(20, 20)), -60 * 16, 120 * 16)
        p.setBrush(fill)
        p.drawEllipse(QtCore.QPointF(cx, cy), r * 0.34, r * 0.34)
    elif key == "sync_snatcher":
        # 同步双箭头抓球
        p.drawLine(pt(4, 12), pt(9, 12))
        p.drawLine(pt(15, 12), pt(20, 12))
        p.drawPolyline(poly([(7, 9), (9.5, 12), (7, 15)]))
        p.drawPolyline(poly([(17, 9), (14.5, 12), (17, 15)]))
        p.setBrush(fill)
        p.drawEllipse(QtCore.QPointF(cx, cy), r * 0.25, r * 0.25)
    elif key == "boxout_boss":
        # 宽大卡位三角楔形
        p.drawPolygon(poly([(4, 19), (12, 5), (20, 19)]))
        p.drawLine(pt(4, 19), pt(20, 19))
    elif key == "breaker":
        # 冲破卡位线
        p.drawLine(pt(4, 14), pt(9, 14))
        p.drawLine(pt(15, 14), pt(20, 14))
        p.drawLine(pt(12, 20), pt(12, 5))
        p.drawPolyline(poly([(8, 9), (12, 4.5), (16, 9)]))

    # ---- 体格 Physicals (6) ----
    elif key == "slippery_offball":
        # 蛇形滑溜无球跑位
        path = QtGui.QPainterPath(pt(5, 19))
        path.cubicTo(pt(18, 17), pt(5, 11), pt(18, 5))
        p.drawPath(path)
        p.setBrush(fill)
        p.drawEllipse(pt(18, 5), w * 0.1, w * 0.1)
    elif key == "pogostick":
        # 弹簧弹跳大师（对齐参考图）
        p.drawLine(pt(7, 5), pt(17, 5))
        p.drawLine(pt(12, 5), pt(12, 20))
        p.drawPolyline(poly([(8, 10), (16, 12.5), (8, 15), (16, 17.5)]))
        p.drawLine(pt(9, 20), pt(15, 20))
    elif key == "brick_wall":
        # 错缝砖墙
        p.drawRect(QtCore.QRectF(pt(4, 6), pt(20, 18)))
        p.drawLine(pt(4, 10), pt(20, 10))
        p.drawLine(pt(4, 14), pt(20, 14))
        p.drawLine(pt(12, 6), pt(12, 10))
        p.drawLine(pt(8.5, 10), pt(8.5, 14))
        p.drawLine(pt(15.5, 10), pt(15.5, 14))
        p.drawLine(pt(12, 14), pt(12, 18))
    elif key == "flash":
        # 转换大师双疾风闪电
        p.drawPolyline(poly([(13, 3), (7, 11), (12, 11), (9, 19)]))
        p.drawPolyline(poly([(18, 6), (14, 13), (18, 13), (15, 20)]))
    elif key == "work_horse":
        # 争球狂人六角活力星
        p.drawPolygon(poly([(12, 3), (15, 9), (21, 12), (15, 15), (12, 21), (9, 15), (3, 12), (9, 9)]))
    elif key == "bruiser":
        # 好斗者重击星爆
        p.drawPolygon(poly([(5, 8), (11, 5), (18, 7), (20, 14), (15, 19), (7, 18)]))
        p.drawLine(pt(9, 12), pt(15, 12))
    else:
        # 通用盾心五角星兜底
        p.drawEllipse(QtCore.QPointF(cx, cy), r * 0.7, r * 0.7)

    p.restore()


# ---------------------------------------------------------------- 自适应流式布局 (FlowLayout)
class _FlowLayout(QtWidgets.QLayout):
    def __init__(self, parent=None, margin=0, h_spacing=7, v_spacing=7):
        super().__init__(parent)
        self._items = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return QtCore.Qt.Orientations(QtCore.Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QtCore.QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QtCore.QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > eff.right() + 1 and line_h > 0:
                x = eff.x()
                y = y + line_h + self._v_space
                next_x = x + hint.width() + self._h_space
                line_h = 0
            if not test_only:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), hint))
            x = next_x
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


# ---------------------------------------------------------------- 单枚徽章卡片 (QPainter 高清绘制)
class BadgePillCard(QtWidgets.QWidget):
    def __init__(self, badge_info, tooltip_text="", parent=None):
        super().__init__(parent)
        self.badge = badge_info
        self._hovered = False
        self.setFixedSize(172, 46)
        self.setMouseTracking(True)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        if tooltip_text:
            self.setToolTip(tooltip_text)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)

        tier = self.badge.get("tier", "铜")
        st = TIER_STYLES.get(tier, TIER_STYLES["铜"])

        rect = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        grad = QtGui.QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        grad.setColorAt(0.0, QtGui.QColor(st["bg1"]))
        grad.setColorAt(1.0, QtGui.QColor(st["bg2"]))
        p.setBrush(grad)
        border_col = st["border_hover"] if self._hovered else st["border"]
        p.setPen(QtGui.QPen(QtGui.QColor(border_col), 1.2 if self._hovered else 1.0))
        p.drawRoundedRect(rect, 6.0, 6.0)

        # ---- 左侧徽章图标（优先直接渲染完整的游戏 4 档透明盾徽原图，不套双重外框）----
        sx, sy, sw, sh = 8.0, 7.0, 28.0, 32.0
        pm = get_custom_badge_pixmap(
            self.badge.get("key", ""),
            tier,
            self.badge.get("cn", ""),
            self.badge.get("en", ""),
        )
        if pm is not None and not pm.isNull():
            scaled = pm.scaled(
                int(sw * self.devicePixelRatioF()),
                int(sh * self.devicePixelRatioF()),
                QtCore.Qt.KeepAspectRatio,
                QtCore.Qt.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(self.devicePixelRatioF())
            dw = scaled.width() / self.devicePixelRatioF()
            dh = scaled.height() / self.devicePixelRatioF()
            p.drawPixmap(QtCore.QPointF(sx + (sw - dw) * 0.5, sy + (sh - dh) * 0.5), scaled)
        else:
            # 回退内置 53 枚 2K 风格金属五边形矢量盾徽 (26 x 30)
            bx, by, bw, bh = 9.0, 8.0, 26.0, 30.0
            shield = QtGui.QPolygonF([
                QtCore.QPointF(bx + 3.0, by),
                QtCore.QPointF(bx + bw - 3.0, by),
                QtCore.QPointF(bx + bw, by + 3.0),
                QtCore.QPointF(bx + bw, by + bh * 0.64),
                QtCore.QPointF(bx + bw * 0.5, by + bh),
                QtCore.QPointF(bx, by + bh * 0.64),
                QtCore.QPointF(bx, by + 3.0),
            ])
            sgrad = QtGui.QLinearGradient(bx, by, bx, by + bh)
            sgrad.setColorAt(0.0, QtGui.QColor(st["shield_fill1"]))
            sgrad.setColorAt(1.0, QtGui.QColor(st["shield_fill2"]))
            rgrad = QtGui.QLinearGradient(bx, by, bx, by + bh)
            rgrad.setColorAt(0.0, QtGui.QColor(st["shield_rim1"]))
            rgrad.setColorAt(1.0, QtGui.QColor(st["shield_rim2"]))
            p.setBrush(sgrad)
            p.setPen(QtGui.QPen(QtGui.QBrush(rgrad), 1.6))
            p.drawPolygon(shield)
            icon_rect = QtCore.QRectF(bx + 4.5, by + 5.0, bw - 9.0, bh - 12.0)
            _draw_badge_glyph(p, self.badge.get("key", ""), icon_rect, st["glyph"])

        # ---- 右侧等级文字（铜 / 银 / 金 / 名人堂）----
        f_tier = QtGui.QFont(self.font())
        f_tier.setPixelSize(11)
        f_tier.setBold(True)
        p.setFont(f_tier)
        fm_t = QtGui.QFontMetrics(f_tier)
        tier_w = fm_t.horizontalAdvance(tier) + 4
        tier_rect = QtCore.QRectF(self.width() - tier_w - 8, 0, tier_w, self.height())
        p.setPen(QtGui.QColor(st["tier"]))
        p.drawText(tier_rect, QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, tier)

        # ---- 中间中文名 + 英文名 ----
        tx = sx + sw + 8
        tw = max(40.0, self.width() - tx - tier_w - 11)

        f_cn = QtGui.QFont(self.font())
        f_cn.setPixelSize(12)
        f_cn.setBold(True)
        p.setFont(f_cn)
        p.setPen(QtGui.QColor(st["title"]))
        cn_txt = QtGui.QFontMetrics(f_cn).elidedText(self.badge.get("cn", ""), QtCore.Qt.ElideRight, int(tw))
        p.drawText(QtCore.QRectF(tx, 6, tw, 18), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, cn_txt)

        f_en = QtGui.QFont(self.font())
        f_en.setPixelSize(10)
        f_en.setBold(False)
        p.setFont(f_en)
        p.setPen(QtGui.QColor(st["sub"]))
        en_txt = QtGui.QFontMetrics(f_en).elidedText(self.badge.get("en", ""), QtCore.Qt.ElideRight, int(tw))
        p.drawText(QtCore.QRectF(tx, 24, tw, 16), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, en_txt)


# ---------------------------------------------------------------- 完整 6 学科金属徽章墙组件
class BadgeWallWidget(QtWidgets.QFrame):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.eng = engine
        self._expanded = True
        self._total_count = 0
        self.setObjectName("BadgeWall")
        self.setStyleSheet(
            "QFrame#BadgeWall { background-color: #101521; border: 1px solid #222b3e; border-radius: 8px; }"
            "QWidget#BadgeWallBody, QWidget#BadgeWallRow, QWidget#BadgeWallLeft, QWidget#BadgeWallFlow "
            "{ background-color: transparent; border: none; }"
        )

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(8)

        # 顶部可折叠标题行
        hdr_row = QtWidgets.QHBoxLayout()
        hdr_row.setContentsMargins(0, 0, 0, 0)
        self.btn_toggle = QtWidgets.QPushButton("▼  可达徽章 · 0 枚")
        self.btn_toggle.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_toggle.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #e2e8f0; "
            "font-size: 13px; font-weight: 700; text-align: left; padding: 2px 0; }"
            "QPushButton:hover { color: #ffffff; }"
        )
        self.btn_toggle.clicked.connect(self._toggle_expand)
        hdr_row.addWidget(self.btn_toggle)
        hdr_row.addStretch()

        self.lbl_hint = QtWidgets.QLabel("悬停看四档门槛（传奇级需局内 Synergy 解锁）")
        self.lbl_hint.setStyleSheet("color: #64748b; font-size: 11px; border: none;")
        hdr_row.addWidget(self.lbl_hint)

        btn_css = (
            "QPushButton { background-color: #161d2c; border: 1px solid #2b364d; border-radius: 5px; "
            "color: #94a3b8; font-size: 11px; padding: 2px 8px; }"
            "QPushButton:hover { border-color: #60a5fa; color: #f8fafc; }"
        )
        self.btn_open_icons = QtWidgets.QPushButton("图标目录")
        self.btn_open_icons.setToolTip("打开 badge_icons/ 文件夹并生成 53 枚徽章命名对照表，放入游戏原版 PNG 后点刷新即刻替换")
        self.btn_open_icons.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_open_icons.setStyleSheet(btn_css)
        self.btn_open_icons.clicked.connect(self._open_icons_dir)
        hdr_row.addWidget(self.btn_open_icons)

        self.btn_reload_icons = QtWidgets.QPushButton("刷新图标")
        self.btn_reload_icons.setToolTip("免重启热加载 badge_icons/ 中的游戏原图")
        self.btn_reload_icons.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_reload_icons.setStyleSheet(btn_css)
        self.btn_reload_icons.clicked.connect(self._reload_icons)
        hdr_row.addWidget(self.btn_reload_icons)
        root.addLayout(hdr_row)

        self.body = QtWidgets.QWidget()
        self.body.setObjectName("BadgeWallBody")
        self.body_lay = QtWidgets.QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 2, 0, 0)
        self.body_lay.setSpacing(0)
        root.addWidget(self.body)

    def _open_icons_dir(self):
        folder = ensure_icon_dir_with_guide(self.eng)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))

    def _reload_icons(self):
        cnt = reload_custom_icons()
        for card in self.findChildren(BadgePillCard):
            card.update()
        self.lbl_hint.setText(
            f"已热加载 {cnt} 张本地游戏原图（未放图的徽章自动使用内置盾徽）"
            if cnt > 0 else "badge_icons/ 中暂无自定义图片，当前使用内置 53 枚金属盾徽"
        )

    def _toggle_expand(self):
        self._expanded = not self._expanded
        self.body.setVisible(self._expanded)
        self._update_header_text()

    def _update_header_text(self):
        arrow = "▼" if self._expanded else "▶"
        self.btn_toggle.setText(f"{arrow}  可达徽章 · {self._total_count} 枚")

    def _build_tooltip(self, b):
        lines = [f"{b['cn']} ({b['en']})  —  当前：{b['tier']}"]
        cost_txt = "免费" if b.get("token_cost", 0) <= 0 else f"{b['token_cost']} 代币"
        lines.append(f"分类：{b['category']} ｜ 代币售价：{cost_txt}")
        lines.append("──────────────")
        for tk, tcn in reversed(TIER_ORDER):
            req_txt = self.eng.format_badge_req(b, tk)
            mark = " ◀ 当前" if tcn == b["tier"] else ""
            lines.append(f"  {tcn:3s}：{req_txt}{mark}")
        return "\n".join(lines)

    def set_badges(self, badges):
        while self.body_lay.count():
            item = self.body_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        by_cat = {c: [] for c in CATEGORIES}
        total = 0
        for b in (badges or []):
            if b.get("tier") != "未解锁" and b.get("category") in by_cat:
                by_cat[b["category"]].append(b)
                total += 1
        self._total_count = total
        self._update_header_text()

        if total == 0:
            empty = QtWidgets.QLabel("当前属性暂未解锁任何徽章。")
            empty.setStyleSheet("color: #64748b; font-size: 12px; padding: 8px 0;")
            self.body_lay.addWidget(empty)
            return

        for cat in CATEGORIES:
            items = by_cat[cat]
            if not items:
                continue

            # 分隔细线
            sep = QtWidgets.QFrame()
            sep.setFixedHeight(1)
            sep.setStyleSheet("background-color: #1d2638; border: none;")
            self.body_lay.addWidget(sep)

            row_w = QtWidgets.QWidget()
            row_w.setObjectName("BadgeWallRow")
            rl = QtWidgets.QHBoxLayout(row_w)
            rl.setContentsMargins(0, 10, 0, 10)
            rl.setSpacing(10)

            # 左侧分类标签（学科色 + 枚数）
            left = QtWidgets.QWidget()
            left.setObjectName("BadgeWallLeft")
            left.setFixedWidth(56)
            ll = QtWidgets.QVBoxLayout(left)
            ll.setContentsMargins(0, 3, 0, 0)
            ll.setSpacing(2)
            lbl_cat = QtWidgets.QLabel(cat)
            lbl_cat.setStyleSheet(
                f"color: {CAT_COLORS.get(cat, '#e2e8f0')}; font-size: 13px; font-weight: 700; border: none;"
            )
            lbl_cnt = QtWidgets.QLabel(f"{len(items)} 枚")
            lbl_cnt.setStyleSheet("color: #64748b; font-size: 11px; border: none;")
            ll.addWidget(lbl_cat)
            ll.addWidget(lbl_cnt)
            ll.addStretch()
            rl.addWidget(left, 0, QtCore.Qt.AlignTop)

            # 右侧自适应流式徽章卡片墙
            flow_host = QtWidgets.QWidget()
            flow_host.setObjectName("BadgeWallFlow")
            flow_host.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
            flow = _FlowLayout(flow_host, margin=0, h_spacing=7, v_spacing=7)
            for b in items:
                card = BadgePillCard(b, tooltip_text=self._build_tooltip(b), parent=flow_host)
                flow.addWidget(card)
            rl.addWidget(flow_host, 1)

            self.body_lay.addWidget(row_w)
