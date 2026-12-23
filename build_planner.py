# -*- coding: utf-8 -*-
"""
NBA 2K27 真实规则引擎驱动的联合破冒与多方向建模求解器 (v5.0)
- 直接调用 engine_2k27.Engine2K27：
  · 精确属性上限公式 (21/21 复现)
  · 精确 15 原型 float32 OVR 定价 (< 98.9999，256/256 误差 < 1e-4)
  · 精确分身高属性联动表 (3,091 行)
  · 真实 53 枚 2K27 徽章门槛 + 精确 6 大类代币数
  · 真实 2,914 个 2K27 官方动作包门槛
  · 经 13,280 条实测数据拟合的破冒跃升函数
"""
import os
import json
import math
from datetime import datetime
import numpy as np

from engine_2k27 import (
    get_engine, ATTR_KEYS, ATTR_IDX, ATTR_CN, ATTR_CAT, ATTR_DISC,
    DISCIPLINE_ORDER, DISCIPLINE_CN, CATEGORIES, TIER_ORDER,
)

OVR_LIMIT = 98.9999
POSITIONS = ["ANY", "PG", "SG", "SF", "PF", "C"]
SPECIALIZATION_DISCIPLINES = ["未选择", "终结", "投篮", "组织", "防守", "篮板", "体格"]
BADGE_PREFS = [
    ("off", "Off · 属性点优先"),
    ("normal", "Normal · 兼顾徽章门槛"),
    ("strong", "Strong · 更积极追徽章"),
]

# 兼容旧版键名（v4.x builds.json）
LEGACY_KEY_MAP = {
    "interior_def": "interior_defense",
    "perimeter_def": "perimeter_defense",
    "off_rebound": "offensive_rebound",
    "def_rebound": "defensive_rebound",
}

# 9 个不同的余量强化方向，用于一次生成多套差异化优选卡片
ENHANCE_DIRECTIONS = [
    ("运速外防向", {"speed_with_ball": 2.8, "perimeter_defense": 2.9, "agility": 2.3, "vertical": 2.0, "block": 1.6}),
    ("三分投射向", {"three_point": 3.8, "mid_range": 2.0, "agility": 1.6, "vertical": 1.6, "interior_defense": 1.4}),
    ("速度运球向", {"speed_with_ball": 3.0, "speed": 3.2, "agility": 2.6, "vertical": 1.6, "ball_handle": 2.2}),
    ("内外双防向", {"perimeter_defense": 2.5, "interior_defense": 3.2, "speed_with_ball": 1.8, "agility": 2.0, "vertical": 1.8}),
    ("极限体格向", {"speed": 2.8, "agility": 3.0, "vertical": 3.2, "strength": 2.4}),
    ("纯外防铁闸", {"perimeter_defense": 3.8, "steal": 2.5, "agility": 2.2, "vertical": 1.8, "strength": 1.6}),
    ("切入隔扣向", {"driving_dunk": 3.8, "vertical": 2.8, "driving_layup": 2.2, "standing_dunk": 1.8, "speed": 1.6}),
    ("组织传控向", {"pass_accuracy": 3.2, "ball_handle": 2.6, "speed_with_ball": 2.6, "three_point": 2.2, "steal": 1.5}),
    ("篮板护框向", {"defensive_rebound": 3.2, "offensive_rebound": 2.4, "interior_defense": 2.6, "block": 2.8, "strength": 2.4}),
]


def inches_to_dual(inches):
    ft = int(inches) // 12
    rem = int(inches) % 12
    cm = int(math.floor(inches * 2.54 + 0.5))
    return f"{ft}'{rem}\" / {cm} cm"


def lb_to_dual(lb):
    kg = int(math.floor(lb * 0.45359237 + 0.5))
    return f"{int(lb)} lb / {kg} kg"


def normalize_targets(targets):
    out = {}
    for k, v in (targets or {}).items():
        nk = LEGACY_KEY_MAP.get(k, k)
        if nk in ATTR_IDX:
            out[nk] = v
    return out


