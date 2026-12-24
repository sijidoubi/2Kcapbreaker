# -*- coding: utf-8 -*-
"""
NBA 2K27 真实规则驱动的 Qt 建模规划页面 (v5.0)
- BuildPlannerPage : 01 真实合法体型(公英双显) -> 02 21项精确上限与分身高联动 -> 03 9套多方向卡片 + 5破冒预览 + 精确代币与53徽章
- BadgeTablePage   : 全部 53 枚 NBA 2K27 真实徽章（AND/OR 门槛 + 分身高代币售价）
- AnimTablePage    : 全部 2,914 个官方 2K27 动作包（简体中文 + 分类筛选 + 门槛校验）
- MyBuildsPage     : 我的建模方案管理
"""
import os
import json
import time
from PySide6 import QtCore, QtGui, QtWidgets

from engine_2k27 import (
    get_engine, ATTR_SPECS, ATTR_KEYS, ATTR_IDX, ATTR_CN, ATTR_CAT,
    CATEGORIES, DISCIPLINE_ORDER, DISCIPLINE_CN, TIER_ORDER, size_allowed,
)
from build_planner import (
    POSITIONS, SPECIALIZATION_DISCIPLINES, BADGE_PREFS,
    MAX_REG_BREAKERS, MAX_SPEC_BREAKERS,
    inches_to_dual, lb_to_dual, normalize_targets, solve_multi_plans,
)
from badge_wall_ui import BadgeWallWidget, get_badge_qicon

QUICK_PRESETS = {
    "6'7\" 持球3D (201cm)": {
        "pos": "ANY", "height": 79, "weight": 215, "wingspan": 82,
        "search_mode": "min", "reg_breakers": 8, "spec_disc": "未选择", "spec_breakers": 0, "badge_pref": "normal",
        "targets": {
            "driving_dunk": 89, "three_point": 78, "ball_handle": 91, "speed_with_ball": 75,
            "interior_defense": 77, "perimeter_defense": 85, "block": 78,
            "speed": 82, "agility": 80, "vertical": 75,
        },
    },
    "6'8\" 203cm 锋卫": {
        "pos": "SG", "height": 80, "weight": 212, "wingspan": 80,
        "search_mode": "fixed", "reg_breakers": 10, "spec_disc": "投篮", "spec_breakers": 2, "badge_pref": "normal",
        "targets": {
            "driving_dunk": 87, "three_point": 89, "mid_range": 85,
            "pass_accuracy": 75, "ball_handle": 85, "speed_with_ball": 78,
            "perimeter_defense": 88, "steal": 85, "interior_defense": 74, "block": 74,
            "speed": 83, "agility": 80, "strength": 75, "vertical": 78,
        },
    },
    "6'3\" 投射控卫 (191cm)": {
        "pos": "PG", "height": 75, "weight": 195, "wingspan": 77,
        "search_mode": "fixed", "reg_breakers": 8, "spec_disc": "投篮", "spec_breakers": 2, "badge_pref": "normal",
        "targets": {
            "driving_layup": 85, "driving_dunk": 75, "three_point": 94,
            "pass_accuracy": 82, "ball_handle": 93, "speed_with_ball": 90,
            "perimeter_defense": 85, "steal": 85,
            "speed": 88, "agility": 85, "vertical": 75,
        },
    },
    "7'0\" 空间护框 (213cm)": {
        "pos": "C", "height": 84, "weight": 245, "wingspan": 88,
        "search_mode": "fixed", "reg_breakers": 8, "spec_disc": "防守", "spec_breakers": 2, "badge_pref": "normal",
        "targets": {
            "close_shot": 84, "standing_dunk": 90, "three_point": 80,
            "pass_accuracy": 85, "interior_defense": 88, "block": 93,
            "offensive_rebound": 85, "defensive_rebound": 92,
            "speed": 72, "agility": 68, "strength": 91, "vertical": 78,
        },
    },
}

# 严格遵循 NBA 2K27 游戏原生 6 大学科配色（终结蓝/投篮绿/组织橘/防守红/篮板紫/体格米黄）
CAT_COLORS = {
    "终结": "#60a5fa",
    "投篮": "#34d399",
    "组织": "#f59e0b",
    "防守": "#f87171",
    "篮板": "#a855f7",
    "体格": "#e5c99b",
}

TIER_COLORS = {
    "名人堂": "#c084fc",
    "金": "#f59e0b",
    "银": "#cbd5e1",
    "铜": "#d97706",
    "未解锁": "#64748b",
}

SIZE_CN = {
    "ANY": "不限体型",
    "SMALLS_ONLY": "仅小个 (≤6'4\")",
    "SWINGS_ONLY": "仅锋卫 (6'5\"~6'9\")",
    "BIGS_ONLY": "仅大个 (≥6'10\")",
    "SWINGS_AND_SMALLS": "小个+锋卫 (≤6'9\")",
    "BIGS_AND_SWINGS": "锋卫+大个 (≥6'5\")",
}


class _NoWheelFilter(QtCore.QObject):
    """拦截数字框/滑条/下拉框的鼠标滚轮事件，防止滚页面时误改属性数值"""

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Wheel:
            event.ignore()
            return True
        return super().eventFilter(obj, event)


class _TickBubble(QtWidgets.QFrame):
    """悬浮在滑条刻度上方的深色卡片（类似网站：显示 徽章/隔扣包/主宰 + 名称 + 差 X 点）"""
    _inst = None

    @classmethod
    def instance(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        super().__init__(
            None,
            QtCore.Qt.ToolTip | QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint,
        )
        self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            "_TickBubble { background-color: #0b1220; border: 1px solid #334a6e; border-radius: 10px; }"
        )
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(13, 9, 13, 9)
        lay.setSpacing(4)

        self.lbl_main = QtWidgets.QLabel("")
        self.lbl_main.setStyleSheet("color: #f8fafc; font-size: 13px; background: transparent; border: none;")
        self.lbl_main.setTextFormat(QtCore.Qt.RichText)
        lay.addWidget(self.lbl_main)

        self.lbl_detail = QtWidgets.QLabel("")
        self.lbl_detail.setStyleSheet("color: #cbd5e1; font-size: 11px; background: transparent; border: none;")
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setMaximumWidth(340)
        lay.addWidget(self.lbl_detail)

        self.lbl_sub = QtWidgets.QLabel("仅比较本项，点击刻度直接吸附 · 点击属性名查看完整条件")
        self.lbl_sub.setStyleSheet("color: #7c8da6; font-size: 11px; background: transparent; border: none;")
        lay.addWidget(self.lbl_sub)

    def show_for(self, slider, global_x, global_y, kind, tick_val, labels, cur_val):
        tag_map = {
            "badge": ("徽章", "#f59e0b"),
            "dunk": ("隔扣包", "#f97316"),
            "takeover": ("主宰", "#c084fc"),
        }
        tag_txt, tag_col = tag_map.get(kind, ("门槛", "#38bdf8"))
        head_name = labels[0] if labels else ""
        if len(labels) > 1:
            head_name = f"{head_name} 等{len(labels)}项"

        cur_eff = cur_val if cur_val >= 25 else 25
        if cur_val <= 24:
            delta_html = f"<span style='color:#38bdf8;font-weight:700;'>{tick_val} · 点击吸附</span>"
        elif cur_eff >= tick_val:
            delta_html = f"<span style='color:#4ade80;font-weight:700;'>{tick_val} · 已达标 ✓</span>"
        else:
            delta_html = f"<span style='color:#4ade80;font-weight:700;'>{tick_val} · 差{tick_val - cur_eff}点</span>"

        self.lbl_main.setText(
            f"<span style='color:{tag_col};font-weight:700;'>{tag_txt}</span>"
            f"&nbsp;&nbsp;<b>{head_name}</b>&nbsp;&nbsp;{delta_html}"
        )
        if len(labels) > 1:
            self.lbl_detail.setText("含：" + "、".join(labels[:5]) + ("…" if len(labels) > 5 else ""))
            self.lbl_detail.setVisible(True)
        else:
            self.lbl_detail.setVisible(False)

        self.adjustSize()
        x = int(global_x - self.width() // 2)
        y = int(global_y - self.height() - 10)
        scr = QtGui.QGuiApplication.screenAt(QtCore.QPoint(int(global_x), int(global_y)))
        if scr is not None:
            geo = scr.availableGeometry()
            x = max(geo.left() + 6, min(geo.right() - self.width() - 6, x))
            if y < geo.top() + 6:
                y = int(global_y + 30)
        self.move(x, y)
        if not self.isVisible():
            self.show()


class TickSlider(QtWidgets.QSlider):
    """高颜值暗色滑条 + 分档位彩色刻度竖线 + 悬停/拖动浮窗提示 + 点击刻度吸附"""

    def __init__(self, orientation=QtCore.Qt.Horizontal, accent_color="#3b82f6", parent=None):
        super().__init__(orientation, parent)
        self._accent = QtGui.QColor(accent_color)
        self._ticks = {"badge": [], "dunk": [], "takeover": []}
        self._details = {"badge": {}, "dunk": {}, "takeover": {}}
        self._hover_tick = None  # (kind, val) or None
        self._dragging = False
        self._hovering = False
        self.setMinimumHeight(30)
        self.setMouseTracking(True)
        self.setCursor(QtCore.Qt.PointingHandCursor)

    def set_tick_details(self, details_dict):
        self._details = details_dict or {"badge": {}, "dunk": {}, "takeover": {}}
        self._ticks = {
            "badge": sorted(self._details.get("badge", {}).keys()),
            "dunk": sorted(self._details.get("dunk", {}).keys()),
            "takeover": sorted(self._details.get("takeover", {}).keys()),
        }
        self._hover_tick = None
        self.update()

    def set_ticks(self, ticks_dict):
        self._ticks = ticks_dict or {"badge": [], "dunk": [], "takeover": []}
        self.update()

    def _track_geom(self):
        pad = 9
        w = max(2, self.width() - pad * 2)
        cy = self.height() // 2 + 1
        return pad, w, cy

    def _val_to_x(self, val):
        mn, mx = self.minimum(), self.maximum()
        pad, w, _ = self._track_geom()
        if mx <= mn:
            return pad
        ratio = max(0.0, min(1.0, (val - mn) / float(mx - mn)))
        return int(round(pad + ratio * w))

    def _x_to_val(self, x):
        mn, mx = self.minimum(), self.maximum()
        pad, w, _ = self._track_geom()
        if mx <= mn or w <= 0:
            return mn
        ratio = max(0.0, min(1.0, (x - pad) / float(w)))
        return int(round(mn + ratio * (mx - mn)))

    def _find_tick_at_pos(self, pos, tol_px=8):
        _, _, cy = self._track_geom()
        px, py = pos.x(), pos.y()
        # 上半区优先徽章，下半区优先隔扣包/主宰
        order = ("badge", "dunk", "takeover") if py <= cy + 2 else ("dunk", "takeover", "badge")
        best = None
        best_dist = tol_px + 1
        for kind in order:
            for v in self._ticks.get(kind, []):
                if not (self.minimum() <= v <= self.maximum()):
                    continue
                tx = self._val_to_x(v)
                d = abs(px - tx)
                if d < best_dist:
                    best_dist = d
                    best = (kind, v)
            if best is not None and best_dist <= 5:
                return best
        return best

    def _find_drag_tick(self, cur_val):
        """拖动时：优先匹配刚好踩中或前方 1~2 点内的门槛（如 89 时高亮 90 · 差1点）"""
        if cur_val <= 24:
            return None
        candidates = []
        for prio, kind in enumerate(("badge", "dunk", "takeover")):
            for v in self._ticks.get(kind, []):
                diff = v - cur_val
                if 0 <= diff <= 2:
                    candidates.append((diff, prio, kind, v))
                elif -1 <= diff < 0:
                    candidates.append((3, prio, kind, v))
        if not candidates:
            return None
        candidates.sort()
        _, _, kind, v = candidates[0]
        return (kind, v)

    def _labels_for_tick(self, kind, val):
        d = self._details.get(kind, {}).get(val)
        if not d:
            return [f"门槛 {val}"]
        if kind == "badge":
            return d.get("labels", [f"徽章 {val}"])
        return list(d)

    def _show_bubble_for(self, tick_tuple):
        if tick_tuple is None:
            _TickBubble.instance().hide()
            return
        kind, val = tick_tuple
        tx = self._val_to_x(val)
        gp = self.mapToGlobal(QtCore.QPoint(tx, 2))
        labels = self._labels_for_tick(kind, val)
        _TickBubble.instance().show_for(self, gp.x(), gp.y(), kind, val, labels, self.value())

    def enterEvent(self, event):
        self._hovering = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovering = False
        if not self._dragging:
            self._hover_tick = None
            _TickBubble.instance().hide()
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if self._dragging:
            v = self._x_to_val(pos.x())
            if v != self.value():
                self.setValue(v)
            hit = self._find_drag_tick(self.value())
            self._hover_tick = hit
            self._show_bubble_for(hit)
            self.update()
            event.accept()
            return

        hit = self._find_tick_at_pos(pos, tol_px=8)
        if hit != self._hover_tick:
            self._hover_tick = hit
            self.update()
        if hit is not None:
            self._show_bubble_for(hit)
        else:
            _TickBubble.instance().hide()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            _, _, cy = self._track_geom()
            # 点在上下刻度带且命中刻度 -> 直接吸附到该精准门槛值！
            hit = self._find_tick_at_pos(pos, tol_px=6)
            if hit is not None and abs(pos.y() - cy) >= 4:
                self._hover_tick = hit
                self.setValue(hit[1])
                self._show_bubble_for(hit)
                self.update()
                event.accept()
                return
            self._dragging = True
            v = self._x_to_val(pos.x())
            self.setValue(v)
            drag_hit = self._find_drag_tick(self.value())
            self._hover_tick = drag_hit
            self._show_bubble_for(drag_hit)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragging and event.button() == QtCore.Qt.LeftButton:
            self._dragging = False
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            hit = self._find_tick_at_pos(pos, tol_px=8) if self.rect().contains(pos) else None
            self._hover_tick = hit
            if hit is not None:
                self._show_bubble_for(hit)
            else:
                _TickBubble.instance().hide()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        mn, mx = self.minimum(), self.maximum()
        if mx <= mn:
            return
        pad, w, cy = self._track_geom()
        cur = self.value()
        hx = self._val_to_x(cur)

        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)

        # 1) 轨道底条（暗色圆角胶囊）
        track_h = 6
        track_rect = QtCore.QRectF(pad, cy - track_h / 2.0, w, track_h)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor("#232d42"))
        p.drawRoundedRect(track_rect, 3.0, 3.0)

        # 2) 已填充进度条（学科主题色，留空 24 时不填充）
        if cur >= 25 and hx > pad:
            fill_rect = QtCore.QRectF(pad, cy - track_h / 2.0, hx - pad, track_h)
            p.setBrush(self._accent)
            p.drawRoundedRect(fill_rect, 3.0, 3.0)

        # 3) 上方徽章刻度竖线（按 铜/银/金/名人堂 着色，悬停或拖拽命中时拉高加粗发光）
        p.setRenderHint(QtGui.QPainter.Antialiasing, False)
        badge_det = self._details.get("badge", {})
        for v in self._ticks.get("badge", []):
            if not (mn <= v <= mx):
                continue
            tx = self._val_to_x(v)
            is_hi = (self._hover_tick == ("badge", v))
            tier_cn = badge_det.get(v, {}).get("max_tier", "铜")
            base_col = QtGui.QColor(TIER_COLORS.get(tier_cn, "#38bdf8"))
            if cur >= v and not is_hi:
                base_col.setAlpha(235)
            elif not is_hi:
                base_col.setAlpha(155)
            h_tick = 10 if is_hi else 5
            pen_w = 3 if is_hi else 2
            y1 = cy - 4
            y0 = max(1, y1 - h_tick)
            p.setPen(QtGui.QPen(QtGui.QColor("#fbbf24") if is_hi else base_col, pen_w))
            p.drawLine(tx, y0, tx, y1)

        # 4) 下方隔扣包（橙）与主宰（紫）刻度竖线
        for v in self._ticks.get("dunk", []):
            if not (mn <= v <= mx):
                continue
            tx = self._val_to_x(v)
            is_hi = (self._hover_tick == ("dunk", v))
            col = QtGui.QColor("#fb923c" if is_hi else "#f97316")
            if not is_hi and cur < v:
                col.setAlpha(175)
            y0 = cy + 5
            y1 = min(self.height() - 1, y0 + (8 if is_hi else 4))
            p.setPen(QtGui.QPen(col, 3 if is_hi else 2))
            p.drawLine(tx, y0, tx, y1)

        for v in self._ticks.get("takeover", []):
            if not (mn <= v <= mx):
                continue
            tx = self._val_to_x(v) + (2 if v in self._ticks.get("dunk", []) else 0)
            is_hi = (self._hover_tick == ("takeover", v))
            col = QtGui.QColor("#e879f9" if is_hi else "#a855f7")
            if not is_hi and cur < v:
                col.setAlpha(175)
            y0 = cy + 5
            y1 = min(self.height() - 1, y0 + (8 if is_hi else 4))
            p.setPen(QtGui.QPen(col, 3 if is_hi else 2))
            p.drawLine(tx, y0, tx, y1)

        # 5) 圆形滑块手柄（白芯 + 学科主题色外环，无难看虚线焦点框）
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        r = 7.0 if (self._dragging or self._hovering) else 6.0
        if self._dragging or self._hovering:
            glow = QtGui.QColor(self._accent)
            glow.setAlpha(70)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QtCore.QPointF(hx, cy), r + 3.5, r + 3.5)
        ring_col = self._accent if cur >= 25 else QtGui.QColor("#64748b")
        p.setPen(QtGui.QPen(ring_col, 2.5))
        p.setBrush(QtGui.QColor("#f8fafc"))
        p.drawEllipse(QtCore.QPointF(hx, cy), r, r)
        p.end()


