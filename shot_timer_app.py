# -*- coding: utf-8 -*-
"""
投篮节奏提示器 v2（只提示、不代按）
- 人物配置：每个人物一套绿窗数据，可用手柄组合键快速切换
- 录像分析：导入录好的投篮视频，自动算出绿窗
- 反应时间：提示音会提前“反应时间”响，听到就松手刚好落在目标上
"""
import os
import sys
import re
import csv
import math
import time
import random
import struct
import ctypes
import msvcrt
import threading
import configparser
from ctypes import wintypes
from datetime import datetime

os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"

from profiles import ProfileStore

APP_NAME = "投篮节奏提示器"
VERSION = "2.0"


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


BASE = app_dir()
CONFIG_PATH = os.path.join(BASE, "config.ini")
PROFILES_PATH = os.path.join(BASE, "profiles.json")
RECORD_DIR = os.path.join(BASE, "records")

DEFAULT_CONFIG = """; ================= 投篮节奏提示器 配置文件 =================
; 用记事本修改后保存，在程序菜单里按 8 重新加载即可生效。以 ; 开头的行是说明文字。
; 把本文件删掉再打开程序，会自动生成一份默认配置。
; 每个人物的绿窗数据不在这里，在同目录的 profiles.json（用菜单 4 管理）。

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
; sdl 模式下的按键编号（菜单里“检测按键”可以看到编号）
sdl_button = 2

[timing]
; 没有选人物配置时使用的目标时间（毫秒）
delay_ms = 500
; 反应时间（毫秒）：从听到提示音到手指松开需要的时间，提示音会提前这么多响。
; 建议用菜单 5“反应时间测试”测出自己的真实值，测试结果会自动写到这里。
reaction_ms = 100
; 额外提前量（毫秒）：比如用蓝牙耳机时再加 100~200
offset_ms = 0
; 偏差在多少毫秒以内算“准”
tolerance_ms = 15
; 运行时用 + - [ ] 调整的目标时间，是否自动保存（yes / no）
save_changes = yes

[profiles]
; 练习时用手柄组合键切换人物配置：按住第一个键，再按第二个键
; 切换后会响 N 声（N = 第几个人物），控制台也会显示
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
; 启动时进入的模式：ask = 每次询问；practice = 提示练习；measure = 手动测绿窗；detect = 检测按键
mode = ask
"""


# ---------------------------------------------------------------- 配置
class Config:
    def __init__(self):
        if not os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "w", encoding="utf-8-sig") as f:
                f.write(DEFAULT_CONFIG)
            print(f"已生成默认配置文件：{CONFIG_PATH}")
        cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
        cp.read_string(DEFAULT_CONFIG)
        cp.read(CONFIG_PATH, encoding="utf-8-sig")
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
        self.next_combo = self._combo(g("profiles", "next_combo"))
        self.prev_combo = self._combo(g("profiles", "prev_combo"))
        self.freq = cp.getint("sound", "freq")
        self.length = cp.getint("sound", "length_ms")
        self.volume = min(1.0, max(0.0, cp.getfloat("sound", "volume")))
        self.beep_in_measure = cp.getboolean("sound", "beep_in_measure")
        self.mode = g("start", "mode").strip().lower()

    @staticmethod
    def _combo(text):
        names = [t.strip().upper() for t in text.split("+") if t.strip()]
        bad = [n for n in names if n not in XNAMES]
        if bad:
            print(f"（组合键 {text} 里有无法识别的键 {bad}，已忽略这个组合键）")
            return []
        return names

    def save_value(self, section, key, value, force=False):
        """改写 config.ini 里的某一项，保留注释"""
        if not (self.save_changes or force):
            return
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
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
            with open(CONFIG_PATH, "w", encoding="utf-8-sig") as f:
                f.write(text)
        except OSError as e:
            print(f"  （保存配置失败：{e}）")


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


XBUTTONS = {
    "UP": 0x0001, "DOWN": 0x0002, "LEFT": 0x0004, "RIGHT": 0x0008,
    "START": 0x0010, "BACK": 0x0020, "LS": 0x0040, "RS": 0x0080,
    "LB": 0x0100, "RB": 0x0200, "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000,
}
XANALOG = ["LT", "RT", "RS_DOWN", "RS_UP", "RS_LEFT", "RS_RIGHT",
           "LS_DOWN", "LS_UP", "LS_LEFT", "LS_RIGHT"]