def can_use_spec(attr_idx, spec_discipline):
    if not spec_discipline or spec_discipline == "未选择":
        return False
    return ATTR_CAT[ATTR_KEYS[attr_idx]] in (spec_discipline, "体格")


def _min_base_for_target(eng, ref_vec, attr_idx, target_val, count, height_in, caps_vec):
    """在当前构建原型参考向量 ref_vec 下，反推用 count 个破冒器至少达到 target_val 的最低基础值"""
    if count <= 0:
        return int(target_val)
    cap = int(caps_vec[attr_idx])
    target_val = min(cap, int(target_val))
    v = ref_vec.copy()
    for b in range(25, target_val + 1):
        v[attr_idx] = b
        g0 = eng._cap_breaker_g0(v, attr_idx, height_in)
        cur = b
        for _ in range(count):
            g = eng._gain_from_g0(cur, cap, g0)
            if g <= 0:
                break
            cur += g
        if cur >= target_val:
            return b
    return target_val


def _eval_base_with_breakers(eng, req_arr, reg_b, spec_b, height_in, caps_vec, ref=None, base_cache=None):
    """给定必达目标数组 req_arr (-1=留空) 和破冒分配，算出满足全部联动底线的最低基础向量、最终向量与真实 OVR"""
    if ref is None:
        ref = np.where(req_arr > 0, req_arr, 25).astype(np.int32)
        ref = eng.enforce_links_vec(ref, height_in, caps_vec)

    raw = np.full(21, 25, dtype=np.int32)
    for i in range(21):
        if req_arr[i] > 0:
            tot_b = int(reg_b[i] + spec_b[i])
            if tot_b <= 0:
                raw[i] = int(req_arr[i])
            else:
                ck = (i, int(req_arr[i]), tot_b)
                if base_cache is not None and ck in base_cache:
                    raw[i] = base_cache[ck]
                else:
                    bv = _min_base_for_target(eng, ref, i, int(req_arr[i]), tot_b, height_in, caps_vec)
                    if base_cache is not None:
                        base_cache[ck] = bv
                    raw[i] = bv
    base = eng.enforce_links_vec(raw, height_in, caps_vec)
    tot_b_vec = reg_b + spec_b
    final = eng.apply_breakers_on_vec(base, tot_b_vec, height_in, caps_vec)
    det, unc, pt = eng.calculate_ovr(base, height_in)
    return base, final, det, unc, pt


