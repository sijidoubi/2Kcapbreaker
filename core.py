# -*- coding: utf-8 -*-
"""
投篮节奏提示器 核心模块
- 配置文件读写 (config.ini)
- 手柄读取 (XInput / SDL)
- 低延迟提示音 (pygame.mixer / winsound)
- 时间与绿窗计算 (Timing)
"""
import os
import sys
import re
import math
import time
import struct
import ctypes
import threading
import configparser
from ctypes import wintypes

os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"

APP_NAME = "投篮节奏提示器 · 2K工具箱"
VERSION = "6.3"


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


BASE = app_dir()
CONFIG_PATH = os.path.join(BASE, "config.ini")
PROFILES_PATH = os.path.join(BASE, "profiles.json")
BUILD_DATA_PATH = os.path.join(BASE, "build_data.json")
BUILDS_PATH = os.path.join(BASE, "builds.json")
RECORD_DIR = os.path.join(BASE, "records")

DEFAULT_CONFIG = """; ================= 投篮节奏提示器 配置文件 =================
; 可以在软件“设置”页面直接修改保存，也可以用记事本修改。
; 把本文件删掉再打开程序，会自动生成一份默认配置。

[input]
; 手柄接口：xinput = Xbox 手柄（推荐）；sdl = 其他手柄（PS 手柄等，用按键编号）
backend = xinput
; 第几个手柄，只接了一个就填 0
controller = 0
; 触发键（xinput 模式）：
;   按键：A B X Y LB RB LT RT BACK START LS RS UP DOWN LEFT RIGHT
;   摇杆：RS_DOWN RS_UP RS_LEFT RS_RIGHT LS_DOWN LS_UP LS_LEFT LS_RIGHT
;   用按键投篮填 X；用投篮摇杆（右摇杆往下拉）填 RS_DOWN
trigger = X
; 扳机 / 摇杆推到多少算“按下”（0.1 ~ 1.0）
threshold = 0.6
; sdl 模式下的按键编号
sdl_button = 2

[timing]
; 没有选人物配置时使用的目标时间（毫秒）
delay_ms = 500
; 反应时间（毫秒）：从听到提示音到手指松开需要的时间，提示音会提前这么多响
reaction_ms = 100
; 额外提前量（毫秒）：比如用蓝牙耳机时再加 100~200
offset_ms = 0
; 偏差在多少毫秒以内算“准”
tolerance_ms = 15
; 调整目标时间时是否自动保存（yes / no）
save_changes = yes

[profiles]
; 练习时用手柄组合键切换人物配置：按住第一个键，再按第二个键
next_combo = BACK+RB
prev_combo = BACK+LB

[sound]
; 提示音频率（Hz）
freq = 1600
; 提示音长度（毫秒）
length_ms = 50
; 音量（0 ~ 1）
volume = 0.7
; 测绿窗模式下是否也响提示音（yes / no）
beep_in_measure = no

[start]
mode = ask
"""


# ---------------------------------------------------------------- 手柄常量
XBUTTONS = {
    "UP": 0x0001, "DOWN": 0x0002, "LEFT": 0x0004, "RIGHT": 0x0008,
    "START": 0x0010, "BACK": 0x0020, "LS": 0x0040, "RS": 0x0080,
    "LB": 0x0100, "RB": 0x0200, "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000,
}
XANALOG = [
    "LT", "RT", "RS_DOWN", "RS_UP", "RS_LEFT", "RS_RIGHT",
    "LS_DOWN", "LS_UP", "LS_LEFT", "LS_RIGHT",
]
XNAMES = list(XBUTTONS) + XANALOG