XNAMES = list(XBUTTONS) + XANALOG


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
        return self._get(self.index, ctypes.byref(self.state)) == 0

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
        pygame.display.init()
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
        return 0.0  # sdl 模式不支持组合键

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
        self.freq, self.ms = freq, ms
        self.snd = None
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=SR, size=-16, channels=1, buffer=256, allowedchanges=0)
            self.snd = pygame.mixer.Sound(buffer=make_pcm(freq, ms, vol))
        except Exception as e:
            print(f"（低延迟音频初始化失败，改用系统蜂鸣：{e}）")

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


# ---------------------------------------------------------------- 工具
def key():
    """非阻塞读取一个按键，没有则返回 None"""
    if msvcrt.kbhit():
        k = msvcrt.getwch()
        if k in ("\x00", "\xe0"):
            msvcrt.getwch()
            return None
        return k
    return None


def flush_keys():
    while msvcrt.kbhit():
        msvcrt.getwch()


def ask_line(prompt):
    flush_keys()
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def make_pad(cfg):
    if cfg.backend == "sdl":
        return SDLPad(cfg.controller)
    if cfg.trigger not in XNAMES:
        raise RuntimeError(f"config.ini 里的 trigger = {cfg.trigger} 无法识别，可选：{' '.join(XNAMES)}")
    return XInputPad(cfg.controller)


def wait_for_pad(pad):
    """等待手柄连接；返回 False 表示用户按 q 放弃"""
    if pad.connected():
        return True
    if isinstance(pad, XInputPad):
        other = pad.first_connected()
        if other is not None:
            print(f"配置的手柄 #{pad.index} 没连接，自动改用手柄 #{other}")
            pad.index = other
            return True
    print("没有检测到手柄，请用数据线连接手柄……（按 q 返回）")
    while True:
        if pad.connected() or (isinstance(pad, XInputPad) and pad.first_connected() is not None):
            if isinstance(pad, XInputPad) and not pad.connected():
                pad.index = pad.first_connected()
            print("手柄已连接！")
            return True
        if key() in ("q", "Q"):
            return False
        time.sleep(0.2)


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
    """把 config（反应时间等）和当前人物配置（绿窗）合在一起"""

    def __init__(self, cfg, store):
        self.cfg, self.store = cfg, store

    @property
    def profile(self):
        return self.store.get()

    @property
    def name(self):
        return self.store.active or "（未选人物，用默认值）"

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

    def describe(self):
        w = self.window()
        wtxt = f"绿窗 {w[0]}~{w[1]} ms" if w else "绿窗未测"
        return (f"人物：{self.name} | {wtxt} | 目标 {self.target} ms\n"
                f"提示音在第 {self.beep_at} ms 响 = 目标 {self.target} - 反应 {self.cfg.reaction}"
                f"{f' - 提前 {self.cfg.offset}' if self.cfg.offset else ''}")


# ---------------------------------------------------------------- 检测模式
def run_detect(pad, cfg):
    print("\n【检测按键】按手柄上的键 / 推摇杆，下面会显示它在配置文件里的写法。按 q 返回菜单。\n")
    prev = set()
    while True:
        if pad.poll():
            if isinstance(pad, XInputPad):
                now = {n for n in XNAMES if pad.value(n) >= 0.5}
                for n in sorted(now - prev):
                    print(f"  按下：{n:<9} -> 配置写法  trigger = {n}")
                prev = now
            else:
                js = pad.js
                now = {i for i in range(js.get_numbuttons()) if js.get_button(i)}
                for i in sorted(now - prev):
                    print(f"  按键编号 {i}  -> 配置写法  sdl_button = {i}")
                prev = now
        if key() in ("q", "Q"):
            return
        time.sleep(0.005)