def _allocate_breakers_coupled(eng, req_arr, height_in, caps_vec,
                               search_mode, max_reg, spec_discipline, max_spec):
    """Phase 1：在真实 15 原型 OVR 与真实分身高联动约束下分配破冒器"""
    reg_b = np.zeros(21, dtype=np.int32)
    spec_b = np.zeros(21, dtype=np.int32)
    rem_reg = 28 if search_mode == "min" else max(0, int(max_reg))
    rem_spec = max(0, int(max_spec)) if spec_discipline != "未选择" else 0
    ref = np.where(req_arr > 0, req_arr, 25).astype(np.int32)
    ref = eng.enforce_links_vec(ref, height_in, caps_vec)
    base_cache = {}

    base, final, det, unc, pt = _eval_base_with_breakers(
        eng, req_arr, reg_b, spec_b, height_in, caps_vec, ref=ref, base_cache=base_cache
    )
    active = [i for i in range(21) if req_arr[i] > 25]
    if not active:
        return reg_b, spec_b, base, final, unc

    # 找出当前身高下有目标的联动对
    coupled_pairs = []
    seen_p = set()
    for src, dst, _ in eng.links_by_h.get(height_in, []):
        if src in active and dst in active:
            pair = (min(src, dst), max(src, dst))
            if pair not in seen_p:
                seen_p.add(pair)
                coupled_pairs.append(pair)

    while True:
        if search_mode == "min" and unc <= OVR_LIMIT:
            break
        if rem_reg <= 0 and rem_spec <= 0:
            break

        best = None
        best_score = 0.0

        # 1) 单项加 1 个破冒
        for i in active:
            if reg_b[i] + spec_b[i] >= 5:
                continue
            use_spec = rem_spec > 0 and can_use_spec(i, spec_discipline)
            if not use_spec and rem_reg <= 0:
                continue
            nr, ns = reg_b.copy(), spec_b.copy()
            if use_spec:
                ns[i] += 1
            else:
                nr[i] += 1
            _, _, _, n_unc, _ = _eval_base_with_breakers(
                eng, req_arr, nr, ns, height_in, caps_vec, ref=ref, base_cache=base_cache
            )
            saved = unc - n_unc
            score = saved * (1.15 if use_spec else 1.0)
            if score > best_score + 1e-4:
                best_score = score
                best = (nr, ns, 0 if use_spec else 1, 1 if use_spec else 0, n_unc)

        # 2) 成对联动项各加 1 个破冒（解开双向互锁；若单加 1 个已能压进 99 线则不再成对过冲）
        single_solved = (best is not None and best[4] <= OVR_LIMIT)
        for i1, i2 in ([] if single_solved else coupled_pairs):
            if reg_b[i1] + spec_b[i1] >= 5 or reg_b[i2] + spec_b[i2] >= 5:
                continue
            nr, ns = reg_b.copy(), spec_b.copy()
            dr = ds = 0
            ok = True
            for idx in (i1, i2):
                if rem_spec - ds > 0 and can_use_spec(idx, spec_discipline):
                    ns[idx] += 1
                    ds += 1
                elif rem_reg - dr > 0:
                    nr[idx] += 1
                    dr += 1
                else:
                    ok = False
                    break
            if not ok:
                continue
            _, _, _, n_unc, _ = _eval_base_with_breakers(
                eng, req_arr, nr, ns, height_in, caps_vec, ref=ref, base_cache=base_cache
            )
            saved_per = (unc - n_unc) / 2.0
            if saved_per > best_score + 1e-4:
                best_score = saved_per
                best = (nr, ns, dr, ds, n_unc)

        if best is None:
            break
        reg_b, spec_b, dr, ds, unc = best
        rem_reg -= dr
        rem_spec -= ds

    # 最少破冒模式下：回收任何多余的破冒器（挑删完后剩余 OVR 最低、留白最多的那一个）
    if search_mode == "min" and unc <= OVR_LIMIT:
        while True:
            best_trim = None
            for i in active:
                for is_spec in (False, True):
                    if (spec_b[i] if is_spec else reg_b[i]) <= 0:
                        continue
                    nr, ns = reg_b.copy(), spec_b.copy()
                    if is_spec:
                        ns[i] -= 1
                    else:
                        nr[i] -= 1
                    _, _, _, t_unc, _ = _eval_base_with_breakers(
                        eng, req_arr, nr, ns, height_in, caps_vec, ref=ref, base_cache=base_cache
                    )
                    if t_unc <= OVR_LIMIT:
                        if best_trim is None or t_unc < best_trim[0]:
                            best_trim = (t_unc, nr, ns)
            if best_trim is None:
                break
            unc, reg_b, spec_b = best_trim

    base, final, det, unc, pt = _eval_base_with_breakers(
        eng, req_arr, reg_b, spec_b, height_in, caps_vec, ref=ref, base_cache=base_cache
    )
    return reg_b, spec_b, base, final, unc


def _badge_thresholds_for_height(eng, height_in):
    """每个属性在当前身高下的所有真实徽章门槛集合"""
    th = [set() for _ in range(21)]
    for b in eng.badges:
        if not (b["min_h"] <= height_in <= b["max_h"]):
            continue
        for t_en, _ in TIER_ORDER:
            for r in b["tiers"].get(t_en, []):
                if r["minimum"] <= 99:
                    th[r["attribute"]].add(int(r["minimum"]))
    return th


