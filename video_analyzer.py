# -*- coding: utf-8 -*-
"""
录像分析绿窗
- 只分析你事先录好的视频文件，不会实时读取游戏画面
- 流程：选视频 -> 框选投篮条 -> 自动识别每一球 -> （可选）逐球复核 -> 算出绿窗
"""
import os
import csv
import ctypes
import shutil
import tempfile
from datetime import datetime

import numpy as np
import cv2

PICK_WIN = "ShotTimer - Pick meter"
REVIEW_WIN = "ShotTimer - Review shots"
MAX_DISP_W, MAX_DISP_H = 1280, 720
ANALYSIS_MAX_SIDE = 160      # 分析用的缩小尺寸
REVIEW_MAX_SIDE = 360        # 复核窗口保存的画面尺寸
MAX_SECONDS = 300            # 最长分析 5 分钟

KEY_LEFT, KEY_UP, KEY_RIGHT, KEY_DOWN = 2424832, 2490368, 2555904, 2621440

INSTRUCTIONS = """
================== 录像分析绿窗 ==================
【怎么录】
 1. 用 Xbox Game Bar（Win+Alt+R）/ NVIDIA / OBS 录屏，60fps 或更高。不要用手机拍屏幕。
 2. 进自由练习，选好要测的人物，打开投篮条，站在原地定点跳投（不要运球后出手）。
 3. 每投一球停 1~2 秒，等投篮条完全消失再投下一球。
 4. 两种录法任选一种：
    A. 统计法（推荐）：投 15~30 球，故意有早有晚，覆盖“偏早没绿 → 绿 → 偏晚没绿”。
       程序会自动识别每一球按住了多久、有没有投绿。
    B. 满条法：按住不放让投篮条走满，在复核窗口里手动标出“进入绿区 / 离开绿区”那两帧。
 5. 视频建议 30 秒 ~ 3 分钟（最多分析前 5 分钟）。
==================================================
"""

REVIEW_HELP = """
【复核窗口按键】（窗口里是英文提示，对照这里）
  A / D 或 ← / →   逐帧后退 / 前进
  S                 把当前帧设为“投篮条出现”（起点）
  R                 把当前帧设为“松手”（投篮条停住的最后一帧）
  G / X             这一球标记为 绿 / 没绿
  K                 跳过这一球（不参与计算）
  Z / C             满条法：当前帧设为 进入绿区 / 离开绿区
  V                 标记“完美点”（你认为的绿窗最顶点那一帧；标了就以它为准）
  N 或 回车          下一球        P 或 退格  上一球
  Q 或 Esc           复核完成
"""


# ---------------------------------------------------------------- 打开视频
def choose_file():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(
            title="选择投篮录像",
            filetypes=[("视频文件", "*.mp4 *.mkv *.mov *.avi *.flv *.webm *.wmv"), ("所有文件", "*.*")],
        )
        root.destroy()
        return path or None
    except Exception:
        p = input("请把视频文件拖到这个窗口里（或输入完整路径），回车确认：").strip().strip('"')
        return p or None


def open_capture(path):
    """返回 (cap, 临时文件路径或 None)。处理中文路径打不开的问题"""
    cap = cv2.VideoCapture(path)
    if cap.isOpened():
        return cap, None
    cap.release()
    try:
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(path, buf, 1024):
            cap = cv2.VideoCapture(buf.value)
            if cap.isOpened():
                return cap, None
            cap.release()
    except Exception:
        pass
    tmp = os.path.join(tempfile.gettempdir(), "shottimer_video" + os.path.splitext(path)[1])
    try:
        shutil.copyfile(path, tmp)
    except OSError:
        return None, None
    cap = cv2.VideoCapture(tmp)
    if cap.isOpened():
        return cap, tmp
    cap.release()
    return None, tmp