def _card():
    f = QtWidgets.QFrame()
    f.setProperty("class", "Card")
    return f


class SolveWorker(QtCore.QThread):
    finishedPlans = QtCore.Signal(list)
    failed = QtCore.Signal(str)

    def __init__(self, kwargs):
        super().__init__()
        self.kwargs = kwargs

    def run(self):
        try:
            res = solve_multi_plans(**self.kwargs)
            self.finishedPlans.emit(res)
        except Exception as e:
            self.failed.emit(str(e))


# ---------------------------------------------------------------- 多方向方案卡片控件
class PlanCard(QtWidgets.QFrame):
    clicked = QtCore.Signal(int)

    def __init__(self, index, plan):
        super().__init__()
        self.index = index
        self.setCursor(QtCore.Qt.PointingHandCursor)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(5)

        title = QtWidgets.QLabel(plan["title"])
        title.setStyleSheet("font-size: 14px; font-weight: 700; color: #f8fafc; background: transparent;")
        title.setWordWrap(True)
        lay.addWidget(title)

        if plan["primary_boosts"]:
            line = "   ".join(f"{name} {t}→{f}" for _, name, t, f, _ in plan["primary_boosts"])
        else:
            line = f"破冒净增 +{plan['total_pts_saved']} 点 ｜ 徽章 {plan['unlocked_badges_count']} 枚"
        lbl_main = QtWidgets.QLabel(line)
        lbl_main.setWordWrap(True)
        lbl_main.setStyleSheet("font-size: 12px; color: #cbd5e1; background: transparent;")
        lay.addWidget(lbl_main)

        sub_parts = []
        if plan["extra_boosts"]:
            sub_parts.append("附带 " + " ".join(f"{name}+{d}" for _, name, _, _, d in plan["extra_boosts"][:3]))
        if plan["used_total"] > 0:
            sub_parts.append(f"破冒 {plan['used_reg']}普+{plan['used_spec']}专")
        else:
            sub_parts.append(f"0破冒 · OVR {plan['ovr']:.3f}")
        sub_parts.append(f"{plan['unlocked_badges_count']}徽章 / {plan['tokens_total']}代币")
        lbl_sub = QtWidgets.QLabel("  ｜  ".join(sub_parts))
        lbl_sub.setStyleSheet("font-size: 11px; color: #38bdf8; background: transparent;")
        lay.addWidget(lbl_sub)

        self.set_selected(False)

    def set_selected(self, selected):
        if selected:
            self.setStyleSheet(
                "PlanCard { background-color: #1e3a6d; border: 2px solid #3b82f6; border-radius: 10px; }"
            )
        else:
            self.setStyleSheet(
                "PlanCard { background-color: #151b27; border: 1px solid #2b354a; border-radius: 10px; }"
                "PlanCard:hover { border-color: #4b5c7d; background-color: #1a2233; }"
            )

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.clicked.emit(self.index)
        super().mousePressEvent(event)


