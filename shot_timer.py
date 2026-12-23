"""
投篮节奏提示器（只提示、不代按）
- 按下指定手柄键 / 推动摇杆开始计时，到 delay 毫秒时播放一声提示音
- 松开时显示你实际按住的时长，以及和目标差多少毫秒
- 控制台里按 + / - 调整 delay（每次 5ms），按 [ / ] 每次 1ms，按 q 退出

用法示例：
  python shot_timer.py --detect                 # 先看你的键位编号
  python shot_timer.py --button 2 --delay 520   # Xbox 手柄 X 键（常见编号 2）
  python shot_timer.py --axis 3 --delay 520     # 右摇杆下拉（投篮摇杆）
  python shot_timer.py --measure                # 测绿窗：每球后按 g=绿 / x=没绿
"""
import os
import sys
import time
import math
import struct
import argparse
import msvcrt
import csv
from datetime import datetime

os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"  # 游戏在前台时也能读手柄
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import pygame

SR = 44100


def make_beep(freq=1600, ms=50, vol=0.7):
    n = int(SR * ms / 1000)
    fade = int(SR * 0.003)
    out = bytearray()
    for i in range(n):
        env = min(1.0, i / fade, (n - i) / fade)
        out += struct.pack("<h", int(vol * env * 32767 * math.sin(2 * math.pi * freq * i / SR)))
    return pygame.mixer.Sound(buffer=bytes(out))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--detect", action="store_true", help="打印所有按键/摇杆事件，用来找编号")
    ap.add_argument("--button", type=int, default=2, help="触发按键编号")
    ap.add_argument("--axis", type=int, default=None, help="改用摇杆轴触发（如右摇杆 Y 轴）")
    ap.add_argument("--threshold", type=float, default=0.6, help="摇杆触发阈值（可为负数，表示反方向）")
    ap.add_argument("--delay", type=int, default=500, help="按下后多少毫秒提示")
    ap.add_argument("--offset", type=int, default=0, help="提前量补偿（毫秒），用来抵消声音延迟")
    ap.add_argument("--joy", type=int, default=0, help="手柄序号")
    ap.add_argument("--measure", action="store_true", help="测绿窗模式（默认不响提示音）")
    ap.add_argument("--beep", action="store_true", help="测量模式下也响提示音")
    args = ap.parse_args()

    pygame.mixer.pre_init(SR, -16, 1, 256)  # 小缓冲 = 低延迟
    pygame.init()
    pygame.joystick.init()
    if pygame.joystick.get_count() == 0:
        print("没有检测到手柄，请用有线连接后重试。")
        return
    js = pygame.joystick.Joystick(args.joy)
    js.init()
    print(f"已连接：{js.get_name()}  (按键 {js.get_numbuttons()} 个, 轴 {js.get_numaxes()} 个)")

    if args.detect:
        print("检测模式：按键/推摇杆查看编号，Ctrl+C 退出")
        try:
            while True:
                for e in pygame.event.get():
                    if e.type == pygame.JOYBUTTONDOWN:
                        print(f"按键 button = {e.button}")
                    elif e.type == pygame.JOYAXISMOTION and abs(e.value) > 0.5:
                        print(f"摇杆 axis = {e.axis}  value = {e.value:+.2f}")
                time.sleep(0.005)
        except KeyboardInterrupt:
            return

    beep = make_beep()
    delay = args.delay
    pressed = False
    fired = False
    t0 = 0.0
    history = []
    play_beep = (not args.measure) or args.beep
    pending = None          # 测量模式：等待标记的上一球按住时长
    greens, misses = [], []
    csv_path = None
    if args.measure:
        csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                f"measure_{datetime.now():%Y%m%d_%H%M%S}.csv")
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(["hold_ms", "green"])
        print("【测绿窗模式】每投一球，在这个窗口按 g = 绿了，x = 没绿，s = 看统计")
        print(f"数据保存到：{csv_path}\n")

    def report():
        if not greens:
            print("  还没有绿球数据")
            return
        g = sorted(greens)
        lo, hi = g[0], g[-1]
        center = sum(g) / len(g)
        print(f"  绿球 {len(g)} 个 / 没绿 {len(misses)} 个")
        print(f"  绿窗范围 ≈ {lo:.0f} ~ {hi:.0f} ms，宽度 ≈ {hi - lo:.0f} ms，绿球平均 {center:.0f} ms")
        early = [m for m in misses if m < lo]
        late = [m for m in misses if m > hi]
        if early:
            print(f"  最接近的偏早没绿：{max(early):.0f} ms")
        if late:
            print(f"  最接近的偏晚没绿：{min(late):.0f} ms")
        print(f"  建议 --delay {round((lo + hi) / 2)}")

    def mark(is_green):
        nonlocal pending
        if pending is None:
            print("  （没有待标记的球）")
            return
        (greens if is_green else misses).append(pending)
        with open(csv_path, "a", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow([round(pending), 1 if is_green else 0])
        print(f"  已标记 {pending:.0f} ms -> {'绿' if is_green else '没绿'}")
        pending = None

    src = f"轴 {args.axis} (阈值 {args.threshold:+.2f})" if args.axis is not None else f"按键 {args.button}"
    print(f"触发：{src} | 提示时间：{delay} ms | 补偿：{args.offset} ms")
    print("+/- 调 5ms，[/] 调 1ms，q 退出\n")

    def is_down():
        if args.axis is not None:
            v = js.get_axis(args.axis)
            return v >= args.threshold if args.threshold >= 0 else v <= args.threshold
        return js.get_button(args.button) == 1

    while True:
        pygame.event.pump()
        now = time.perf_counter()
        down = is_down()

        if down and not pressed:
            pressed, fired, t0 = True, False, now
        elif pressed and not fired and (now - t0) * 1000 >= delay - args.offset:
            if play_beep:
                beep.play()
            fired = True
        elif not down and pressed:
            pressed = False
            held = (now - t0) * 1000
            diff = held - delay
            history.append(diff)
            last = history[-10:]
            avg = sum(last) / len(last)
            tag = "准" if abs(diff) <= 15 else ("晚" if diff > 0 else "早")
            if args.measure:
                if held < 80:   # 太短，多半是误触
                    continue
                pending = held
                print(f"按住 {held:6.0f} ms   -> 按 g(绿) / x(没绿)")
            else:
                print(f"按住 {held:6.0f} ms | 差 {diff:+5.0f} ms [{tag}] | 近10次平均 {avg:+5.0f} ms")

        if msvcrt.kbhit():
            k = msvcrt.getwch()
            step = {"+": 5, "=": 5, "-": -5, "]": 1, "[": -1}.get(k)
            if step:
                delay = max(50, delay + step)
                print(f"-> 提示时间 {delay} ms")
            elif args.measure and k in ("g", "G"):
                mark(True)
            elif args.measure and k in ("x", "X"):
                mark(False)
            elif args.measure and k in ("s", "S"):
                report()
            elif k in ("q", "Q"):
                if args.measure:
                    print("\n最终统计：")
                    report()
                break

        time.sleep(0.001)

    pygame.quit()


if __name__ == "__main__":
    main()
