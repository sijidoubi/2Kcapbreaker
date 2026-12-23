# -*- coding: utf-8 -*-
"""生成一个模拟投篮条的测试视频，并用 video_analyzer 自动分析，检查结果是否接近真实绿窗"""
import os
import sys
import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import video_analyzer as va  # noqa: E402

FPS = 60
FMS = 1000 / FPS
W, H = 1280, 720
MX0, MX1, MY0, MY1 = 760, 784, 240, 460       # 投篮条位置
ZONE = (550, 620)                              # 真实绿窗（ms）
FULL_MS = 1000                                 # 投篮条走满需要的时间
HOLDS = [420, 480, 520, 545, 560, 575, 590, 600, 615, 630, 660, 720, 585, 605, 535, 640]


def draw_meter(img, frac, color, outline=(255, 255, 255)):
    h = MY1 - MY0
    top = int(MY1 - frac * h)
    if frac > 0:
        cv2.rectangle(img, (MX0 + 3, top), (MX1 - 3, MY1 - 3), color, -1)
    cv2.rectangle(img, (MX0, MY0), (MX1, MY1), outline, 2)
    for z in ZONE:
        y = int(MY1 - z / FULL_MS * h)
        cv2.line(img, (MX0 - 6, y), (MX0, y), (255, 255, 255), 2)
        cv2.line(img, (MX1, y), (MX1 + 6, y), (255, 255, 255), 2)


def make_video(path):
    rng = np.random.default_rng(0)
    base = np.zeros((H, W, 3), np.uint8)
    for y in range(H):
        base[y, :] = (40 + y * 60 // H, 70, 90 + y * 40 // H)
    events = []  # (press_frame, release_frame, green)
    f = 60
    for hold in HOLDS:
        rf = int(round(hold / FMS))
        held_ms = rf * FMS
        green = ZONE[0] <= held_ms <= ZONE[1]
        events.append((f, f + rf, green, held_ms))
        f += rf + 24 + 70
    total = f + 30
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    for i in range(total):
        img = base.copy()
        jump = 0
        ev = next((e for e in events if e[0] <= i <= e[1] + 24), None)
        if ev:
            jump = int(40 * np.sin(min(1.0, (i - ev[0]) / 50) * np.pi))
        cv2.rectangle(img, (600, 300 - jump), (680, 600 - jump), (60, 60, 200), -1)  # “球员”
        if ev:
            p, r, green, _ = ev
            frac = min(1.0, (min(i, r) - p) * FMS / FULL_MS)
            if i > r and green:
                draw_meter(img, frac, (60, 230, 60), outline=(80, 255, 80))
            else:
                draw_meter(img, frac, (90, 230, 255))
        noise = rng.normal(0, 3, img.shape)
        img = np.clip(img + noise, 0, 255).astype(np.uint8)
        vw.write(img)
    vw.release()
    return events


if __name__ == "__main__":
    out = os.path.join(HERE, "synthetic_meter.mp4")
    events = make_video(out)
    print("真实数据：")
    for k, (p, r, g, ms) in enumerate(events, 1):
        print(f"  第{k:>2}球  按住 {ms:5.0f} ms  {'绿' if g else '没绿'}")
    g_true = [e[3] for e in events if e[2]]
    print(f"真实绿窗 {ZONE[0]}~{ZONE[1]} ms；本视频里的绿球范围 {min(g_true):.0f}~{max(g_true):.0f} ms\n")

    roi = (MX0 - 8, MY0 - 4, MX1 - MX0 + 16, MY1 - MY0 + 8)
    data, shots, res = va.analyze_file(out, roi)
    print(f"识别到 {len(shots)} 球（真实 {len(events)} 球）")
    va.print_shots(data, shots)
    va.print_summary(res)

    ok = len(shots) == len(events)
    errs = []
    for sh, ev in zip(shots, events):
        if sh["r"] is None:
            ok = False
            continue
        hold = va._ms(data, sh, sh["r"])
        errs.append(abs(hold - ev[3]))
        if sh["green"] != ev[2]:
            ok = False
    if errs:
        print(f"\n按住时长最大误差 {max(errs):.1f} ms（一帧 = {FMS:.1f} ms）")
    ok = ok and errs and max(errs) <= FMS + 0.5
    print("TEST_PASS" if ok else "TEST_FAIL")
