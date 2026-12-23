# -*- coding: utf-8 -*-
"""
验证：1) 毫秒数严格按“帧序号 ÷ 帧率”算；2) 标记完美点后以它为准；
      3) 分析结果自动保存为人物，并同步到设置面板与 config.ini
全部用临时目录，不会污染真实的 config.ini / profiles.json
"""
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
import video_analyzer as va  # noqa: E402
import core  # noqa: E402

VID = os.path.join(HERE, "synthetic_meter.mp4")
ROI = (752, 236, 40, 228)
FAILS = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        FAILS.append(msg)


print("== 1. 按帧率算毫秒（fps_override=60）")
data, shots, res = va.analyze_file(VID, ROI, progress=lambda *_: None, fps_override=60)
exp = np.arange(len(data["ts"])) * 1000.0 / 60
check(np.allclose(data["ts"], exp), "时间戳 = 帧序号 × 1000/60")
check(abs(res["frame_ms"] - 1000 / 60) < 1e-6, "每帧 16.67 ms")
check(res["fps"] == 60, "结果里记录的帧率是 60")
check(res.get("perfect_src") == "center" and abs(res["target"] - (res["lo"] + res["hi"]) / 2) < 1e-6,
      "没标记时，完美点 = 绿窗中间值")
mid_default = res["target"]
print(f"     默认完美点 {mid_default:.0f} ms，绿窗 {res['lo']:.0f}~{res['hi']:.0f}")

print("== 2. 手动标记完美点")
n = 0
for sh in shots:
    if sh["green"] is True and sh["r"] is not None:
        sh["zp"] = sh["s"] + 36          # 36 帧 = 600 ms
        n += 1
res2 = va.summarize(data, shots)
check(res2.get("perfect_src") == "marked", "标记后来源变成 marked")
check(abs(res2["target"] - 600) <= 0.5, f"完美点 = 600 ms（实际 {res2['target']:.1f}）")
check(res2["n_perfect"] == n, f"用到 {n} 个标记")
check(res2["method"] == "stats" and res2["lo"] < 600 < res2["hi"], "绿窗范围仍保留，且完美点在窗口内")

print("== 3. 只标完美点、没有绿球")
orig_green = [sh["green"] for sh in shots]
for sh in shots:
    sh["green"] = None
res3 = va.summarize(data, shots)
check(res3["method"] == "perfect" and abs(res3["target"] - 600) <= 0.5, "没有绿窗数据时，也能只靠完美点得出结果")
for sh, g in zip(shots, orig_green):  # 还原
    sh["green"] = g

print("== 4. 界面：自动保存人物并填到设置面板")
tmp = tempfile.mkdtemp()
core.CONFIG_PATH = os.path.join(tmp, "config.ini")
from PySide6 import QtWidgets  # noqa: E402
import gui_app  # noqa: E402
gui_app.PROFILES_PATH = os.path.join(tmp, "profiles.json")
gui_app.CONFIG_PATH = core.CONFIG_PATH
app = QtWidgets.QApplication([])
w = gui_app.MainWindow()
data, shots, res = va.analyze_file(VID, ROI, progress=lambda *_: None, fps_override=60)
w.video_path = VID
w.ed_v_name.setText("测试人物A")
w.sp_v_fps.setValue(60)
w._on_video_done(data, shots, res)
p = w.store.get("测试人物A")
check(p is not None and w.store.active == "测试人物A", "人物已保存并设为当前")
check(p["target"] == int(round(res["target"])), f"人物目标 = 分析结果 {p['target']} ms")
check(w.cfg.delay == p["target"], "cfg.delay 同步")
check(w.sp_s_delay.value() == p["target"], "设置面板“默认目标”已自动填好")
check(f"delay_ms = {p['target']}" in open(core.CONFIG_PATH, encoding="utf-8-sig").read(), "config.ini 已写入")
check("完美点" in w.lbl_v_result.text(), "结果文字显示“完美点”")
print("     结果文字：", w.lbl_v_result.text())
w.sp_v_fps.setValue(30)
check("不是 60fps" in w.lbl_v_fps_hint.text(), "非 60fps 时给出提示")
w.sp_v_fps.setValue(60)
w.close()

print("\nTEST_PASS" if not FAILS else f"\nTEST_FAIL {FAILS}")