# ---------------------------------------------------------------- 配置
class Config:
    def __init__(self, path=None):
        self.path = path or CONFIG_PATH
        self.load()

    def load(self):
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8-sig") as f:
                f.write(DEFAULT_CONFIG)
        cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
        cp.read_string(DEFAULT_CONFIG)
        cp.read(self.path, encoding="utf-8-sig")
        g = cp.get
        self.backend = g("input", "backend").strip().lower()
        self.controller = cp.getint("input", "controller")
        self.trigger = g("input", "trigger").strip().upper()
        self.threshold = min(1.0, max(0.05, cp.getfloat("input", "threshold")))
        self.sdl_button = cp.getint("input", "sdl_button")
        self.delay = max(50, cp.getint("timing", "delay_ms"))
        self.reaction = max(0, cp.getint("timing", "reaction_ms"))
        self.offset = cp.getint("timing", "offset_ms")
        self.tolerance = max(1, cp.getint("timing", "tolerance_ms"))
        self.save_changes = cp.getboolean("timing", "save_changes")
        self.next_combo_str = g("profiles", "next_combo").strip().upper()
        self.prev_combo_str = g("profiles", "prev_combo").strip().upper()
        self.next_combo = self._combo(self.next_combo_str)
        self.prev_combo = self._combo(self.prev_combo_str)
        self.freq = cp.getint("sound", "freq")
        self.length = cp.getint("sound", "length_ms")
        self.volume = min(1.0, max(0.0, cp.getfloat("sound", "volume")))
        self.beep_in_measure = cp.getboolean("sound", "beep_in_measure")
        self.mode = g("start", "mode").strip().lower()

    @staticmethod
    def _combo(text):
        names = [t.strip().upper() for t in text.split("+") if t.strip()]
        if any(n not in XNAMES for n in names):
            return []
        return names

    def save_value(self, section, key, value, force=False):
        if not (self.save_changes or force):
            return
        try:
            if not os.path.exists(self.path):
                with open(self.path, "w", encoding="utf-8-sig") as f:
                    f.write(DEFAULT_CONFIG)
            with open(self.path, "r", encoding="utf-8-sig") as f:
                text = f.read()
            pat = re.compile(rf"(?m)^(\s*{re.escape(key)}\s*=\s*)[^\r\n;#]*")
            if pat.search(text):
                text = pat.sub(lambda m: m.group(1) + str(value), text, count=1)
            else:
                sec = re.search(rf"(?m)^\[{re.escape(section)}\][ \t]*$", text)
                if sec:
                    text = text[:sec.end()] + f"\n{key} = {value}" + text[sec.end():]
                else:
                    text += f"\n[{section}]\n{key} = {value}\n"
            with open(self.path, "w", encoding="utf-8-sig") as f:
                f.write(text)
        except OSError:
            pass

    def save_all(self):
        pairs = [
            ("input", "backend", self.backend),
            ("input", "controller", self.controller),
            ("input", "trigger", self.trigger),
            ("input", "threshold", f"{self.threshold:.2f}"),
            ("input", "sdl_button", self.sdl_button),
            ("timing", "delay_ms", self.delay),
            ("timing", "reaction_ms", self.reaction),
            ("timing", "offset_ms", self.offset),
            ("timing", "tolerance_ms", self.tolerance),
            ("timing", "save_changes", "yes" if self.save_changes else "no"),
            ("profiles", "next_combo", self.next_combo_str),
            ("profiles", "prev_combo", self.prev_combo_str),
            ("sound", "freq", self.freq),
            ("sound", "length_ms", self.length),
            ("sound", "volume", f"{self.volume:.2f}"),
            ("sound", "beep_in_measure", "yes" if self.beep_in_measure else "no"),
        ]
        for sec, k, v in pairs:
            self.save_value(sec, k, v, force=True)


# ---------------------------------------------------------------- 手柄：XInput
class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_ushort),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("Gamepad", XINPUT_GAMEPAD)]


def _axis(v, sign):
    return min(1.0, max(0.0, v / 32767.0 * sign))


class XInputPad:
    def __init__(self, index):
        self.dll = None
        for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
            try:
                self.dll = ctypes.WinDLL(name)
                break
            except OSError:
                continue
        if self.dll is None:
            raise RuntimeError("系统里找不到 XInput 组件，请改用 backend = sdl")
        self._get = self.dll.XInputGetState
        self._get.argtypes = [wintypes.DWORD, ctypes.POINTER(XINPUT_STATE)]
        self._get.restype = wintypes.DWORD
        self.index = index
        self.state = XINPUT_STATE()

    def connected(self, index=None):
        s = XINPUT_STATE()
        return self._get(self.index if index is None else index, ctypes.byref(s)) == 0

    def first_connected(self):
        for i in range(4):
            if self.connected(i):
                return i
        return None

    def poll(self):
        if self._get(self.index, ctypes.byref(self.state)) == 0:
            return True
        other = self.first_connected()
        if other is not None:
            self.index = other
            return self._get(self.index, ctypes.byref(self.state)) == 0
        return False

    def value(self, name):
        g = self.state.Gamepad
        if name in XBUTTONS:
            return 1.0 if g.wButtons & XBUTTONS[name] else 0.0
        return {
            "LT": lambda: g.bLeftTrigger / 255.0,
            "RT": lambda: g.bRightTrigger / 255.0,
            "RS_DOWN": lambda: _axis(g.sThumbRY, -1),
            "RS_UP": lambda: _axis(g.sThumbRY, 1),
            "RS_LEFT": lambda: _axis(g.sThumbRX, -1),
            "RS_RIGHT": lambda: _axis(g.sThumbRX, 1),
            "LS_DOWN": lambda: _axis(g.sThumbLY, -1),
            "LS_UP": lambda: _axis(g.sThumbLY, 1),
            "LS_LEFT": lambda: _axis(g.sThumbLX, -1),
            "LS_RIGHT": lambda: _axis(g.sThumbLX, 1),
        }[name]()

    def describe(self):
        return f"Xbox 手柄 #{self.index}"