def _allocate_breakers_beam(eng, req_arr, height_in, caps_vec,
                            search_mode, max_reg, spec_discipline, max_spec, beam_width=10):
    """深度模式 Phase 1：束搜索 (Beam Search)，每层保留 OVR 最低的 beam_width 条不同路径以跳出局部最优"""
    rem_reg_max = 28 if search_mode == "min" else max(0, int(max_reg))
    rem_spec_max = max(0, int(max_spec)) if spec_discipline != "未选择" else 0
    total_cap = rem_reg_max + rem_spec_max
    ref = np.where(req_arr > 0, req_arr, 25).astype(np.int32)
    ref = eng.enforce_links_vec(ref, height_in, caps_vec)
    base_cache = {}
    active = [i for i in range(21) if req_arr[i] > 25]

    reg0 = np.zeros(21, dtype=np.int32)
    spec0 = np.zeros(21, dtype=np.int32)
    base0, final0, _, unc0, _ = _eval_base_with_breakers(
        eng, req_arr, reg0, spec0, height_in, caps_vec, ref=ref, base_cache=base_cache
    )
    if not active or (search_mode == "min" and unc0 <= OVR_LIMIT) or total_cap <= 0:
        return reg0, spec0, base0, final0, unc0

    # beam 元素：(unc, reg_b, spec_b)
    beam = [(unc0, reg0, spec0)]
    best_overall = (unc0, reg0, spec0)

    for _step in range(total_cap):
        next_cands = []
        seen = set()
        for cur_unc, rb, sb in beam:
            used_r = int(np.sum(rb))
            used_s = int(np.sum(sb))
            for i in active:
                if rb[i] + sb[i] >= 5:
                    continue
                use_spec = (used_s < rem_spec_max) and can_use_spec(i, spec_discipline)
                if not use_spec and used_r >= rem_reg_max:
                    continue
                nr, ns = rb.copy(), sb.copy()
                if use_spec:
                    ns[i] += 1
                else:
                    nr[i] += 1
                sig = (tuple(nr.tolist()), tuple(ns.tolist()))
                if sig in seen:
                    continue
                seen.add(sig)
                _, _, _, n_unc, _ = _eval_base_with_breakers(
                    eng, req_arr, nr, ns, height_in, caps_vec, ref=ref, base_cache=base_cache
                )
                if n_unc < cur_unc - 1e-5:
                    next_cands.append((n_unc, nr, ns))
        if not next_cands:
            break
        next_cands.sort(key=lambda x: x[0])
        beam = next_cands[:beam_width]
        if beam[0][0] < best_overall[0]:
            best_overall = beam[0]
        if search_mode == "min" and beam[0][0] <= OVR_LIMIT:
            break

    _, rb_best, sb_best = best_overall
    base, final, _, unc, _ = _eval_base_with_breakers(
        eng, req_arr, rb_best, sb_best, height_in, caps_vec, ref=ref, base_cache=base_cache
    )
    return rb_best, sb_best, base, final, unc


def _local_swap_refine(eng, base, reg_b, spec_b, caps_vec, req_arr, height_in, w_arr, badge_th, pref_mult):
    """深度模式 Phase 2 尾段精修：尝试从低优先级非目标项扣 1 点，换给高优先级或刚好跨过徽章门槛的属性"""
    base = base.copy()
    _, cur_ovr, _ = eng.calculate_ovr(base, height_in)
    for _ in range(30):
        improved = False
        # 找可以安全降 1 点的低优先级属性
        donors = sorted(
            [i for i in range(21) if base[i] > (req_arr[i] if req_arr[i] > 0 else 25)],
            key=lambda i: float(w_arr[i]),
        )[:6]
        receivers = sorted(
            [i for i in range(21) if base[i] < caps_vec[i]],
            key=lambda i: -float(w_arr[i]),
        )[:8]
        for d in donors:
            test_d = base.copy()
            test_d[d] -= 1
            test_d = eng.enforce_links_vec(test_d, height_in, caps_vec)
            if test_d[d] >= base[d]:
                continue  # 被联动顶住了，扣不下来
            for r in receivers:
                if r == d or float(w_arr[r]) <= float(w_arr[d]) * 1.15:
                    continue
                cand = test_d.copy()
                cand[r] += 1
                cand = eng.enforce_links_vec(cand, height_in, caps_vec)
                _, n_ovr, _ = eng.calculate_ovr(cand, height_in)
                if n_ovr <= OVR_LIMIT:
                    # 若接收项权重显著更高，或刚好踩中徽章门槛，接受交换
                    hit_badge = pref_mult > 0 and (int(cand[r]) in badge_th[r])
                    if hit_badge or float(w_arr[r]) > float(w_arr[d]) * 1.35:
                        base = cand
                        cur_ovr = n_ovr
                        improved = True
                        break
            if improved:
                break
        if not improved:
            break
    return base


