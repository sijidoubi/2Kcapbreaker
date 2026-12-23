# -*- coding: utf-8 -*-
"""
验证 v4.1：
1) 21 项标准属性与公英双显
2) 属性联动底线传播 (enforce_links)
3) 联合破冒 + 专长破冒 (0/2) + 多方向优选卡片网格 + 5 破冒预览
4) 99 OVR 样本最小二乘权重校准器
5) 全部 10 个 Qt 页面离屏渲染与卡片点击/方案载入联动
"""
import os
import sys
import shutil
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from build_data import BuildDataStore, ATTR_KEYS  # noqa: E402
from build_planner import (  # noqa: E402
    compute_caps, enforce_links, solve_multi_plans,
    calibrate_weights_from_samples,
)
from build_ui import QUICK_PRESETS  # noqa: E402

tmp = tempfile.mkdtemp()
FAILS = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        FAILS.append(msg)


try:
    check(len(ATTR_KEYS) == 21, f"属性总数 = 21（实际 {len(ATTR_KEYS)}）")
    ds = BuildDataStore(os.path.join(tmp, "build_data.json"))
    check(os.path.exists(ds.path), "自动生成 v4.1 build_data.json")

    # 1. 属性联动测试
    caps = compute_caps(79, 215, 82)
    base_enforced, forced = enforce_links({"driving_dunk": 89, "three_point": 87}, caps, ds.links)
    check(base_enforced["driving_layup"] >= 76 and base_enforced["vertical"] >= 74 and base_enforced["mid_range"] >= 77,
          f"属性联动正确：上篮={base_enforced['driving_layup']}, 弹跳={base_enforced['vertical']}, 中投={base_enforced['mid_range']}")

    # 2. 最少破冒器 + 多方向方案卡片测试（用用户同款 6'7" 10 项输入）
    p0 = QUICK_PRESETS["6'7\" 持球3D (201cm)"]
    plans_min = solve_multi_plans(
        p0["targets"], p0["pos"], p0["height"], p0["weight"], p0["wingspan"], ds,
        search_mode="min", badge_pref="normal",
    )
    check(len(plans_min) >= 4, f"最少破冒器模式生成多套差异化方案（共 {len(plans_min)} 套）")
    for idx, pl in enumerate(plans_min[:4]):
        print(f"     方案{idx+1}: {pl['title']} | OVR {pl['ovr']:.2f} | 破冒 {pl['used_reg']}+{pl['used_spec']} | 徽章 {pl['unlocked_badges_count']}")
    # 检查 5 破冒预览列格式
    row_sd = next(r for r in plans_min[0]["rows"] if r["key"] == "standing_dunk")
    check(len(row_sd["preview5"]) == 5 and row_sd["preview5"][0].startswith("+"),
          f"5破冒预览正常（原地扣篮 {row_sd['final']}: {' '.join(row_sd['preview5'])}）")

    # 3. 固定破冒器 + 2 个专长破冒器测试（6'8" 203cm 锋卫）
    p1 = QUICK_PRESETS["6'8\" 203cm 锋卫"]
    plans_fix = solve_multi_plans(
        p1["targets"], p1["pos"], p1["height"], p1["weight"], p1["wingspan"], ds,
        search_mode="fixed", max_reg_breakers=10, spec_discipline="投篮", max_spec_breakers=2, badge_pref="strong",
    )
    check(len(plans_fix) >= 3 and plans_fix[0]["status"] == "ok",
          f"指定数量+专长破冒生成 {len(plans_fix)} 套方案，首方案用破冒 {plans_fix[0]['used_reg']}普+{plans_fix[0]['used_spec']}专")
    check(plans_fix[0]["used_spec"] <= 2 and plans_fix[0]["used_reg"] <= 10, "破冒器总数未超上限")

    # 4. 本地 99 OVR 样本权重校准器测试
    samples = [
        {"height": 79, "wingspan": 82, "attrs": pl["base_attrs"]}
        for pl in plans_min[:4]
    ]
    _, mae = calibrate_weights_from_samples(samples, ds)
    check(mae < 5.0, f"99 OVR 样本最小二乘权重校准通过（拟合平均误差 {mae:.2f}%）")

    # 5. 全 Qt 界面离屏渲染与交互测试
    import core  # noqa: E402
    import gui_app  # noqa: E402
    core.CONFIG_PATH = gui_app.CONFIG_PATH = os.path.join(tmp, "config.ini")
    gui_app.PROFILES_PATH = os.path.join(tmp, "profiles.json")
    gui_app.BUILD_DATA_PATH = os.path.join(tmp, "build_data_ui.json")
    gui_app.BUILDS_PATH = os.path.join(tmp, "builds.json")

    from PySide6 import QtWidgets  # noqa: E402
    app = QtWidgets.QApplication([])
    app.setStyleSheet(gui_app.DARK_QSS)
    w = gui_app.MainWindow()
    w.show()
    for i in range(10):
        w._switch_page(i)
    bp = w.page_build_planner
    check(len(bp.plans) >= 4 and len(bp.plan_cards) == len(bp.plans),
          f"UI 生成并渲染 {len(bp.plan_cards)} 张多方向方案卡片")
    if len(bp.plans) > 1:
        bp._select_plan(1)
        check(bp.active_plan_idx == 1 and bp.tbl_detail.rowCount() == 21, "点击切换方案卡片并刷新 21 项明细表正常")
    bp._apply_preset("6'8\" 203cm 锋卫")
    check(bp.current_height() == 80 and len(bp.plans) >= 1, "切换 203cm 模板并重新求解正常")
    w.close()
    check(True, "全部 10 个 Qt 页面离屏渲染通过")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\nBUILD_LAB_V41_PASS" if not FAILS else f"\nBUILD_LAB_V41_FAIL {FAILS}")
sys.exit(1 if FAILS else 0)
