# -*- coding: utf-8 -*-
"""
NBA 2K27 真实引擎 (v5.0) 全链路回归测试：
1) 21/21 精确属性上限
2) 256/256 混合向量 OVR 与获胜原型精确对齐 (< 1e-4)
3) 75/75 均分向量 OVR 精确对齐 (< 1e-4)
4) 53 枚真实徽章 + 精确代币 + 2,914 个官方动作包
5) 联合破冒 + 专长破冒 + 9 方向求解
6) 全部 10 个 Qt 页面离屏渲染与搜索联动
"""
import os
import sys
import json
import time
import shutil
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from engine_2k27 import Engine2K27  # noqa: E402
from build_planner import solve_multi_plans, inches_to_dual  # noqa: E402
from build_ui import QUICK_PRESETS  # noqa: E402
import numpy as np  # noqa: E402

tmp = tempfile.mkdtemp()
FAILS = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        FAILS.append(msg)


try:
    t0 = time.perf_counter()
    eng = Engine2K27()
    load_s = time.perf_counter() - t0
    check(load_s < 1.5, f"高速加载 2K27 编译缓存完成（{load_s:.3f}s）")
    check(len(eng.badges) == 53, f"真实 2K27 徽章数 = {len(eng.badges)}")
    # 校验徽章累计代币售价（铜 < 银 < 金 < 名人堂，避免只取单档增量）
    b_max = {b["key"]: b["token_cost"] for b in eng.evaluate_badges([99] * 21, 79)}
    check(b_max["posterizer"] == 7 and b_max["aerial_wizard"] == 5 and b_max["handles_for_days"] == 6,
          f"徽章累计代币售价正确（名人堂 隔扣达人={b_max['posterizer']} / 运球老手={b_max['handles_for_days']} / 空中作业={b_max['aerial_wizard']}）")
    # 校验 6'10"~7'4" 大个子重构代币精度（对标 7'1" 中锋实测 60 代币 & 2K八倍镜 43 代币）
    c71_v1 = [80, 55, 60, 95, 64, 70, 80, 55, 90, 56, 26, 84, 39, 39, 94, 94, 94, 26, 25, 94, 67]
    d71_1, tot71_1 = eng.badge_tokens(c71_v1, 85)
    check(abs(tot71_1 - 60) <= 2 and all(abs(d71_1[k] - v) <= 1 for k, v in zip(
        ["finishing", "shooting", "playmaking", "defense", "rebounding", "physicals"], [9, 10, 10, 12, 13, 6]
    )), f"7'1\" 大个子重构代币精准对齐（{list(d71_1.values())}={tot71_1} vs 实测 [9,10,10,12,13,6]=60）")
    check(len(eng.animations) == 2914, f"官方动作包数 = {len(eng.animations)}")

    # 1) 21/21 属性上限校验（参考体型） + 18 组跨身高实时热更 149/149 校验
    sample_caps = json.load(open(os.path.join(ROOT, "data_2k27/bodies/attribute_caps_sample.json"), encoding="utf-8"))["data"]
    my_caps = eng.compute_caps_vec(75, 198, 78)
    cap_ok = sum(1 for r in sample_caps if int(my_caps[r["attribute"]]) == r["cap"])
    check(cap_ok == 21, f"属性上限精确复现：{cap_ok}/21")

    live_checks = [
        (69, 145, 69, {0: 92, 1: 92, 2: 72, 5: 99}),
        (74, 165, 75, {0: 94, 1: 94, 2: 89, 3: 46, 4: 73, 5: 99, 6: 99, 7: 99, 8: 99, 9: 98, 10: 94, 11: 65, 12: 82, 13: 96, 14: 59, 15: 55, 16: 57, 17: 99, 18: 99, 19: 51, 20: 99}),
        (74, 220, 80, {0: 99, 1: 99, 2: 95, 5: 90}),
        (76, 175, 76, {2: 90, 12: 87, 14: 61}),
        (77, 175, 77, {0: 92, 1: 92, 2: 90, 3: 64, 4: 86, 5: 99, 6: 99, 7: 99, 8: 99, 9: 95, 10: 89, 11: 74, 12: 87, 13: 92, 14: 62, 15: 64, 16: 66, 17: 97, 18: 97, 19: 65, 20: 99}),
        (78, 180, 78, {2: 90, 12: 87, 13: 90, 14: 64}),
        (79, 180, 79, {0: 92, 1: 92, 2: 90, 3: 91, 4: 92, 5: 98, 6: 92, 7: 99, 8: 99, 9: 91, 10: 83, 11: 89, 12: 87, 13: 88, 14: 70, 15: 67, 16: 73, 17: 91, 18: 91, 19: 76, 20: 99}),
        (79, 270, 79, {2: 90, 12: 92, 13: 88, 14: 70, 19: 99, 17: 88}),
        (79, 215, 82, {0: 99, 1: 99, 2: 96, 5: 93, 12: 95}),
        (79, 180, 85, {0: 99, 1: 99, 2: 99, 3: 99, 5: 87, 6: 81, 12: 99, 13: 99, 14: 87, 19: 69, 20: 99}),
        (79, 270, 85, {0: 99, 1: 99, 2: 99, 3: 99, 17: 88, 19: 99, 20: 95}),
        (80, 185, 80, {2: 88, 12: 87, 13: 84, 14: 75}),
        (80, 275, 80, {2: 88, 12: 90, 14: 75}),
        (81, 185, 81, {2: 87, 12: 87, 14: 81}),
        (81, 188, 87, {0: 99, 1: 99, 2: 99, 3: 99, 4: 98, 5: 83, 6: 80, 7: 95, 8: 99, 9: 80, 10: 75, 11: 89, 12: 91, 13: 90, 14: 99, 15: 84, 16: 87, 17: 85, 18: 85, 19: 72, 20: 95}),
        (82, 200, 82, {2: 85, 12: 84, 14: 88}),
        (82, 215, 82, {0: 92, 1: 89, 2: 85, 3: 94, 4: 99, 5: 94, 6: 91, 7: 94, 8: 99, 9: 78, 10: 70, 11: 92, 12: 83, 13: 73, 14: 88, 15: 79, 16: 80, 17: 79, 18: 75, 19: 88, 20: 92}),
        (82, 240, 85, {0: 99, 1: 96, 2: 91, 5: 88}),
        (85, 220, 85, {0: 92, 1: 80, 2: 77, 5: 93}),
        (85, 262, 87, {0: 97, 1: 79, 2: 75, 3: 99, 4: 99, 5: 89, 6: 86, 7: 91, 8: 99, 9: 68, 10: 49, 11: 99, 12: 61, 13: 61, 14: 99, 15: 99, 16: 99, 17: 60, 18: 46, 19: 99, 20: 76}),
        (85, 290, 91, {0: 99, 1: 82, 2: 78, 3: 99, 4: 99, 5: 80, 6: 78, 7: 91, 8: 99, 9: 61, 10: 43, 11: 99, 12: 57, 13: 67, 14: 99, 15: 99, 16: 99, 17: 52, 18: 37, 19: 99, 20: 72}),
        (88, 230, 88, {0: 92, 1: 72, 2: 69, 3: 99, 4: 99, 5: 90, 6: 89, 7: 89, 8: 99, 9: 65, 10: 44, 11: 91, 12: 62, 13: 53, 14: 99, 15: 84, 16: 85, 17: 62, 18: 47, 19: 81, 20: 73}),
    ]
    live_ok = live_tot = 0
    for h, w_lb, ws, exp in live_checks:
        cv = eng.compute_caps_vec(h, w_lb, ws)
        for idx, sv in exp.items():
            live_tot += 1
            if int(cv[idx]) == sv:
                live_ok += 1
    check(live_ok == live_tot, f"18 组跨身高实时热更上限零误差对齐：{live_ok}/{live_tot}")

    # 2) 256/256 混合向量 OVR + 获胜原型校验
    mixed = json.load(open(os.path.join(ROOT, "data_2k27/overall/mixed_vectors.json"), encoding="utf-8"))["data"]
    max_err = 0.0
    pt_ok = 0
    for r in mixed:
        _, unc, pt = eng.calculate_ovr(r["values"], 75)
        max_err = max(max_err, abs(unc - r["uncapped"]))
        if pt == r["uncapped_player_type"]:
            pt_ok += 1
    check(max_err < 1e-4 and pt_ok == 256, f"256 组混合向量 OVR max_err={max_err:.6f}，获胜原型={pt_ok}/256")

    # 3) 75/75 均分向量校验
    unif = json.load(open(os.path.join(ROOT, "data_2k27/overall/uniform_ratings.json"), encoding="utf-8"))["data"]
    u_err = max(abs(eng.calculate_ovr([r["rating"]] * 21, 75)[0] - r["detailed"]) for r in unif)
    check(u_err < 1e-4, f"75 组均分向量 OVR max_err={u_err:.6f}")

    # 3.5) 13,280 条破冒实测精准度校验（K=16 + 14档台阶）
    cb_rows = json.load(open(os.path.join(ROOT, "data_2k27/cap_breakers/gains_by_rating.json"), encoding="utf-8"))["data"]
    cb_ex = cb_tot = cb_es = 0
    for sc in ("near_caps", "isolated"):
        base0 = my_caps.copy() if sc == "near_caps" else np.full(21, 25, dtype=np.int32)
        by_ar = {}
        for row in cb_rows:
            if row["scenario"] == sc:
                by_ar.setdefault((row["attribute"], row["rating"]), {})[row["application"]] = row["gain"]
        for (a, r), apps in by_ar.items():
            v = base0.copy()
            v[a] = r
            g0 = eng._cap_breaker_g0(v, a, 75)
            cur = r
            for app in range(5):
                if app not in apps:
                    continue
                pg = eng._gain_from_g0(cur, int(my_caps[a]), g0)
                cb_tot += 1
                if pg == apps[app]:
                    cb_ex += 1
                cb_es += abs(pg - apps[app])
                cur += apps[app]
    cb_pct = cb_ex / cb_tot * 100.0
    cb_mae = cb_es / cb_tot
    check(cb_pct >= 92.0 and cb_mae < 0.09, f"13,280 条破冒实测精准度：零误差命中 {cb_pct:.2f}% ({cb_ex}/{cb_tot})，MAE={cb_mae:.4f}")
    check(inches_to_dual(75) == "6'3\" / 191 cm", f"公英双显四舍五入正确：{inches_to_dual(75)}")

    # 4) 多方向求解（快速 + 深度束搜索）
    p0 = QUICK_PRESETS["6'7\" 持球3D (201cm)"]
    t1 = time.perf_counter()
    plans_min = solve_multi_plans(p0["targets"], p0["pos"], p0["height"], p0["weight"], p0["wingspan"],
                                  search_mode="min", badge_pref="normal", depth="fast", engine=eng)
    dt = time.perf_counter() - t1
    check(len(plans_min) >= 6 and all(p["uncapped_ovr"] <= 98.9999 for p in plans_min),
          f"最少破冒器 9 方向快速求解生成 {len(plans_min)} 套合法方案（耗时 {dt:.2f}s）")

    p1 = QUICK_PRESETS["6'8\" 203cm 锋卫"]
    t2 = time.perf_counter()
    plans_deep = solve_multi_plans(p1["targets"], p1["pos"], p1["height"], p1["weight"], p1["wingspan"],
                                   search_mode="fixed", max_reg_breakers=10,
                                   spec_discipline="投篮", max_spec_breakers=2, badge_pref="strong",
                                   depth="deep", engine=eng)
    dt2 = time.perf_counter() - t2
    check(len(plans_deep) >= 5 and plans_deep[0]["status"] == "ok",
          f"深度束搜索+2专长破冒生成 {len(plans_deep)} 套方案（耗时 {dt2:.2f}s，首方案 {plans_deep[0]['used_reg']}普+{plans_deep[0]['used_spec']}专，{plans_deep[0]['unlocked_badges_count']}徽章，{plans_deep[0]['tokens_total']}代币）")

    # 4b) 6'9" 原型翻转破冒专项回归（对标网站 21 破冒：三分 56->80 + 抢断 80->90）
    t_flip = {
        "driving_dunk": 99, "three_point": 80, "pass_accuracy": 80, "ball_handle": 72, "speed_with_ball": 75,
        "interior_defense": 84, "perimeter_defense": 85, "steal": 90, "block": 99,
        "offensive_rebound": 80, "speed": 85, "agility": 85, "vertical": 90,
    }
    plans_flip = solve_multi_plans(
        t_flip, pos="SF", height_in=81, weight_lb=188, wingspan_in=87,
        search_mode="min", max_reg_breakers=26, depth="fast", engine=eng,
    )
    pf0 = plans_flip[0]
    all_met = all(pf0["final_attrs"][k] >= v for k, v in t_flip.items())
    check(pf0["status"] == "ok" and all_met and pf0["used_total"] <= 21,
          f"6'9\" 原型翻转破冒达标：{pf0['used_total']} 破冒（OVR={pf0['ovr']:.4f}，三分 {pf0['base_attrs']['three_point']}→{pf0['final_attrs']['three_point']}）")

    # 4c) 专长破冒强制优先使用回归（选 2 个防守专长，必须用满 2 个专长破冒并减少普通破冒数）
    t_pf_spec = {
        "standing_dunk": 90, "three_point": 80, "pass_accuracy": 99,
        "interior_defense": 77, "block": 93, "offensive_rebound": 99, "defensive_rebound": 99,
        "speed": 70, "agility": 60, "strength": 96, "vertical": 83,
    }
    ps_def = solve_multi_plans(
        t_pf_spec, pos="PF", height_in=83, weight_lb=257, wingspan_in=89,
        search_mode="min", max_reg_breakers=26, spec_discipline="防守", max_spec_breakers=2,
        depth="fast", engine=eng,
    )
    pd0 = ps_def[0]
    spec_used_attrs = {r["name"]: r["spec_b"] for r in pd0["rows"] if r["spec_b"] > 0}
    spec_cats = {r["category"] for r in pd0["rows"] if r["spec_b"] > 0}
    check(pd0["status"] == "ok" and pd0["used_spec"] == 2 and spec_cats == {"防守"} and pd0["used_reg"] <= 21,
          f"防守专长 2 个严格落防守且省普通破冒：{pd0['used_reg']}普+{pd0['used_spec']}专（专长落点 {spec_used_attrs}）")

    # 4d) 26 常规 + 2 专长 = 28 总破冒硬上限校验（绝不允许用出 27/28 个常规破冒）
    t_extreme = {k: 99 for k in [
        "close_shot", "driving_layup", "driving_dunk", "standing_dunk",
        "three_point", "pass_accuracy", "ball_handle", "perimeter_defense",
        "steal", "block", "defensive_rebound", "speed", "agility", "strength", "vertical",
    ]}
    p_lim_no_spec = solve_multi_plans(
        t_extreme, pos="PG", height_in=78, weight_lb=223, wingspan_in=84,
        search_mode="min", max_reg_breakers=99, spec_discipline="未选择", max_spec_breakers=9,
        depth="fast", engine=eng,
    )[0]
    p_lim_with_spec = solve_multi_plans(
        t_extreme, pos="PG", height_in=78, weight_lb=223, wingspan_in=84,
        search_mode="fixed", max_reg_breakers=99, spec_discipline="防守", max_spec_breakers=9,
        depth="fast", engine=eng,
    )[0]
    check(
        p_lim_no_spec["used_reg"] <= 26 and p_lim_no_spec["used_spec"] == 0
        and p_lim_with_spec["used_reg"] <= 26 and p_lim_with_spec["used_spec"] <= 2
        and p_lim_with_spec["used_total"] <= 28,
        f"26常规+2专长=28硬上限生效（无专长 {p_lim_no_spec['used_reg']}普+{p_lim_no_spec['used_spec']}专，带专长 {p_lim_with_spec['used_reg']}普+{p_lim_with_spec['used_spec']}专）",
    )

    # 5) Qt 全 10 页离屏渲染与检索
    import core  # noqa: E402
    import gui_app  # noqa: E402
    core.CONFIG_PATH = gui_app.CONFIG_PATH = os.path.join(tmp, "config.ini")
    gui_app.PROFILES_PATH = os.path.join(tmp, "profiles.json")
    gui_app.BUILDS_PATH = os.path.join(tmp, "builds.json")

    from PySide6 import QtWidgets  # noqa: E402
    app = QtWidgets.QApplication([])
    app.setStyleSheet(gui_app.DARK_QSS)
    w = gui_app.MainWindow()
    w.show()
    for i in range(10):
        w._switch_page(i)
    check(w.page_badges.tbl.rowCount() == 53, f"徽章门槛页完整显示 {w.page_badges.tbl.rowCount()} 枚真实徽章")
    w.page_anims.ed_search.setText("Curry")
    check(w.page_anims.tbl.rowCount() >= 1, f"动作包页搜索 Curry 命中 {w.page_anims.tbl.rowCount()} 条")
    w.page_build_planner._select_plan(1)
    check(w.page_build_planner.tbl_detail.rowCount() == 21, "切换方案卡片刷新 21 项明细表正常")
    check("QToolTip" in gui_app.DARK_QSS, "全局 QToolTip 深色气泡样式已配置（防悬停黑框）")
    # 触发破冒面板绘制并验证未投破冒项右侧显示满 5 破可达值
    w.page_build_planner.tbl_detail.resize(1100, 420)
    w.page_build_planner.tbl_detail.grab()
    fin_tips = [tip for _, tip, _, k in w.page_build_planner.tbl_detail._hit_cells if k == 5]
    check(len(fin_tips) == 21 and any("若砸满 5 个破冒可达" in t for t in fin_tips),
          "破冒面板未分配破冒项右侧已改为显示满 5 破可达值与悬停提示")
    from badge_wall_ui import BadgePillCard, _split_stem_tier  # noqa: E402
    check(_split_stem_tier("off_ball_pest_hof") == ("offballpest", "名人堂")
          and _split_stem_tier("无球跑位杀手_金") == ("无球跑位杀手", "金")
          and _split_stem_tier("posterizer", folder_tier="银") == ("posterizer", "银"),
          "外置 4 档原图文件名与子目录解析正确")
    bw = w.page_build_planner.badge_wall
    bw_cards = bw.findChildren(BadgePillCard)
    check(len(bw_cards) == w.page_build_planner.plans[1]["unlocked_badges_count"] and len(bw_cards) > 0,
          f"金属质感徽章墙渲染 {len(bw_cards)} 张徽章卡片（含 53 枚定制盾徽图标）正常")
    bw._toggle_expand()
    check(bw.body.isHidden(), "徽章墙点击标题可折叠隐藏")
    bw._toggle_expand()
    check(not bw.body.isHidden(), "徽章墙点击标题可重新展开")
    check(w.page_build_planner.sp_reg_b.maximum() == 26, f"界面常规破冒器上限为 {w.page_build_planner.sp_reg_b.maximum()}（26+2=28）")
    from build_ui import AttributeBadgesDialog  # noqa: E402
    dlg = AttributeBadgesDialog(w, eng, "three_point", 74, 89, 99, [75] * 21)
    check(dlg.tbl.rowCount() == 6, f"点击属性弹出关联徽章卡点窗口正常（三分命中 {dlg.tbl.rowCount()} 枚）")
    dlg.close()
    # 6) 离线一机一码授权（Ed25519 公私钥 + 激活弹窗 + 发码器 UI）测试
    import license_mgr as licmgr  # noqa: E402
    import keygen_tool  # noqa: E402
    kd = json.load(open(os.path.join(ROOT, "owner_tools", "owner_private_key.json"), encoding="utf-8"))
    seed = bytes.fromhex(kd["private_seed_hex"])
    my_mid = licmgr.get_machine_id()
    my_tok = licmgr.sign_license(seed, my_mid, note="测试用户", expire_date="0")
    ok_t, info_t = licmgr.verify_license_token(my_tok, expected_machine_id=my_mid)
    ok_bad, _ = licmgr.verify_license_token(my_tok, expected_machine_id="1111-2222-3333-4444")
    check(ok_t and not ok_bad and info_t["note"] == "测试用户", f"Ed25519 一机一码验签与防拷贝正常（本机码 {my_mid}）")
    lic_dlg = gui_app.LicenseDialog(initial_err="尚未激活")
    check(lic_dlg.ed_mid.text() == my_mid, "离线激活弹窗正常显示本机机器码")
    lic_dlg.close()

    # 测试第一梯队新功能（1/2/4/5）：主宰与隔扣、滑条刻度、三标签属性弹窗、徽章/主宰潜力、上限变化高亮、单项帮填撤销与缺失胶囊
    from build_ui import AttributeBadgesDialog, BadgePotentialDialog, TakeoverPotentialDialog
    check(len(eng.contact_dunks()) == 12, f"官方隔扣包数量 = {len(eng.contact_dunks())}")
    tks_all = eng.evaluate_takeovers(eng.compute_caps_vec(79, 215, 82))
    check(len(tks_all) == 19, f"2K27 专精主宰数量 = {len(tks_all)}")

    bp = w.page_build_planner
    bp.show()
    # 1) 滑条刻度、悬停/拖动悬浮卡 & 全维度 3 标签属性弹窗（切入扣篮同时关联徽章、隔扣包、主宰）
    from build_ui import _TickBubble
    dd_sl = bp.attr_sliders["driving_dunk"]
    dd_ticks = dd_sl._ticks
    check(len(dd_ticks["badge"]) > 0 and len(dd_ticks["dunk"]) > 0 and len(dd_ticks["takeover"]) > 0,
          f"切入扣篮滑条三类刻度正常（徽章{len(dd_ticks['badge'])}/隔扣{len(dd_ticks['dunk'])}/主宰{len(dd_ticks['takeover'])}）")
    cs_sl = bp.attr_sliders["close_shot"]
    cs_sl.setValue(89)
    drag_hit = cs_sl._find_drag_tick(89)
    check(drag_hit == ("badge", 90), f"近距离投篮 89 时自动高亮前方卡点 90（命中 {drag_hit}）")
    cs_sl._show_bubble_for(drag_hit)
    bubble = _TickBubble.instance()
    check(bubble.isVisible() and "90" in bubble.lbl_main.text() and "差1点" in bubble.lbl_main.text(),
          "刻度悬浮卡正确显示 徽章名称 + 90 · 差1点")
    bubble.hide()
    dd_dlg = AttributeBadgesDialog(bp, eng, "driving_dunk", 79, 89, 96, bp.active_vec_for_tables())
    check(dd_dlg.tabs.count() == 3 and dd_dlg.tbl.rowCount() >= 2 and dd_dlg.tbl_dunk.rowCount() >= 4 and dd_dlg.tbl_tk.rowCount() >= 1,
          "点击属性弹出 3 标签卡点窗口（徽章/隔扣包/主宰）正常")
    dd_dlg.close()

    # 2) 徽章潜力 & 主宰潜力弹窗 + 按钮文字
    check("/53" in bp.btn_badge_pot.text() and "/19" in bp.btn_tk_pot.text(),
          f"顶部潜力按钮正常（{bp.btn_badge_pot.text()} ｜ {bp.btn_tk_pot.text()}）")
    bpot_dlg = BadgePotentialDialog(bp, eng, 79, 215, 82, eng.compute_caps_vec(79, 215, 82))
    tpot_dlg = TakeoverPotentialDialog(bp, eng, 79, 215, 82, eng.compute_caps_vec(79, 215, 82))
    check(bpot_dlg.tbl.rowCount() == 53, "徽章潜力弹窗完整渲染 53 枚徽章")
    bpot_dlg.close()
    tpot_dlg.close()

    # 4) 调整臂展触发上限变化 ↑ / ↓ 绿红提示
    old_wg = bp.current_wingspan()
    new_wg = old_wg + 2 if old_wg + 2 <= bp.sl_wing.maximum() else old_wg - 2
    bp.sl_wing.setValue(new_wg)
    deltas = [bp.attr_caps[k].text() for k in ("three_point", "block", "driving_dunk", "close_shot") if ("↑" in bp.attr_caps[k].text() or "↓" in bp.attr_caps[k].text())]
    check(len(deltas) >= 1, f"调整臂展实时显示上限变化 ↑/↓ 提示正常（如 {deltas[0] if deltas else '无'}）")

    # 5) 逐项 ✦ 帮填与 ↶ 撤销 + 缺失关键项胶囊栏
    bp._clear_all_targets()
    check(not bp.missing_keys_frame.isHidden() and bp.missing_pills_lay.count() >= 4,
          f"清空目标后显示缺失关键项胶囊栏（{bp.missing_pills_lay.count()} 个胶囊）")
    check(bp.attr_assist_btns["three_point"].text() == "✦", "空白属性显示 ✦ 帮填单项按钮")
    bp._on_attr_assist_click("three_point")
    check(bp.attr_spins["three_point"].value() >= 70 and bp.attr_assist_btns["three_point"].text() == "↶",
          f"点击 ✦ 帮填三分={bp.attr_spins['three_point'].value()} 并切换为 ↶ 撤销")
    bp._on_attr_assist_click("three_point")
    check(bp.attr_spins["three_point"].value() == 24 and bp.attr_assist_btns["three_point"].text() == "✦",
          "点击 ↶ 撤销帮填恢复留空正常")

    # 测试发码器窗口（使用临时台账文件，不污染作者真实台账）
    orig_rec = keygen_tool.RECORDS_FILE
    keygen_tool.RECORDS_FILE = os.path.join(tmp, "test_records.json")
    try:
        kg = keygen_tool.KeygenWindow()
        check(kg.max_seats == 5, "发码器默认名额上限 = 5 台")
        kg.close()
    finally:
        keygen_tool.RECORDS_FILE = orig_rec

    w.close()
    check(True, "全部 10 个 Qt 页面离屏渲染通过")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\nV5_2K27_ALL_PASS" if not FAILS else f"\nV5_2K27_FAIL {FAILS}")
sys.exit(1 if FAILS else 0)