def _spend_leftover_2k27(eng, base_in, reg_b_in, spec_b_in, caps_vec, req_arr,
                         height_in, dir_weights, badge_pref,
                         rem_reg_extra=0, rem_spec_extra=0, spec_discipline="未选择", deep=False):
    """Phase 2：利用批量向量化真实 15 原型 OVR，把剩余 99 OVR 空间按强化方向花到 98.9999 极限"""
    base = base_in.copy()
    reg_b = reg_b_in.copy()
    spec_b = spec_b_in.copy()
    _, cur_ovr, _ = eng.calculate_ovr(base, height_in)
    badge_th = _badge_thresholds_for_height(eng, height_in)
    pref_mult = {"off": 0.0, "normal": 1.3, "strong": 3.0}.get(badge_pref, 1.0)
    w_arr = np.array([dir_weights.get(ATTR_KEYS[i], 0.30) * (1.45 if req_arr[i] > 0 else 1.0) for i in range(21)])

    for _ in range(220):
        if OVR_LIMIT - cur_ovr < 0.0005:
            break
        cand_indices = [i for i in range(21) if base[i] < caps_vec[i]]
        if not cand_indices:
            break

        cands = []
        for i in cand_indices:
            c = base.copy()
            c[i] += 1
            cands.append(eng.enforce_links_vec(c, height_in, caps_vec))
        mat = np.stack(cands, axis=0)
        ovrs = eng.calculate_ovr_batch(mat, height_in)

        best_pos = -1
        best_ratio = -1.0
        for idx_in_batch, attr_i in enumerate(cand_indices):
            n_ovr = float(ovrs[idx_in_batch])
            if n_ovr > OVR_LIMIT:
                continue
            d_ovr = max(0.0, n_ovr - cur_ovr)
            cand_vec = mat[idx_in_batch]
            val = float(w_arr[attr_i])
            # 顺带联动提升的附加点价值
            extra_pts = int(np.sum(cand_vec - base)) - 1
            val += extra_pts * 0.25
            # 徽章门槛跃升奖励
            if pref_mult > 0:
                nf = int(cand_vec[attr_i])
                if nf in badge_th[attr_i]:
                    val += 3.5 * pref_mult
                elif (nf + 1) in badge_th[attr_i]:
                    val += 1.4 * pref_mult
            # 关键：当 d_ovr 极小时（非获胜原型的“免费属性点”），避免无限刷无关项，给分母设下限 0.015
            ratio = val / max(0.015, d_ovr)
            if ratio > best_ratio:
                best_ratio = ratio
                best_pos = idx_in_batch

        if best_pos < 0:
            break
        base = mat[best_pos]
        cur_ovr = float(ovrs[best_pos])

    if deep:
        base = _local_swap_refine(eng, base, reg_b, spec_b, caps_vec, req_arr, height_in, w_arr, badge_th, pref_mult)

    # 固定破冒模式下，把剩余未用的破冒器按该方向加在收益最高的未满属性上
    final = eng.apply_breakers_on_vec(base, reg_b + spec_b, height_in, caps_vec)
    while rem_spec_extra > 0 or rem_reg_extra > 0:
        best_i = -1
        best_spec = False
        best_sc = 0.0
        for i in range(21):
            if reg_b[i] + spec_b[i] >= 5 or final[i] >= caps_vec[i]:
                continue
            use_spec = rem_spec_extra > 0 and can_use_spec(i, spec_discipline)
            if not use_spec and rem_reg_extra <= 0:
                continue
            g = eng.cap_breaker_step(final, i, height_in, caps_vec)
            sc = g * float(w_arr[i]) * (1.15 if use_spec else 1.0)
            if sc > best_sc:
                best_sc = sc
                best_i = i
                best_spec = use_spec
        if best_i < 0:
            break
        if best_spec:
            spec_b[best_i] += 1
            rem_spec_extra -= 1
        else:
            reg_b[best_i] += 1
            rem_reg_extra -= 1
        final = eng.apply_breakers_on_vec(base, reg_b + spec_b, height_in, caps_vec)

    det, unc, pt = eng.calculate_ovr(base, height_in)
    return base, final, reg_b, spec_b, det, unc, pt