# ---------------------------------------------------------------- NBA 2K27 原生风格：双栏斜切破冒规划面板
class CapBreakerBoardWidget(QtWidgets.QWidget):
    """仿 2K27 游戏内与网站的双栏平行四边形破冒规划面板（21 项一屏展示、学科色亮格、悬停看逐次跃升）"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._hit_cells = []  # [(QPolygonF, tooltip_str, row_idx, cell_k)]
        self._hover_key = None  # (row_idx, cell_k)
        self.setMouseTracking(True)
        self.setMinimumHeight(420)
        self.setMinimumWidth(820)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

    def rowCount(self):
        return len(self._rows)

    def set_rows(self, rows):
        self._rows = list(rows or [])
        self._hover_key = None
        self.update()

    def leaveEvent(self, event):
        if self._hover_key is not None:
            self._hover_key = None
            self.update()
        QtWidgets.QToolTip.hideText()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
        found = None
        tip = ""
        for poly, t_str, r_idx, c_k in self._hit_cells:
            if poly.containsPoint(pos, QtCore.Qt.OddEvenFill):
                found = (r_idx, c_k)
                tip = t_str
                break
        if found != self._hover_key:
            self._hover_key = found
            self.update()
        if found is not None and tip:
            gp = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            QtWidgets.QToolTip.showText(gp, tip, self)
        else:
            QtWidgets.QToolTip.hideText()
        super().mouseMoveEvent(event)

    @staticmethod
    def _slant_poly(x, y, w, h, skew):
        return QtGui.QPolygonF([
            QtCore.QPointF(x, y),
            QtCore.QPointF(x + w, y),
            QtCore.QPointF(x + w + skew, y + h),
            QtCore.QPointF(x + skew, y + h),
        ])

    def _layout_metrics(self):
        W = max(820, self.width())
        pad_x = 8
        col_gap = 22
        col_w = (W - pad_x * 2 - col_gap) / 2.0
        # 右侧固定列宽：最终框(36) + 上限(24) + 目标(38) + 间距(14) = 112
        cap_w = 24.0
        tgt_w = 38.0
        fin_w = 36.0
        skew = 6.0
        cb_gap = 3.0
        # 5 格破冒总宽占比约 44%，属性+初始栏占剩余
        rem = max(260.0, col_w - fin_w - cap_w - tgt_w - 18.0)
        cb_tot = min(230.0, max(165.0, rem * 0.54))
        cb_w = (cb_tot - cb_gap * 4.0) / 5.0
        base_w = rem - cb_tot - 6.0
        return pad_x, col_gap, col_w, base_w, cb_w, cb_gap, fin_w, cap_w, tgt_w, skew

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QtGui.QColor("#0f1420"))

        if not self._rows:
            p.setPen(QtGui.QColor("#64748b"))
            p.drawText(self.rect(), QtCore.Qt.AlignCenter, "点击「寻找最优多方向方案」生成 2K27 破冒规划图")
            p.end()
            return

        pad_x, col_gap, col_w, base_w, cb_w, cb_gap, fin_w, cap_w, tgt_w, skew = self._layout_metrics()
        self._hit_cells = []

        # 顶部小提示
        y_top = 4.0
        f_hint = QtGui.QFont(self.font())
        f_hint.setPointSize(8)
        p.setFont(f_hint)
        p.setPen(QtGui.QColor("#7c8da6"))
        p.drawText(
            QtCore.QRectF(pad_x, y_top, self.width() - pad_x * 2, 16),
            QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
            "按初始值建号 · 亮色斜格 = 已投入破冒（右侧为最终值） · 暗色斜格 = 未投入预览（右侧为满 5 破可达值） · 悬停查看逐次跳变",
        )

        # 左栏：终结(0..4) / 投篮(5..7) / 组织(8..10)；右栏：防守(11..14) / 篮板(15..16) / 体格(17..20)
        left_rows = list(enumerate(self._rows[:11]))
        right_rows = [(i + 11, r) for i, r in enumerate(self._rows[11:])]

        hdr_y = 22.0
        row_start_y = 44.0
        row_h = 26.0
        row_gap = 5.0
        grp_gap = 9.0

        f_hdr = QtGui.QFont(self.font())
        f_hdr.setPointSize(8)
        f_hdr.setBold(True)

        f_name = QtGui.QFont(self.font())
        f_name.setPointSize(9)
        f_name.setBold(True)

        f_num = QtGui.QFont(self.font())
        f_num.setPointSize(10)
        f_num.setBold(True)

        f_tag = QtGui.QFont(self.font())
        f_tag.setPointSize(8)
        f_tag.setBold(True)

        f_cb = QtGui.QFont(self.font())
        f_cb.setPointSize(9)
        f_cb.setBold(True)

        f_small = QtGui.QFont(self.font())
        f_small.setPointSize(9)

        for col_idx, col_rows in enumerate((left_rows, right_rows)):
            x0 = pad_x + col_idx * (col_w + col_gap)
            x_cb0 = x0 + base_w + 5.0
            x_fin = x_cb0 + 5.0 * cb_w + 4.0 * cb_gap + 5.0
            x_cap = x_fin + fin_w + skew + 4.0
            x_tgt = x_cap + cap_w + 2.0

            # 表头
            p.setFont(f_hdr)
            p.setPen(QtGui.QColor("#7c8da6"))
            p.drawText(QtCore.QRectF(x0 + 6, hdr_y, 50, 18), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, "属性")
            p.drawText(QtCore.QRectF(x0 + base_w - 34, hdr_y, 34, 18), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, "初始")
            p.drawText(QtCore.QRectF(x_cb0, hdr_y, 5 * cb_w + 4 * cb_gap, 18), QtCore.Qt.AlignCenter, "破冒增益")
            p.drawText(QtCore.QRectF(x_fin - 4, hdr_y, fin_w + skew + 8, 18), QtCore.Qt.AlignCenter, "最终/满破")
            p.drawText(QtCore.QRectF(x_cap, hdr_y, cap_w, 18), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, "上限")
            p.drawText(QtCore.QRectF(x_tgt, hdr_y, tgt_w, 18), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, "目标")

            y = row_start_y
            prev_cat = None
            for r_idx, it in col_rows:
                cat = it["category"]
                if prev_cat is not None and cat != prev_cat:
                    y += grp_gap
                prev_cat = cat

                col_hex = CAT_COLORS.get(cat, "#60a5fa")
                accent = QtGui.QColor(col_hex)
                total_b = int(it["total_b"])
                base_v = int(it["base"])
                fin_v = int(it["final"])
                cap_v = int(it["cap"])
                prev5 = it["preview5"]

                # 1) 左侧属性 + 初始值框（右端斜切与破冒格衔接）
                base_poly = QtGui.QPolygonF([
                    QtCore.QPointF(x0, y),
                    QtCore.QPointF(x0 + base_w, y),
                    QtCore.QPointF(x0 + base_w + skew, y + row_h),
                    QtCore.QPointF(x0, y + row_h),
                ])
                grad = QtGui.QLinearGradient(x0, y, x0 + base_w, y)
                c_l = QtGui.QColor(accent)
                c_l.setAlpha(48 if total_b > 0 else 28)
                c_r = QtGui.QColor(accent)
                c_r.setAlpha(18 if total_b > 0 else 10)
                grad.setColorAt(0.0, c_l)
                grad.setColorAt(1.0, c_r)
                border_c = QtGui.QColor(accent)
                border_c.setAlpha(200 if total_b > 0 else 115)
                p.setBrush(grad)
                p.setPen(QtGui.QPen(border_c, 1.2 if total_b > 0 else 1.0))
                p.drawPolygon(base_poly)

                # 属性名
                p.setFont(f_name)
                p.setPen(QtGui.QColor("#f1f5f9"))
                p.drawText(
                    QtCore.QRectF(x0 + 8, y, base_w - 58, row_h),
                    QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                    it["name"],
                )

                # 已投破冒个数标签（如 "5个" / "2个·专2" / "3+2专"）
                if total_b > 0:
                    if it["spec_b"] and it["reg_b"] == 0:
                        b_tag = f"{total_b}个·专{it['spec_b']}"
                    elif it["spec_b"]:
                        b_tag = f"{it['reg_b']}+{it['spec_b']}专"
                    else:
                        b_tag = f"{total_b}个"
                    p.setFont(f_tag)
                    p.setPen(accent)
                    p.drawText(
                        QtCore.QRectF(x0 + base_w - 84, y, 50, row_h),
                        QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter,
                        b_tag,
                    )

                # 初始值数字
                p.setFont(f_num)
                p.setPen(QtGui.QColor("#ffffff"))
                p.drawText(
                    QtCore.QRectF(x0 + base_w - 30, y, 28, row_h),
                    QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter,
                    str(base_v),
                )

                # 2) 5 个平行四边形破冒增益格
                running_v = base_v
                for k in range(5):
                    cx = x_cb0 + k * (cb_w + cb_gap)
                    poly = self._slant_poly(cx, y, cb_w, row_h, skew)
                    cell_txt = prev5[k] if k < len(prev5) else "🔒"
                    is_locked = (cell_txt == "🔒")
                    is_applied = (k < total_b) and not is_locked
                    is_hover = (self._hover_key == (r_idx, k))

                    if is_locked:
                        tip = f"{it['name']} · 第 {k+1} 格：已达上限 {cap_v}（无法继续破冒）"
                    else:
                        g_int = int(cell_txt.replace("+", ""))
                        nxt_v = min(cap_v, running_v + g_int)
                        st_txt = "已投入" if is_applied else "继续投入收益"
                        tip = f"{it['name']} · 第 {k+1} 个破冒（{st_txt}）：{running_v} → {nxt_v} ({cell_txt})"
                        running_v = nxt_v
                    self._hit_cells.append((poly, tip, r_idx, k))

                    if is_applied:
                        fill_c = QtGui.QColor(accent)
                        if is_hover:
                            fill_c = fill_c.lighter(115)
                        p.setBrush(fill_c)
                        p.setPen(QtGui.QPen(QtGui.QColor("#ffffff") if is_hover else fill_c.lighter(120), 1.4 if is_hover else 1.0))
                        p.drawPolygon(poly)
                        p.setFont(f_cb)
                        p.setPen(QtGui.QColor("#0b1220"))
                        p.drawText(QtCore.QRectF(cx + skew * 0.45, y, cb_w, row_h), QtCore.Qt.AlignCenter, cell_txt)
                    elif is_locked:
                        p.setBrush(QtGui.QColor("#111723"))
                        p.setPen(QtGui.QPen(QtGui.QColor("#334155") if is_hover else QtGui.QColor("#1e273a"), 1.0))
                        p.drawPolygon(poly)
                        # 手绘精致矢量小锁图标（避免 Windows 彩色 emoji 违和）
                        lcx = cx + skew * 0.5 + cb_w * 0.5
                        lcy = y + row_h * 0.5 + 1.5
                        lock_col = QtGui.QColor("#64748b" if is_hover else "#475569")
                        p.setPen(QtGui.QPen(lock_col, 1.3))
                        p.setBrush(QtCore.Qt.NoBrush)
                        p.drawArc(QtCore.QRectF(lcx - 3.2, lcy - 6.8, 6.4, 6.8), 0, 180 * 16)
                        p.setBrush(lock_col)
                        p.setPen(QtCore.Qt.NoPen)
                        p.drawRoundedRect(QtCore.QRectF(lcx - 4.4, lcy - 2.6, 8.8, 6.8), 1.5, 1.5)
                    else:
                        p.setBrush(QtGui.QColor("#1b2538") if is_hover else QtGui.QColor("#151d2c"))
                        p.setPen(QtGui.QPen(accent if is_hover else QtGui.QColor("#2a354b"), 1.2 if is_hover else 1.0))
                        p.drawPolygon(poly)
                        p.setFont(f_cb)
                        p.setPen(QtGui.QColor("#f8fafc") if is_hover else QtGui.QColor("#cbd5e1"))
                        p.drawText(QtCore.QRectF(cx + skew * 0.45, y, cb_w, row_h), QtCore.Qt.AlignCenter, cell_txt)

                # 3) 右侧斜切框：已投入破冒显示最终值(fin_v)，未投入破冒显示砸满 5 破可达值(max5_v = running_v)
                max5_v = running_v
                disp_v = fin_v if total_b > 0 else max5_v
                fin_poly = self._slant_poly(x_fin, y, fin_w, row_h, skew)
                is_fin_hover = (self._hover_key == (r_idx, 5))
                if total_b > 0:
                    fin_tip = (
                        f"{it['name']} · 已投入 {total_b} 个破冒最终值：{base_v} → {fin_v}"
                        + (f"（若继续砸满 5 破可达 {max5_v}）" if max5_v > fin_v else "（已达满破/上限）")
                    )
                else:
                    fin_tip = (
                        f"{it['name']} · 未投入破冒（初始 {base_v}），若砸满 5 个破冒可达 {max5_v}"
                        + (f"（+{max5_v - base_v}，体型硬上限 {cap_v}）" if max5_v > base_v else f"（已达上限 {cap_v}）")
                    )
                self._hit_cells.append((fin_poly, fin_tip, r_idx, 5))

                f_bg = QtGui.QColor(accent)
                f_bg.setAlpha(72 if total_b > 0 else (34 if is_fin_hover else 20))
                f_bd = QtGui.QColor(accent)
                f_bd.setAlpha(245 if (total_b > 0 or is_fin_hover) else 135)
                p.setBrush(f_bg)
                p.setPen(QtGui.QPen(f_bd, 1.4 if (total_b > 0 or is_fin_hover) else 1.0))
                p.drawPolygon(fin_poly)
                p.setFont(f_num)
                p.setPen(QtGui.QColor("#ffffff") if total_b > 0 else QtGui.QColor("#cbd5e1"))
                p.drawText(QtCore.QRectF(x_fin + skew * 0.45, y, fin_w, row_h), QtCore.Qt.AlignCenter, str(disp_v))

                # 4) 上限值
                p.setFont(f_small)
                p.setPen(QtGui.QColor("#8b95a8"))
                p.drawText(QtCore.QRectF(x_cap, y, cap_w, row_h), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, str(cap_v))

                # 5) 目标值（带绿勾或 —）
                if it["target"] is None:
                    p.setPen(QtGui.QColor("#475569"))
                    p.drawText(QtCore.QRectF(x_tgt, y, tgt_w, row_h), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, "—")
                else:
                    p.setFont(f_tag)
                    met = fin_v >= int(it["target"])
                    p.setPen(QtGui.QColor("#4ade80" if met else "#f87171"))
                    p.drawText(
                        QtCore.QRectF(x_tgt, y, tgt_w, row_h),
                        QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter,
                        f"{it['target']}{'✓' if met else '!'}",
                    )

                y += row_h + row_gap

        p.end()


# ---------------------------------------------------------------- 点击属性弹出：关联徽章 / 隔扣包 / 主宰 全维度卡点
class AttributeBadgesDialog(QtWidgets.QDialog):
    def __init__(self, parent, eng, attr_key, height_in, cur_val, cap, vec21, on_apply_value=None):
        super().__init__(parent)
        self.eng = eng
        self.attr_key = attr_key
        self.attr_idx = ATTR_IDX[attr_key]
        self.height_in = height_in
        self.cur_val = cur_val
        self.cap = cap
        self.vec21 = vec21
        self.on_apply_value = on_apply_value

        cn = ATTR_CN[attr_key]
        self.setWindowTitle(f"{cn} — 关联徽章 / 隔扣包 / 主宰门槛")
        self.resize(900, 520)
        self.setStyleSheet(
            "QDialog { background-color: #0f1420; color: #e2e8f0; }"
            "QLabel { color: #e2e8f0; }"
            "QTableWidget { background-color: #141a28; border: 1px solid #2b354a; gridline-color: #242d40; }"
            "QHeaderView::section { background-color: #1b2333; color: #cbd5e1; border: none; padding: 6px; font-weight: 700; }"
            "QTabWidget::pane { border: 1px solid #2b354a; background-color: #121723; border-radius: 6px; }"
            "QTabBar::tab { background-color: #161d2c; color: #94a3b8; padding: 7px 14px; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 4px; }"
            "QTabBar::tab:selected { background-color: #1e3a6d; color: #f8fafc; font-weight: 700; }"
        )

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        # 1) 关联徽章
        eval_map = {b["id"]: b for b in eng.evaluate_badges(vec21, height_in)}
        badge_rows = []
        unlocked_cnt = 0
        for b in eng.badges:
            if not (b["min_h"] <= height_in <= b["max_h"]):
                continue
            tier_vals = {}
            tier_full = {}
            used = False
            for t_en, _t_cn in TIER_ORDER:
                reqs = b["tiers"].get(t_en) or []
                hit = [r["minimum"] for r in reqs if r["attribute"] == self.attr_idx and r["minimum"] < 100]
                if hit:
                    used = True
                    tier_vals[t_en] = min(hit)
                    tier_full[t_en] = eng.format_badge_req(b, t_en)
            if not used:
                continue
            ev = eval_map[b["id"]]
            if ev["tier_rank"] > 0:
                unlocked_cnt += 1
            badge_rows.append((b, ev, tier_vals, tier_full))

        # 2) 关联隔扣包（区分当前体型可用与体型受限）
        dunk_rows = []
        for a in eng.contact_dunks():
            hit = [mn for a_idx, mn in a["reqs"] if a_idx == self.attr_idx]
            if not hit:
                continue
            h_ok = size_allowed(a["allowed_sizes"], height_in)
            a_ok = all(vec21[i] >= mn for i, mn in a["reqs"]) if a["op"] != "OR" else any(vec21[i] >= mn for i, mn in a["reqs"])
            dunk_rows.append((a, min(hit), h_ok, h_ok and a_ok))
        dunk_rows.sort(key=lambda x: (not x[2], x[1]))

        # 3) 关联主宰
        tk_rows = []
        for tk in eng.evaluate_takeovers(vec21):
            hit = [mn for a_idx, mn in tk["reqs"] if a_idx == self.attr_idx]
            if not hit:
                continue
            tk_rows.append((tk, min(hit)))
        tk_rows.sort(key=lambda x: x[1])

        title = QtWidgets.QLabel(
            f"<b>{cn}</b>　当前值：<span style='color:#f59e0b;font-weight:700;'>{cur_val}</span>"
            f" / 体型上限：<b>{cap}</b>　·　身高 {inches_to_dual(height_in)}："
            f"关联徽章 <b>{len(badge_rows)}</b> 枚（已达 <b>{unlocked_cnt}</b>）｜"
            f"隔扣包 <b>{len(dunk_rows)}</b> 个｜主宰 <b>{len(tk_rows)}</b> 个"
        )
        title.setStyleSheet("font-size: 14px;")
        lay.addWidget(title)

        hint = QtWidgets.QLabel("提示：双击任意徽章档位数字、隔扣包或主宰行，可直接把本属性目标设为对应门槛值（不超过体型上限）。")
        hint.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(hint)

        self.tabs = QtWidgets.QTabWidget()

        # --- Tab 1: 徽章 ---
        self.tbl = QtWidgets.QTableWidget(len(badge_rows), 8)
        self.tbl.setHorizontalHeaderLabels(["徽章", "分类", "当前状态", "铜", "银", "金", "名人堂", "卡点 / 距下一档"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tbl.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.tbl.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectItems)
        hdr = self.tbl.horizontalHeader()
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        for col in (3, 4, 5, 6):
            hdr.setSectionResizeMode(col, QtWidgets.QHeaderView.Stretch)
        hdr.setSectionResizeMode(7, QtWidgets.QHeaderView.Stretch)

        tier_cols = [("bronze", 3), ("silver", 4), ("gold", 5), ("hall_of_fame", 6)]
        for r_idx, (b, ev, tier_vals, tier_full) in enumerate(badge_rows):
            it_name = QtWidgets.QTableWidgetItem(f"{b['cn']} ({b['en']})")
            it_cat = QtWidgets.QTableWidgetItem(b["category"])
            it_st = QtWidgets.QTableWidgetItem(ev["tier"])
            it_st.setForeground(QtGui.QColor(TIER_COLORS.get(ev["tier"], "#94a3b8")))
            it_st.setTextAlignment(QtCore.Qt.AlignCenter)
            f_st = it_st.font()
            f_st.setBold(True)
            it_st.setFont(f_st)

            self.tbl.setItem(r_idx, 0, it_name)
            self.tbl.setItem(r_idx, 1, it_cat)
            self.tbl.setItem(r_idx, 2, it_st)

            next_gap = "已满级"
            next_val_found = False
            for t_en, col in tier_cols:
                req_v = tier_vals.get(t_en)
                if req_v is None:
                    it = QtWidgets.QTableWidgetItem("—")
                    it.setForeground(QtGui.QColor("#475569"))
                    it.setTextAlignment(QtCore.Qt.AlignCenter)
                else:
                    it = QtWidgets.QTableWidgetItem(str(req_v))
                    it.setTextAlignment(QtCore.Qt.AlignCenter)
                    it.setToolTip(f"完整门槛：{tier_full.get(t_en, '')}")
                    it.setData(QtCore.Qt.UserRole, req_v)
                    if req_v > cap:
                        it.setForeground(QtGui.QColor("#ef4444"))
                        it.setText(f"{req_v} (超上限)")
                    elif cur_val >= req_v:
                        it.setForeground(QtGui.QColor("#22c55e"))
                        f = it.font()
                        f.setBold(True)
                        it.setFont(f)
                    else:
                        it.setForeground(QtGui.QColor("#e2e8f0"))
                self.tbl.setItem(r_idx, col, it)

            for t_en, t_cn in [("bronze", "铜"), ("silver", "银"), ("gold", "金"), ("hall_of_fame", "名人堂")]:
                req_v = tier_vals.get(t_en)
                if req_v is None:
                    continue
                if cur_val < req_v:
                    next_val_found = True
                    if req_v > cap:
                        next_gap = f"{t_cn} {req_v} 超体型上限({cap})"
                    else:
                        next_gap = f"差 {req_v - cur_val} 点达{t_cn} ({req_v})"
                    break
            if not next_val_found:
                if ev["tier_rank"] == 4:
                    next_gap = "已达名人堂满级"
                elif ev["tier_rank"] < 4:
                    next_gap = "本项已达标（需其他属性配合）"

            it_gap = QtWidgets.QTableWidgetItem(next_gap)
            it_gap.setForeground(QtGui.QColor("#38bdf8" if "差 " in next_gap else "#94a3b8"))
            self.tbl.setItem(r_idx, 7, it_gap)

        if not badge_rows:
            self.tbl.setRowCount(1)
            self.tbl.setSpan(0, 0, 1, 8)
            it = QtWidgets.QTableWidgetItem(f"{cn} 在当前身高下没有直接关联的徽章门槛。")
            it.setTextAlignment(QtCore.Qt.AlignCenter)
            self.tbl.setItem(0, 0, it)

        self.tbl.cellDoubleClicked.connect(self._on_badge_double_clicked)
        self.tabs.addTab(self.tbl, f"徽章 ({len(badge_rows)})")

        # --- Tab 2: 隔扣包 ---
        self.tbl_dunk = QtWidgets.QTableWidget(len(dunk_rows), 5)
        self.tbl_dunk.setHorizontalHeaderLabels(["隔扣包名称", "分类", "体型限制", "完整属性门槛", "当前状态"])
        self.tbl_dunk.verticalHeader().setVisible(False)
        self.tbl_dunk.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tbl_dunk.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        dh = self.tbl_dunk.horizontalHeader()
        dh.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        dh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        dh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        dh.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        dh.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        for r_idx, (a, req_v, h_ok, unlocked) in enumerate(dunk_rows):
            it0 = QtWidgets.QTableWidgetItem(a["name"])
            if h_ok and req_v <= cap:
                it0.setData(QtCore.Qt.UserRole, req_v)
            it1 = QtWidgets.QTableWidgetItem(a["group"])
            it2 = QtWidgets.QTableWidgetItem(SIZE_CN.get(a["allowed_sizes"], a["allowed_sizes"]))
            it3 = QtWidgets.QTableWidgetItem(eng.format_req_pairs(a["reqs"], a["op"]))
            if not h_ok:
                st, col = "体型受限", "#64748b"
            elif req_v > cap:
                st, col = f"超上限 ({req_v}>{cap})", "#ef4444"
            elif unlocked:
                st, col = "已解锁 ✓", "#22c55e"
            elif cur_val >= req_v:
                st, col = "本项已达标（需弹跳/扣篮配合）", "#38bdf8"
            else:
                st, col = f"差 {req_v - cur_val} 点 ({req_v})", "#f59e0b"
            it4 = QtWidgets.QTableWidgetItem(st)
            it4.setForeground(QtGui.QColor(col))
            if not h_ok:
                for it in (it0, it1, it2, it3):
                    it.setForeground(QtGui.QColor("#64748b"))
            for c_idx, it in enumerate((it0, it1, it2, it3, it4)):
                self.tbl_dunk.setItem(r_idx, c_idx, it)
        if not dunk_rows:
            self.tbl_dunk.setRowCount(1)
            self.tbl_dunk.setSpan(0, 0, 1, 5)
            it = QtWidgets.QTableWidgetItem(f"{cn} 无关联隔扣包。")
            it.setTextAlignment(QtCore.Qt.AlignCenter)
            self.tbl_dunk.setItem(0, 0, it)
        self.tbl_dunk.cellDoubleClicked.connect(self._on_dunk_double_clicked)
        self.tabs.addTab(self.tbl_dunk, f"隔扣包 ({len(dunk_rows)})")

        # --- Tab 3: 主宰 ---
        self.tbl_tk = QtWidgets.QTableWidget(len(tk_rows), 5)
        self.tbl_tk.setHorizontalHeaderLabels(["主宰名称", "学科", "属性门槛", "效果说明", "当前状态"])
        self.tbl_tk.verticalHeader().setVisible(False)
        self.tbl_tk.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tbl_tk.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        th = self.tbl_tk.horizontalHeader()
        th.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        th.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        th.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        th.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        th.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        for r_idx, (tk, req_v) in enumerate(tk_rows):
            it0 = QtWidgets.QTableWidgetItem(f"{tk['cn']} ({tk['en']})")
            if req_v <= cap:
                it0.setData(QtCore.Qt.UserRole, req_v)
            it1 = QtWidgets.QTableWidgetItem(tk["category"])
            it2 = QtWidgets.QTableWidgetItem(tk["req_text"])
            it3 = QtWidgets.QTableWidgetItem(tk["desc"])
            if req_v > cap:
                st, col = f"超上限 ({req_v}>{cap})", "#ef4444"
            elif tk["unlocked"]:
                st, col = "已解锁 ✓", "#22c55e"
            elif cur_val >= req_v:
                st, col = "本项已达标（需联动项配合）", "#38bdf8"
            else:
                st, col = f"差 {req_v - cur_val} 点 ({req_v})", "#c084fc"
            it4 = QtWidgets.QTableWidgetItem(st)
            it4.setForeground(QtGui.QColor(col))
            for c_idx, it in enumerate((it0, it1, it2, it3, it4)):
                self.tbl_tk.setItem(r_idx, c_idx, it)
        if not tk_rows:
            self.tbl_tk.setRowCount(1)
            self.tbl_tk.setSpan(0, 0, 1, 5)
            it = QtWidgets.QTableWidgetItem(f"{cn} 无关联主宰门槛。")
            it.setTextAlignment(QtCore.Qt.AlignCenter)
            self.tbl_tk.setItem(0, 0, it)
        self.tbl_tk.cellDoubleClicked.connect(self._on_tk_double_clicked)
        self.tabs.addTab(self.tbl_tk, f"主宰 ({len(tk_rows)})")

        lay.addWidget(self.tabs, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_close = QtWidgets.QPushButton("关闭")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

    def _apply_and_close(self, v):
        if v is None or self.on_apply_value is None:
            return
        target = max(25, min(self.cap, int(v)))
        self.on_apply_value(self.attr_key, target)
        self.accept()

    def _on_badge_double_clicked(self, row, col):
        if col not in (3, 4, 5, 6):
            return
        it = self.tbl.item(row, col)
        if it:
            self._apply_and_close(it.data(QtCore.Qt.UserRole))

    def _on_dunk_double_clicked(self, row, _col):
        it = self.tbl_dunk.item(row, 0)
        if it:
            self._apply_and_close(it.data(QtCore.Qt.UserRole))

    def _on_tk_double_clicked(self, row, _col):
        it = self.tbl_tk.item(row, 0)
        if it:
            self._apply_and_close(it.data(QtCore.Qt.UserRole))


# ---------------------------------------------------------------- 体型天花板弹窗：徽章潜力 (X/53)
class BadgePotentialDialog(QtWidgets.QDialog):
    def __init__(self, parent, eng, height_in, weight_lb, wingspan_in, caps_vec):
        super().__init__(parent)
        self.setWindowTitle("当前体型 · 徽章潜力总览（按 21 项属性上限推算）")
        self.resize(860, 560)
        self.setStyleSheet(
            "QDialog { background-color: #0f1420; color: #e2e8f0; }"
            "QLabel { color: #e2e8f0; }"
            "QTableWidget { background-color: #141a28; border: 1px solid #2b354a; gridline-color: #242d40; }"
            "QHeaderView::section { background-color: #1b2333; color: #cbd5e1; border: none; padding: 6px; font-weight: 700; }"
        )
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        ev = eng.evaluate_badges(caps_vec, height_in)
        avail = [b for b in ev if b["tier_rank"] > 0]
        cnt_by_tier = {t: sum(1 for b in avail if b["tier"] == t) for t in ("名人堂", "金", "银", "铜")}

        hdr = QtWidgets.QLabel(
            f"<b>当前体型</b>：{inches_to_dual(height_in)} ｜ {lb_to_dual(weight_lb)} ｜ 臂展 {inches_to_dual(wingspan_in)}<br>"
            f"上限最高可达徽章：<b style='color:#22c55e;'>{len(avail)} / {len(ev)}</b> 枚　"
            f"（名人堂 <b>{cnt_by_tier['名人堂']}</b> · 金 <b>{cnt_by_tier['金']}</b> · 银 <b>{cnt_by_tier['银']}</b> · 铜 <b>{cnt_by_tier['铜']}</b>）"
        )
        hdr.setStyleSheet("font-size: 13px;")
        lay.addWidget(hdr)

        # 分类筛选
        flt = QtWidgets.QHBoxLayout()
        flt.addWidget(QtWidgets.QLabel("分类筛选："))
        self.cmb_cat = QtWidgets.QComboBox()
        self.cmb_cat.addItems(["全部学科"] + CATEGORIES)
        self.chk_only = QtWidgets.QCheckBox("只看当前体型可达的徽章")
        self.chk_only.setChecked(False)
        flt.addWidget(self.cmb_cat)
        flt.addWidget(self.chk_only)
        flt.addStretch()
        lay.addLayout(flt)

        self.tbl = QtWidgets.QTableWidget(0, 5)
        self.tbl.setHorizontalHeaderLabels(["学科", "徽章名称", "适用身高", "上限最高可达等级", "该档门槛 / 限制原因"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)
        lay.addWidget(self.tbl, 1)

        self._ev = sorted(ev, key=lambda b: (CATEGORIES.index(b["category"]) if b["category"] in CATEGORIES else 9, -b["tier_rank"], b["cn"]))
        self._eng = eng
        self.cmb_cat.currentIndexChanged.connect(self._fill)
        self.chk_only.toggled.connect(self._fill)
        self._fill()

        br = QtWidgets.QHBoxLayout()
        br.addStretch()
        btn = QtWidgets.QPushButton("关闭")
        btn.clicked.connect(self.accept)
        br.addWidget(btn)
        lay.addLayout(br)

    def _fill(self):
        cat = self.cmb_cat.currentText()
        only = self.chk_only.isChecked()
        rows = [
            b for b in self._ev
            if (cat == "全部学科" or b["category"] == cat) and (not only or b["tier_rank"] > 0)
        ]
        self.tbl.setRowCount(len(rows))
        for r, b in enumerate(rows):
            it0 = QtWidgets.QTableWidgetItem(b["category"])
            it0.setForeground(QtGui.QColor(CAT_COLORS.get(b["category"], "#cbd5e1")))
            it1 = QtWidgets.QTableWidgetItem(f"{b['cn']} ({b['en']})")
            h_txt = "全身高" if (b["min_h"] <= 69 and b["max_h"] >= 88) else f"{inches_to_dual(b['min_h'])} ~ {inches_to_dual(b['max_h'])}"
            it2 = QtWidgets.QTableWidgetItem(h_txt)
            st = b["tier"] if b["height_ok"] else "身高受限"
            it3 = QtWidgets.QTableWidgetItem(st)
            it3.setTextAlignment(QtCore.Qt.AlignCenter)
            it3.setForeground(QtGui.QColor(TIER_COLORS.get(b["tier"], "#ef4444") if b["height_ok"] else "#64748b"))
            f = it3.font()
            f.setBold(b["tier_rank"] > 0)
            it3.setFont(f)
            if not b["height_ok"]:
                desc = f"需要身高 {h_txt}"
            elif b["tier_en"]:
                desc = f"{b['tier']}门槛：{self._eng.format_badge_req(b, b['tier_en'])}"
            else:
                desc = f"铜门槛：{self._eng.format_badge_req(b, 'bronze')}（超出当前体型上限）"
            it4 = QtWidgets.QTableWidgetItem(desc)
            if b["tier_rank"] == 0:
                it4.setForeground(QtGui.QColor("#64748b"))
            for c, it in enumerate((it0, it1, it2, it3, it4)):
                self.tbl.setItem(r, c, it)


# ---------------------------------------------------------------- 体型天花板弹窗：主宰潜力 (Y/19)
class TakeoverPotentialDialog(QtWidgets.QDialog):
    def __init__(self, parent, eng, height_in, weight_lb, wingspan_in, caps_vec):
        super().__init__(parent)
        self.setWindowTitle("当前体型 · 主宰潜力总览（共 19 项专精主宰）")
        self.resize(860, 540)
        self.setStyleSheet(
            "QDialog { background-color: #0f1420; color: #e2e8f0; }"
            "QLabel { color: #e2e8f0; }"
            "QTableWidget { background-color: #141a28; border: 1px solid #2b354a; gridline-color: #242d40; }"
            "QHeaderView::section { background-color: #1b2333; color: #cbd5e1; border: none; padding: 6px; font-weight: 700; }"
        )
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        tks = eng.evaluate_takeovers(caps_vec)
        avail = [t for t in tks if t["unlocked"]]
        locked = [t for t in tks if not t["unlocked"]]

        hdr = QtWidgets.QLabel(
            f"<b>当前体型</b>：{inches_to_dual(height_in)} ｜ {lb_to_dual(weight_lb)} ｜ 臂展 {inches_to_dual(wingspan_in)}<br>"
            f"当前体型上限可达主宰：<b style='color:#c084fc;'>{len(avail)} / {len(tks)}</b> 项"
            f"　·　超出体型上限：<b>{len(locked)}</b> 项"
        )
        hdr.setStyleSheet("font-size: 13px;")
        lay.addWidget(hdr)

        rows = avail + locked
        tbl = QtWidgets.QTableWidget(len(rows), 5)
        tbl.setHorizontalHeaderLabels(["学科", "主宰名称", "属性门槛", "体型潜力", "效果说明"])
        tbl.verticalHeader().setVisible(False)
        tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        hh = tbl.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)

        for r, t in enumerate(rows):
            it0 = QtWidgets.QTableWidgetItem(t["category"])
            it0.setForeground(QtGui.QColor(CAT_COLORS.get(t["category"], "#38bdf8")))
            it1 = QtWidgets.QTableWidgetItem(f"{t['cn']} ({t['en']})")
            it2 = QtWidgets.QTableWidgetItem(t["req_text"])
            it3 = QtWidgets.QTableWidgetItem("可达 ✓" if t["unlocked"] else "超体型上限")
            it3.setTextAlignment(QtCore.Qt.AlignCenter)
            it3.setForeground(QtGui.QColor("#22c55e" if t["unlocked"] else "#ef4444"))
            it4 = QtWidgets.QTableWidgetItem(t["desc"])
            if not t["unlocked"]:
                for it in (it1, it2, it4):
                    it.setForeground(QtGui.QColor("#64748b"))
            for c, it in enumerate((it0, it1, it2, it3, it4)):
                tbl.setItem(r, c, it)
        lay.addWidget(tbl, 1)

        br = QtWidgets.QHBoxLayout()
        br.addStretch()
        btn = QtWidgets.QPushButton("关闭")
        btn.clicked.connect(self.accept)
        br.addWidget(btn)
        lay.addLayout(br)


# ---------------------------------------------------------------- 主页面：自定义建模与破冒规划
class BuildPlannerPage(QtWidgets.QWidget):
    buildChanged = QtCore.Signal()
    buildSaved = QtCore.Signal()

    def __init__(self, build_store):
        super().__init__()
        self.eng = get_engine()
        self.build_store = build_store
        self.current_pos = "ANY"
        self.attr_labels = {}
        self.attr_assist_btns = {}
        self.attr_spins = {}
        self.attr_sliders = {}
        self.attr_caps = {}
        self._assisted_attrs = set()
        self._prev_caps = None
        self.plans = []
        self.plan_cards = []
        self.active_plan_idx = 0
        self._syncing_body = False
        self._build_ui()
        self._apply_preset("6'7\" 持球3D (201cm)")

    def _build_ui(self):
        root_lay = QtWidgets.QVBoxLayout(self)
        root_lay.setContentsMargins(0, 0, 0, 0)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.scroll_area = scroll
        host = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(host)
        lay.setContentsMargins(18, 14, 18, 22)
        lay.setSpacing(14)

        # ================== 顶部标题 ==================
        top_row = QtWidgets.QHBoxLayout()
        t_lbl = QtWidgets.QLabel("NBA 2K27 真实引擎建模与破冒规划")
        t_lbl.setStyleSheet("font-size: 18px; font-weight: 700; color: #f8fafc;")
        sub = QtWidgets.QLabel("接入 2K27 实测规则库：21项精确上限 · 15原型 float32 OVR · 3091条联动 · 53徽章与代币 · 2914动作包")
        sub.setProperty("class", "Muted")
        top_row.addWidget(t_lbl)
        top_row.addSpacing(10)
        top_row.addWidget(sub, 1)
        lay.addLayout(top_row)

        # ================== 01 身体模板 ==================
        c1 = _card()
        l1 = QtWidgets.QVBoxLayout(c1)
        l1.setContentsMargins(16, 14, 16, 14)
        l1.setSpacing(10)

        h1 = QtWidgets.QHBoxLayout()
        s1_t = QtWidgets.QLabel("01  身体模板与搜索参数（严格按 2K27 合法体型范围）")
        s1_t.setStyleSheet("font-size: 15px; font-weight: 700; color: #f59e0b;")
        h1.addWidget(s1_t)
        h1.addStretch()
        h1.addWidget(QtWidgets.QLabel("快捷模板："))
        for pname in QUICK_PRESETS:
            b = QtWidgets.QPushButton(pname)
            b.setStyleSheet("padding: 4px 9px; font-size: 12px;")
            b.clicked.connect(lambda _=False, n=pname: self._apply_preset(n))
            h1.addWidget(b)
        l1.addLayout(h1)

        # 位置分段按钮
        pos_row = QtWidgets.QHBoxLayout()
        pos_row.setSpacing(6)
        self.pos_btns = {}
        for p in POSITIONS:
            b = QtWidgets.QPushButton(p)
            b.setCursor(QtCore.Qt.PointingHandCursor)
            b.setFixedHeight(32)
            b.clicked.connect(lambda _=False, pos=p: self._set_pos(pos, rebuild_heights=True))
            pos_row.addWidget(b, 1)
            self.pos_btns[p] = b
        l1.addLayout(pos_row)

        body_grid = QtWidgets.QGridLayout()
        body_grid.setHorizontalSpacing(10)
        body_grid.setVerticalSpacing(8)

        self.cmb_height = QtWidgets.QComboBox()
        self.sl_height = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self._add_body_row(body_grid, 0, "身高", self.cmb_height, self.sl_height, self._on_height_combo, self._on_height_slider)

        self.cmb_weight = QtWidgets.QComboBox()
        self.sl_weight = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self._add_body_row(body_grid, 1, "体重", self.cmb_weight, self.sl_weight, self._on_weight_combo, self._on_weight_slider)

        self.cmb_wing = QtWidgets.QComboBox()
        self.sl_wing = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self._add_body_row(body_grid, 2, "臂展", self.cmb_wing, self.sl_wing, self._on_wing_combo, self._on_wing_slider)
        l1.addLayout(body_grid)

        delta_legend = QtWidgets.QLabel(
            "属性上限随体型实时变化：<span style='color:#22c55e;font-weight:700;'>↑ 提升</span>　"
            "<span style='color:#ef4444;font-weight:700;'>↓ 降低</span>"
        )
        delta_legend.setStyleSheet("color: #8b95a8; font-size: 11px;")
        l1.addWidget(delta_legend)

        opt_row = QtWidgets.QHBoxLayout()
        opt_row.setSpacing(10)
        opt_row.addWidget(QtWidgets.QLabel("搜索方式:"))
        self.cmb_mode = QtWidgets.QComboBox()
        self.cmb_mode.addItem("最少破冒器", "min")
        self.cmb_mode.addItem("指定数量", "fixed")
        self.cmb_mode.currentIndexChanged.connect(self._on_mode_changed)
        opt_row.addWidget(self.cmb_mode)

        self.sp_reg_b = QtWidgets.QSpinBox()
        self.sp_reg_b.setRange(0, MAX_REG_BREAKERS)
        self.sp_reg_b.setValue(8)
        self.sp_reg_b.setSuffix(" 个普通")
        self.sp_reg_b.setToolTip(f"常规破冒器最多 {MAX_REG_BREAKERS} 个（总上限 28 个 = {MAX_REG_BREAKERS} 常规 + {MAX_SPEC_BREAKERS} 专长）")
        self.sp_reg_b.setEnabled(False)
        opt_row.addWidget(self.sp_reg_b)

        opt_row.addWidget(QtWidgets.QLabel("专长学科:"))
        self.cmb_spec_disc = QtWidgets.QComboBox()
        self.cmb_spec_disc.addItems(SPECIALIZATION_DISCIPLINES)
        opt_row.addWidget(self.cmb_spec_disc)

        opt_row.addWidget(QtWidgets.QLabel("专长破冒:"))
        self.cmb_spec_cnt = QtWidgets.QComboBox()
        self.cmb_spec_cnt.addItem("无 (0)", 0)
        self.cmb_spec_cnt.addItem("1 个", 1)
        self.cmb_spec_cnt.addItem("2 个", 2)
        self.cmb_spec_cnt.setToolTip(f"专长破冒最多 {MAX_SPEC_BREAKERS} 个（严格用于所选学科，与最多 {MAX_REG_BREAKERS} 个常规合计上限 28 个）")
        opt_row.addWidget(self.cmb_spec_cnt)

        opt_row.addWidget(QtWidgets.QLabel("徽章偏好:"))
        self.cmb_badge_pref = QtWidgets.QComboBox()
        for k, label in BADGE_PREFS:
            self.cmb_badge_pref.addItem(label, k)
        self.cmb_badge_pref.setCurrentIndex(1)
        opt_row.addWidget(self.cmb_badge_pref, 1)

        opt_row.addWidget(QtWidgets.QLabel("搜索深度:"))
        self.cmb_depth = QtWidgets.QComboBox()
        self.cmb_depth.addItem("快速 (~1秒)", "fast")
        self.cmb_depth.addItem("深度抠极限 (束搜索)", "deep")
        opt_row.addWidget(self.cmb_depth)
        l1.addLayout(opt_row)
        lay.addWidget(c1)

        # ================== 02 目标属性与上限 ==================
        c2 = _card()
        l2 = QtWidgets.QVBoxLayout(c2)
        l2.setContentsMargins(16, 14, 16, 14)
        l2.setSpacing(10)

        h2 = QtWidgets.QHBoxLayout()
        s2_t = QtWidgets.QLabel("02  目标属性与真实体型上限")
        s2_t.setStyleSheet("font-size: 15px; font-weight: 700; color: #f59e0b;")

        self.btn_badge_pot = QtWidgets.QPushButton("徽章潜力 --/53")
        self.btn_badge_pot.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_badge_pot.setStyleSheet(
            "QPushButton { background-color: #162238; border: 1px solid #38bdf8; color: #bae6fd; "
            "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background-color: #1e3354; }"
        )
        self.btn_badge_pot.clicked.connect(self._show_badge_potential)

        self.btn_tk_pot = QtWidgets.QPushButton("主宰潜力 --/19")
        self.btn_tk_pot.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_tk_pot.setStyleSheet(
            "QPushButton { background-color: #241738; border: 1px solid #a855f7; color: #e9d5ff; "
            "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background-color: #321f4f; }"
        )
        self.btn_tk_pot.clicked.connect(self._show_takeover_potential)

        self.lbl_set_count = QtWidgets.QLabel("已设置 0/21 项")
        self.lbl_set_count.setProperty("class", "Muted")
        btn_fill = QtWidgets.QPushButton("✦ 一键补填关键项")
        btn_fill.clicked.connect(self._quick_fill_missing)
        btn_clear = QtWidgets.QPushButton("清空全部")
        btn_clear.clicked.connect(self._clear_all_targets)
        h2.addWidget(s2_t)
        h2.addSpacing(8)
        h2.addWidget(self.btn_badge_pot)
        h2.addWidget(self.btn_tk_pot)
        h2.addSpacing(8)
        h2.addWidget(self.lbl_set_count)
        h2.addStretch()
        h2.addWidget(btn_fill)
        h2.addWidget(btn_clear)
        l2.addLayout(h2)

        legend2 = QtWidgets.QLabel(
            "留空 “—” 自由分配 ｜ <b>悬停/拖动滑条刻度</b>显示悬浮卡点提示，<b>点击刻度直接吸附</b> ｜ "
            "刻度上方=徽章（<span style='color:#d97706;'>铜</span>/<span style='color:#cbd5e1;'>银</span>/"
            "<span style='color:#f59e0b;'>金</span>/<span style='color:#c084fc;'>名人堂</span>）· "
            "<span style='color:#f97316;'>下橙=隔扣包</span> · <span style='color:#c084fc;'>下紫=主宰</span>"
        )
        legend2.setStyleSheet("color: #94a3b8; font-size: 11px;")
        l2.addWidget(legend2)

        # 缺失关键属性提示栏（带单项可点击胶囊 + 一键补填）
        self.missing_keys_frame = QtWidgets.QFrame()
        self.missing_keys_frame.setStyleSheet(
            "QFrame { background-color: #211a10; border: 1px solid #92400e; border-radius: 8px; }"
        )
        mk_outer = QtWidgets.QHBoxLayout(self.missing_keys_frame)
        mk_outer.setContentsMargins(10, 7, 10, 7)
        mk_outer.setSpacing(6)
        self.lbl_phys_warn = QtWidgets.QLabel("关键项留空：")
        self.lbl_phys_warn.setStyleSheet("color: #fbbf24; font-size: 12px; font-weight: 600; border: none;")
        mk_outer.addWidget(self.lbl_phys_warn)
        self.missing_pills_lay = QtWidgets.QHBoxLayout()
        self.missing_pills_lay.setSpacing(5)
        mk_outer.addLayout(self.missing_pills_lay)
        mk_outer.addStretch()
        self.btn_missing_fill_all = QtWidgets.QPushButton("✦ 全部填入")
        self.btn_missing_fill_all.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_missing_fill_all.setStyleSheet(
            "QPushButton { background-color: #92400e; border: 1px solid #f59e0b; color: #fef3c7; "
            "border-radius: 5px; padding: 3px 9px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background-color: #b45309; }"
        )
        self.btn_missing_fill_all.clicked.connect(self._quick_fill_missing)
        mk_outer.addWidget(self.btn_missing_fill_all)
        self.missing_keys_frame.setVisible(False)
        l2.addWidget(self.missing_keys_frame)

        cat_grid = QtWidgets.QGridLayout()
        cat_grid.setSpacing(10)
        for ci, cat in enumerate(CATEGORIES):
            cc = QtWidgets.QFrame()
            cc.setStyleSheet(
                "QFrame { background-color: #141924; border: 1px solid #252e42; border-radius: 8px; }"
            )
            cl = QtWidgets.QVBoxLayout(cc)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(6)

            ch = QtWidgets.QLabel(f"▎ {cat}")
            ch.setStyleSheet(f"color: {CAT_COLORS[cat]}; font-weight: 700; font-size: 13px; border: none;")
            cl.addWidget(ch)

            for spec in ATTR_SPECS:
                key, cn, c = spec[0], spec[1], spec[2]
                if c != cat:
                    continue
                row = QtWidgets.QHBoxLayout()
                row.setSpacing(5)

                lbl = QtWidgets.QPushButton(cn)
                lbl.setFixedWidth(74)
                lbl.setCursor(QtCore.Qt.PointingHandCursor)
                lbl.setStyleSheet(
                    "QPushButton { background: transparent; border: none; color: #e2e8f0; "
                    "text-align: left; padding: 2px 2px; font-weight: 500; }"
                    "QPushButton:hover { color: #f59e0b; text-decoration: underline; }"
                )
                lbl.clicked.connect(lambda _=False, k=key: self._show_attr_badges(k))

                abtn = QtWidgets.QPushButton("✦")
                abtn.setFixedSize(24, 22)
                abtn.setCursor(QtCore.Qt.PointingHandCursor)
                abtn.clicked.connect(lambda _=False, k=key: self._on_attr_assist_click(k))

                sl = TickSlider(QtCore.Qt.Horizontal, accent_color=CAT_COLORS[cat])
                sl.setRange(24, 99)
                sl.setValue(24)

                btn_dec = QtWidgets.QPushButton("−")
                btn_dec.setFixedSize(22, 26)
                btn_dec.setCursor(QtCore.Qt.PointingHandCursor)
                btn_dec.setStyleSheet(
                    "QPushButton { background: transparent; border: 1px solid #263044; color: #94a3b8; "
                    "border-radius: 5px; font-size: 13px; font-weight: 700; padding: 0; }"
                    "QPushButton:hover { background-color: #1e293b; border-color: #475569; color: #f8fafc; }"
                )

                sp = QtWidgets.QSpinBox()
                sp.setRange(24, 99)
                sp.setSpecialValueText("—")
                sp.setValue(24)
                sp.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
                sp.setAlignment(QtCore.Qt.AlignCenter)
                sp.setFixedSize(46, 26)
                sp.setStyleSheet(
                    "QSpinBox { background-color: #101520; border: 1px solid #303b52; border-radius: 6px; "
                    "padding: 1px 4px; color: #f8fafc; font-size: 13px; font-weight: 700; }"
                    "QSpinBox:focus { border-color: #3b82f6; background-color: #131b2b; }"
                )

                btn_inc = QtWidgets.QPushButton("+")
                btn_inc.setFixedSize(22, 26)
                btn_inc.setCursor(QtCore.Qt.PointingHandCursor)
                btn_inc.setStyleSheet(
                    "QPushButton { background: transparent; border: 1px solid #263044; color: #94a3b8; "
                    "border-radius: 5px; font-size: 13px; font-weight: 700; padding: 0; }"
                    "QPushButton:hover { background-color: #1e293b; border-color: #475569; color: #f8fafc; }"
                )
                btn_dec.clicked.connect(lambda _=False, s=sp: s.setValue(max(s.minimum(), s.value() - 1)))
                btn_inc.clicked.connect(lambda _=False, s=sp: s.setValue(min(s.maximum(), s.value() + 1)))

                cap_lbl = QtWidgets.QLabel("99")
                cap_lbl.setFixedWidth(58)
                cap_lbl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                cap_lbl.setStyleSheet("color: #8b95a8; border: none; font-size: 12px;")

                sl.valueChanged.connect(lambda v, k=key: self._sync_attr_from_slider(k, v))
                sp.valueChanged.connect(lambda v, k=key: self._sync_attr_from_spin(k, v))

                self.attr_labels[key] = lbl
                self.attr_assist_btns[key] = abtn
                self.attr_sliders[key] = sl
                self.attr_spins[key] = sp
                self.attr_caps[key] = cap_lbl

                row.addWidget(lbl)
                row.addWidget(abtn)
                row.addWidget(sl, 1)
                row.addWidget(btn_dec)
                row.addWidget(sp)
                row.addWidget(btn_inc)
                row.addWidget(cap_lbl)
                cl.addLayout(row)

            cat_grid.addWidget(cc, ci // 2, ci % 2)
        l2.addLayout(cat_grid)

        act_row = QtWidgets.QHBoxLayout()
        self.btn_solve = QtWidgets.QPushButton("寻找最优多方向方案 →")
        self.btn_solve.setStyleSheet(
            "background-color: #f59e0b; border: 1px solid #fbbf24; color: #111827; "
            "font-size: 14px; font-weight: 700; padding: 10px 24px; border-radius: 8px;"
        )
        self.btn_solve.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_solve.clicked.connect(lambda _=False: self.run_solver(notify=True))

        self.ed_build_name = QtWidgets.QLineEdit()
        self.ed_build_name.setPlaceholderText("方案名称（用于保存）")
        self.ed_build_name.setMaximumWidth(200)
        self.btn_save = QtWidgets.QPushButton("保存当前方案")
        self.btn_save.setProperty("class", "Success")
        self.btn_save.clicked.connect(self._save_current_build)

        act_row.addWidget(self.btn_solve)
        self.lbl_solving = QtWidgets.QLabel("")
        self.lbl_solving.setStyleSheet("color: #f59e0b; font-weight: 600;")
        act_row.addWidget(self.lbl_solving)
        act_row.addStretch()
        act_row.addWidget(self.ed_build_name)
        act_row.addWidget(self.btn_save)
        l2.addLayout(act_row)

        self.lbl_over_budget = QtWidgets.QLabel("")
        self.lbl_over_budget.setWordWrap(True)
        self.lbl_over_budget.setStyleSheet(
            "background-color: #2b1216; border: 1px solid #ef4444; border-radius: 8px; "
            "color: #fca5a5; padding: 11px 14px; font-size: 13px; font-weight: 600;"
        )
        self.lbl_over_budget.setVisible(False)
        l2.addWidget(self.lbl_over_budget)
        lay.addWidget(c2)

        # ================== 03 多方向优选方案卡片网格 & 详细明细 ==================
        c3 = _card()
        self.card_plans = c3
        l3 = QtWidgets.QVBoxLayout(c3)
        l3.setContentsMargins(16, 14, 16, 14)
        l3.setSpacing(12)

        self.lbl_plans_hdr = QtWidgets.QLabel("03  多方向优选方案")
        self.lbl_plans_hdr.setStyleSheet("font-size: 15px; font-weight: 700; color: #f59e0b;")
        l3.addWidget(self.lbl_plans_hdr)

        self.cards_widget = QtWidgets.QWidget()
        self.cards_grid = QtWidgets.QGridLayout(self.cards_widget)
        self.cards_grid.setContentsMargins(0, 0, 0, 0)
        self.cards_grid.setSpacing(8)
        l3.addWidget(self.cards_widget)

        met_row = QtWidgets.QHBoxLayout()
        met_row.setSpacing(8)
        self.met_ovr = self._metric_box("模型 OVERALL / 显示 99", "-")
        self.met_brk = self._metric_box("破冒器使用", "-")
        self.met_bdg = self._metric_box("可达徽章 (共53)", "-")
        self.met_tok = self._metric_box("徽章代币总数", "-")
        self.met_anm = self._metric_box("已解锁动作包", "-")
        for box in (self.met_ovr, self.met_brk, self.met_bdg, self.met_tok, self.met_anm):
            met_row.addWidget(box, 1)
        l3.addLayout(met_row)

        # 6 大类徽章代币分项条（对齐网站展示）
        tok_row = QtWidgets.QHBoxLayout()
        tok_row.setSpacing(6)
        self.tok_disc_lbls = {}
        for d in DISCIPLINE_ORDER:
            box = QtWidgets.QFrame()
            col = CAT_COLORS[DISCIPLINE_CN[d]]
            qc = QtGui.QColor(col)
            box.setStyleSheet(
                f"QFrame {{ background-color: #141925; "
                f"border: 1px solid rgba({qc.red()},{qc.green()},{qc.blue()},115); border-radius: 6px; }}"
            )
            bl = QtWidgets.QHBoxLayout(box)
            bl.setContentsMargins(10, 5, 10, 5)
            nl = QtWidgets.QLabel(DISCIPLINE_CN[d])
            nl.setStyleSheet(f"color: {col}; font-size: 12px; font-weight: 600; border: none;")
            vl = QtWidgets.QLabel("0")
            vl.setStyleSheet(f"color: {col}; font-size: 13px; font-weight: 700; border: none;")
            vl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            bl.addWidget(nl)
            bl.addStretch()
            bl.addWidget(vl)
            tok_row.addWidget(box, 1)
            self.tok_disc_lbls[d] = vl
        l3.addLayout(tok_row)

        self.lbl_plan_delta = QtWidgets.QLabel("")
        self.lbl_plan_delta.setWordWrap(True)
        self.lbl_plan_delta.setStyleSheet(
            "background-color: #102520; border: 1px solid #16a34a; border-radius: 8px; "
            "padding: 8px 12px; color: #bbf7d0; font-size: 13px;"
        )
        l3.addWidget(self.lbl_plan_delta)

        self.tbl_detail = CapBreakerBoardWidget()
        l3.addWidget(self.tbl_detail)

        self.badge_wall = BadgeWallWidget(self.eng)
        l3.addWidget(self.badge_wall)
        lay.addWidget(c3)

        scroll.setWidget(host)
        root_lay.addWidget(scroll)

        # 全局禁用建模页所有数字框、滑条、下拉框的鼠标滚轮，防止滚屏时误改数值
        self._no_wheel_filter = _NoWheelFilter(self)
        for cls in (QtWidgets.QAbstractSpinBox, QtWidgets.QSlider, QtWidgets.QComboBox):
            for widget in host.findChildren(cls):
                widget.setFocusPolicy(QtCore.Qt.StrongFocus)
                widget.installEventFilter(self._no_wheel_filter)

    @staticmethod
    def _metric_box(title, val):
        f = QtWidgets.QFrame()
        f.setStyleSheet("QFrame { background-color: #131823; border: 1px solid #252e42; border-radius: 8px; }")
        vl = QtWidgets.QVBoxLayout(f)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(2)
        t = QtWidgets.QLabel(title)
        t.setStyleSheet("color: #8b95a8; font-size: 11px; border: none;")
        v = QtWidgets.QLabel(val)
        v.setStyleSheet("color: #f8fafc; font-size: 16px; font-weight: 700; border: none;")
        v.setWordWrap(True)
        vl.addWidget(t)
        vl.addWidget(v)
        f._val_lbl = v
        return f

    def _add_body_row(self, grid, row, label, cmb, slider, on_cmb, on_sl):
        btn_m = QtWidgets.QPushButton("−")
        btn_p = QtWidgets.QPushButton("+")
        btn_m.setFixedWidth(30)
        btn_p.setFixedWidth(30)
        btn_m.clicked.connect(lambda: slider.setValue(max(slider.minimum(), slider.value() - 1)))
        btn_p.clicked.connect(lambda: slider.setValue(min(slider.maximum(), slider.value() + 1)))
        cmb.setMinimumWidth(145)
        cmb.currentIndexChanged.connect(on_cmb)
        slider.valueChanged.connect(on_sl)
        grid.addWidget(QtWidgets.QLabel(label), row, 0)
        grid.addWidget(btn_m, row, 1)
        grid.addWidget(cmb, row, 2)
        grid.addWidget(btn_p, row, 3)
        grid.addWidget(slider, row, 4)

    # ------------------------------------------------------------ 真实 2K27 合法体型联动
    def _set_pos(self, pos, rebuild_heights=False):
        self.current_pos = pos
        for p, b in self.pos_btns.items():
            if p == pos:
                b.setStyleSheet(
                    "background-color: #f59e0b; border: 1px solid #fbbf24; color: #111827; font-weight: 700; border-radius: 6px;"
                )
            else:
                b.setStyleSheet(
                    "background-color: #161c29; border: 1px solid #2b3448; color: #cbd5e1; border-radius: 6px;"
                )
        if rebuild_heights:
            cur_h = self.current_height()
            self._rebuild_height_range(keep_height=cur_h)
            self._rebuild_weight_and_wing_ranges()
            self._refresh_caps()

    def _rebuild_height_range(self, keep_height=None):
        hs = self.eng.legal_heights(self.current_pos)
        lo, hi = hs[0], hs[-1]
        cur_h = keep_height if (keep_height is not None and lo <= keep_height <= hi) else (
            self.eng.legal_bodies[self.current_pos]["default_height_inches"]
            if self.current_pos in self.eng.legal_bodies else 79
        )
        self._syncing_body = True
        self.cmb_height.clear()
        for h in hs:
            self.cmb_height.addItem(inches_to_dual(h), h)
        self.sl_height.setRange(lo, hi)
        self.sl_height.setValue(cur_h)
        idx = self.cmb_height.findData(cur_h)
        if idx >= 0:
            self.cmb_height.setCurrentIndex(idx)
        self._syncing_body = False

    def _rebuild_weight_and_wing_ranges(self, keep_weight=None, keep_wing=None):
        h = self.current_height()
        info = self.eng.legal_body_info(self.current_pos, h)
        w_lo, w_hi = info["weight_lb"]
        wg_lo, wg_hi = info["wingspan_inches"]

        self._syncing_body = True
        cur_w = keep_weight if keep_weight is not None else self.sl_weight.value()
        cur_w = min(w_hi, max(w_lo, cur_w if w_lo <= cur_w <= w_hi else info["default_weight_lb"]))
        self.cmb_weight.clear()
        for w in range(w_lo, w_hi + 1):
            self.cmb_weight.addItem(lb_to_dual(w), w)
        self.sl_weight.setRange(w_lo, w_hi)
        self.sl_weight.setValue(cur_w)
        self.cmb_weight.setCurrentIndex(cur_w - w_lo)

        cur_wg = keep_wing if keep_wing is not None else self.sl_wing.value()
        cur_wg = min(wg_hi, max(wg_lo, cur_wg if wg_lo <= cur_wg <= wg_hi else info["default_wingspan_inches"]))
        self.cmb_wing.clear()
        for wg in range(wg_lo, wg_hi + 1):
            self.cmb_wing.addItem(inches_to_dual(wg), wg)
        self.sl_wing.setRange(wg_lo, wg_hi)
        self.sl_wing.setValue(cur_wg)
        self.cmb_wing.setCurrentIndex(cur_wg - wg_lo)
        self._syncing_body = False

    def _on_height_combo(self, _):
        if self._syncing_body:
            return
        self._syncing_body = True
        self.sl_height.setValue(self.current_height())
        self._syncing_body = False
        self._rebuild_weight_and_wing_ranges()
        self._refresh_caps()

    def _on_height_slider(self, v):
        if self._syncing_body:
            return
        self._syncing_body = True
        idx = self.cmb_height.findData(v)
        if idx >= 0:
            self.cmb_height.setCurrentIndex(idx)
        self._syncing_body = False
        self._rebuild_weight_and_wing_ranges()
        self._refresh_caps()

    def _on_weight_combo(self, _):
        if self._syncing_body:
            return
        self._syncing_body = True
        self.sl_weight.setValue(self.current_weight())
        self._syncing_body = False
        self._refresh_caps()

    def _on_weight_slider(self, v):
        if self._syncing_body:
            return
        self._syncing_body = True
        idx = self.cmb_weight.findData(v)
        if idx >= 0:
            self.cmb_weight.setCurrentIndex(idx)
        self._syncing_body = False
        self._refresh_caps()

    def _on_wing_combo(self, _):
        if self._syncing_body:
            return
        self._syncing_body = True
        self.sl_wing.setValue(self.current_wingspan())
        self._syncing_body = False
        self._refresh_caps()

    def _on_wing_slider(self, v):
        if self._syncing_body:
            return
        self._syncing_body = True
        idx = self.cmb_wing.findData(v)
        if idx >= 0:
            self.cmb_wing.setCurrentIndex(idx)
        self._syncing_body = False
        self._refresh_caps()

    def _on_mode_changed(self, _):
        self.sp_reg_b.setEnabled(self.cmb_mode.currentData() == "fixed")

    # ------------------------------------------------------------ 属性读写
    def current_height(self):
        return int(self.cmb_height.currentData() or 79)

    def current_weight(self):
        return int(self.cmb_weight.currentData() or 215)

    def current_wingspan(self):
        return int(self.cmb_wing.currentData() or 82)

    def current_targets(self):
        out = {}
        for k in ATTR_KEYS:
            v = self.attr_spins[k].value()
            out[k] = None if v <= 24 else v
        return out

    def active_vec_for_tables(self):
        if self.plans and 0 <= self.active_plan_idx < len(self.plans):
            return self.plans[self.active_plan_idx]["final_vec"]
        t = self.current_targets()
        return [t[k] if t[k] is not None else 25 for k in ATTR_KEYS]

    def _sync_attr_from_slider(self, key, val):
        self._assisted_attrs.discard(key)
        sp = self.attr_spins[key]
        if sp.value() != val:
            sp.blockSignals(True)
            sp.setValue(val)
            sp.blockSignals(False)
        self.attr_sliders[key].update()
        self._refresh_assist_btn(key)
        self._update_target_count_hint()
        self.buildChanged.emit()

    def _sync_attr_from_spin(self, key, val):
        self._assisted_attrs.discard(key)
        sl = self.attr_sliders[key]
        if sl.value() != val:
            sl.blockSignals(True)
            sl.setValue(val)
            sl.blockSignals(False)
        sl.update()
        self._refresh_assist_btn(key)
        self._update_target_count_hint()
        self.buildChanged.emit()

    def _refresh_caps(self, show_delta=True):
        h = self.current_height()
        w = self.current_weight()
        wg = self.current_wingspan()
        caps = self.eng.compute_caps(h, w, wg)
        caps_vec = self.eng.compute_caps_vec(h, w, wg)
        links = self.eng.links_by_h.get(h, [])
        prev = self._prev_caps if show_delta else None

        for k in ATTR_KEYS:
            cap = caps[k]
            sp = self.attr_spins[k]
            sl = self.attr_sliders[k]
            sp.blockSignals(True)
            sl.blockSignals(True)
            sp.setMaximum(cap)
            sl.setMaximum(cap)
            if sp.value() > cap:
                sp.setValue(cap)
                sl.setValue(cap)
            sp.blockSignals(False)
            sl.blockSignals(False)

            # 更新滑条三类刻度竖线与悬浮卡详情（徽章档位 / 隔扣包 / 主宰）
            sl.set_tick_details(self.eng.attr_threshold_details(k, h, cap))

            # 上限变化 ↑ 提升 / ↓ 降低 实时绿红高亮
            cap_lbl = self.attr_caps[k]
            if prev is not None and k in prev and cap != prev[k]:
                diff = cap - prev[k]
                if diff > 0:
                    cap_lbl.setText(f"{cap} ↑+{diff}")
                    cap_lbl.setStyleSheet("color: #22c55e; border: none; font-weight: 700; font-size: 11px;")
                else:
                    cap_lbl.setText(f"{cap} ↓{diff}")
                    cap_lbl.setStyleSheet("color: #ef4444; border: none; font-weight: 700; font-size: 11px;")
            else:
                cap_lbl.setText(str(cap))
                cap_lbl.setStyleSheet("color: #8b95a8; border: none; font-size: 12px;")

            # 更新分身高真实联动提示
            idx = ATTR_IDX[k]
            l_txt = [f"{ATTR_CN[ATTR_KEYS[d]]} ≥ 本项-{delta}" for s, d, delta in links if s == idx]
            self.attr_labels[k].setToolTip(
                "点击查看该属性关联的 徽章 / 隔扣包 / 主宰 门槛与卡点\n"
                + "本身高真实联动：" + ("，".join(l_txt) if l_txt else "无强制联动")
            )
            self._refresh_assist_btn(k, caps=caps)

        self._prev_caps = dict(caps)

        # 实时刷新「徽章潜力」与「主宰潜力」按钮数字
        ev_bdg = self.eng.evaluate_badges(caps_vec, h)
        bdg_ok = sum(1 for b in ev_bdg if b["tier_rank"] > 0)
        self.btn_badge_pot.setText(f"徽章潜力 {bdg_ok}/{len(ev_bdg)}")

        ev_tk = self.eng.evaluate_takeovers(caps_vec)
        tk_ok = sum(1 for t in ev_tk if t["unlocked"])
        self.btn_tk_pot.setText(f"主宰潜力 {tk_ok}/{len(ev_tk)}")

        self._update_target_count_hint()
        self.buildChanged.emit()

    def _show_badge_potential(self):
        h, w, wg = self.current_height(), self.current_weight(), self.current_wingspan()
        caps_vec = self.eng.compute_caps_vec(h, w, wg)
        dlg = BadgePotentialDialog(self, self.eng, h, w, wg, caps_vec)
        dlg.exec()

    def _show_takeover_potential(self):
        h, w, wg = self.current_height(), self.current_weight(), self.current_wingspan()
        caps_vec = self.eng.compute_caps_vec(h, w, wg)
        dlg = TakeoverPotentialDialog(self, self.eng, h, w, wg, caps_vec)
        dlg.exec()

    def _refresh_assist_btn(self, key, caps=None):
        btn = self.attr_assist_btns.get(key)
        if btn is None:
            return
        cur = self.attr_spins[key].value()
        if key in self._assisted_attrs and cur >= 25:
            btn.setText("↶")
            btn.setEnabled(True)
            btn.setToolTip("撤销帮填（恢复为留空 “—”）")
            btn.setStyleSheet(
                "QPushButton { background-color: #2b2112; border: 1px solid #f59e0b; color: #fbbf24; "
                "border-radius: 4px; font-size: 12px; font-weight: 700; padding: 0; }"
                "QPushButton:hover { background-color: #3f2f16; }"
            )
            return
        if cur >= 25:
            btn.setText("–")
            btn.setEnabled(False)
            btn.setToolTip("已手动填写目标值")
            btn.setStyleSheet(
                "QPushButton { background-color: #121620; border: 1px solid #232b3d; color: #475569; "
                "border-radius: 4px; font-size: 11px; padding: 0; }"
            )
            return
        h = self.current_height()
        if caps is None:
            caps = self.eng.compute_caps(h, self.current_weight(), self.current_wingspan())
        val, reason = self.eng.smart_recommend_attr(key, h, caps[key], self.current_pos)
        if val is not None:
            btn.setText("✦")
            btn.setEnabled(True)
            btn.setToolTip(f"帮填单项：建议 {val}（{reason}）")
            btn.setStyleSheet(
                "QPushButton { background-color: #122338; border: 1px solid #38bdf8; color: #7dd3fc; "
                "border-radius: 4px; font-size: 11px; font-weight: 700; padding: 0; }"
                "QPushButton:hover { background-color: #1a3554; color: #ffffff; }"
            )
        else:
            btn.setText("–")
            btn.setEnabled(False)
            btn.setToolTip("当前体型上限下暂无推荐卡点")
            btn.setStyleSheet(
                "QPushButton { background-color: #121620; border: 1px solid #232b3d; color: #475569; "
                "border-radius: 4px; font-size: 11px; padding: 0; }"
            )

    def _apply_assisted_value(self, key, val):
        sp = self.attr_spins[key]
        sl = self.attr_sliders[key]
        val = max(25, min(sp.maximum(), int(val)))
        sp.blockSignals(True)
        sl.blockSignals(True)
        sp.setValue(val)
        sl.setValue(val)
        sp.blockSignals(False)
        sl.blockSignals(False)
        sl.update()
        self._assisted_attrs.add(key)
        self._refresh_assist_btn(key)
        self._update_target_count_hint()
        self.buildChanged.emit()

    def _on_attr_assist_click(self, key):
        if key in self._assisted_attrs and self.attr_spins[key].value() >= 25:
            # 撤销帮填 -> 恢复留空 24
            sp = self.attr_spins[key]
            sl = self.attr_sliders[key]
            sp.blockSignals(True)
            sl.blockSignals(True)
            sp.setValue(24)
            sl.setValue(24)
            sp.blockSignals(False)
            sl.blockSignals(False)
            sl.update()
            self._assisted_attrs.discard(key)
            self._refresh_assist_btn(key)
            self._update_target_count_hint()
            self.buildChanged.emit()
            return
        h = self.current_height()
        caps = self.eng.compute_caps(h, self.current_weight(), self.current_wingspan())
        val, _reason = self.eng.smart_recommend_attr(key, h, caps[key], self.current_pos)
        if val is not None:
            self._apply_assisted_value(key, val)

    def _show_attr_badges(self, key):
        h = self.current_height()
        caps = self.eng.compute_caps(h, self.current_weight(), self.current_wingspan())
        cap = caps[key]
        # 优先取当前填的目标值；留空则取 25 预览
        sp_val = self.attr_spins[key].value()
        cur_val = sp_val if sp_val >= 25 else 25
        vec = list(self.active_vec_for_tables())
        vec[ATTR_IDX[key]] = cur_val

        def _apply(k, val):
            self.attr_spins[k].setValue(val)

        dlg = AttributeBadgesDialog(self, self.eng, key, h, cur_val, cap, vec, on_apply_value=_apply)
        dlg.exec()

    def _key_attr_list_for_body(self):
        h = self.current_height()
        is_big = (self.current_pos == "C") or (h >= 82)
        if is_big:
            return ["standing_dunk", "three_point", "pass_accuracy", "interior_defense", "block",
                    "offensive_rebound", "defensive_rebound", "strength", "speed", "agility", "vertical"]
        return ["driving_dunk", "three_point", "ball_handle", "speed_with_ball",
                "perimeter_defense", "speed", "agility", "vertical"]

    def _update_target_count_hint(self):
        t = self.current_targets()
        cnt = sum(1 for v in t.values() if v is not None)
        self.lbl_set_count.setText(f"已设置 {cnt}/21 项")

        # 刷新「缺失关键项」胶囊按钮
        while self.missing_pills_lay.count():
            item = self.missing_pills_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        h = self.current_height()
        caps = self.eng.compute_caps(h, self.current_weight(), self.current_wingspan())
        missing_pills = []
        for k in self._key_attr_list_for_body():
            if t[k] is None:
                val, reason = self.eng.smart_recommend_attr(k, h, caps[k], self.current_pos)
                if val is not None:
                    missing_pills.append((k, val, reason))

        if missing_pills:
            for k, val, reason in missing_pills[:8]:
                pill = QtWidgets.QPushButton(f"+ {ATTR_CN[k]} {val}")
                pill.setCursor(QtCore.Qt.PointingHandCursor)
                pill.setToolTip(f"点击填入 {ATTR_CN[k]} = {val}（{reason}）")
                pill.setStyleSheet(
                    "QPushButton { background-color: #2f2314; border: 1px solid #d97706; color: #fde68a; "
                    "border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { background-color: #b45309; color: #ffffff; }"
                )
                pill.clicked.connect(lambda _=False, key=k, v=val: self._apply_assisted_value(key, v))
                self.missing_pills_lay.addWidget(pill)
            self.lbl_phys_warn.setText(f"以下 {len(missing_pills)} 项关键数值还留空：")
            self.missing_keys_frame.setVisible(True)
        else:
            self.missing_keys_frame.setVisible(False)

    def _clear_all_targets(self):
        self._assisted_attrs.clear()
        for k in ATTR_KEYS:
            sp = self.attr_spins[k]
            sl = self.attr_sliders[k]
            sp.blockSignals(True)
            sl.blockSignals(True)
            sp.setValue(24)
            sl.setValue(24)
            sp.blockSignals(False)
            sl.blockSignals(False)
            sl.update()
            self._refresh_assist_btn(k)
        self._update_target_count_hint()
        self.buildChanged.emit()

    def _quick_fill_missing(self):
        h = self.current_height()
        caps = self.eng.compute_caps(h, self.current_weight(), self.current_wingspan())
        for k in self._key_attr_list_for_body():
            if self.attr_spins[k].value() <= 24:
                val, _reason = self.eng.smart_recommend_attr(k, h, caps[k], self.current_pos)
                if val is not None:
                    self._apply_assisted_value(k, val)

    def _apply_preset(self, name):
        self.load_payload(QUICK_PRESETS[name], build_name=name)
        self.run_solver()

    def load_payload(self, p, build_name=""):
        self._assisted_attrs.clear()
        self._set_pos(p.get("pos", "ANY"), rebuild_heights=False)
        h = int(p.get("height", 79))
        self._rebuild_height_range(keep_height=h)
        self._rebuild_weight_and_wing_ranges(keep_weight=int(p.get("weight", 215)),
                                             keep_wing=int(p.get("wingspan", h + 3)))
        self._refresh_caps(show_delta=False)

        mi = self.cmb_mode.findData(p.get("search_mode", "min"))
        if mi >= 0:
            self.cmb_mode.setCurrentIndex(mi)
        self.sp_reg_b.setValue(int(p.get("reg_breakers", p.get("breakers", 8))))
        if p.get("spec_disc") in SPECIALIZATION_DISCIPLINES:
            self.cmb_spec_disc.setCurrentText(p["spec_disc"])
        si = self.cmb_spec_cnt.findData(int(p.get("spec_breakers", 0)))
        if si >= 0:
            self.cmb_spec_cnt.setCurrentIndex(si)
        bi = self.cmb_badge_pref.findData(p.get("badge_pref", "normal"))
        if bi >= 0:
            self.cmb_badge_pref.setCurrentIndex(bi)

        targets = normalize_targets(p.get("targets", {}))
        for k in ATTR_KEYS:
            val = targets.get(k)
            sp = self.attr_spins[k]
            sl = self.attr_sliders[k]
            sp.blockSignals(True)
            sl.blockSignals(True)
            v = 24 if (val is None or int(val) <= 24) else min(sp.maximum(), int(val))
            sp.setValue(v)
            sl.setValue(v)
            sp.blockSignals(False)
            sl.blockSignals(False)
            sl.update()
            self._refresh_assist_btn(k)
        self._update_target_count_hint()
        if build_name:
            self.ed_build_name.setText(build_name)
        self.buildChanged.emit()

    # ------------------------------------------------------------ 求解与展示
    def run_solver(self, sync=False, notify=False):
        self._notify_on_done = bool(notify)
        self._solve_t0 = time.perf_counter()
        kw = dict(
            targets=self.current_targets(),
            pos=self.current_pos,
            height_in=self.current_height(),
            weight_lb=self.current_weight(),
            wingspan_in=self.current_wingspan(),
            search_mode=self.cmb_mode.currentData(),
            max_reg_breakers=self.sp_reg_b.value(),
            spec_discipline=self.cmb_spec_disc.currentText(),
            max_spec_breakers=int(self.cmb_spec_cnt.currentData() or 0),
            badge_pref=self.cmb_badge_pref.currentData(),
            depth=self.cmb_depth.currentData(),
            engine=self.eng,
        )
        if sync or kw["depth"] == "fast":
            self.lbl_solving.setStyleSheet("color: #f59e0b; font-weight: 600;")
            self.lbl_solving.setText("计算中...")
            QtWidgets.QApplication.processEvents()
            self.plans = solve_multi_plans(**kw)
            self._on_plans_ready(self.plans)
            return
        self.btn_solve.setEnabled(False)
        self.lbl_solving.setStyleSheet("color: #f59e0b; font-weight: 600;")
        self.lbl_solving.setText("深度束搜索计算中，请稍候...")
        self._solve_worker = SolveWorker(kw)
        self._solve_worker.finishedPlans.connect(self._on_plans_ready)
        self._solve_worker.failed.connect(self._on_solve_failed)
        self._solve_worker.start()

    def _on_solve_failed(self, err):
        self.btn_solve.setEnabled(True)
        self.lbl_solving.setText("")
        QtWidgets.QMessageBox.warning(self, "求解出错", err)

    def _on_plans_ready(self, plans):
        self.btn_solve.setEnabled(True)
        dt = time.perf_counter() - getattr(self, "_solve_t0", time.perf_counter())
        ok_plans = [p for p in (plans or []) if p.get("status") == "ok"]

        if not ok_plans:
            # 像网站一样拦截不生成误导卡片，直接展示大红框警示
            self.plans = []
            self._render_plan_cards()
            self.card_plans.setVisible(False)
            p0 = plans[0] if plans else None
            mode = self.cmb_mode.currentData()
            ovr_hint = f"（满破冒基础总评仍为 {p0['uncapped_ovr']:.2f} > 99）" if p0 else ""
            spec_disc = self.cmb_spec_disc.currentText()
            spec_cnt = int(self.cmb_spec_cnt.currentData() or 0) if spec_disc != "未选择" else 0
            if mode == "min":
                if spec_cnt > 0:
                    lim_desc = f"{MAX_REG_BREAKERS} 常规 + {spec_cnt} {spec_disc}专长（共 {MAX_REG_BREAKERS + spec_cnt} 个破冒器）"
                else:
                    lim_desc = f"{MAX_REG_BREAKERS} 个常规破冒器（总 28 个中另有 {MAX_SPEC_BREAKERS} 个需选专长学科获取）"
                err_msg = (
                    f"✕ 在 {lim_desc} 的上限内，未能找到符合你全部目标数值的方案{ovr_hint}。"
                    f"请降低部分属性的目标值或启用专长破冒后重试。"
                )
            else:
                reg_cnt = self.sp_reg_b.value()
                lim_desc = f"{reg_cnt} 常规 + {spec_cnt} {spec_disc}专长（共 {reg_cnt + spec_cnt} 个）" if spec_cnt > 0 else f"{reg_cnt} 个常规破冒器"
                err_msg = (
                    f"✕ 在当前指定的 {lim_desc} 上限内，未能找到符合你全部目标数值的方案{ovr_hint}。"
                    f"请增加破冒数量、切到「最少破冒器」或降低部分属性目标后重试。"
                )
            self.lbl_solving.setStyleSheet("color: #f87171; font-weight: 700;")
            self.lbl_solving.setText("✕ 无可行方案（超 99 总评上限）")
            self.lbl_over_budget.setText(err_msg)
            self.lbl_over_budget.setVisible(True)

            if getattr(self, "_notify_on_done", False):
                self._notify_on_done = False
                QtWidgets.QMessageBox.warning(self, "未能找到可行方案", err_msg.lstrip("✕ "))
            return

        self.lbl_over_budget.setVisible(False)
        self.card_plans.setVisible(True)
        self.plans = ok_plans
        self._render_plan_cards()
        self._select_plan(0)
        self.lbl_solving.setStyleSheet("color: #22c55e; font-weight: 600;")
        self.lbl_solving.setText(f"✓ 已生成 {len(self.plans)} 套方案（耗时 {dt:.2f}s）")

        if getattr(self, "_notify_on_done", False):
            self._notify_on_done = False
            # 自动滚动到下方 03 方案区，防止结果藏在屏幕下方看不到
            QtCore.QTimer.singleShot(
                50,
                lambda: self.scroll_area.verticalScrollBar().setValue(self.card_plans.y()),
            )
            p0 = self.plans[0]
            QtWidgets.QMessageBox.information(
                self,
                "建模方案计算完成",
                f"计算完成！（耗时 {dt:.2f} 秒）\n\n"
                f"共生成 {len(self.plans)} 套不同强化方向的真实 2K27 方案：\n"
                f"· 首选方案：{p0['title']}\n"
                f"· 模型 OVR：{p0['ovr']:.3f}（未截断 {p0['uncapped_ovr']:.4f}）\n"
                f"· 破冒使用：{p0['used_reg']} 普通 + {p0['used_spec']} 专长\n"
                f"· 徽章 / 代币：{p0['unlocked_badges_count']} 枚徽章 / {p0['tokens_total']} 个代币\n\n"
                f"页面已自动滚动到下方「03 多方向优选方案」，点击不同卡片即可切换查看。",
            )

    def _render_plan_cards(self):
        while self.cards_grid.count():
            item = self.cards_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.plan_cards.clear()
        self.lbl_plans_hdr.setText(f"03  多方向优选方案（共生成 {len(self.plans)} 套真实 2K27 方案，点击卡片切换）")
        for i, plan in enumerate(self.plans):
            card = PlanCard(i, plan)
            card.clicked.connect(self._select_plan)
            self.cards_grid.addWidget(card, i // 2, i % 2)
            self.plan_cards.append(card)

    def _select_plan(self, idx):
        if not (0 <= idx < len(self.plans)):
            return
        self.active_plan_idx = idx
        for i, c in enumerate(self.plan_cards):
            c.set_selected(i == idx)
        p = self.plans[idx]

        self.met_ovr._val_lbl.setText(f"{p['ovr']:.3f}  ({'原型#' + str(p['archetype']) if p['status'] == 'ok' else '超99'})")
        self.met_ovr._val_lbl.setStyleSheet(
            f"color: {'#22c55e' if p['status'] == 'ok' else '#f97316'}; font-size: 16px; font-weight: 700; border: none;"
        )
        self.met_brk._val_lbl.setText(f"{p['used_reg']} 普 + {p['used_spec']} 专")
        self.met_bdg._val_lbl.setText(f"{p['unlocked_badges_count']} / 53 枚")
        td = p["tokens_by_disc"]
        self.met_tok._val_lbl.setText(f"{p['tokens_total']} 个")
        for d in DISCIPLINE_ORDER:
            if d in self.tok_disc_lbls:
                self.tok_disc_lbls[d].setText(str(td.get(d, 0)))
        self.met_tok.setToolTip(
            " / ".join(f"{DISCIPLINE_CN[d]} {td[d]}" for d in DISCIPLINE_ORDER)
        )
        self.met_anm._val_lbl.setText(f"{p['unlocked_anims_count']} / {len(p['animations'])}")

        tok_detail = "  ".join(f"{DISCIPLINE_CN[d]}:{td[d]}" for d in DISCIPLINE_ORDER)
        if p["primary_boosts"]:
            boost_txt = "  ".join(f"{n} {t}→{f}(+{d})" for _, n, t, f, d in p["primary_boosts"])
            extra = ""
            if p["extra_boosts"]:
                extra = "  ｜  附带：" + " ".join(f"{n}+{d}" for _, n, _, _, d in p["extra_boosts"])
            self.lbl_plan_delta.setText(
                f"【{p['title']} · {p['pos']}】 已填目标 +{p['total_target_gain']} 点：{boost_txt}{extra}\n"
                f"精确代币分布（共 {p['tokens_total']} 个）：{tok_detail}"
            )
        else:
            self.lbl_plan_delta.setText(
                f"【{p['title']} · {p['pos']}】 OVR {p['ovr']:.3f} ｜ 破冒净增 +{p['total_pts_saved']} 点\n"
                f"精确代币分布（共 {p['tokens_total']} 个）：{tok_detail}"
            )

        rows = p["rows"]
        self.tbl_detail.set_rows(rows)

        self.badge_wall.set_badges(p["badges"])
        self.buildChanged.emit()

    def _save_current_build(self):
        if not self.plans:
            self.run_solver()
        p = self.plans[self.active_plan_idx] if self.plans else None
        h_txt = inches_to_dual(self.current_height()).split("/")[1].strip()
        default_name = f"{p['pos'] if p else self.current_pos} {h_txt} {p['title'] if p else ''}".strip()
        name = self.ed_build_name.text().strip() or default_name
        payload = {
            "pos": self.current_pos,
            "height": self.current_height(),
            "weight": self.current_weight(),
            "wingspan": self.current_wingspan(),
            "search_mode": self.cmb_mode.currentData(),
            "reg_breakers": self.sp_reg_b.value(),
            "spec_disc": self.cmb_spec_disc.currentText(),
            "spec_breakers": int(self.cmb_spec_cnt.currentData() or 0),
            "badge_pref": self.cmb_badge_pref.currentData(),
            "targets": self.current_targets(),
            "used_breakers": p["used_total"] if p else 0,
            "total_pts_saved": p["total_pts_saved"] if p else 0,
            "ovr": p["ovr"] if p else 0.0,
            "badges_count": p["unlocked_badges_count"] if p else 0,
        }
        self.build_store.upsert(name, payload)
        self.buildSaved.emit()
        QtWidgets.QMessageBox.information(self, "已保存", f"建模方案“{name}”已保存到「我的建模方案」！")


# ---------------------------------------------------------------- 页面：全部 53 枚 2K27 真实徽章门槛表
class BadgeTablePage(QtWidgets.QWidget):
    def __init__(self, planner_page):
        super().__init__()
        self.eng = get_engine()
        self.planner = planner_page
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        top = _card()
        tl = QtWidgets.QHBoxLayout(top)
        tl.setContentsMargins(14, 10, 14, 10)
        self.ed_search = QtWidgets.QLineEdit()
        self.ed_search.setPlaceholderText("搜索 53 枚 2K27 徽章中/英文名...")
        self.ed_search.textChanged.connect(self.refresh)
        self.cmb_cat = QtWidgets.QComboBox()
        self.cmb_cat.addItems(["全部分类"] + CATEGORIES)
        self.cmb_cat.currentIndexChanged.connect(self.refresh)
        self.chk_only = QtWidgets.QCheckBox("仅看当前方案可解锁")
        self.chk_only.stateChanged.connect(self.refresh)
        tl.addWidget(self.ed_search, 1)
        tl.addWidget(self.cmb_cat)
        tl.addWidget(self.chk_only)
        lay.addWidget(top)

        self.lbl_info = QtWidgets.QLabel("")
        self.lbl_info.setProperty("class", "Muted")
        lay.addWidget(self.lbl_info)

        self.tbl = QtWidgets.QTableWidget(0, 9)
        self.tbl.setHorizontalHeaderLabels(
            ["徽章名称", "分类", "身高范围", "铜门槛", "银门槛", "金门槛", "名人堂门槛", "当前等级", "代币售价"]
        )
        self.tbl.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.tbl, 1)

    def refresh(self):
        vec = self.planner.active_vec_for_tables()
        h = self.planner.current_height()
        kw = self.ed_search.text().strip().lower()
        cat = self.cmb_cat.currentText()
        only = self.chk_only.isChecked()

        rows = []
        for b in self.eng.evaluate_badges(vec, h):
            full_name = f"{b['cn']} ({b['en']})"
            if kw and kw not in full_name.lower() and kw not in b["key"].lower():
                continue
            if cat != "全部分类" and b["category"] != cat:
                continue
            if only and b["tier"] == "未解锁":
                continue
            rows.append((full_name, b))

        self.lbl_info.setText(
            f"显示 {len(rows)} / 53 枚 2K27 真实徽章（对照身高 {inches_to_dual(h)}；含真实 AND/OR 门槛与本身高代币售价）"
        )
        self.tbl.setUpdatesEnabled(False)
        self.tbl.setRowCount(len(rows))
        for r, (full_name, b) in enumerate(rows):
            h_rng = "不限" if (b["min_h"] <= 69 and b["max_h"] >= 88) else (
                f"{inches_to_dual(b['min_h']).split('/')[0].strip()}~{inches_to_dual(b['max_h']).split('/')[0].strip()}"
            )
            vals = [
                full_name, b["category"], h_rng,
                self.eng.format_badge_req(b, "bronze"),
                self.eng.format_badge_req(b, "silver"),
                self.eng.format_badge_req(b, "gold"),
                self.eng.format_badge_req(b, "hall_of_fame"),
                b["tier"],
                "-" if b["token_cost"] <= 0 else f"{b['token_cost']} 代币",
            ]
            tier_col_map = {3: "铜", 4: "银", 5: "金", 6: "名人堂"}
            for c, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                it.setTextAlignment(QtCore.Qt.AlignCenter if c > 0 else QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft)
                if c in tier_col_map and v and v != "-":
                    it.setIcon(get_badge_qicon(b["key"], tier_col_map[c], b["cn"], b["en"], size=20))
                if c == 7:
                    it.setForeground(QtGui.QColor(TIER_COLORS.get(v, "#e2e8f0")))
                self.tbl.setItem(r, c, it)
        self.tbl.setUpdatesEnabled(True)


# ---------------------------------------------------------------- 页面：2,914 个 2K27 官方动作包门槛表
class AnimTablePage(QtWidgets.QWidget):
    def __init__(self, planner_page):
        super().__init__()
        self.eng = get_engine()
        self.planner = planner_page
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        top = _card()
        tl = QtWidgets.QHBoxLayout(top)
        tl.setContentsMargins(14, 10, 14, 10)
        self.ed_search = QtWidgets.QLineEdit()
        self.ed_search.setPlaceholderText("搜索 2,914 个官方动作包（如 库里 / 哈登 / 隔扣 / Curry）...")
        self.ed_search.textChanged.connect(self.refresh)

        tabs = sorted({a["tab"] for a in self.eng.animations if a["tab"]})
        self.cmb_tab = QtWidgets.QComboBox()
        self.cmb_tab.addItems(["全部大类"] + tabs)
        self.cmb_tab.currentIndexChanged.connect(self._on_tab_changed)

        self.cmb_grp = QtWidgets.QComboBox()
        self.cmb_grp.setMinimumWidth(130)
        self.cmb_grp.currentIndexChanged.connect(self.refresh)

        self.chk_only = QtWidgets.QCheckBox("仅看当前方案可装备")
        self.chk_only.stateChanged.connect(self.refresh)

        tl.addWidget(self.ed_search, 1)
        tl.addWidget(self.cmb_tab)
        tl.addWidget(self.cmb_grp)
        tl.addWidget(self.chk_only)
        lay.addWidget(top)

        self.lbl_info = QtWidgets.QLabel("")
        self.lbl_info.setProperty("class", "Muted")
        lay.addWidget(self.lbl_info)

        self.tbl = QtWidgets.QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["动作包名称", "大类", "细分类型", "体型要求", "属性门槛", "当前方案"])
        hdr = self.tbl.horizontalHeader()
        hdr.setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for col, w in ((1, 80), (2, 110), (3, 130), (4, 150), (5, 75)):
            self.tbl.setColumnWidth(col, w)
        self.tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.tbl, 1)

        self._rebuild_groups()

    def _on_tab_changed(self, _):
        self._rebuild_groups()
        self.refresh()

    def _rebuild_groups(self):
        tab = self.cmb_tab.currentText()
        grps = sorted({a["group"] for a in self.eng.animations if (tab == "全部大类" or a["tab"] == tab) and a["group"]})
        self.cmb_grp.blockSignals(True)
        self.cmb_grp.clear()
        self.cmb_grp.addItems(["全部细分"] + grps)
        self.cmb_grp.blockSignals(False)

    def refresh(self):
        vec = self.planner.active_vec_for_tables()
        h = self.planner.current_height()
        kw = self.ed_search.text().strip().lower()
        tab = self.cmb_tab.currentText()
        grp = self.cmb_grp.currentText()
        only = self.chk_only.isChecked()

        all_ev = self.eng.evaluate_animations(vec, h)
        rows = []
        for a in all_ev:
            if tab != "全部大类" and a["tab"] != tab:
                continue
            if grp != "全部细分" and a["group"] != grp:
                continue
            if only and not a["unlocked"]:
                continue
            if kw and kw not in a["name"].lower() and kw not in a["group"].lower():
                continue
            rows.append(a)

        # 避免一次性渲染 2914 行造成卡顿：上限显示前 400 条并提示可按关键词/类型缩小范围
        shown = rows[:400]
        extra_tip = "（列表过多，仅显示前 400 条，可用搜索或细分类型精准筛选）" if len(rows) > 400 else ""
        self.lbl_info.setText(
            f"匹配 {len(rows)} / {len(all_ev)} 个 NBA 2K27 官方动作包（身高 {inches_to_dual(h)}）{extra_tip}"
        )
        self.tbl.setUpdatesEnabled(False)
        self.tbl.setRowCount(len(shown))
        for r, a in enumerate(shown):
            sep = " 或 " if a["op"] == "OR" else " + "
            req_txt = sep.join(f"{ATTR_CN[ATTR_KEYS[i]]} {mn}" for i, mn in a["reqs"]) if a["reqs"] else "无属性门槛"
            sz_txt = SIZE_CN.get(a["allowed_sizes"], a["allowed_sizes"])
            status = "可装备" if a["unlocked"] else ("体型不符" if not a["height_ok"] else "属性不足")
            vals = [a["name"], a["tab"], a["group"], sz_txt, req_txt, status]
            for c, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                it.setTextAlignment(QtCore.Qt.AlignCenter if c > 0 else QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft)
                if c == 5:
                    it.setForeground(QtGui.QColor("#22c55e" if a["unlocked"] else "#64748b"))
                self.tbl.setItem(r, c, it)
        self.tbl.setUpdatesEnabled(True)


# ---------------------------------------------------------------- 页面：我的建模方案
class MyBuildsPage(QtWidgets.QWidget):
    loadBuildRequested = QtCore.Signal(str, dict)

    def __init__(self, build_store):
        super().__init__()
        self.store = build_store
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        bar = QtWidgets.QHBoxLayout()
        lbl = QtWidgets.QLabel("我的建模方案（保存在 builds.json）")
        lbl.setProperty("class", "CardTitle")
        btn_load = QtWidgets.QPushButton("载入到建模器")
        btn_load.setProperty("class", "Primary")
        btn_ren = QtWidgets.QPushButton("重命名")
        btn_exp = QtWidgets.QPushButton("导出 JSON")
        btn_imp = QtWidgets.QPushButton("导入 JSON")
        btn_del = QtWidgets.QPushButton("删除")
        btn_del.setProperty("class", "Danger")

        btn_load.clicked.connect(self._on_load)
        btn_ren.clicked.connect(self._on_rename)
        btn_exp.clicked.connect(self._on_export)
        btn_imp.clicked.connect(self._on_import)
        btn_del.clicked.connect(self._on_delete)

        bar.addWidget(lbl)
        bar.addStretch()
        bar.addWidget(btn_load)
        bar.addWidget(btn_ren)
        bar.addWidget(btn_exp)
        bar.addWidget(btn_imp)
        bar.addWidget(btn_del)
        lay.addLayout(bar)

        self.tbl = QtWidgets.QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["方案名称", "位置 / 体型", "破冒数", "模型总评", "可达徽章", "更新时间"])
        self.tbl.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.tbl.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tbl.doubleClicked.connect(self._on_load)
        lay.addWidget(self.tbl, 1)

    def refresh(self):
        names = self.store.names()
        self.tbl.setRowCount(len(names))
        for r, n in enumerate(names):
            b = self.store.builds[n]
            body = f"{b.get('pos', 'ANY')} {inches_to_dual(b.get('height', 79))} · {lb_to_dual(b.get('weight', 215))}"
            vals = [
                n, body,
                f"{b.get('used_breakers', b.get('reg_breakers', 0))} 个",
                f"{b.get('ovr', 99.0):.3f}",
                f"{b.get('badges_count', '-')} 枚",
                b.get("updated", ""),
            ]
            for c, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                it.setTextAlignment(QtCore.Qt.AlignCenter)
                self.tbl.setItem(r, c, it)

    def _selected_name(self):
        row = self.tbl.currentRow()
        names = self.store.names()
        return names[row] if 0 <= row < len(names) else None

    def _on_load(self):
        n = self._selected_name()
        if n:
            self.loadBuildRequested.emit(n, self.store.builds[n])

    def _on_rename(self):
        n = self._selected_name()
        if not n:
            return
        new, ok = QtWidgets.QInputDialog.getText(self, "重命名", "新方案名：", text=n)
        if ok and new.strip():
            if not self.store.rename(n, new.strip()):
                QtWidgets.QMessageBox.warning(self, "失败", "名字为空或已存在。")
            else:
                self.refresh()

    def _on_delete(self):
        n = self._selected_name()
        if not n:
            return
        if QtWidgets.QMessageBox.question(self, "确认删除", f"确定删除方案“{n}”吗？") == QtWidgets.QMessageBox.Yes:
            self.store.delete(n)
            self.refresh()

    def _on_export(self):
        n = self._selected_name()
        if not n:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "导出建模方案", f"{n}.json", "JSON (*.json)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            json.dump({n: self.store.builds[n]}, f, ensure_ascii=False, indent=2)
        QtWidgets.QMessageBox.information(self, "已导出", f"方案已导出至：{path}")

    def _on_import(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "导入建模方案", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "targets" in data:
                name = os.path.splitext(os.path.basename(path))[0]
                self.store.upsert(name, data)
            elif isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, dict) and "targets" in v:
                        self.store.upsert(k, v)
            self.refresh()
            QtWidgets.QMessageBox.information(self, "已导入", "建模方案导入成功！")
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "导入失败", str(e))
