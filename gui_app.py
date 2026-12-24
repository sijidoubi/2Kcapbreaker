# -*- coding: utf-8 -*-
"""
投篮节奏提示器 v3.0 — Qt 桌面图形界面
- 只读取手柄状态并播放提示音，不代按、不读屏、不修改游戏
"""
import os
import sys
import time
import math
import random
import ctypes
from datetime import datetime

from PySide6 import QtCore, QtGui, QtWidgets

from core import (
    APP_NAME, VERSION, CONFIG_PATH, PROFILES_PATH, BUILDS_PATH, RECORD_DIR,
    XNAMES, Config, Beeper, Timing, make_pad, trigger_name, is_down, combo_down,
)
from profiles import ProfileStore
from build_planner import BuildStore
from build_ui import BuildPlannerPage, BadgeTablePage, AnimTablePage, MyBuildsPage
import license_mgr as licmgr


# ---------------------------------------------------------------- 深色主题样式
DARK_QSS = """
QMainWindow, QWidget {
    background-color: #12151c;
    color: #e6eaf2;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}
QToolTip {
    background-color: #161e2e;
    color: #f1f5f9;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 12px;
}
#HeaderBar {
    background-color: #181c26;
    border-bottom: 1px solid #262c3a;
}
#Sidebar {
    background-color: #161a23;
    border-right: 1px solid #262c3a;
}
QPushButton.NavBtn {
    text-align: left;
    padding: 11px 16px;
    border: none;
    border-radius: 8px;
    background-color: transparent;
    color: #9aa4b8;
    font-size: 14px;
    font-weight: 500;
}
QPushButton.NavBtn:hover {
    background-color: #202636;
    color: #ffffff;
}
QPushButton.NavBtn[active="true"] {
    background-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
}
QFrame.Card {
    background-color: #1a1f2b;
    border: 1px solid #272e3f;
    border-radius: 12px;
}
QLabel.Muted {
    color: #8b95a8;
}
QLabel.CardTitle {
    font-size: 15px;
    font-weight: 600;
    color: #f1f5f9;
}
QPushButton {
    background-color: #262d3d;
    border: 1px solid #353e54;
    border-radius: 8px;
    padding: 7px 14px;
    color: #e6eaf2;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #313a4f;
    border-color: #475370;
}
QPushButton:pressed {
    background-color: #1f2533;
}
QPushButton:disabled {
    background-color: #1b202b;
    color: #5c6578;
    border-color: #252b38;
}
QPushButton.Primary {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
    font-weight: 600;
}
QPushButton.Primary:hover {
    background-color: #1d4ed8;
}
QPushButton.Success {
    background-color: #16a34a;
    border-color: #22c55e;
    color: #ffffff;
    font-weight: 600;
}
QPushButton.Success:hover {
    background-color: #15803d;
}
QPushButton.Danger {
    background-color: #dc2626;
    border-color: #ef4444;
    color: #ffffff;
    font-weight: 600;
}
QPushButton.Danger:hover {
    background-color: #b91c1c;
}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {
    background-color: #12151c;
    border: 1px solid #30384b;
    border-radius: 6px;
    padding: 6px 10px;
    color: #e6eaf2;
}
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {
    border-color: #3b82f6;
}
QTableWidget {
    background-color: #141821;
    border: 1px solid #272e3f;
    border-radius: 8px;
    gridline-color: #232938;
    selection-background-color: #2563eb;
}
QHeaderView::section {
    background-color: #1d2230;
    color: #9aa4b8;
    padding: 6px 10px;
    border: none;
    border-bottom: 1px solid #2a3142;
    font-weight: 600;
}
QProgressBar {
    background-color: #12151c;
    border: 1px solid #2d3548;
    border-radius: 8px;
    text-align: center;
    color: #e6eaf2;
    font-weight: 600;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 7px;
}
QScrollBar:vertical {
    background: #141821;
    width: 8px;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #333c52;
    border-radius: 4px;
}
"""


# ---------------------------------------------------------------- 后台手柄轮询线程
class PadWorker(QtCore.QThread):
    connectionChanged = QtCore.Signal(bool, str)
    holdProgress = QtCore.Signal(float)          # ms while held
    shotFinished = QtCore.Signal(float)          # held ms
    comboTriggered = QtCore.Signal(int)          # +1 / -1
    detectKeys = QtCore.Signal(list)             # list of pressed names/ids
    reactionState = QtCore.Signal(str, float)    # phase, ms

    def __init__(self, cfg, timing, beeper):
        super().__init__()
        self.cfg = cfg
        self.timing = timing
        self.beeper = beeper
        self._lock = QtCore.QMutex()
        self._running = True
        self._mode = "practice"  # idle / practice / measure / reaction / detect
        self._paused = False
        self._pad = None
        self._rebuild_pad = True

        # reaction test state
        self._rt_active = False

    def set_mode(self, mode):
        with QtCore.QMutexLocker(self._lock):
            self._mode = mode
            if mode != "reaction":
                self._rt_active = False

    def set_paused(self, paused):
        with QtCore.QMutexLocker(self._lock):
            self._paused = paused

    def start_reaction_trial(self):
        with QtCore.QMutexLocker(self._lock):
            self._mode = "reaction"
            self._rt_active = True

    def stop_reaction(self):
        with QtCore.QMutexLocker(self._lock):
            self._rt_active = False

    def reload_pad(self):
        with QtCore.QMutexLocker(self._lock):
            self._rebuild_pad = True

    def stop(self):
        self._running = False
        self.wait(1500)

    def run(self):
        winmm = ctypes.WinDLL("winmm")
        winmm.timeBeginPeriod(1)
        last_conn = None
        last_desc = ""
        pressed = fired = False
        t0 = 0.0
        last_prog = 0.0
        combo_prev = {"next": False, "prev": False}
        prev_detect = []

        # reaction sub-state: wait_press -> wait_wait -> wait_release -> cooldown
        rt_phase = "idle"
        rt_wait_until = 0.0
        rt_beep_at = 0.0

        try:
            while self._running:
                with QtCore.QMutexLocker(self._lock):
                    mode = self._mode
                    paused = self._paused
                    rt_active = self._rt_active
                    rebuild = self._rebuild_pad
                    self._rebuild_pad = False

                if rebuild or self._pad is None:
                    try:
                        self._pad = make_pad(self.cfg)
                    except Exception:
                        self._pad = None

                if self._pad is None:
                    if last_conn is not False:
                        last_conn = False
                        self.connectionChanged.emit(False, "手柄接口初始化失败")
                    time.sleep(0.25)
                    continue

                down = is_down(self._pad, self.cfg)
                if down is None:
                    if last_conn is not False:
                        last_conn = False
                        self.connectionChanged.emit(False, "未检测到手柄")
                    pressed = False
                    rt_phase = "idle"
                    time.sleep(0.15)
                    continue

                desc = self._pad.describe()
                if last_conn is not True or desc != last_desc:
                    last_conn = True
                    last_desc = desc
                    self.connectionChanged.emit(True, desc)

                now = time.perf_counter()

                # -------- 检测按键模式
                if mode == "detect":
                    if self.cfg.backend != "sdl":
                        cur = [n for n in XNAMES if self._pad.value(n) >= 0.5]
                    else:
                        js = self._pad.js
                        cur = [f"编号 {i}" for i in range(js.get_numbuttons()) if js.get_button(i)] if js else []
                    if cur != prev_detect:
                        prev_detect = cur
                        self.detectKeys.emit(cur)
                    time.sleep(0.01)
                    continue

                # -------- 反应时间测试模式
                if mode == "reaction":
                    if not rt_active:
                        rt_phase = "idle"
                        time.sleep(0.02)
                        continue
                    if rt_phase == "idle":
                        rt_phase = "wait_press"
                        self.reactionState.emit("wait_press", 0.0)
                    elif rt_phase == "wait_press":
                        if down:
                            rt_wait_until = now + random.uniform(1.5, 3.5)
                            rt_phase = "wait_beep"
                            self.reactionState.emit("wait_beep", 0.0)
                    elif rt_phase == "wait_beep":
                        if not down:
                            rt_phase = "wait_press"
                            self.reactionState.emit("early", 0.0)
                        elif now >= rt_wait_until:
                            self.beeper.play()
                            rt_beep_at = time.perf_counter()
                            rt_phase = "wait_release"
                            self.reactionState.emit("go", 0.0)
                    elif rt_phase == "wait_release":
                        if not down:
                            rt_ms = (now - rt_beep_at) * 1000.0
                            with QtCore.QMutexLocker(self._lock):
                                self._rt_active = False
                            rt_phase = "idle"
                            self.reactionState.emit("done", rt_ms)
                        elif now - rt_beep_at > 1.5:
                            with QtCore.QMutexLocker(self._lock):
                                self._rt_active = False
                            rt_phase = "idle"
                            self.reactionState.emit("timeout", 0.0)
                    time.sleep(0.001)
                    continue

                # -------- 练习 / 手动测绿窗模式
                if mode in ("practice", "measure") and not paused:
                    if self.cfg.backend != "sdl":
                        for tag, names, step in (
                            ("next", self.cfg.next_combo, 1),
                            ("prev", self.cfg.prev_combo, -1),
                        ):
                            c = combo_down(self._pad, names, self.cfg.threshold)
                            if c and not combo_prev[tag]:
                                self.comboTriggered.emit(step)
                            combo_prev[tag] = c

                    if down and not pressed:
                        pressed, fired, t0 = True, False, now
                        last_prog = now
                        self.holdProgress.emit(0.0)
                    elif pressed and down:
                        held_ms = (now - t0) * 1000.0
                        if not fired and held_ms >= self.timing.beep_at:
                            if mode == "practice" or self.cfg.beep_in_measure:
                                self.beeper.play()
                            fired = True
                        if now - last_prog >= 0.025:
                            last_prog = now
                            self.holdProgress.emit(held_ms)
                    elif pressed and not down:
                        pressed = False
                        held_ms = (now - t0) * 1000.0
                        self.holdProgress.emit(0.0)
                        if held_ms >= 80:
                            self.shotFinished.emit(held_ms)
                    time.sleep(0.001)
                else:
                    pressed = False
                    time.sleep(0.02)
        finally:
            winmm.timeEndPeriod(1)