# ---------------------------------------------------------------- 反应时间测试
def run_reaction_test(pad, cfg, beeper, trials=10):
    print(f"""
【反应时间测试】测的是“听到提示音 -> 松开 {trigger_name(cfg)}”要多久（已包含你的耳机/音箱延迟）。
  1. 按住 {trigger_name(cfg)} 不放
  2. 等 1.5~3.5 秒会随机响一声，听到就立刻松开
  3. 共 {trials} 次，按 q 中途退出
戴上你打游戏时用的耳机再测，结果才准。
""")
    results = []
    while len(results) < trials:
        print(f"第 {len(results) + 1}/{trials} 次：按住 {trigger_name(cfg)} ……", end="", flush=True)
        while not is_down(pad, cfg):
            if key() in ("q", "Q"):
                print("\n已退出。")
                return
            time.sleep(0.002)
        wait = random.uniform(1.5, 3.5)
        t_start = time.perf_counter()
        early = False
        while time.perf_counter() - t_start < wait:
            if not is_down(pad, cfg):
                early = True
                break
            time.sleep(0.001)
        if early:
            print(" 还没响就松手了，这次重来")
            continue
        t_beep = time.perf_counter()
        beeper.play()
        released = None
        while time.perf_counter() - t_beep < 1.5:
            if not is_down(pad, cfg):
                released = time.perf_counter()
                break
            time.sleep(0.001)
        if released is None:
            print(" 超过 1.5 秒没松手，这次不算")
            while is_down(pad, cfg):
                time.sleep(0.01)
            continue
        rt = (released - t_beep) * 1000
        if rt < 70:
            print(f" {rt:.0f} ms —— 太快了，多半是猜的，这次不算")
            continue
        results.append(rt)
        print(f" {rt:.0f} ms")
        time.sleep(0.3)

    s = sorted(results)
    core = s[1:-1] if len(s) >= 5 else s  # 去掉最快和最慢
    median = s[len(s) // 2] if len(s) % 2 else (s[len(s) // 2 - 1] + s[len(s) // 2]) / 2
    mean = sum(core) / len(core)
    sd = math.sqrt(sum((x - mean) ** 2 for x in core) / len(core))
    print(f"\n结果：中位数 {median:.0f} ms | 去掉最快最慢后平均 {mean:.0f} ms | 波动 ±{sd:.0f} ms")
    print(f"当前设置的反应时间是 {cfg.reaction} ms。")
    ans = ask_line(f"要把反应时间改成 {median:.0f} ms 吗？(y/n)：").lower()
    if ans == "y":
        cfg.reaction = int(round(median))
        cfg.save_value("timing", "reaction_ms", cfg.reaction, force=True)
        print(f"已保存：reaction_ms = {cfg.reaction}")


# ---------------------------------------------------------------- 练习 / 手动测绿窗
class Session:
    def __init__(self, cfg, timing, beeper, measure):
        self.cfg = cfg
        self.timing = timing
        self.beeper = beeper
        self.measure = measure
        self.diffs = []
        self.greens, self.misses = [], []
        self.pending = None
        self.csv_path = None

    # ----- 手动测绿窗
    def ensure_csv(self):
        if self.csv_path:
            return
        os.makedirs(RECORD_DIR, exist_ok=True)
        self.csv_path = os.path.join(RECORD_DIR, f"手动测量_{datetime.now():%Y%m%d_%H%M%S}.csv")
        with open(self.csv_path, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(["按住时长ms", "是否绿(1/0)", "时间", "人物"])

    def mark(self, green):
        if self.pending is None:
            print("  （没有待标记的球，先投一球）")
            return
        self.ensure_csv()
        (self.greens if green else self.misses).append(self.pending)
        with open(self.csv_path, "a", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow([round(self.pending), 1 if green else 0,
                                    f"{datetime.now():%H:%M:%S}", self.timing.store.active or ""])
        print(f"  已标记 {self.pending:.0f} ms -> {'绿' if green else '没绿'}")
        self.pending = None

    def measured_window(self):
        if not self.greens:
            return None
        g = sorted(self.greens)
        lo, hi = g[0], g[-1]
        early = [m for m in self.misses if m < lo]
        late = [m for m in self.misses if m > hi]
        return ((max(early) + lo) / 2 if early else lo), ((min(late) + hi) / 2 if late else hi)

    def report_measure(self):
        w = self.measured_window()
        if not w:
            print("  还没有绿球数据")
            return
        print(f"  绿球 {len(self.greens)} 个 / 没绿 {len(self.misses)} 个")
        print(f"  绿窗 ≈ {w[0]:.0f} ~ {w[1]:.0f} ms，中间值 {(w[0] + w[1]) / 2:.0f} ms   （按 a 保存到人物配置）")
        if self.csv_path:
            print(f"  数据文件：{self.csv_path}")

    def apply_measure(self):
        w = self.measured_window()
        if not w:
            print("  还没有绿球数据")
            return
        store = self.timing.store
        name = store.active or f"手动测量_{datetime.now():%m%d_%H%M}"
        store.upsert(name, w[0], w[1], method="手动测量", shots=len(self.greens) + len(self.misses))
        print(f"  -> 已保存到人物配置“{name}”：绿窗 {w[0]:.0f}~{w[1]:.0f} ms，目标 {self.timing.target} ms")

    # ----- 练习统计
    def report_practice(self):
        if not self.diffs:
            print("  还没有数据")
            return
        d = self.diffs
        n = len(d)
        avg = sum(d) / n
        sd = math.sqrt(sum((x - avg) ** 2 for x in d) / n)
        ok = sum(1 for x in d if abs(x) <= self.cfg.tolerance)
        print(f"  共 {n} 次 | 准 {ok} 次 ({ok * 100 / n:.0f}%) | 平均偏差 {avg:+.0f} ms | 波动 ±{sd:.0f} ms")
        if abs(avg) > self.cfg.tolerance:
            print(f"  整体偏{'晚' if avg > 0 else '早'}：可以把反应时间 reaction_ms 调{'大' if avg > 0 else '小'}约 {abs(avg):.0f} ms")

    def report(self):
        self.report_measure() if self.measure else self.report_practice()

    def help(self):
        print("-" * 64)
        print(f"模式：{'手动测绿窗' if self.measure else '提示练习'} | 触发：{trigger_name(self.cfg)}")
        print(self.timing.describe())
        print("快捷键： + / -  目标 ±5ms    [ / ]  目标 ±1ms    n / p  下一个 / 上一个人物")
        print("         s 统计    m 切换模式    h 帮助    q 返回菜单")
        nc, pc = "+".join(self.cfg.next_combo), "+".join(self.cfg.prev_combo)
        if self.cfg.backend != "sdl" and (nc or pc):
            print(f"手柄切人物：{nc or '-'} 下一个，{pc or '-'} 上一个（响几声 = 第几个人物）")
        if self.measure:
            print("手动测绿窗：每投一球，按 g = 绿了，x = 没绿；按 a 把结果存进当前人物")
        print("-" * 64)

    def adjust(self, step):
        self.timing.set_target(self.timing.target + step)
        print(f"  -> 目标 {self.timing.target} ms，提示音在第 {self.timing.beep_at} ms 响")

    def switch(self, step):
        store = self.timing.store
        if not store.names():
            print("  还没有人物配置（菜单 3 录像分析 或 手动测绿窗后按 a 可以创建）")
            return
        store.cycle(step)
        idx = store.index_of(store.active) + 1
        self.beeper.play_count(min(idx, 8))
        print(f"  -> 切换到第 {idx} 个人物：{self.timing.describe()}")

    def run(self, pad):
        cfg = self.cfg
        self.help()
        pressed = fired = False
        t0 = 0.0
        lost = False
        combo_prev = {"next": False, "prev": False}
        while True:
            down = is_down(pad, cfg)
            now = time.perf_counter()
            if down is None:
                if not lost:
                    print("  ！手柄断开了，请重新连接")
                    lost = True
                pressed = False
                down = False
            else:
                if lost:
                    print("  手柄已重新连接")
                    lost = False
                # 组合键切换人物（按下瞬间触发一次）
                for tag, names, step in (("next", cfg.next_combo, 1), ("prev", cfg.prev_combo, -1)):
                    c = combo_down(pad, names, cfg.threshold)
                    if c and not combo_prev[tag]:
                        self.switch(step)
                    combo_prev[tag] = c

            if down and not pressed:
                pressed, fired, t0 = True, False, now
            elif pressed and down and not fired and (now - t0) * 1000 >= self.timing.beep_at:
                if (not self.measure) or cfg.beep_in_measure:
                    self.beeper.play()
                fired = True
            elif pressed and not down:
                pressed = False
                held = (now - t0) * 1000
                if held >= 80:
                    if self.measure:
                        self.pending = held
                        print(f"按住 {held:6.0f} ms   -> 按 g(绿) / x(没绿)")
                    else:
                        target = self.timing.target
                        diff = held - target
                        self.diffs.append(diff)
                        last = self.diffs[-10:]
                        avg = sum(last) / len(last)
                        tag = "准" if abs(diff) <= cfg.tolerance else ("晚" if diff > 0 else "早")
                        w = self.timing.window()
                        wtag = ""
                        if w:
                            wtag = " | 绿窗内" if w[0] <= held <= w[1] else " | 绿窗外"
                        print(f"按住 {held:6.0f} ms | 差 {diff:+5.0f} ms [{tag}]{wtag} | 近10次平均 {avg:+5.0f} ms")

            k = key()
            if k:
                step = {"+": 5, "=": 5, "-": -5, "_": -5, "]": 1, "[": -1}.get(k)
                kl = k.lower()
                if step:
                    self.adjust(step)
                elif kl == "s":
                    self.report()
                elif kl == "h":
                    self.help()
                elif kl == "m":
                    self.measure = not self.measure
                    self.help()
                elif kl == "n":
                    self.switch(1)
                elif kl == "p":
                    self.switch(-1)
                elif self.measure and kl == "g":
                    self.mark(True)
                elif self.measure and kl == "x":
                    self.mark(False)
                elif self.measure and kl == "a":
                    self.apply_measure()
                elif kl == "q":
                    print("\n本次统计：")
                    self.report()
                    return
            time.sleep(0.001)


# ---------------------------------------------------------------- 人物配置管理
def manage_profiles(store):
    while True:
        names = store.names()
        print("\n================ 人物配置 ================")
        if not names:
            print("  （还没有人物配置。用菜单 3 导入录像分析，或者手动测绿窗后按 a 保存）")
        for i, n in enumerate(names, 1):
            p = store.profiles[n]
            mark = "*" if n == store.active else " "
            extra = p.get("method", "")
            print(f" {mark}{i:>2}. {n}  绿窗 {p['green_lo']}~{p['green_hi']} ms  目标 {p['target']} ms"
                  f"  [{extra}] {p.get('updated', '')}")
        print("------------------------------------------")
        print("输入：编号 = 切换为当前人物 | d编号 = 删除 | r编号 = 重命名 | t编号 = 改目标时间 | 回车 = 返回")
        s = ask_line("> ")
        if not s:
            return
        m = re.fullmatch(r"([drt]?)\s*(\d+)", s.lower())
        if not m or not (1 <= int(m.group(2)) <= len(names)):
            print("输入不对，再来一次。")
            continue
        op, name = m.group(1), names[int(m.group(2)) - 1]
        if op == "":
            store.activate(name)
            print(f"当前人物：{name}")
        elif op == "d":
            if ask_line(f"确定删除“{name}”？(y/n)：").lower() == "y":
                store.delete(name)
                print("已删除。")
        elif op == "r":
            new = ask_line("新名字：")
            print("已重命名。" if store.rename(name, new) else "改名失败（名字为空或已存在）。")
        elif op == "t":
            v = ask_line("新的目标时间（毫秒）：")
            if v.isdigit():
                store.set_target(int(v), name)
                print("已修改。")


# ---------------------------------------------------------------- 录像分析
def run_video_analysis(store):
    try:
        import video_analyzer as va
    except ImportError as e:
        print(f"视频分析组件加载失败：{e}")
        return
    res = va.analyze_interactive(RECORD_DIR, msvcrt.getwch)
    if not res:
        return
    default = res["video_stem"]
    names = store.names()
    if names:
        print("已有人物：" + "、".join(f"{i}.{n}" for i, n in enumerate(names, 1)))
        print("输入已有人物的编号可以覆盖它。")
    s = ask_line(f"给这个人物配置起个名字（回车用“{default}”）：")
    if s.isdigit() and 1 <= int(s) <= len(names):
        name = names[int(s) - 1]
    else:
        name = s or default
    p = store.upsert(name, res["lo"], res["hi"],
                     method="录像-满条法" if res["method"] == "zone" else "录像-统计法",
                     shots=res["n_shots"], fps=round(res["fps"]),
                     source=os.path.basename(res["video"]))
    print(f"已保存并设为当前人物：{name}  绿窗 {p['green_lo']}~{p['green_hi']} ms  目标 {p['target']} ms")


# ---------------------------------------------------------------- 主程序
MENU = """
==================== 请选择 ====================
  1. 提示练习       按住触发键，到时间响一声
  2. 手动测绿窗     在游戏练习场投篮，按键标记绿 / 没绿
  3. 录像分析绿窗   导入录好的投篮视频，自动算出绿窗
  4. 人物配置       查看 / 切换 / 删除 / 改名
  5. 反应时间测试   测出你“听到声音到松手”要多久
  6. 检测按键       查看手柄按键在配置文件里的写法
  7. 打开配置文件（记事本）
  8. 重新加载配置文件
  0. 退出
================================================"""


def choose_mode(cfg, timing):
    if cfg.mode in ("practice", "measure", "detect"):
        m, cfg.mode = cfg.mode, "ask"
        return m
    print(MENU)
    print(timing.describe())
    print("请按数字键：", end="", flush=True)
    flush_keys()
    table = {"1": "practice", "2": "measure", "3": "video", "4": "profiles", "5": "reaction",
             "6": "detect", "7": "config", "8": "reload", "0": "exit"}
    while True:
        k = msvcrt.getwch()
        if k in table:
            print(k)
            return table[k]


def main():
    ctypes.windll.kernel32.SetConsoleTitleW(f"{APP_NAME} v{VERSION}")
    print(f"{APP_NAME} v{VERSION}  —— 只提示、不代按\n")
    winmm = ctypes.WinDLL("winmm")
    winmm.timeBeginPeriod(1)
    try:
        cfg = Config()
        store = ProfileStore(PROFILES_PATH)
        timing = Timing(cfg, store)
        print(f"配置文件：{CONFIG_PATH}")
        print(f"手柄接口：{cfg.backend} | 触发：{trigger_name(cfg)} | 人物配置 {len(store.names())} 个")
        beeper = Beeper(cfg.freq, cfg.length, cfg.volume)
        if "--analyze-test" in sys.argv:  # 无界面分析：--analyze-test 视频路径 x,y,w,h
            import video_analyzer as va
            i = sys.argv.index("--analyze-test")
            roi = tuple(int(v) for v in sys.argv[i + 2].split(","))
            data, shots, res = va.analyze_file(sys.argv[i + 1], roi)
            va.print_shots(data, shots)
            va.print_summary(res)
            print(f"ANALYZE_TEST shots={len(shots)} lo={res.get('lo', 0):.0f} hi={res.get('hi', 0):.0f}")
            return
        if "--self-test" in sys.argv:
            pad = make_pad(cfg)
            import video_analyzer  # noqa: F401  确认打包进去了
            print(f"SELF_TEST_OK backend={cfg.backend} audio={'pygame' if beeper.snd else 'winsound'} "
                  f"pad={pad.describe()} profiles={len(store.names())} cv2=ok")
            return
        beeper.play()
        pad = make_pad(cfg)

        while True:
            mode = choose_mode(cfg, timing)
            if mode == "exit":
                break
            if mode == "config":
                os.startfile(CONFIG_PATH)
                print("改完并保存记事本后，按 8 重新加载配置即可生效。")
                continue
            if mode == "reload":
                cfg = Config()
                store.load()
                timing = Timing(cfg, store)
                beeper = Beeper(cfg.freq, cfg.length, cfg.volume)
                pad = make_pad(cfg)
                beeper.play()
                print("已重新加载。")
                continue
            if mode == "profiles":
                manage_profiles(store)
                continue
            if mode == "video":
                run_video_analysis(store)
                continue
            if not wait_for_pad(pad):
                continue
            print(f"使用：{pad.describe()}")
            if mode == "detect":
                run_detect(pad, cfg)
            elif mode == "reaction":
                run_reaction_test(pad, cfg, beeper)
            else:
                Session(cfg, timing, beeper, measure=(mode == "measure")).run(pad)
    finally:
        winmm.timeEndPeriod(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"\n程序出错：{e}")
        print("按任意键退出……")
        msvcrt.getwch()