def _build_plan_card(eng, base, final, reg_b, spec_b, caps_vec, req_arr, pos,
                     height_in, weight_lb, wingspan_in, det, unc, pt, fallback_title):
    used_reg = int(np.sum(reg_b))
    used_spec = int(np.sum(spec_b))
    legal_pos = eng.legal_positions_for_body(height_in, weight_lb, wingspan_in)
    assigned_pos = pos if (pos != "ANY" and pos in legal_pos) else legal_pos[0]

    target_boosts = []
    for i in range(21):
        if req_arr[i] > 0 and int(final[i]) > int(req_arr[i]):
            k = ATTR_KEYS[i]
            target_boosts.append((k, ATTR_CN[k], int(req_arr[i]), int(final[i]), int(final[i] - req_arr[i])))
    target_boosts.sort(key=lambda x: -x[4])

    if target_boosts:
        top_names = [x[1] for x in target_boosts[:4]]
        if all(ATTR_CAT[x[0]] == "体格" for x in target_boosts[:3]) and len(target_boosts) >= 2:
            title = "体格强化"
        else:
            title = "＋".join(top_names) + "强化"
    else:
        title = fallback_title

    badges = eng.evaluate_badges(final, height_in)
    unlocked_badges = [b for b in badges if b["tier"] != "未解锁"]
    tok_by_disc, tok_total = eng.badge_tokens(base, height_in)
    anims = eng.evaluate_animations(final, height_in)
    unlocked_anims = [a for a in anims if a["unlocked"]]

    rows = []
    for i in range(21):
        k = ATTR_KEYS[i]
        tot_b = int(reg_b[i] + spec_b[i])
        prev5 = eng.preview_5_breakers(final, i, height_in, caps_vec)
        rows.append({
            "key": k,
            "category": ATTR_CAT[k],
            "name": ATTR_CN[k],
            "base": int(base[i]),
            "final": int(final[i]),
            "cap": int(caps_vec[i]),
            "target": None if req_arr[i] <= 0 else int(req_arr[i]),
            "reg_b": int(reg_b[i]),
            "spec_b": int(spec_b[i]),
            "total_b": tot_b,
            "preview5": prev5,
        })

    return {
        "title": title,
        "pos": assigned_pos,
        "height_in": height_in,
        "weight_lb": weight_lb,
        "wingspan_in": wingspan_in,
        "status": "ok" if unc <= OVR_LIMIT else "over_budget",
        "ovr": round(det, 3),
        "uncapped_ovr": round(unc, 4),
        "archetype": pt,
        "used_reg": used_reg,
        "used_spec": used_spec,
        "used_total": used_reg + used_spec,
        "total_pts_saved": int(np.sum(final - base)),
        "total_target_gain": sum(x[4] for x in target_boosts),
        "primary_boosts": target_boosts[:4],
        "extra_boosts": target_boosts[4:],
        "base_vec": base.tolist(),
        "final_vec": final.tolist(),
        "base_attrs": {ATTR_KEYS[i]: int(base[i]) for i in range(21)},
        "final_attrs": {ATTR_KEYS[i]: int(final[i]) for i in range(21)},
        "rows": rows,
        "badges": badges,
        "unlocked_badges_count": len(unlocked_badges),
        "tokens_by_disc": tok_by_disc,
        "tokens_total": tok_total,
        "animations": anims,
        "unlocked_anims_count": len(unlocked_anims),
    }