# ---------------------------------------------------------------- 后台视频扫描线程
class VideoScanWorker(QtCore.QThread):
    progressText = QtCore.Signal(str)
    finishedData = QtCore.Signal(object, object, object)  # data, shots, res
    failed = QtCore.Signal(str)

    def __init__(self, path, roi, fps=None):
        super().__init__()
        self.path = path
        self.roi = roi
        self.fps = fps

    def run(self):
        try:
            import video_analyzer as va
            data, shots, res = va.analyze_file(self.path, self.roi, progress=self.progressText.emit,
                                               fps_override=self.fps)
            self.finishedData.emit(data, shots, res)
        except Exception as e:
            self.failed.emit(str(e))


# ---------------------------------------------------------------- 主窗口
class LicenseDialog(QtWidgets.QDialog):
    """离线一机一码激活弹窗（仅含公钥验签，未激活时阻止进入主界面）"""

    def __init__(self, initial_err="", parent=None):
        super().__init__(parent)
        self.license_info = None
        self.setWindowTitle(f"{APP_NAME} v{VERSION} — 离线激活")
        self.setFixedSize(560, 410)
        self.setModal(True)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)

        t = QtWidgets.QLabel("需要激活离线授权（一机一码）")
        t.setStyleSheet("font-size: 18px; font-weight: 700; color: #f8fafc;")
        lay.addWidget(t)

        desc = QtWidgets.QLabel(
            "本工具采用离线硬件绑定授权，每台电脑需要专属授权码：\n"
            "1. 点击下方「复制机器码」发给作者；\n"
            "2. 把作者回复的离线授权码（ST2K- 开头）粘贴到下方输入框；\n"
            "3. 点击「验证并激活」即可永久离线使用（换电脑需重新申请）。"
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #94a3b8; line-height: 1.5;")
        lay.addWidget(desc)

        mid = licmgr.get_machine_id()
        mid_card = QtWidgets.QFrame()
        mid_card.setProperty("class", "Card")
        ml = QtWidgets.QHBoxLayout(mid_card)
        ml.setContentsMargins(14, 10, 14, 10)
        ml.addWidget(QtWidgets.QLabel("本机机器码："))
        self.ed_mid = QtWidgets.QLineEdit(mid)
        self.ed_mid.setReadOnly(True)
        self.ed_mid.setStyleSheet(
            "font-family: Consolas, monospace; font-size: 16px; font-weight: 700; "
            "color: #f59e0b; background: #10131a; border: 1px solid #334155; padding: 6px 10px;"
        )
        btn_copy = QtWidgets.QPushButton("复制机器码")
        btn_copy.setProperty("class", "Primary")
        btn_copy.clicked.connect(self._copy_mid)
        ml.addWidget(self.ed_mid, 1)
        ml.addWidget(btn_copy)
        lay.addWidget(mid_card)

        lay.addWidget(QtWidgets.QLabel("粘贴离线授权码："))
        self.ed_token = QtWidgets.QPlainTextEdit()
        self.ed_token.setPlaceholderText("在此粘贴作者发给你的 ST2K-xxxxxxxx... 离线授权码")
        self.ed_token.setFixedHeight(86)
        self.ed_token.setStyleSheet(
            "font-family: Consolas, monospace; font-size: 12px; background: #10131a; "
            "border: 1px solid #334155; border-radius: 8px; padding: 8px; color: #e2e8f0;"
        )
        lay.addWidget(self.ed_token)

        self.lbl_err = QtWidgets.QLabel(initial_err or "")
        self.lbl_err.setWordWrap(True)
        self.lbl_err.setStyleSheet("color: #f87171; font-size: 12px;")
        lay.addWidget(self.lbl_err)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_exit = QtWidgets.QPushButton("退出")
        btn_exit.clicked.connect(self.reject)
        btn_act = QtWidgets.QPushButton("验证并激活")
        btn_act.setProperty("class", "Success")
        btn_act.setMinimumWidth(130)
        btn_act.clicked.connect(self._do_activate)
        btn_row.addWidget(btn_exit)
        btn_row.addWidget(btn_act)
        lay.addLayout(btn_row)

    def _copy_mid(self):
        QtWidgets.QApplication.clipboard().setText(self.ed_mid.text())
        self.lbl_err.setStyleSheet("color: #22c55e; font-size: 12px;")
        self.lbl_err.setText("✓ 已复制本机机器码，直接发给作者即可获取授权码。")

    def _do_activate(self):
        tok = self.ed_token.toPlainText().strip()
        if not tok:
            self.lbl_err.setStyleSheet("color: #f87171; font-size: 12px;")
            self.lbl_err.setText("请先粘贴离线授权码。")
            return
        ok, res = licmgr.verify_license_token(tok)
        if not ok:
            self.lbl_err.setStyleSheet("color: #f87171; font-size: 12px;")
            self.lbl_err.setText(f"激活失败：{res}")
            return
        try:
            licmgr.save_license_token(tok)
        except Exception as e:
            self.lbl_err.setStyleSheet("color: #f87171; font-size: 12px;")
            self.lbl_err.setText(f"写入授权文件失败：{e}")
            return
        self.license_info = res
        QtWidgets.QMessageBox.information(
            self,
            "激活成功",
            f"离线授权激活成功！\n\n授权备注：{res['note']}\n有效期：{res['expire']}\n绑定机器：{res['machine_id']}",
        )
        self.accept()


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, license_info=None):
        super().__init__()
        self.license_info = license_info or {}
        self.setWindowTitle(f"{APP_NAME} v{VERSION}")
        self.resize(1180, 740)
        self.setMinimumSize(980, 640)

        self.cfg = Config()
        self.store = ProfileStore(PROFILES_PATH)
        self.build_store = BuildStore(BUILDS_PATH)
        self.timing = Timing(self.cfg, self.store)
        self.beeper = Beeper(self.cfg.freq, self.cfg.length, self.cfg.volume)

        self.practice_diffs = []
        self.measure_greens = []
        self.measure_misses = []
        self.measure_pending = None
        self.measure_csv = None

        self.video_path = None
        self.video_info = None
        self.video_data = None
        self.video_shots = None
        self.video_res = None

        self.rt_results = []
        self.rt_running = False

        self._build_ui()
        self._refresh_profiles_ui()
        self._refresh_timing_ui()

        self.worker = PadWorker(self.cfg, self.timing, self.beeper)
        self.worker.connectionChanged.connect(self._on_pad_conn)
        self.worker.holdProgress.connect(self._on_hold_progress)
        self.worker.shotFinished.connect(self._on_shot_finished)
        self.worker.comboTriggered.connect(self._on_combo_switch)
        self.worker.detectKeys.connect(self._on_detect_keys)
        self.worker.reactionState.connect(self._on_reaction_state)
        self.worker.start()

        self._switch_page(0)

    # ------------------------------------------------------------ 构建界面
    def _build_ui(self):
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        vbox = QtWidgets.QVBoxLayout(root)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # 顶部状态栏
        header = QtWidgets.QFrame()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(58)
        hl = QtWidgets.QHBoxLayout(header)
        hl.setContentsMargins(18, 8, 18, 8)
        hl.setSpacing(14)

        title_lbl = QtWidgets.QLabel(f"{APP_NAME} v{VERSION}")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc;")
        sub_lbl = QtWidgets.QLabel("只提示 · 不代按 · 不读游戏")
        sub_lbl.setProperty("class", "Muted")

        self.lbl_pad_status = QtWidgets.QLabel("● 检测手柄中...")
        self.lbl_pad_status.setStyleSheet("color: #f59e0b; font-weight: 600;")

        hl.addWidget(title_lbl)
        hl.addWidget(sub_lbl)
        hl.addStretch()
        hl.addWidget(QtWidgets.QLabel("当前人物："))
        self.cmb_profile = QtWidgets.QComboBox()
        self.cmb_profile.setMinimumWidth(170)
        self.cmb_profile.currentIndexChanged.connect(self._on_header_profile_changed)
        hl.addWidget(self.cmb_profile)
        hl.addSpacing(10)
        hl.addWidget(self.lbl_pad_status)
        vbox.addWidget(header)

        # 主体：左侧导航 + 右侧堆栈页
        body = QtWidgets.QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        sidebar = QtWidgets.QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(185)
        sl = QtWidgets.QVBoxLayout(sidebar)
        sl.setContentsMargins(10, 14, 10, 14)
        sl.setSpacing(6)

        self.nav_btns = []
        nav_groups = [
            ("投篮节奏", [
                (0, "提示练习"),
                (1, "录像分析绿窗"),
                (2, "手动测绿窗"),
                (3, "人物配置管理"),
                (4, "反应时间测试"),
            ]),
            ("2K 建模规划", [
                (5, "自定义建模与破冒"),
                (6, "徽章门槛表"),
                (7, "动作包门槛表"),
                (8, "我的建模方案"),
            ]),
            ("系统", [
                (9, "设置与按键检测"),
            ]),
        ]
        for group_title, items in nav_groups:
            glbl = QtWidgets.QLabel(group_title)
            glbl.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 700; padding: 8px 10px 2px 10px;")
            sl.addWidget(glbl)
            for idx, text in items:
                btn = QtWidgets.QPushButton(text)
                btn.setProperty("class", "NavBtn")
                btn.setCursor(QtCore.Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
                sl.addWidget(btn)
                self.nav_btns.append(btn)

        sl.addStretch()
        lic_note = self.license_info.get("note", "")
        lic_exp = self.license_info.get("expire", "")
        lic_txt = f"已授权：{lic_note}\n({lic_exp})" if lic_note else f"本机码：{licmgr.get_machine_id()[:9]}..."
        lbl_lic = QtWidgets.QLabel(lic_txt)
        lbl_lic.setStyleSheet("color: #22c55e; font-size: 11px; padding: 4px 6px;")
        lbl_lic.setToolTip(f"本机机器码：{licmgr.get_machine_id()}")
        sl.addWidget(lbl_lic)

        hint = QtWidgets.QLabel("手柄切人物：\nBACK+RB / LB")
        hint.setProperty("class", "Muted")
        hint.setStyleSheet("font-size: 11px; padding: 6px;")
        sl.addWidget(hint)

        self.page_build_planner = BuildPlannerPage(self.build_store)
        self.page_badges = BadgeTablePage(self.page_build_planner)
        self.page_anims = AnimTablePage(self.page_build_planner)
        self.page_my_builds = MyBuildsPage(self.build_store)
        self.page_build_planner.buildSaved.connect(self.page_my_builds.refresh)
        self.page_my_builds.loadBuildRequested.connect(self._on_load_saved_build)

        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(self._build_practice_page())      # 0
        self.stack.addWidget(self._build_video_page())         # 1
        self.stack.addWidget(self._build_measure_page())       # 2
        self.stack.addWidget(self._build_profiles_page())      # 3
        self.stack.addWidget(self._build_reaction_page())      # 4
        self.stack.addWidget(self.page_build_planner)          # 5
        self.stack.addWidget(self.page_badges)                 # 6
        self.stack.addWidget(self.page_anims)                  # 7
        self.stack.addWidget(self.page_my_builds)              # 8
        self.stack.addWidget(self._build_settings_page())      # 9

        body.addWidget(sidebar)
        body.addWidget(self.stack, 1)
        vbox.addLayout(body, 1)

    @staticmethod
    def _card():
        f = QtWidgets.QFrame()
        f.setProperty("class", "Card")
        return f

    # ------------------------------------------------------------ 页面 0：提示练习
    def _build_practice_page(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(14)

        # 核心参数与实时条卡片
        hero = self._card()
        hl = QtWidgets.QVBoxLayout(hero)
        hl.setContentsMargins(20, 16, 20, 16)
        hl.setSpacing(12)

        top_row = QtWidgets.QHBoxLayout()
        self.lbl_p_profile = QtWidgets.QLabel("人物：未选人物（默认）")
        self.lbl_p_profile.setStyleSheet("font-size: 16px; font-weight: 700; color: #60a5fa;")
        self.lbl_p_window = QtWidgets.QLabel("绿窗：未测")
        self.lbl_p_window.setProperty("class", "Muted")
        self.btn_p_pause = QtWidgets.QPushButton("监听中（点击暂停）")
        self.btn_p_pause.setCheckable(True)
        self.btn_p_pause.setProperty("class", "Success")
        self.btn_p_pause.clicked.connect(self._toggle_practice_pause)
        top_row.addWidget(self.lbl_p_profile)
        top_row.addSpacing(12)
        top_row.addWidget(self.lbl_p_window)
        top_row.addStretch()
        top_row.addWidget(self.btn_p_pause)
        hl.addLayout(top_row)

        # 大数字行
        num_row = QtWidgets.QHBoxLayout()
        self.lbl_p_target = QtWidgets.QLabel("目标 500 ms")
        self.lbl_p_target.setStyleSheet("font-size: 28px; font-weight: 700; color: #f8fafc;")
        self.lbl_p_beep = QtWidgets.QLabel("提示音在第 400 ms 响（反应 100 ms）")
        self.lbl_p_beep.setStyleSheet("font-size: 14px; color: #94a3b8;")

        btn_m5 = QtWidgets.QPushButton("-5 ms")
        btn_m1 = QtWidgets.QPushButton("-1 ms")
        btn_p1 = QtWidgets.QPushButton("+1 ms")
        btn_p5 = QtWidgets.QPushButton("+5 ms")
        for b, d in ((btn_m5, -5), (btn_m1, -1), (btn_p1, 1), (btn_p5, 5)):
            b.clicked.connect(lambda _=False, step=d: self._adjust_target(step))

        num_row.addWidget(self.lbl_p_target)
        num_row.addSpacing(14)
        num_row.addWidget(self.lbl_p_beep)
        num_row.addStretch()
        num_row.addWidget(btn_m5)
        num_row.addWidget(btn_m1)
        num_row.addWidget(btn_p1)
        num_row.addWidget(btn_p5)
        hl.addLayout(num_row)

        # 实时按住进度条
        self.pb_hold = QtWidgets.QProgressBar()
        self.pb_hold.setFixedHeight(24)
        self.pb_hold.setRange(0, 800)
        self.pb_hold.setValue(0)
        self.pb_hold.setFormat("等待按住触发键...")
        hl.addWidget(self.pb_hold)

        # 上一球大字反馈
        self.lbl_last_shot = QtWidgets.QLabel("按住手柄触发键开始练习，听到提示音时争取同步松手")
        self.lbl_last_shot.setStyleSheet("font-size: 18px; font-weight: 600; color: #cbd5e1; padding: 4px 0;")
        hl.addWidget(self.lbl_last_shot)
        lay.addWidget(hero)

        # 统计行
        stats_card = self._card()
        stl = QtWidgets.QHBoxLayout(stats_card)
        stl.setContentsMargins(18, 12, 18, 12)
        self.lbl_p_stats = QtWidgets.QLabel("本次统计：暂无数据")
        self.lbl_p_stats.setStyleSheet("font-size: 14px;")
        btn_prev = QtWidgets.QPushButton("← 上一个人物")
        btn_next = QtWidgets.QPushButton("下一个人物 →")
        btn_clear = QtWidgets.QPushButton("清空统计")
        btn_prev.clicked.connect(lambda: self._on_combo_switch(-1))
        btn_next.clicked.connect(lambda: self._on_combo_switch(1))
        btn_clear.clicked.connect(self._clear_practice_stats)
        stl.addWidget(self.lbl_p_stats)
        stl.addStretch()
        stl.addWidget(btn_prev)
        stl.addWidget(btn_next)
        stl.addWidget(btn_clear)
        lay.addWidget(stats_card)

        # 历史记录表格
        self.tbl_practice = QtWidgets.QTableWidget(0, 5)
        self.tbl_practice.setHorizontalHeaderLabels(["次数", "按住时长", "偏差", "节奏判定", "是否在绿窗"])
        self.tbl_practice.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.tbl_practice.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.tbl_practice, 1)
        return w

    # ------------------------------------------------------------ 页面 1：录像分析绿窗
    def _build_video_page(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        top = self._card()
        tl = QtWidgets.QVBoxLayout(top)
        tl.setContentsMargins(18, 14, 18, 14)
        tl.setSpacing(8)
        t = QtWidgets.QLabel("录像分析绿窗（只分析本地录好的视频，不读游戏画面）")
        t.setProperty("class", "CardTitle")
        desc = QtWidgets.QLabel(
            "1. 录一段 60fps 的自由练习原地跳投视频（Win+Alt+R / NVIDIA / OBS，别用手机拍屏幕），投 15~30 球，故意有早有晚。\n"
            "2. 点【选择视频】，确认下方帧率（自动读取，可手动改），再点【框选投篮条并开始分析】。\n"
            "3. 结果 = 投篮条出现（按下 X）到完美绿点的毫秒数，分析完自动保存为人物并填到设置面板。"
        )
        desc.setProperty("class", "Muted")
        tl.addWidget(t)
        tl.addWidget(desc)

        row1 = QtWidgets.QHBoxLayout()
        self.btn_v_pick = QtWidgets.QPushButton("1. 选择视频...")
        self.btn_v_pick.setProperty("class", "Primary")
        self.btn_v_pick.clicked.connect(self._pick_video_file)
        self.lbl_v_file = QtWidgets.QLabel("未选择视频")
        self.lbl_v_file.setProperty("class", "Muted")
        row1.addWidget(self.btn_v_pick)
        row1.addWidget(self.lbl_v_file, 1)

        row2 = QtWidgets.QHBoxLayout()
        row2.addWidget(QtWidgets.QLabel("视频帧率："))
        self.sp_v_fps = QtWidgets.QDoubleSpinBox()
        self.sp_v_fps.setRange(10.0, 240.0)
        self.sp_v_fps.setDecimals(2)
        self.sp_v_fps.setSingleStep(1.0)
        self.sp_v_fps.setValue(60.0)
        self.sp_v_fps.setSuffix(" fps")
        self.lbl_v_fps_hint = QtWidgets.QLabel("")
        self.lbl_v_fps_hint.setWordWrap(True)
        self.sp_v_fps.valueChanged.connect(self._update_fps_hint)
        row2.addWidget(self.sp_v_fps)
        row2.addSpacing(8)
        row2.addWidget(self.lbl_v_fps_hint, 1)

        row3 = QtWidgets.QHBoxLayout()
        self.btn_v_run = QtWidgets.QPushButton("2. 框选投篮条并开始分析")
        self.btn_v_run.setProperty("class", "Success")
        self.btn_v_run.setEnabled(False)
        self.btn_v_run.clicked.connect(self._run_video_analysis)
        self.btn_v_review = QtWidgets.QPushButton("逐帧复核 / 标记完美点")
        self.btn_v_review.setEnabled(False)
        self.btn_v_review.clicked.connect(self._open_video_review)
        self.chk_v_auto = QtWidgets.QCheckBox("分析完自动保存为人物，并填到设置面板")
        self.chk_v_auto.setChecked(True)
        row3.addWidget(self.btn_v_run)
        row3.addWidget(self.btn_v_review)
        row3.addSpacing(10)
        row3.addWidget(self.chk_v_auto)
        row3.addStretch()

        self.lbl_v_status = QtWidgets.QLabel("未选择视频")
        self.lbl_v_status.setProperty("class", "Muted")
        tl.addLayout(row1)
        tl.addLayout(row2)
        tl.addLayout(row3)
        tl.addWidget(self.lbl_v_status)
        lay.addWidget(top)
        self._update_fps_hint()

        # 结果汇总 + 保存
        res_card = self._card()
        rl = QtWidgets.QHBoxLayout(res_card)
        rl.setContentsMargins(18, 12, 18, 12)
        self.lbl_v_result = QtWidgets.QLabel("分析结果将显示在这里")
        self.lbl_v_result.setStyleSheet("font-size: 14px; font-weight: 600;")
        self.lbl_v_result.setWordWrap(True)
        self.ed_v_name = QtWidgets.QLineEdit()
        self.ed_v_name.setPlaceholderText("输入人物名称（如：库里包）")
        self.ed_v_name.setMaximumWidth(200)
        self.btn_v_save = QtWidgets.QPushButton("保存为人物配置")
        self.btn_v_save.setProperty("class", "Success")
        self.btn_v_save.setEnabled(False)
        self.btn_v_save.clicked.connect(self._save_video_profile)
        rl.addWidget(self.lbl_v_result, 1)
        rl.addWidget(self.ed_v_name)
        rl.addWidget(self.btn_v_save)
        lay.addWidget(res_card)

        # 逐球表格
        self.tbl_video = QtWidgets.QTableWidget(0, 6)
        self.tbl_video.setHorizontalHeaderLabels(["球序号", "按住时长(ms)", "识别结果", "进入绿区(ms)", "离开绿区(ms)", "完美点(ms)"])
        self.tbl_video.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.tbl_video.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.tbl_video, 1)
        return w

    # ------------------------------------------------------------ 页面 2：手动测绿窗
    def _build_measure_page(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        top = self._card()
        tl = QtWidgets.QVBoxLayout(top)
        tl.setContentsMargins(18, 14, 18, 14)
        tl.setSpacing(10)
        t = QtWidgets.QLabel("手动测绿窗（边在游戏练习场投，边点 绿了 / 没绿）")
        t.setProperty("class", "CardTitle")
        self.lbl_m_pending = QtWidgets.QLabel("待标记的球：请先用触发键投一球")
        self.lbl_m_pending.setStyleSheet("font-size: 18px; font-weight: 700; color: #f8fafc;")

        br = QtWidgets.QHBoxLayout()
        self.btn_m_green = QtWidgets.QPushButton("绿了 (G)")
        self.btn_m_green.setProperty("class", "Success")
        self.btn_m_green.setMinimumHeight(42)
        self.btn_m_miss = QtWidgets.QPushButton("没绿 (X)")
        self.btn_m_miss.setProperty("class", "Danger")
        self.btn_m_miss.setMinimumHeight(42)
        btn_m_clear = QtWidgets.QPushButton("清空重测")
        self.btn_m_green.clicked.connect(lambda: self._mark_measure(True))
        self.btn_m_miss.clicked.connect(lambda: self._mark_measure(False))
        btn_m_clear.clicked.connect(self._clear_measure)
        br.addWidget(self.btn_m_green)
        br.addWidget(self.btn_m_miss)
        br.addStretch()
        br.addWidget(btn_m_clear)

        tl.addWidget(t)
        tl.addWidget(self.lbl_m_pending)
        tl.addLayout(br)
        lay.addWidget(top)

        save_card = self._card()
        sl = QtWidgets.QHBoxLayout(save_card)
        sl.setContentsMargins(18, 12, 18, 12)
        self.lbl_m_summary = QtWidgets.QLabel("绿球 0 个 / 没绿 0 个")
        self.ed_m_name = QtWidgets.QLineEdit()
        self.ed_m_name.setPlaceholderText("人物名称（留空则更新当前人物）")
        self.ed_m_name.setMaximumWidth(220)
        btn_m_save = QtWidgets.QPushButton("保存到人物配置")
        btn_m_save.setProperty("class", "Primary")
        btn_m_save.clicked.connect(self._save_measure_profile)
        sl.addWidget(self.lbl_m_summary, 1)
        sl.addWidget(self.ed_m_name)
        sl.addWidget(btn_m_save)
        lay.addWidget(save_card)

        self.tbl_measure = QtWidgets.QTableWidget(0, 3)
        self.tbl_measure.setHorizontalHeaderLabels(["球序号", "按住时长(ms)", "结果"])
        self.tbl_measure.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.tbl_measure.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.tbl_measure, 1)
        return w

    # ------------------------------------------------------------ 页面 3：人物配置管理
    def _build_profiles_page(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        bar = QtWidgets.QHBoxLayout()
        lbl = QtWidgets.QLabel("人物配置列表（保存在 profiles.json）")
        lbl.setProperty("class", "CardTitle")
        btn_add = QtWidgets.QPushButton("手动新建")
        btn_act = QtWidgets.QPushButton("设为当前")
        btn_act.setProperty("class", "Primary")
        btn_tgt = QtWidgets.QPushButton("改目标时间")
        btn_ren = QtWidgets.QPushButton("重命名")
        btn_del = QtWidgets.QPushButton("删除")
        btn_del.setProperty("class", "Danger")

        btn_add.clicked.connect(self._profile_add)
        btn_act.clicked.connect(self._profile_activate)
        btn_tgt.clicked.connect(self._profile_edit_target)
        btn_ren.clicked.connect(self._profile_rename)
        btn_del.clicked.connect(self._profile_delete)

        bar.addWidget(lbl)
        bar.addStretch()
        bar.addWidget(btn_add)
        bar.addWidget(btn_act)
        bar.addWidget(btn_tgt)
        bar.addWidget(btn_ren)
        bar.addWidget(btn_del)
        lay.addLayout(bar)

        self.tbl_profiles = QtWidgets.QTableWidget(0, 6)
        self.tbl_profiles.setHorizontalHeaderLabels(["当前", "人物名称", "绿窗范围(ms)", "目标时间(ms)", "测量方式", "更新时间"])
        self.tbl_profiles.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.tbl_profiles.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tbl_profiles.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tbl_profiles.doubleClicked.connect(self._profile_activate)
        lay.addWidget(self.tbl_profiles, 1)
        return w

    # ------------------------------------------------------------ 页面 4：反应时间测试
    def _build_reaction_page(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(14)

        card = self._card()
        cl = QtWidgets.QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(12)
        t = QtWidgets.QLabel("反应时间测试（包含你的耳机/音箱延迟）")
        t.setProperty("class", "CardTitle")
        d = QtWidgets.QLabel("戴上平时打游戏用的耳机再测。共 10 次：按住触发键不放，听到提示音后立刻松开。")
        d.setProperty("class", "Muted")

        self.lbl_rt_prompt = QtWidgets.QLabel("点击“开始测试”进行 10 次反应测试")
        self.lbl_rt_prompt.setAlignment(QtCore.Qt.AlignCenter)
        self.lbl_rt_prompt.setMinimumHeight(88)
        self.lbl_rt_prompt.setStyleSheet(
            "background-color: #12151c; border: 1px solid #2d3548; border-radius: 10px; "
            "font-size: 20px; font-weight: 700; color: #e2e8f0;"
        )

        self.pb_rt = QtWidgets.QProgressBar()
        self.pb_rt.setRange(0, 10)
        self.pb_rt.setValue(0)
        self.pb_rt.setFormat("进度 %v / 10")

        br = QtWidgets.QHBoxLayout()
        self.btn_rt_start = QtWidgets.QPushButton("开始 10 次测试")
        self.btn_rt_start.setProperty("class", "Primary")
        self.btn_rt_start.clicked.connect(self._toggle_rt_test)
        self.lbl_rt_summary = QtWidgets.QLabel("当前配置反应时间：100 ms")
        self.btn_rt_apply = QtWidgets.QPushButton("应用测试结果")
        self.btn_rt_apply.setProperty("class", "Success")
        self.btn_rt_apply.setEnabled(False)
        self.btn_rt_apply.clicked.connect(self._apply_rt_result)
        br.addWidget(self.btn_rt_start)
        br.addSpacing(12)
        br.addWidget(self.lbl_rt_summary, 1)
        br.addWidget(self.btn_rt_apply)

        cl.addWidget(t)
        cl.addWidget(d)
        cl.addWidget(self.lbl_rt_prompt)
        cl.addWidget(self.pb_rt)
        cl.addLayout(br)
        lay.addWidget(card)

        self.lst_rt = QtWidgets.QListWidget()
        self.lst_rt.setStyleSheet("background-color: #141821; border: 1px solid #272e3f; border-radius: 8px; padding: 6px;")
        lay.addWidget(self.lst_rt, 1)
        return w

    # ------------------------------------------------------------ 页面 5：设置与按键检测
    def _build_settings_page(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(14)

        form_card = self._card()
        fl = QtWidgets.QGridLayout(form_card)
        fl.setContentsMargins(20, 16, 20, 16)
        fl.setHorizontalSpacing(14)
        fl.setVerticalSpacing(10)

        self.cmb_s_backend = QtWidgets.QComboBox()
        self.cmb_s_backend.addItems(["xinput", "sdl"])
        self.sp_s_ctrl = QtWidgets.QSpinBox()
        self.sp_s_ctrl.setRange(0, 7)
        self.cmb_s_trigger = QtWidgets.QComboBox()
        self.cmb_s_trigger.addItems(XNAMES)
        self.sp_s_thresh = QtWidgets.QDoubleSpinBox()
        self.sp_s_thresh.setRange(0.1, 1.0)
        self.sp_s_thresh.setSingleStep(0.05)
        self.sp_s_sdlbtn = QtWidgets.QSpinBox()
        self.sp_s_sdlbtn.setRange(0, 32)

        self.sp_s_delay = QtWidgets.QSpinBox()
        self.sp_s_delay.setRange(50, 2000)
        self.sp_s_react = QtWidgets.QSpinBox()
        self.sp_s_react.setRange(0, 600)
        self.sp_s_offset = QtWidgets.QSpinBox()
        self.sp_s_offset.setRange(-300, 500)
        self.sp_s_tol = QtWidgets.QSpinBox()
        self.sp_s_tol.setRange(1, 100)

        self.ed_s_next = QtWidgets.QLineEdit()
        self.ed_s_prev = QtWidgets.QLineEdit()
        self.sp_s_freq = QtWidgets.QSpinBox()
        self.sp_s_freq.setRange(200, 5000)
        self.sp_s_len = QtWidgets.QSpinBox()
        self.sp_s_len.setRange(15, 300)
        self.sp_s_vol = QtWidgets.QDoubleSpinBox()
        self.sp_s_vol.setRange(0.0, 1.0)
        self.sp_s_vol.setSingleStep(0.1)
        self.chk_s_save = QtWidgets.QCheckBox("微调目标时间后自动保存")

        rows = [
            ("手柄接口", self.cmb_s_backend, "手柄序号", self.sp_s_ctrl),
            ("触发键(XInput)", self.cmb_s_trigger, "触发阈值", self.sp_s_thresh),
            ("SDL 按键编号", self.sp_s_sdlbtn, "默认目标(ms)", self.sp_s_delay),
            ("反应时间(ms)", self.sp_s_react, "额外提前量(ms)", self.sp_s_offset),
            ("准度容差(ms)", self.sp_s_tol, "提示音频率(Hz)", self.sp_s_freq),
            ("提示音长度(ms)", self.sp_s_len, "提示音量(0~1)", self.sp_s_vol),
            ("下一个人物组合键", self.ed_s_next, "上一个人物组合键", self.ed_s_prev),
        ]
        for r, (l1, w1, l2, w2) in enumerate(rows):
            fl.addWidget(QtWidgets.QLabel(l1), r, 0)
            fl.addWidget(w1, r, 1)
            fl.addWidget(QtWidgets.QLabel(l2), r, 2)
            fl.addWidget(w2, r, 3)
        fl.addWidget(self.chk_s_save, len(rows), 0, 1, 2)

        br = QtWidgets.QHBoxLayout()
        btn_save = QtWidgets.QPushButton("保存并应用设置")
        btn_save.setProperty("class", "Primary")
        btn_test_beep = QtWidgets.QPushButton("试听提示音")
        btn_open_ini = QtWidgets.QPushButton("打开 config.ini")
        btn_save.clicked.connect(self._save_settings)
        btn_test_beep.clicked.connect(self._test_sound)
        btn_open_ini.clicked.connect(lambda: os.startfile(CONFIG_PATH))
        br.addWidget(btn_save)
        br.addWidget(btn_test_beep)
        br.addWidget(btn_open_ini)
        br.addStretch()
        fl.addLayout(br, len(rows) + 1, 0, 1, 4)
        lay.addWidget(form_card)

        # 实时按键检测卡片
        det_card = self._card()
        dl = QtWidgets.QVBoxLayout(det_card)
        dl.setContentsMargins(20, 14, 20, 14)
        dt = QtWidgets.QLabel("实时按键检测（切换到此页面时自动开启，按手柄任意键查看名称）")
        dt.setProperty("class", "CardTitle")
        self.lbl_detect = QtWidgets.QLabel("等待手柄按键...")
        self.lbl_detect.setStyleSheet("font-size: 16px; font-weight: 700; color: #60a5fa; padding: 8px 0;")
        dl.addWidget(dt)
        dl.addWidget(self.lbl_detect)
        lay.addWidget(det_card)
        lay.addStretch()

        self._load_settings_to_form()
        return w

    def _on_load_saved_build(self, name, payload):
        self.page_build_planner.load_payload(payload, build_name=name)
        self.page_build_planner.run_solver()
        self._switch_page(5)

    # ------------------------------------------------------------ 导航与同步
    def _switch_page(self, idx):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.nav_btns):
            b.setProperty("active", "true" if i == idx else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        mode_map = {0: "practice", 2: "measure", 4: "reaction", 9: "detect"}
        self.worker.set_mode(mode_map.get(idx, "idle"))
        if idx == 9:
            self._load_settings_to_form()
        elif idx == 4:
            self.lbl_rt_summary.setText(f"当前配置反应时间：{self.cfg.reaction} ms")
        elif idx == 6:
            self.page_badges.refresh()
        elif idx == 7:
            self.page_anims.refresh()
        elif idx == 8:
            self.page_my_builds.refresh()

    def _refresh_profiles_ui(self):
        self.cmb_profile.blockSignals(True)
        self.cmb_profile.clear()
        names = self.store.names()
        if not names:
            self.cmb_profile.addItem("（未选人物，用默认值）")
        else:
            for n in names:
                self.cmb_profile.addItem(n)
            idx = self.store.index_of(self.store.active)
            if idx >= 0:
                self.cmb_profile.setCurrentIndex(idx)
        self.cmb_profile.blockSignals(False)

        # 刷新人物表
        self.tbl_profiles.setRowCount(len(names))
        for r, n in enumerate(names):
            p = self.store.profiles[n]
            vals = [
                "★" if n == self.store.active else "",
                n,
                f"{p['green_lo']} ~ {p['green_hi']}",
                str(p["target"]),
                p.get("method", ""),
                p.get("updated", ""),
            ]
            for c, v in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(v)
                item.setTextAlignment(QtCore.Qt.AlignCenter)
                self.tbl_profiles.setItem(r, c, item)

    def _refresh_timing_ui(self):
        t = self.timing
        w = t.window()
        self.lbl_p_profile.setText(f"人物：{t.name}")
        self.lbl_p_window.setText(f"绿窗：{w[0]} ~ {w[1]} ms" if w else "绿窗：未测")
        self.lbl_p_target.setText(f"目标 {t.target} ms")
        extra = f" + 额外提前 {self.cfg.offset} ms" if self.cfg.offset else ""
        self.lbl_p_beep.setText(f"提示音在第 {t.beep_at} ms 响（反应 {self.cfg.reaction} ms{extra}）")
        self.pb_hold.setRange(0, max(300, int(t.target * 1.4)))

    # ------------------------------------------------------------ 信号处理
    def _on_pad_conn(self, ok, desc):
        if ok:
            self.lbl_pad_status.setText(f"● 已连接：{desc}")
            self.lbl_pad_status.setStyleSheet("color: #22c55e; font-weight: 600;")
        else:
            self.lbl_pad_status.setText(f"● {desc}")
            self.lbl_pad_status.setStyleSheet("color: #ef4444; font-weight: 600;")

    def _on_header_profile_changed(self, idx):
        names = self.store.names()
        if 0 <= idx < len(names):
            self.store.activate(names[idx])
            self._refresh_profiles_ui()
            self._refresh_timing_ui()

    def _on_combo_switch(self, step):
        if not self.store.names():
            return
        self.store.cycle(step)
        idx = self.store.index_of(self.store.active) + 1
        self.beeper.play_count(min(idx, 8))
        self._refresh_profiles_ui()
        self._refresh_timing_ui()

    def _toggle_practice_pause(self, checked):
        self.worker.set_paused(checked)
        if checked:
            self.btn_p_pause.setText("已暂停（点击恢复）")
            self.btn_p_pause.setProperty("class", "")
        else:
            self.btn_p_pause.setText("监听中（点击暂停）")
            self.btn_p_pause.setProperty("class", "Success")
        self.btn_p_pause.style().unpolish(self.btn_p_pause)
        self.btn_p_pause.style().polish(self.btn_p_pause)

    def _adjust_target(self, step):
        self.timing.set_target(self.timing.target + step)
        self._refresh_profiles_ui()
        self._refresh_timing_ui()

    def _on_hold_progress(self, ms):
        if ms <= 0:
            self.pb_hold.setValue(0)
            self.pb_hold.setFormat("等待按住触发键...")
        else:
            self.pb_hold.setValue(min(self.pb_hold.maximum(), int(ms)))
            self.pb_hold.setFormat(f"按住中：{ms:.0f} ms")

    def _on_shot_finished(self, held_ms):
        idx = self.stack.currentIndex()
        if idx == 2:
            self.measure_pending = held_ms
            self.lbl_m_pending.setText(f"待标记的球：按住了 {held_ms:.0f} ms —— 请点击 绿了(G) 或 没绿(X)")
            return
        if idx != 0:
            return
        target = self.timing.target
        diff = held_ms - target
        self.practice_diffs.append(diff)
        tol = self.cfg.tolerance
        tag = "准" if abs(diff) <= tol else ("晚" if diff > 0 else "早")
        w = self.timing.window()
        in_win = "-"
        if w:
            in_win = "绿窗内" if w[0] <= held_ms <= w[1] else "绿窗外"

        color = "#22c55e" if tag == "准" else ("#38bdf8" if tag == "早" else "#f97316")
        self.lbl_last_shot.setText(
            f"上一球：{held_ms:.0f} ms  |  偏差 {diff:+.0f} ms [{tag}]"
            + (f"  |  {in_win}" if w else "")
        )
        self.lbl_last_shot.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {color}; padding: 4px 0;")

        row = 0
        self.tbl_practice.insertRow(row)
        vals = [str(len(self.practice_diffs)), f"{held_ms:.0f} ms", f"{diff:+.0f} ms", tag, in_win]
        for c, v in enumerate(vals):
            it = QtWidgets.QTableWidgetItem(v)
            it.setTextAlignment(QtCore.Qt.AlignCenter)
            if c == 3:
                it.setForeground(QtGui.QColor(color))
            self.tbl_practice.setItem(row, c, it)

        n = len(self.practice_diffs)
        avg = sum(self.practice_diffs) / n
        last10 = self.practice_diffs[-10:]
        avg10 = sum(last10) / len(last10)
        sd = math.sqrt(sum((x - avg) ** 2 for x in self.practice_diffs) / n)
        ok = sum(1 for x in self.practice_diffs if abs(x) <= tol)
        self.lbl_p_stats.setText(
            f"共 {n} 次 | 准 {ok} 次 ({ok * 100 / n:.0f}%) | 近10次平均 {avg10:+.0f} ms | 全部平均 {avg:+.0f} ms | 波动 ±{sd:.0f} ms"
        )

    def _clear_practice_stats(self):
        self.practice_diffs.clear()
        self.tbl_practice.setRowCount(0)
        self.lbl_p_stats.setText("本次统计：暂无数据")
        self.lbl_last_shot.setText("已清空，按住手柄触发键继续练习")
        self.lbl_last_shot.setStyleSheet("font-size: 18px; font-weight: 600; color: #cbd5e1; padding: 4px 0;")

    # ------------------------------------------------------------ 录像分析
    def _update_fps_hint(self, *_):
        fps = self.sp_v_fps.value()
        ms = 1000.0 / fps
        txt = f"每帧 {ms:.1f} ms，结果精度约 ±{ms:.0f} ms。毫秒数 = 帧数 × {ms:.2f}。"
        warn = abs(fps - 60) > 2
        if warn:
            txt += " 不是 60fps：请确认这是视频的真实帧率（填错会让所有毫秒数等比例出错），建议用 60fps 重录。"
        self.lbl_v_fps_hint.setText(txt)
        self.lbl_v_fps_hint.setStyleSheet("color: #f59e0b;" if warn else "color: #8b95a8;")

    def _set_video_idle(self):
        self.btn_v_pick.setEnabled(True)
        self.btn_v_run.setEnabled(bool(self.video_path))
        self.sp_v_fps.setEnabled(True)

    def _pick_video_file(self):
        import video_analyzer as va
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "选择投篮录像", "", "视频文件 (*.mp4 *.mkv *.mov *.avi *.flv *.webm *.wmv);;所有文件 (*.*)"
        )
        if not path:
            return
        info = va.probe_video(path)
        if info is None:
            QtWidgets.QMessageBox.warning(self, "打不开视频", "这个视频文件无法读取，请换成 mp4 格式再试。")
            return
        self.video_path, self.video_info = path, info
        self.video_data = self.video_shots = self.video_res = None
        self.tbl_video.setRowCount(0)
        self.btn_v_review.setEnabled(False)
        self.btn_v_save.setEnabled(False)
        self.lbl_v_result.setText("分析结果将显示在这里")
        fps = info["fps"] if 1 < info["fps"] < 1000 else 60.0
        self.sp_v_fps.setValue(round(fps, 2))
        dur = info["frames"] / fps if info["frames"] > 0 else 0
        self.lbl_v_file.setText(
            f"{os.path.basename(path)} | {info['w']}x{info['h']} | 读到帧率 {info['fps']:.2f} fps | 约 {dur:.1f} 秒"
        )
        self.ed_v_name.setText(os.path.splitext(os.path.basename(path))[0])
        self.lbl_v_status.setText("请确认帧率是否正确，然后点“2. 框选投篮条并开始分析”")
        self._set_video_idle()

    def _run_video_analysis(self):
        import video_analyzer as va
        path = self.video_path
        if not path:
            return
        fps = self.sp_v_fps.value()
        cap, tmp = va.open_capture(path)
        if cap is None:
            QtWidgets.QMessageBox.warning(self, "打不开视频", "这个视频文件无法读取，请换成 mp4 格式再试。")
            return
        try:
            n = int(cap.get(va.cv2.CAP_PROP_FRAME_COUNT) or int(fps * va.MAX_SECONDS))
            roi = va.pick_roi(cap, n, fps)
        finally:
            cap.release()
            va.cv2.destroyAllWindows()
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        if roi is None:
            self.lbl_v_status.setText("已取消框选")
            return

        self.btn_v_pick.setEnabled(False)
        self.btn_v_run.setEnabled(False)
        self.btn_v_review.setEnabled(False)
        self.btn_v_save.setEnabled(False)
        self.sp_v_fps.setEnabled(False)
        self.lbl_v_status.setText(f"正在按 {fps:.2f} fps 扫描分析视频，请稍候...")

        self._vscan = VideoScanWorker(path, roi, fps)
        self._vscan.progressText.connect(self.lbl_v_status.setText)
        self._vscan.finishedData.connect(self._on_video_done)
        self._vscan.failed.connect(self._on_video_failed)
        self._vscan.start()

    def _on_video_failed(self, err):
        self._set_video_idle()
        self.lbl_v_status.setText(f"分析出错：{err}")
        QtWidgets.QMessageBox.warning(self, "分析失败", err)

    def _on_video_done(self, data, shots, res):
        self._set_video_idle()
        self.video_data, self.video_shots, self.video_res = data, shots, res
        self._render_video_table()
        if shots:
            self.btn_v_review.setEnabled(True)
        if res and res.get("method") and self.chk_v_auto.isChecked():
            self._apply_video_result(silent=True)

    def _render_video_table(self):
        import video_analyzer as va
        data, shots, res = self.video_data, self.video_shots, self.video_res
        self.tbl_video.setRowCount(len(shots))
        for i, sh in enumerate(shots):
            def fmt(f):
                return "-" if f is None else f"{va._ms(data, sh, f):.0f}"
            rt = {True: "绿", False: "没绿", None: "?"}[sh["green"]]
            if sh["skip"]:
                rt += " (已跳过)"
            vals = [str(i + 1), fmt(sh["r"]), rt, fmt(sh["zin"]), fmt(sh["zout"]), fmt(sh.get("zp"))]
            for c, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                it.setTextAlignment(QtCore.Qt.AlignCenter)
                if c == 2:
                    it.setForeground(QtGui.QColor("#22c55e" if sh["green"] is True else "#f97316"))
                self.tbl_video.setItem(i, c, it)

        if res and res.get("method"):
            self.lbl_v_status.setText(f"识别到 {res['n_shots']} 球（绿 {res['n_green']} / 没绿 {res['n_miss']}）")
            fm = res["frame_ms"]
            win = "" if res["method"] == "perfect" else f" ｜ 绿窗 {res['lo']:.0f} ~ {res['hi']:.0f} ms"
            self.lbl_v_result.setText(
                f"按下 X → 完美点 ≈ {res['target']:.0f} ms（约 {res['target'] / fm:.1f} 帧 @ {res['fps']:.0f}fps）{win}"
            )
            self.btn_v_save.setEnabled(True)
        elif not shots:
            self.lbl_v_status.setText("没识别到投篮条：可能框选的位置不对，或投篮之间间隔太短，请重新框选再试")
            self.lbl_v_result.setText("没有识别结果")
            self.btn_v_save.setEnabled(False)
        else:
            self.lbl_v_status.setText(f"识别到 {len(shots)} 球，但没有算出完美点，可点“逐帧复核”手动标记（按 V 标完美点）")
            self.lbl_v_result.setText("尚未得出结果，请打开复核窗口标记")
            self.btn_v_save.setEnabled(False)

    def _open_video_review(self):
        if not self.video_data or not self.video_shots:
            return
        import video_analyzer as va
        va.review(self.video_data, self.video_shots)
        self.video_res = va.summarize(self.video_data, self.video_shots)
        self._render_video_table()
        if self.video_res.get("method") and self.chk_v_auto.isChecked():
            self._apply_video_result(silent=True)

    def _save_video_profile(self):
        self._apply_video_result(silent=False)

    def _apply_video_result(self, silent=False):
        """保存为人物配置，并把目标时间同步填到设置面板"""
        res = self.video_res
        if not res or not res.get("method"):
            return
        stem = os.path.splitext(os.path.basename(self.video_path or "未命名"))[0]
        name = self.ed_v_name.text().strip() or stem
        method_txt = {"zone": "录像-满条法", "stats": "录像-统计法", "perfect": "录像-完美点"}.get(res["method"], "录像")
        p = self.store.upsert(
            name, res["lo"], res["hi"], target=res["target"],
            method=method_txt, shots=res["n_shots"], fps=round(res["fps"]),
            source=os.path.basename(self.video_path or ""),
        )
        # 同步到设置面板（默认目标时间）并写入 config.ini
        self.cfg.delay = int(p["target"])
        self.cfg.save_value("timing", "delay_ms", self.cfg.delay, force=True)
        self._load_settings_to_form()
        self._refresh_profiles_ui()
        self._refresh_timing_ui()
        msg = f"已保存并应用“{name}”：目标 {p['target']} ms，绿窗 {p['green_lo']} ~ {p['green_hi']} ms，已填到设置面板"
        self.lbl_v_status.setText(msg)
        if not silent:
            QtWidgets.QMessageBox.information(self, "已保存", msg)

    # ------------------------------------------------------------ 手动测绿窗
    def keyPressEvent(self, event):
        if self.stack.currentIndex() == 2 and not self.ed_m_name.hasFocus():
            k = event.key()
            if k == QtCore.Qt.Key_G:
                self._mark_measure(True)
                return
            if k == QtCore.Qt.Key_X:
                self._mark_measure(False)
                return
        super().keyPressEvent(event)

    def _mark_measure(self, is_green):
        if self.measure_pending is None:
            return
        ms = self.measure_pending
        self.measure_pending = None
        (self.measure_greens if is_green else self.measure_misses).append(ms)
        row = self.tbl_measure.rowCount()
        self.tbl_measure.insertRow(row)
        for c, v in enumerate([str(row + 1), f"{ms:.0f}", "绿" if is_green else "没绿"]):
            it = QtWidgets.QTableWidgetItem(v)
            it.setTextAlignment(QtCore.Qt.AlignCenter)
            if c == 2:
                it.setForeground(QtGui.QColor("#22c55e" if is_green else "#ef4444"))
            self.tbl_measure.setItem(row, c, it)
        self.lbl_m_pending.setText("已标记，请投下一球")
        self._update_measure_summary()

    def _measure_window(self):
        if not self.measure_greens:
            return None
        g = sorted(self.measure_greens)
        lo, hi = g[0], g[-1]
        early = [m for m in self.measure_misses if m < lo]
        late = [m for m in self.measure_misses if m > hi]
        return ((max(early) + lo) / 2 if early else lo), ((min(late) + hi) / 2 if late else hi)

    def _update_measure_summary(self):
        w = self._measure_window()
        txt = f"绿球 {len(self.measure_greens)} 个 / 没绿 {len(self.measure_misses)} 个"
        if w:
            txt += f" | 绿窗 ≈ {w[0]:.0f} ~ {w[1]:.0f} ms（建议目标 {(w[0] + w[1]) / 2:.0f} ms）"
        self.lbl_m_summary.setText(txt)

    def _clear_measure(self):
        self.measure_greens.clear()
        self.measure_misses.clear()
        self.measure_pending = None
        self.tbl_measure.setRowCount(0)
        self.lbl_m_pending.setText("待标记的球：请先用触发键投一球")
        self._update_measure_summary()

    def _save_measure_profile(self):
        w = self._measure_window()
        if not w:
            QtWidgets.QMessageBox.information(self, "提示", "还没有标记任何绿球，无法计算绿窗。")
            return
        name = self.ed_m_name.text().strip() or self.store.active or f"手动测量_{datetime.now():%m%d_%H%M}"
        p = self.store.upsert(
            name, w[0], w[1], method="手动测量",
            shots=len(self.measure_greens) + len(self.measure_misses),
        )
        self._refresh_profiles_ui()
        self._refresh_timing_ui()
        QtWidgets.QMessageBox.information(
            self, "已保存",
            f"人物“{name}”已保存：绿窗 {p['green_lo']} ~ {p['green_hi']} ms，目标 {p['target']} ms"
        )

    # ------------------------------------------------------------ 人物配置管理
    def _selected_profile_name(self):
        row = self.tbl_profiles.currentRow()
        names = self.store.names()
        return names[row] if 0 <= row < len(names) else None

    def _profile_add(self):
        name, ok = QtWidgets.QInputDialog.getText(self, "新建人物配置", "人物名称：")
        if not ok or not name.strip():
            return
        name = name.strip()
        lo, ok1 = QtWidgets.QInputDialog.getInt(self, "绿窗下限", "绿窗开始 (ms)：", 480, 50, 2000)
        if not ok1:
            return
        hi, ok2 = QtWidgets.QInputDialog.getInt(self, "绿窗上限", "绿窗结束 (ms)：", max(lo + 20, 530), lo, 2500)
        if not ok2:
            return
        self.store.upsert(name, lo, hi, method="手动输入")
        self._refresh_profiles_ui()
        self._refresh_timing_ui()

    def _profile_activate(self):
        n = self._selected_profile_name()
        if n:
            self.store.activate(n)
            self._refresh_profiles_ui()
            self._refresh_timing_ui()

    def _profile_edit_target(self):
        n = self._selected_profile_name()
        if not n:
            return
        cur = self.store.profiles[n]["target"]
        v, ok = QtWidgets.QInputDialog.getInt(self, "修改目标时间", f"“{n}”的目标时间 (ms)：", cur, 50, 2500)
        if ok:
            self.store.set_target(v, n)
            self._refresh_profiles_ui()
            self._refresh_timing_ui()

    def _profile_rename(self):
        n = self._selected_profile_name()
        if not n:
            return
        new, ok = QtWidgets.QInputDialog.getText(self, "重命名", "新名字：", text=n)
        if ok and new.strip():
            if not self.store.rename(n, new.strip()):
                QtWidgets.QMessageBox.warning(self, "失败", "名字为空或已存在。")
            else:
                self._refresh_profiles_ui()
                self._refresh_timing_ui()

    def _profile_delete(self):
        n = self._selected_profile_name()
        if not n:
            return
        ans = QtWidgets.QMessageBox.question(self, "确认删除", f"确定删除人物配置“{n}”吗？")
        if ans == QtWidgets.QMessageBox.Yes:
            self.store.delete(n)
            self._refresh_profiles_ui()
            self._refresh_timing_ui()

    # ------------------------------------------------------------ 反应时间测试
    def _toggle_rt_test(self):
        if self.rt_running:
            self.rt_running = False
            self.worker.stop_reaction()
            self.btn_rt_start.setText("开始 10 次测试")
            self.lbl_rt_prompt.setText("测试已停止")
            return
        self.rt_results.clear()
        self.lst_rt.clear()
        self.pb_rt.setValue(0)
        self.btn_rt_apply.setEnabled(False)
        self.rt_running = True
        self.btn_rt_start.setText("停止测试")
        self.worker.start_reaction_trial()

    def _on_reaction_state(self, phase, ms):
        if not self.rt_running:
            return
        tname = trigger_name(self.cfg)
        if phase == "wait_press":
            self.lbl_rt_prompt.setText(f"第 {len(self.rt_results) + 1}/10 次：请按住 {tname} 不放...")
            self.lbl_rt_prompt.setStyleSheet(
                "background-color: #12151c; border: 1px solid #3b82f6; border-radius: 10px; "
                "font-size: 20px; font-weight: 700; color: #93c5fd;"
            )
        elif phase == "wait_beep":
            self.lbl_rt_prompt.setText("保持按住！等听到“嘀”一声立刻松开...")
            self.lbl_rt_prompt.setStyleSheet(
                "background-color: #1e293b; border: 1px solid #f59e0b; border-radius: 10px; "
                "font-size: 20px; font-weight: 700; color: #fcd34d;"
            )
        elif phase == "early":
            self.lbl_rt_prompt.setText("还没响就松手了！请重新按住...")
        elif phase == "go":
            self.lbl_rt_prompt.setText("松开！！")
            self.lbl_rt_prompt.setStyleSheet(
                "background-color: #14532d; border: 2px solid #22c55e; border-radius: 10px; "
                "font-size: 26px; font-weight: 700; color: #ffffff;"
            )
        elif phase == "timeout":
            self.lst_rt.addItem("超时未松手（不算，请重来）")
            self.worker.start_reaction_trial()
        elif phase == "done":
            if ms < 70:
                self.lst_rt.addItem(f"{ms:.0f} ms —— 太快（像在猜，不算）")
                self.worker.start_reaction_trial()
                return
            self.rt_results.append(ms)
            self.lst_rt.addItem(f"第 {len(self.rt_results)} 次：{ms:.0f} ms")
            self.pb_rt.setValue(len(self.rt_results))
            if len(self.rt_results) < 10:
                QtCore.QTimer.singleShot(350, self._next_rt_trial)
            else:
                self.rt_running = False
                self.btn_rt_start.setText("重新测试")
                s = sorted(self.rt_results)
                med = s[len(s) // 2] if len(s) % 2 else (s[len(s) // 2 - 1] + s[len(s) // 2]) / 2
                self._rt_median = int(round(med))
                self.lbl_rt_prompt.setText(f"测试完成！中位数 {self._rt_median} ms")
                self.lbl_rt_summary.setText(f"测得中位数：{self._rt_median} ms（当前设置 {self.cfg.reaction} ms）")
                self.btn_rt_apply.setEnabled(True)

    def _next_rt_trial(self):
        if self.rt_running:
            self.worker.start_reaction_trial()

    def _apply_rt_result(self):
        if hasattr(self, "_rt_median"):
            self.cfg.reaction = self._rt_median
            self.cfg.save_value("timing", "reaction_ms", self.cfg.reaction, force=True)
            self.lbl_rt_summary.setText(f"已保存反应时间：{self.cfg.reaction} ms")
            self._refresh_timing_ui()
            QtWidgets.QMessageBox.information(self, "已保存", f"反应时间已更新为 {self.cfg.reaction} ms")

    # ------------------------------------------------------------ 设置与检测
    def _load_settings_to_form(self):
        c = self.cfg
        self.cmb_s_backend.setCurrentText(c.backend)
        self.sp_s_ctrl.setValue(c.controller)
        self.cmb_s_trigger.setCurrentText(c.trigger)
        self.sp_s_thresh.setValue(c.threshold)
        self.sp_s_sdlbtn.setValue(c.sdl_button)
        self.sp_s_delay.setValue(c.delay)
        self.sp_s_react.setValue(c.reaction)
        self.sp_s_offset.setValue(c.offset)
        self.sp_s_tol.setValue(c.tolerance)
        self.ed_s_next.setText(c.next_combo_str)
        self.ed_s_prev.setText(c.prev_combo_str)
        self.sp_s_freq.setValue(c.freq)
        self.sp_s_len.setValue(c.length)
        self.sp_s_vol.setValue(c.volume)
        self.chk_s_save.setChecked(c.save_changes)

    def _save_settings(self):
        c = self.cfg
        c.backend = self.cmb_s_backend.currentText()
        c.controller = self.sp_s_ctrl.value()
        c.trigger = self.cmb_s_trigger.currentText()
        c.threshold = self.sp_s_thresh.value()
        c.sdl_button = self.sp_s_sdlbtn.value()
        c.delay = self.sp_s_delay.value()
        c.reaction = self.sp_s_react.value()
        c.offset = self.sp_s_offset.value()
        c.tolerance = self.sp_s_tol.value()
        c.next_combo_str = self.ed_s_next.text().strip().upper()
        c.prev_combo_str = self.ed_s_prev.text().strip().upper()
        c.next_combo = c._combo(c.next_combo_str)
        c.prev_combo = c._combo(c.prev_combo_str)
        c.freq = self.sp_s_freq.value()
        c.length = self.sp_s_len.value()
        c.volume = self.sp_s_vol.value()
        c.save_changes = self.chk_s_save.isChecked()
        c.save_all()
        self.beeper.rebuild(c.freq, c.length, c.volume)
        self.worker.reload_pad()
        self._refresh_timing_ui()
        QtWidgets.QMessageBox.information(self, "已保存", "设置已保存并生效！")

    def _test_sound(self):
        self.beeper.rebuild(self.sp_s_freq.value(), self.sp_s_len.value(), self.sp_s_vol.value())
        self.beeper.play()

    def _on_detect_keys(self, keys):
        if keys:
            self.lbl_detect.setText("当前按下：" + "  +  ".join(keys))
        else:
            self.lbl_detect.setText("等待手柄按键...")

    def closeEvent(self, event):
        self.worker.stop()
        super().closeEvent(event)


def main():
    if "--self-test" in sys.argv:
        cfg = Config()
        store = ProfileStore(PROFILES_PATH)
        beeper = Beeper(cfg.freq, cfg.length, cfg.volume)
        pad = make_pad(cfg)
        import video_analyzer  # noqa: F401
        print(f"GUI_SELF_TEST_OK qt=ok backend={cfg.backend} audio={'pygame' if beeper.snd else 'winsound'} "
              f"pad={pad.describe()} profiles={len(store.names())}")
        return
    if "--analyze-test" in sys.argv:
        import video_analyzer as va
        i = sys.argv.index("--analyze-test")
        roi = tuple(int(v) for v in sys.argv[i + 2].split(","))
        fps = float(sys.argv[i + 3]) if len(sys.argv) > i + 3 else None
        data, shots, res = va.analyze_file(sys.argv[i + 1], roi, fps_override=fps)
        print(f"ANALYZE_TEST shots={len(shots)} lo={res.get('lo', 0):.0f} hi={res.get('hi', 0):.0f} "
              f"target={res.get('target', 0):.0f}")
        return

    app = QtWidgets.QApplication(sys.argv)
    app.setStyleSheet(DARK_QSS)

    ok_lic, lic_res = licmgr.load_and_verify_local_license()
    if not ok_lic:
        dlg = LicenseDialog(initial_err=lic_res)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            sys.exit(0)
        lic_res = dlg.license_info or {}

    win = MainWindow(license_info=lic_res)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