# ---------------------------------------------------------------- 画面工具
def put_lines(img, lines, x=10, y=24, scale=0.6, color=(255, 255, 255), step=24):
    for i, t in enumerate(lines):
        yy = y + i * step
        cv2.putText(img, t, (x, yy), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, t, (x, yy), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


def window_closed(name):
    try:
        return cv2.getWindowProperty(name, cv2.WND_PROP_VISIBLE) < 1
    except cv2.error:
        return True


def char_of(k):
    return chr(k).lower() if 0 <= k < 256 else ""


# ---------------------------------------------------------------- 第 1 步：框选投篮条
def pick_roi(cap, n, fps):
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    scale = min(MAX_DISP_W / W, MAX_DISP_H / H, 1.0)
    st = {"i": 0, "frame": None, "busy": False}

    def load(i):
        i = int(min(max(i, 0), max(n - 1, 0)))
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, fr = cap.read()
        if ok:
            st["i"], st["frame"] = i, fr

    def scaled():
        fr = st["frame"]
        return cv2.resize(fr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else fr.copy()

    def show():
        if st["frame"] is None:
            return
        disp = scaled()
        put_lines(disp, [
            f"frame {st['i']}/{n - 1}  ({st['i'] / fps:.2f}s)",
            "A/D: 1 frame   W/S: 0.5 s   or drag the bar",
            "Find a frame where the SHOT METER is visible, then press ENTER",
            "Q / ESC: cancel",
        ])
        cv2.imshow(PICK_WIN, disp)

    def on_bar(v):
        if not st["busy"]:
            load(v)
            show()

    cv2.namedWindow(PICK_WIN, cv2.WINDOW_AUTOSIZE)
    cv2.createTrackbar("frame", PICK_WIN, 0, max(1, n - 1), on_bar)
    load(0)
    show()
    half = max(1, int(round(fps / 2)))
    while True:
        k = cv2.waitKeyEx(30)
        if window_closed(PICK_WIN):
            return None
        if k == -1:
            continue
        c = char_of(k)
        step = 0
        if k == KEY_LEFT or c == "a":
            step = -1
        elif k == KEY_RIGHT or c == "d":
            step = 1
        elif k == KEY_UP or c == "w":
            step = half
        elif k == KEY_DOWN or c == "s":
            step = -half
        elif k in (13, 32):
            r = cv2.selectROI(PICK_WIN, scaled(), showCrosshair=True, fromCenter=False)
            if r[2] < 4 or r[3] < 4:
                show()
                continue
            x, y, w, h = [int(round(v / scale)) for v in r]
            pad = 2
            x0, y0 = max(0, x - pad), max(0, y - pad)
            x1, y1 = min(W, x + w + pad), min(H, y + h + pad)
            cv2.destroyWindow(PICK_WIN)
            cv2.waitKey(1)
            return x0, y0, x1 - x0, y1 - y0
        elif k == 27 or c == "q":
            cv2.destroyWindow(PICK_WIN)
            cv2.waitKey(1)
            return None
        if step:
            load(st["i"] + step)
            st["busy"] = True
            cv2.setTrackbarPos("frame", PICK_WIN, st["i"])
            st["busy"] = False
            show()


# ---------------------------------------------------------------- 第 2 步：逐帧扫描
def scan_video(cap, roi, fps, progress=print, frame_time=False):
    x, y, w, h = roi
    a = min(1.0, ANALYSIS_MAX_SIDE / max(w, h))
    aw, ah = max(2, int(round(w * a))), max(2, int(round(h * a)))
    r = REVIEW_MAX_SIDE / max(w, h)
    rw, rh = max(2, int(round(w * r))), max(2, int(round(h * r)))
    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
    grays, greens, jpgs, ts = [], [], [], []
    limit = int(MAX_SECONDS * fps)
    while len(grays) < limit:
        ok, fr = cap.read()
        if not ok:
            break
        ts.append(cap.get(cv2.CAP_PROP_POS_MSEC))
        crop = fr[y:y + h, x:x + w]
        small = cv2.resize(crop, (aw, ah), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        gm = (hsv[..., 0] >= 40) & (hsv[..., 0] <= 85) & (hsv[..., 1] >= 90) & (hsv[..., 2] >= 90)
        greens.append(float(gm.mean()))
        grays.append(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        interp = cv2.INTER_AREA if r < 1 else cv2.INTER_NEAREST
        jpgs.append(cv2.imencode(".jpg", cv2.resize(crop, (rw, rh), interpolation=interp),
                                 [cv2.IMWRITE_JPEG_QUALITY, 90])[1])
        if len(grays) % 600 == 0:
            progress(f"  已扫描 {len(grays)} 帧……")
    if not grays:
        return None
    ts = np.asarray(ts, dtype=float)
    if frame_time or len(ts) < 2 or np.any(np.diff(ts) <= 0):
        ts = np.arange(len(grays)) * 1000.0 / fps  # 按“帧序号 ÷ 帧率”算时间
    return {"gray": np.stack(grays), "green": np.asarray(greens), "jpg": jpgs, "ts": ts, "fps": fps}


# ---------------------------------------------------------------- 第 3 步：自动识别
def detect_shots(data):
    G = data["gray"]
    fps = data["fps"]
    N = len(G)
    idx = np.linspace(0, N - 1, min(N, 301)).astype(int)
    bg = np.median(G[idx].astype(np.float32), axis=0)  # 大部分时间没有投篮条，中位数就是背景
    presence = np.array([(np.abs(G[i].astype(np.float32) - bg) > 25).mean() for i in range(N)])
    base = float(np.median(presence))
    mad = float(np.median(np.abs(presence - base)))
    noise = base + max(6 * mad, 0.01)
    p99 = float(np.percentile(presence, 99))
    on = max(noise * 1.5, 0.35 * p99, noise + 0.02)
    data["presence"] = presence

    segs, i = [], 0
    back = int(0.6 * fps)
    while i < N:
        if presence[i] >= on:
            s = i
            while s > 0 and presence[s - 1] > noise and i - s < back:
                s -= 1
            e = i
            while e + 1 < N and (presence[e + 1] > noise or (e + 2 < N and presence[e + 2] > noise)):
                e += 1
            segs.append((s, e))
            i = e + 1
        else:
            i += 1
    min_len = max(4, int(0.15 * fps))
    segs = [(s, e) for s, e in segs if e - s + 1 >= min_len]
    return [auto_shot(data, s, e) for s, e in segs]


def auto_shot(data, s, e):
    G, green, fps = data["gray"], data["green"], data["fps"]
    N = len(G)
    ref = G[s].astype(np.int16)
    lv = np.array([(np.abs(G[t].astype(np.int16) - ref) > 30).sum() for t in range(s, e + 1)], dtype=float)
    maxlv = float(lv.max()) if len(lv) else 0.0
    eps = max(2.0, 0.01 * maxlv)
    growth = np.diff(lv)                       # growth[k] = 第 k+1 帧相对第 k 帧新增的填充
    pos = growth[growth > eps]
    typical = float(np.median(pos[:6])) if len(pos) else 0.0
    release = None
    for k in range(1, len(lv) - 2):
        # 投篮条突然整体变色（投绿闪光等）：跳变前一帧就是松手
        if k >= 2 and typical > 0 and growth[k] > max(4 * typical, 0.15 * maxlv):
            release = s + k
            break
        # 投篮条停住不动：最后一次增长的那一帧就是松手
        if growth[k] <= eps and growth[k + 1] <= eps and lv[k] > eps:
            release = s + k
            break
    flag = None
    if release is not None:
        pre = float(np.median(green[s:release + 1]))
        end = min(N, release + int(0.5 * fps) + 1, e + int(0.2 * fps) + 1)
        post = float(green[release:end].max())
        flag = bool(post - pre > 0.03)
    return {"s": s, "e": e, "r": release, "green": flag, "zin": None, "zout": None, "zp": None, "skip": False}


# ---------------------------------------------------------------- 第 4 步：逐球复核
def _ms(data, sh, f):
    return float(data["ts"][f] - data["ts"][sh["s"]])


def render(data, shots, k, cur):
    sh = shots[k]
    fps = data["fps"]
    N = len(data["ts"])
    img = cv2.imdecode(data["jpg"][cur], cv2.IMREAD_COLOR)
    sc = min(420 / img.shape[0], 900 / img.shape[1])
    img = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_NEAREST)
    W = max(980, img.shape[1] + 20)
    Hc = img.shape[0] + 20 + 210
    canvas = np.full((Hc, W, 3), 32, np.uint8)
    xo = (W - img.shape[1]) // 2
    canvas[10:10 + img.shape[0], xo:xo + img.shape[1]] = img

    def fmt(f):
        return "-" if f is None else f"{_ms(data, sh, f):.0f} ms"

    res = {True: "GREEN", False: "MISS", None: "?"}[sh["green"]]
    lines = [
        f"Shot {k + 1}/{len(shots)}    frame {cur - sh['s']:+d}    {_ms(data, sh, cur):+.0f} ms from meter start"
        f"    ({1000 / fps:.1f} ms/frame)",
        f"HOLD (release) {fmt(sh['r'])}    RESULT {res}" + ("    [SKIPPED]" if sh["skip"] else ""),
        f"ZONE IN {fmt(sh['zin'])}    ZONE OUT {fmt(sh['zout'])}    PERFECT {fmt(sh.get('zp'))}",
        "A/D: step   S: start   R: release   G: green   X: miss   K: skip",
        "Z: zone in   C: zone out   V: perfect   N/Enter: next   P/Backspace: prev   Q/Esc: done",
    ]
    put_lines(canvas, lines, x=14, y=img.shape[0] + 40, scale=0.58, step=26)

    # 时间轴
    margin = int(0.3 * fps)
    lo, hi = max(0, sh["s"] - margin), min(N - 1, sh["e"] + margin)
    y0 = Hc - 22
    x0, x1 = 20, W - 20
    cv2.line(canvas, (x0, y0), (x1, y0), (120, 120, 120), 2)

    def px(f):
        return int(x0 + (f - lo) / max(1, hi - lo) * (x1 - x0))

    for f, col in ((sh["s"], (255, 255, 255)), (sh["r"], (0, 220, 255)),
                   (sh["zin"], (0, 200, 0)), (sh["zout"], (0, 200, 0)),
                   (sh.get("zp"), (0, 140, 255))):
        if f is not None:
            cv2.line(canvas, (px(f), y0 - 10), (px(f), y0 + 10), col, 3)
    cv2.line(canvas, (px(cur), y0 - 14), (px(cur), y0 + 14), (0, 0, 255), 2)
    return canvas


def review(data, shots):
    if not shots:
        return
    N = len(data["ts"])
    margin = int(0.3 * data["fps"])
    k = 0

    def start_frame(sh):
        return sh["r"] if sh["r"] is not None else sh["s"]

    cur = start_frame(shots[0])
    cv2.namedWindow(REVIEW_WIN, cv2.WINDOW_AUTOSIZE)
    dirty = True
    while True:
        sh = shots[k]
        lo, hi = max(0, sh["s"] - margin), min(N - 1, sh["e"] + margin)
        cur = min(max(cur, lo), hi)
        if dirty:
            cv2.imshow(REVIEW_WIN, render(data, shots, k, cur))
            dirty = False
        key = cv2.waitKeyEx(40)
        if window_closed(REVIEW_WIN):
            break
        if key == -1:
            continue
        c = char_of(key)
        dirty = True
        if key == KEY_LEFT or c == "a":
            cur -= 1
        elif key == KEY_RIGHT or c == "d":
            cur += 1
        elif c == "s":
            sh["s"] = cur
        elif c == "r":
            sh["r"] = cur if cur > sh["s"] else sh["r"]
        elif c == "g":
            sh["green"], sh["skip"] = True, False
        elif c == "x":
            sh["green"], sh["skip"] = False, False
        elif c == "k":
            sh["skip"] = not sh["skip"]
        elif c == "v":
            sh["zp"] = cur
        elif c == "z":
            sh["zin"] = cur
        elif c == "c":
            sh["zout"] = cur
        elif c == "n" or key == 13:
            if k + 1 < len(shots):
                k += 1
                cur = start_frame(shots[k])
        elif c == "p" or key == 8:
            if k > 0:
                k -= 1
                cur = start_frame(shots[k])
        elif c == "q" or key == 27:
            break
    cv2.destroyWindow(REVIEW_WIN)
    cv2.waitKey(1)


# ---------------------------------------------------------------- 第 5 步：算绿窗
def summarize(data, shots):
    fps = data["fps"]
    used = [sh for sh in shots if not sh["skip"]]
    zones = [(_ms(data, sh, sh["zin"]), _ms(data, sh, sh["zout"])) for sh in used
             if sh["zin"] is not None and sh["zout"] is not None and sh["zout"] > sh["zin"]]
    greens = sorted(_ms(data, sh, sh["r"]) for sh in used if sh["r"] is not None and sh["green"] is True)
    misses = sorted(_ms(data, sh, sh["r"]) for sh in used if sh["r"] is not None and sh["green"] is False)
    res = {"fps": fps, "frame_ms": 1000.0 / fps, "greens": greens, "misses": misses,
           "n_green": len(greens), "n_miss": len(misses), "n_shots": len(shots), "method": None}
    if zones:
        res.update(method="zone", n_zone=len(zones),
                   lo=float(np.median([z[0] for z in zones])), hi=float(np.median([z[1] for z in zones])))
    elif greens:
        g_lo, g_hi = greens[0], greens[-1]
        early = [m for m in misses if m < g_lo]
        late = [m for m in misses if m > g_hi]
        res.update(
            method="stats", g_lo=g_lo, g_hi=g_hi,
            near_early=max(early) if early else None, near_late=min(late) if late else None,
            lo=(max(early) + g_lo) / 2 if early else g_lo,
            hi=(min(late) + g_hi) / 2 if late else g_hi,
            conflicts=[m for m in misses if g_lo < m < g_hi],
        )
    marks = [_ms(data, sh, sh["zp"]) for sh in used if sh.get("zp") is not None]
    if marks:
        perfect = float(np.median(marks))
        res["n_perfect"] = len(marks)
        if not res["method"]:
            res.update(method="perfect", lo=perfect, hi=perfect)
        res["target"] = perfect
        res["perfect_src"] = "marked"
    elif res["method"]:
        res["target"] = (res["lo"] + res["hi"]) / 2
        res["perfect_src"] = "center"
    return res


def print_summary(res):
    print("\n------------------ 分析结果 ------------------")
    print(f"识别到 {res['n_shots']} 球：绿 {res['n_green']} 个，没绿 {res['n_miss']} 个"
          f"（视频 {res['fps']:.0f}fps，每帧 {res['frame_ms']:.1f} ms）")
    if res["greens"]:
        print("  绿球按住时长：" + "、".join(f"{v:.0f}" for v in res["greens"]))
    if res["misses"]:
        print("  没绿按住时长：" + "、".join(f"{v:.0f}" for v in res["misses"]))
    if not res["method"]:
        print("没法算出绿窗：没有识别到投绿的球，也没有标记绿区。可以按 r 进复核窗口手动标记。")
        return
    if res["method"] == "zone":
        print(f"方法：满条法（{res['n_zone']} 球手动标记绿区）")
    elif res["method"] == "perfect":
        print(f"方法：手动标记完美点（{res['n_perfect']} 球）")
    else:
        print("方法：统计法（绿球范围 + 两侧最近的没绿球取中点）")
    if res["method"] != "perfect":
        print(f"绿窗 ≈ {res['lo']:.0f} ~ {res['hi']:.0f} ms（宽 {res['hi'] - res['lo']:.0f} ms）")
    src = "你标记的完美点" if res.get("perfect_src") == "marked" else "绿窗中间值"
    print(f"按下 X → 完美点 ≈ {res['target']:.0f} ms（约 {res['target'] / res['frame_ms']:.1f} 帧，取{src}）")
    print(f"精度：约 ±{res['frame_ms']:.0f} ms（一帧）")
    if res["method"] == "stats":
        if res["near_early"] is None:
            print("  ！偏早那一侧没有“没绿”的球，绿窗起点可能还要更早。建议补录几个故意投早的球。")
        if res["near_late"] is None:
            print("  ！偏晚那一侧没有“没绿”的球，绿窗终点可能还要更晚。建议补录几个故意投晚的球。")
        if res["conflicts"]:
            print("  ！有没绿的球落在绿球范围中间：" + "、".join(f"{v:.0f}" for v in res["conflicts"])
                  + " ms，可能识别错了，建议按 r 复核。")
        if res["n_green"] < 5:
            print("  ！绿球少于 5 个，结果可能不稳，建议多录一些。")
    print("----------------------------------------------")


def save_csv(records_dir, video_path, data, shots):
    os.makedirs(records_dir, exist_ok=True)
    path = os.path.join(records_dir, f"录像分析_{datetime.now():%Y%m%d_%H%M%S}.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["视频", video_path])
        w.writerow(["球序号", "起点帧", "松手帧", "按住ms", "结果", "进入绿区ms", "离开绿区ms", "完美点ms", "跳过"])
        for i, sh in enumerate(shots, 1):
            def m(fr):
                return "" if fr is None else round(_ms(data, sh, fr))
            res = {True: "绿", False: "没绿", None: "?"}[sh["green"]]
            w.writerow([i, sh["s"], "" if sh["r"] is None else sh["r"], m(sh["r"]), res,
                        m(sh["zin"]), m(sh["zout"]), m(sh.get("zp")), "是" if sh["skip"] else ""])
    return path


def print_shots(data, shots):
    for i, sh in enumerate(shots, 1):
        hold = "未识别" if sh["r"] is None else f"{_ms(data, sh, sh['r']):.0f} ms"
        res = {True: "绿", False: "没绿", None: "?"}[sh["green"]]
        print(f"  第{i:>2}球  按住 {hold:>8}  {res}")


# ---------------------------------------------------------------- 入口
def probe_video(path):
    """读取视频基本信息：{fps, frames, w, h}；打不开返回 None"""
    cap, tmp = open_capture(path)
    if cap is None:
        return None
    try:
        return {
            "fps": float(cap.get(cv2.CAP_PROP_FPS) or 0),
            "frames": int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0),
            "w": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            "h": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        }
    finally:
        cap.release()
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def analyze_file(path, roi, progress=print, fps_override=None):
    """无界面分析：返回 (data, shots, res)。给了 fps_override 就严格按“帧序号 ÷ 帧率”算毫秒"""
    cap, tmp = open_capture(path)
    if cap is None:
        raise RuntimeError("视频打不开")
    try:
        fps = float(fps_override) if fps_override else (cap.get(cv2.CAP_PROP_FPS) or 60.0)
        data = scan_video(cap, roi, fps, progress, frame_time=bool(fps_override))
        shots = detect_shots(data)
        return data, shots, summarize(data, shots)
    finally:
        cap.release()
        if tmp and os.path.exists(tmp):
            os.remove(tmp)


def analyze_interactive(records_dir, getch):
    """交互式分析。getch: 读一个按键的函数。返回结果 dict 或 None"""
    print(INSTRUCTIONS)
    print("正在打开文件选择窗口……")
    path = choose_file()
    if not path:
        print("已取消。")
        return None
    cap, tmp = open_capture(path)
    if cap is None:
        print("视频打不开，换成 mp4 格式再试试。")
        return None
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if not (1 < fps < 1000):
            print("（读不到视频帧率，按 60fps 计算）")
            fps = 60.0
        if n <= 0:
            n = int(fps * MAX_SECONDS)
        W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        print(f"视频：{os.path.basename(path)} | {W}x{H} | {fps:.2f} fps | 约 {n / fps:.1f} 秒")
        if fps < 50:
            print(f"  ！帧率只有 {fps:.0f}fps，每帧 {1000 / fps:.0f} ms，精度会比较差，建议用 60fps 重录。")
        if n / fps > MAX_SECONDS:
            print(f"  ！视频较长，只分析前 {MAX_SECONDS // 60} 分钟。")

        print("\n第 1 步：在弹出的窗口里拖动进度条，找到投篮条出现的一帧，按回车，")
        print("        然后用鼠标把投篮条框起来（框紧一点，尽量别框到人），再按回车确认。")
        roi = pick_roi(cap, n, fps)
        if roi is None:
            print("已取消。")
            return None

        print("\n第 2 步：逐帧扫描中……")
        data = scan_video(cap, roi, fps)
        if data is None:
            print("没读到画面。")
            return None
        shots = detect_shots(data)
        if not shots:
            print("没识别到投篮条。可能是框选的位置不对，或者投篮之间间隔太短。")
            return None
        print(f"\n自动识别到 {len(shots)} 球：")
        print_shots(data, shots)
        res = summarize(data, shots)
        print_summary(res)

        while True:
            print("\n按 回车 = 使用这个结果；r = 打开复核窗口逐球检查/修改；q = 放弃：", end="", flush=True)
            k = getch().lower()
            print(k if k.strip() else "")
            if k in ("\r", "\n"):
                break
            if k == "q":
                return None
            if k == "r":
                print(REVIEW_HELP)
                review(data, shots)
                res = summarize(data, shots)
                print_summary(res)
        csv_path = save_csv(records_dir, path, data, shots)
        print(f"逐球数据已保存：{csv_path}")
        if not res["method"]:
            return None
        res["video"] = path
        res["video_stem"] = os.path.splitext(os.path.basename(path))[0]
        return res
    finally:
        cap.release()
        cv2.destroyAllWindows()
        cv2.waitKey(1)
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