# ---------------------------------------------------------------- 手柄：SDL（备用）
class SDLPad:
    def __init__(self, index):
        import pygame
        self.pg = pygame
        if not pygame.display.get_init():
            pygame.display.init()
        if not pygame.joystick.get_init():
            pygame.joystick.init()
        self.index = index
        self.js = None

    def _open(self):
        pg = self.pg
        pg.event.pump()
        if pg.joystick.get_count() > self.index:
            if self.js is None:
                self.js = pg.joystick.Joystick(self.index)
                self.js.init()
            return True
        self.js = None
        return False

    def connected(self, index=None):
        return self._open()

    def first_connected(self):
        return self.index if self._open() else None

    def poll(self):
        return self._open()

    def button(self, n):
        try:
            return self.js.get_button(n) == 1
        except Exception:
            return False

    def value(self, name):
        return 0.0

    def describe(self):
        return self.js.get_name() if self.js else f"手柄 #{self.index}"


# ---------------------------------------------------------------- 提示音
SR = 44100


def make_pcm(freq, ms, vol):
    n = max(1, int(SR * ms / 1000))
    fade = max(1, int(SR * 0.003))
    out = bytearray()
    for i in range(n):
        env = min(1.0, i / fade, (n - i) / fade)
        out += struct.pack("<h", int(vol * env * 32767 * math.sin(2 * math.pi * freq * i / SR)))
    return bytes(out)


class Beeper:
    def __init__(self, freq, ms, vol):
        self.freq, self.ms, self.vol = freq, ms, vol
        self.snd = None
        self.rebuild(freq, ms, vol)

    def rebuild(self, freq, ms, vol):
        self.freq, self.ms, self.vol = freq, ms, vol
        self.snd = None
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=SR, size=-16, channels=1, buffer=256, allowedchanges=0)
            self.snd = pygame.mixer.Sound(buffer=make_pcm(freq, ms, vol))
        except Exception:
            pass

    def play(self):
        if self.snd is not None:
            self.snd.play()
        else:
            import winsound
            threading.Thread(target=winsound.Beep, args=(self.freq, self.ms), daemon=True).start()

    def play_count(self, n, gap=0.16):
        def run():
            for _ in range(n):
                self.play()
                time.sleep(gap)
        threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- 辅助函数
def make_pad(cfg):
    if cfg.backend == "sdl":
        return SDLPad(cfg.controller)
    if cfg.trigger not in XNAMES:
        raise RuntimeError(f"trigger = {cfg.trigger} 无法识别，可选：{' '.join(XNAMES)}")
    return XInputPad(cfg.controller)


def trigger_name(cfg):
    return f"按键编号 {cfg.sdl_button}" if cfg.backend == "sdl" else cfg.trigger


def is_down(pad, cfg):
    if not pad.poll():
        return None
    if cfg.backend == "sdl":
        return pad.button(cfg.sdl_button)
    return pad.value(cfg.trigger) >= cfg.threshold


def combo_down(pad, names, th):
    return bool(names) and all(pad.value(n) >= th for n in names)


# ---------------------------------------------------------------- 当前生效的时间设置
class Timing:
    def __init__(self, cfg, store):
        self.cfg, self.store = cfg, store

    @property
    def profile(self):
        return self.store.get()

    @property
    def name(self):
        return self.store.active or "未选人物（默认）"

    @property
    def target(self):
        p = self.profile
        return p["target"] if p else self.cfg.delay

    @property
    def lead(self):
        return self.cfg.reaction + self.cfg.offset

    @property
    def beep_at(self):
        return max(30, self.target - self.lead)

    def set_target(self, v):
        v = max(50, int(round(v)))
        if self.profile:
            if self.cfg.save_changes:
                self.store.set_target(v)
            else:
                self.profile["target"] = v
        else:
            self.cfg.delay = v
            self.cfg.save_value("timing", "delay_ms", v)

    def window(self):
        p = self.profile
        return (p["green_lo"], p["green_hi"]) if p else None