def solve_multi_plans(targets, pos, height_in, weight_lb, wingspan_in,
                      search_mode="min", max_reg_breakers=10,
                      spec_discipline="未选择", max_spec_breakers=0, badge_pref="normal",
                      depth="fast", engine=None):
    """主求解入口：基于真实 NBA 2K27 引擎返回最多 9 套去重后的多方向优选方案
    depth: 'fast' (~0.7s) / 'deep' (束搜索 + 局部交换精修，约 2~6s)
    """
    eng = engine or get_engine()
    caps_vec = eng.compute_caps_vec(height_in, weight_lb, wingspan_in)
    norm_t = normalize_targets(targets)

    req_arr = np.full(21, -1, dtype=np.int32)
    for i, k in enumerate(ATTR_KEYS):
        v = norm_t.get(k)
        if v is not None and int(v) > 25:
            req_arr[i] = min(int(caps_vec[i]), int(v))

    is_deep = (depth == "deep")
    if is_deep:
        reg_b0, spec_b0, base0, final0, unc0 = _allocate_breakers_beam(
            eng, req_arr, height_in, caps_vec,
            search_mode=search_mode, max_reg=max_reg_breakers,
            spec_discipline=spec_discipline, max_spec=max_spec_breakers, beam_width=10,
        )
    else:
        reg_b0, spec_b0, base0, final0, unc0 = _allocate_breakers_coupled(
            eng, req_arr, height_in, caps_vec,
            search_mode=search_mode, max_reg=max_reg_breakers,
            spec_discipline=spec_discipline, max_spec=max_spec_breakers,
        )

    if unc0 > OVR_LIMIT:
        det0, _, pt0 = eng.calculate_ovr(base0, height_in)
        return [_build_plan_card(
            eng, base0, final0, reg_b0, spec_b0, caps_vec, req_arr, pos,
            height_in, weight_lb, wingspan_in, det0, unc0, pt0,
            "最接近达标方案（当前超 99 总评，建议增加破冒或微调目标）"
        )]

    rem_reg_extra = max(0, int(max_reg_breakers) - int(np.sum(reg_b0))) if search_mode == "fixed" else 0
    rem_spec_extra = max(0, int(max_spec_breakers) - int(np.sum(spec_b0))) if (
        search_mode == "fixed" and spec_discipline != "未选择"
    ) else 0

    plans = []
    seen = set()
    for dir_name, dir_w in ENHANCE_DIRECTIONS:
        b, f, rb, sb, det, unc, pt = _spend_leftover_2k27(
            eng, base0, reg_b0, spec_b0, caps_vec, req_arr, height_in,
            dir_weights=dir_w, badge_pref=badge_pref,
            rem_reg_extra=rem_reg_extra, rem_spec_extra=rem_spec_extra,
            spec_discipline=spec_discipline, deep=is_deep,
        )
        sig = (tuple(f.tolist()), tuple(rb.tolist()), tuple(sb.tolist()))
        if sig in seen:
            continue
        seen.add(sig)
        plans.append(_build_plan_card(
            eng, b, f, rb, sb, caps_vec, req_arr, pos,
            height_in, weight_lb, wingspan_in, det, unc, pt, dir_name
        ))

    plans.sort(key=lambda p: (-p["total_target_gain"], -p["unlocked_badges_count"], -p["tokens_total"]))
    return plans[:9]


# ---------------------------------------------------------------- 我的建模方案存储
class BuildStore:
    def __init__(self, path):
        self.path = path
        self.builds = {}
        self.load()

    def load(self):
        self.builds = {}
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    self.builds = dict(json.load(f))
            except Exception:
                self.builds = {}

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.builds, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def names(self):
        return list(self.builds)

    def upsert(self, name, payload):
        rec = dict(payload)
        rec["updated"] = f"{datetime.now():%Y-%m-%d %H:%M}"
        self.builds[name] = rec
        self.save()
        return rec

    def delete(self, name):
        if name in self.builds:
            del self.builds[name]
            self.save()
            return True
        return False

    def rename(self, old, new):
        if old not in self.builds or not new or new in self.builds:
            return False
        self.builds = {(new if k == old else k): v for k, v in self.builds.items()}
        self.save()
        return True
