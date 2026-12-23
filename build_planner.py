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
MAX_REG_BREAKERS = 26
MAX_SPEC_BREAKERS = 2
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
    """NBA 2K27 官方规则：体格已独立为第 6 个专长学科，专长破冒严格限定用于所选学科本身"""
    if not spec_discipline or spec_discipline == "未选择":
        return False
    return ATTR_CAT[ATTR_KEYS[attr_idx]] == spec_discipline


def _min_base_table_for_pt(eng, pt, req_arr, height_in, caps_vec):
    """在指定获胜原型 pt 下，预计算全部 21 项属性吃 0..5 个破冒器所需的最低基础值 (21, 6)"""
    w_vec = eng.ovr_weights[height_in][pt, :]
    w_max = float(np.max(w_vec))
    tbl = np.full((21, 6), 25, dtype=np.int32)
    for i in range(21):
        if req_arr[i] <= 0:
            continue
        tgt = min(int(caps_vec[i]), int(req_arr[i]))
        tbl[i, 0] = tgt
        wn = float(w_vec[i]) / max(1e-6, w_max)
        cap = int(caps_vec[i])
        for k in range(1, 6):
            best_b = tgt
            for b in range(25, tgt + 1):
                cur = b
                for _ in range(k):
                    g = eng._gain_from_wn(cur, cap, wn)
                    if g <= 0:
                        break
                    cur += g
                if cur >= tgt:
                    best_b = b
                    break
            tbl[i, k] = best_b
    return tbl


def _eval_with_tbl(eng, tbl, active, reg_b, spec_b, height_in, caps_vec):
    """用预计算表 tbl 计算当前破冒分配的联动基础向量与真实 15 原型 OVR"""
    raw = np.full(21, 25, dtype=np.int32)
    tot_b = reg_b + spec_b
    for i in active:
        raw[i] = int(tbl[i, int(tot_b[i])])
    base = eng.enforce_links_vec(raw, height_in, caps_vec)
    det, unc, actual_pt = eng.calculate_ovr(base, height_in)
    return base, det, unc, actual_pt


def _ovrs_all15(eng, vec21, height_in):
    r = np.asarray(vec21, dtype=np.int32)
    s = eng.rating_scale[np.arange(21), r]
    ws = eng.ovr_weights[height_in] * s
    raw = np.sum(ws * r.astype(np.float32), axis=1, dtype=np.float32) / np.sum(ws, axis=1, dtype=np.float32)
    in0, in1, out0, out1 = eng.ovr_lerp[height_in]
    return out0 + ((raw - in0) / (in1 - in0)) * (out1 - out0)


def _nudge_to_pt(eng, base, target_pt, height_in, caps_vec):
    """当基础向量 OVR <= 99 但获胜原型尚未翻到 target_pt 时，用极少剩余 OVR 补强 target_pt 专属低权属性触发原型翻转"""
    v = base.copy()
    ov = _ovrs_all15(eng, v, height_in)
    cur_pt = int(np.argmax(ov))
    cur_max = float(ov[cur_pt])
    if cur_pt == target_pt:
        return v, cur_max, True
    if cur_max > OVR_LIMIT or float(cur_max - ov[target_pt]) > 2.2:
        return v, cur_max, False
    w_t = eng.ovr_weights[height_in][target_pt]
    for _ in range(36):
        cur_pt = int(np.argmax(ov))
        cur_max = float(ov[cur_pt])
        if cur_pt == target_pt:
            return v, cur_max, True
        gap = float(cur_max - ov[target_pt])
        w_r = eng.ovr_weights[height_in][cur_pt]
        cands = [i for i in range(21) if v[i] < caps_vec[i] and w_t[i] > w_r[i]]
        if not cands:
            break
        best = None
        for i in cands:
            nv = v.copy()
            nv[i] += 1
            nv = eng.enforce_links_vec(nv, height_in, caps_vec)
            nov = _ovrs_all15(eng, nv, height_in)
            nmax = float(np.max(nov))
            if nmax > OVR_LIMIT:
                continue
            d_gap = gap - float(nmax - nov[target_pt])
            if d_gap > 1e-5:
                sc = d_gap / max(0.005, nmax - cur_max)
                if best is None or sc > best[0]:
                    best = (sc, nv, nov)
        if best is None:
            break
        _, v, ov = best
    return v, float(np.max(ov)), int(np.argmax(ov)) == target_pt


def _targets_met_truly(eng, base, tot_b, active, req_arr, height_in, caps_vec):
    """用 base 真实获胜原型的破冒跃升严格校验：所有必达目标是否全部达成"""
    fin = eng.apply_breakers_on_vec(base, tot_b, height_in, caps_vec)
    for i in active:
        if int(fin[i]) < int(req_arr[i]):
            return False, fin
    return True, fin


def _eval_feasible_for_pt(eng, target_pt, tbl, active, req_arr, reg_b, spec_b, height_in, caps_vec):
    """评估破冒分配在 target_pt 下是否真正可行（若 OVR<=99 但差一点翻原型，自动尝试微补原型翻转）"""
    base, _, unc, actual_pt = _eval_with_tbl(eng, tbl, active, reg_b, spec_b, height_in, caps_vec)
    tot_b = reg_b + spec_b
    if unc > OVR_LIMIT:
        ok, fin = _targets_met_truly(eng, base, tot_b, active, req_arr, height_in, caps_vec)
        return False, base, fin, unc
    ok, fin = _targets_met_truly(eng, base, tot_b, active, req_arr, height_in, caps_vec)
    if ok:
        return True, base, fin, unc
    if actual_pt != target_pt:
        nv, nunc, flipped = _nudge_to_pt(eng, base, target_pt, height_in, caps_vec)
        if flipped and nunc <= OVR_LIMIT:
            ok2, fin2 = _targets_met_truly(eng, nv, tot_b, active, req_arr, height_in, caps_vec)
            if ok2:
                return True, nv, fin2, nunc
    return False, base, fin, unc


def _trim_and_swap_feasible(eng, target_pt, tbl, active, req_arr, reg_b, spec_b, height_in, caps_vec,
                            search_mode, spec_discipline, max_reg, max_spec):
    """在已可行解上反复做「回收多余破冒 + 1换1降OVR + 2换1减破冒」，压到全局极小破冒数"""
    reg_b = reg_b.copy()
    spec_b = spec_b.copy()
    ok, base, fin, unc = _eval_feasible_for_pt(
        eng, target_pt, tbl, active, req_arr, reg_b, spec_b, height_in, caps_vec
    )
    if not ok:
        return reg_b, spec_b, base, fin, unc, False

    def _do_trim(rb, sb, cur_u, cur_b, cur_f):
        if search_mode != "min":
            return rb, sb, cur_u, cur_b, cur_f
        # 只回收普通破冒器 reg_b，保留用户选定的免费专长破冒器 spec_b
        while True:
            best_trim = None
            for i in active:
                if rb[i] <= 0:
                    continue
                nr = rb.copy()
                nr[i] -= 1
                tok, nb, tf, nu = _eval_feasible_for_pt(
                    eng, target_pt, tbl, active, req_arr, nr, sb, height_in, caps_vec
                )
                if tok and (best_trim is None or nu < best_trim[0]):
                    best_trim = (nu, nr, sb, nb, tf)
            if best_trim is None:
                break
            cur_u, rb, sb, cur_b, cur_f = best_trim
        return rb, sb, cur_u, cur_b, cur_f

    reg_b, spec_b, unc, base, fin = _do_trim(reg_b, spec_b, unc, base, fin)

    # 1 换 1 降 OVR + 2 换 1 直接减破冒数
    for _ in range(12):
        improved = False
        # 优先尝试 2 换 1（仅最少破冒模式：从 d 拆 2 个、给 r 加 1 个，净省 1 个破冒）
        if search_mode == "min":
            best_2to1 = None
            donors2 = [i for i in active if reg_b[i] >= 2]
            receivers = [i for i in active if reg_b[i] + spec_b[i] < 5]
            for d in donors2:
                for r in receivers:
                    if r == d:
                        continue
                    nr, ns = reg_b.copy(), spec_b.copy()
                    nr[d] -= 2
                    nr[r] += 1
                    tok, nb, tf, nu = _eval_feasible_for_pt(
                        eng, target_pt, tbl, active, req_arr, nr, ns, height_in, caps_vec
                    )
                    if tok and (best_2to1 is None or nu < best_2to1[0]):
                        best_2to1 = (nu, nr, ns, nb, tf)
            if best_2to1 is not None:
                unc, reg_b, spec_b, base, fin = best_2to1
                reg_b, spec_b, unc, base, fin = _do_trim(reg_b, spec_b, unc, base, fin)
                improved = True
                continue

        # 1 换 1 交换降 OVR
        best_swap = None
        donors = [i for i in active if reg_b[i] + spec_b[i] > 0]
        receivers = [i for i in active if reg_b[i] + spec_b[i] < 5]
        for d in donors:
            d_spec = (reg_b[d] == 0)
            for r in receivers:
                if r == d:
                    continue
                if d_spec and not can_use_spec(r, spec_discipline):
                    continue
                nr, ns = reg_b.copy(), spec_b.copy()
                if d_spec:
                    ns[d] -= 1
                    ns[r] += 1
                else:
                    nr[d] -= 1
                    nr[r] += 1
                tok, nb, tf, nu = _eval_feasible_for_pt(
                    eng, target_pt, tbl, active, req_arr, nr, ns, height_in, caps_vec
                )
                if tok and nu < unc - 1e-4 and (best_swap is None or nu < best_swap[0]):
                    best_swap = (nu, nr, ns, nb, tf)
        if best_swap is not None:
            unc, reg_b, spec_b, base, fin = best_swap
            reg_b, spec_b, unc, base, fin = _do_trim(reg_b, spec_b, unc, base, fin)
            improved = True
        if not improved:
            break

    return reg_b, spec_b, base, fin, unc, True


def _distinct_pt_tables(eng, req_arr, height_in, caps_vec):
    """枚举全部 15 原型并去重，返回 [(pt, tbl), ...]"""
    out = []
    seen = set()
    ref0 = np.where(req_arr > 0, req_arr, 25).astype(np.int32)
    ref0 = eng.enforce_links_vec(ref0, height_in, caps_vec)
    _, _, pt0 = eng.calculate_ovr(ref0, height_in)
    order = [pt0] + [p for p in range(15) if p != pt0]
    for pt in order:
        tbl = _min_base_table_for_pt(eng, pt, req_arr, height_in, caps_vec)
        sig = tbl.tobytes()
        if sig not in seen:
            seen.add(sig)
            out.append((pt, tbl))
    return out


def _allocate_breakers_coupled(eng, req_arr, height_in, caps_vec,
                               search_mode, max_reg, spec_discipline, max_spec):
    """Phase 1（快速模式）：跨全部 15 原型搜索（支持原型翻转触发高破冒跃升）+ 1换1精修与多余破冒回收"""
    rem_reg_max = MAX_REG_BREAKERS if search_mode == "min" else min(MAX_REG_BREAKERS, max(0, int(max_reg)))
    rem_spec_max = min(MAX_SPEC_BREAKERS, max(0, int(max_spec))) if spec_discipline != "未选择" else 0
    active = [i for i in range(21) if req_arr[i] > 25]

    reg0 = np.zeros(21, dtype=np.int32)
    spec0 = np.zeros(21, dtype=np.int32)
    raw0 = np.where(req_arr > 0, req_arr, 25).astype(np.int32)
    base0 = eng.enforce_links_vec(raw0, height_in, caps_vec)
    _, unc0, _ = eng.calculate_ovr(base0, height_in)
    if not active or (search_mode == "min" and unc0 <= OVR_LIMIT) or (rem_reg_max + rem_spec_max <= 0):
        return reg0, spec0, base0, base0.copy(), unc0

    # 找出当前身高下有目标的联动对
    coupled_pairs = []
    seen_p = set()
    for src, dst, _ in eng.links_by_h.get(height_in, []):
        if src in active and dst in active:
            pair = (min(src, dst), max(src, dst))
            if pair not in seen_p:
                seen_p.add(pair)
                coupled_pairs.append(pair)

    best_feasible = None  # (rank_key, reg_b, spec_b, base, final, unc)
    best_infeasible = (unc0, reg0, spec0, base0, base0.copy())

    for pt, tbl in _distinct_pt_tables(eng, req_arr, height_in, caps_vec):
        reg_b = np.zeros(21, dtype=np.int32)
        spec_b = np.zeros(21, dtype=np.int32)
        rem_reg = rem_reg_max
        rem_spec = rem_spec_max
        base, _, unc, _ = _eval_with_tbl(eng, tbl, active, reg_b, spec_b, height_in, caps_vec)

        while True:
            # 若用户选了专长破冒且存在可受益的专长属性，先用满免费专长破冒再动普通破冒，确保真正省普通破冒
            spec_elig_active = [
                i for i in active
                if rem_spec > 0 and can_use_spec(i, spec_discipline) and (reg_b[i] + spec_b[i] < 5)
            ]
            if search_mode == "min" and unc <= OVR_LIMIT and not spec_elig_active:
                ok_f, _, _, _ = _eval_feasible_for_pt(
                    eng, pt, tbl, active, req_arr, reg_b, spec_b, height_in, caps_vec
                )
                if ok_f:
                    break
            if rem_reg <= 0 and rem_spec <= 0:
                break

            best = None
            best_score = 0.0

            # 0) 优先阶段：尚有免费专长破冒时，优先投到专长学科/体格中省 OVR 最高的必达属性
            if spec_elig_active:
                for i in spec_elig_active:
                    nr, ns = reg_b.copy(), spec_b.copy()
                    ns[i] += 1
                    nb, _, n_unc, _ = _eval_with_tbl(eng, tbl, active, nr, ns, height_in, caps_vec)
                    saved = max(0.0, unc - n_unc)
                    # 本专长学科略优先于体格，保证选“防守”时优先落到防守属性
                    cat_bonus = 1.08 if ATTR_CAT[ATTR_KEYS[i]] == spec_discipline else 1.0
                    score = (saved + 0.01) * cat_bonus
                    if score > best_score:
                        best_score = score
                        best = (nr, ns, 0, 1, nb, n_unc)
                if best is not None:
                    reg_b, spec_b, dr, ds, base, unc = best
                    rem_reg -= dr
                    rem_spec -= ds
                    continue

            # 1) 单项加 1 个普通破冒，或整项打满到 5 个（用于一次跨越原型翻转门槛，如三分 80→56）
            for i in active:
                cur_cnt = int(reg_b[i] + spec_b[i])
                if cur_cnt >= 5:
                    continue
                max_add = min(5 - cur_cnt, rem_reg)
                if max_add <= 0:
                    continue
                dks = (1,) if max_add == 1 else (1, max_add)
                for dk in dks:
                    nr, ns = reg_b.copy(), spec_b.copy()
                    nr[i] += dk
                    nb, _, n_unc, _ = _eval_with_tbl(eng, tbl, active, nr, ns, height_in, caps_vec)
                    saved = unc - n_unc
                    if saved <= 1e-5:
                        continue
                    score = saved / dk
                    # 单步就能直接达标时优先，防止整项跳步过冲
                    if dk == 1 and search_mode == "min" and n_unc <= OVR_LIMIT:
                        ok_s, _ = _targets_met_truly(eng, nb, nr + ns, active, req_arr, height_in, caps_vec)
                        if ok_s:
                            score += 50.0
                    if score > best_score + 1e-5:
                        best_score = score
                        best = (nr, ns, dk, 0, nb, n_unc)

            # 2) 成对联动项各加 1 个破冒（解开双向互锁）
            single_solved = (best is not None and search_mode == "min" and best[5] <= OVR_LIMIT)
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
                nb, _, n_unc, _ = _eval_with_tbl(eng, tbl, active, nr, ns, height_in, caps_vec)
                saved_per = (unc - n_unc) / 2.0
                if saved_per > best_score + 1e-5:
                    best_score = saved_per
                    best = (nr, ns, dr, ds, nb, n_unc)

            if best is None:
                break
            reg_b, spec_b, dr, ds, base, unc = best
            rem_reg -= dr
            rem_spec -= ds

        ok_f, base_f, fin, unc_f = _eval_feasible_for_pt(
            eng, pt, tbl, active, req_arr, reg_b, spec_b, height_in, caps_vec
        )
        if ok_f and unc_f <= OVR_LIMIT:
            reg_b, spec_b, base, fin, unc, ok_t = _trim_and_swap_feasible(
                eng, pt, tbl, active, req_arr, reg_b, spec_b, height_in, caps_vec,
                search_mode, spec_discipline, rem_reg_max, rem_spec_max,
            )
            if ok_t:
                used_reg = int(np.sum(reg_b))
                used_spec = int(np.sum(spec_b))
                # 最少破冒模式严格以「普通破冒器最少」为第一目标，优先用满免费专长破冒
                rk = (used_reg, -used_spec, unc) if search_mode == "min" else (-used_spec, unc, used_reg)
                if best_feasible is None or rk < best_feasible[0]:
                    best_feasible = (rk, reg_b, spec_b, base, fin, unc)
        elif unc_f < best_infeasible[0]:
            ok_raw, _ = _targets_met_truly(eng, base_f, reg_b + spec_b, active, req_arr, height_in, caps_vec)
            if ok_raw:
                best_infeasible = (unc_f, reg_b.copy(), spec_b.copy(), base_f.copy(), fin.copy())

    if best_feasible is not None:
        _, reg_b, spec_b, base, final, unc = best_feasible
        return reg_b, spec_b, base, final, unc
    unc, reg_b, spec_b, base, final = best_infeasible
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
    """深度模式 Phase 1：先跨 15 原型找极优底子，再对最优原型跑束搜索 + 1换1精修"""
    # 先用跨 15 原型搜索拿到全局可行解与最具潜力的原型
    f_reg, f_spec, f_base, f_fin, f_unc = _allocate_breakers_coupled(
        eng, req_arr, height_in, caps_vec, search_mode, max_reg, spec_discipline, max_spec
    )
    rem_reg_max = MAX_REG_BREAKERS if search_mode == "min" else min(MAX_REG_BREAKERS, max(0, int(max_reg)))
    rem_spec_max = min(MAX_SPEC_BREAKERS, max(0, int(max_spec))) if spec_discipline != "未选择" else 0
    total_cap = rem_reg_max + rem_spec_max
    active = [i for i in range(21) if req_arr[i] > 25]
    if not active or total_cap <= 0:
        return f_reg, f_spec, f_base, f_fin, f_unc

    best_feasible = None
    ok_f, _ = _targets_met_truly(eng, f_base, f_reg + f_spec, active, req_arr, height_in, caps_vec)
    if ok_f and f_unc <= OVR_LIMIT:
        ur0 = int(np.sum(f_reg))
        us0 = int(np.sum(f_spec))
        rk0 = (ur0, -us0, f_unc) if search_mode == "min" else (-us0, f_unc, ur0)
        best_feasible = (rk0, f_reg, f_spec, f_base, f_fin, f_unc)

    # 挑出最有潜力的前 3 个原型表（含 f_base 所在原型）分别跑束搜索
    _, _, f_pt = eng.calculate_ovr(f_base, height_in)
    pt_tables = _distinct_pt_tables(eng, req_arr, height_in, caps_vec)
    cand_pts = [x for x in pt_tables if x[0] == f_pt] + [x for x in pt_tables if x[0] != f_pt]
    cand_pts = cand_pts[:3]

    reg0 = np.zeros(21, dtype=np.int32)
    spec0 = np.zeros(21, dtype=np.int32)
    for pt, tbl in cand_pts:
        base0, _, unc0, _ = _eval_with_tbl(eng, tbl, active, reg0, spec0, height_in, caps_vec)
        beam = [(unc0, reg0, spec0)]
        best_pt_feas = None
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
                    nb, _, n_unc, _ = _eval_with_tbl(eng, tbl, active, nr, ns, height_in, caps_vec)
                    if n_unc < cur_unc - 1e-5:
                        next_cands.append((n_unc, nr, ns, nb))
            if not next_cands:
                break
            next_cands.sort(key=lambda x: x[0])
            beam = [(x[0], x[1], x[2]) for x in next_cands[:beam_width]]
            if search_mode == "min":
                for nu, nr, ns, _nb in next_cands[:4]:
                    if nu <= OVR_LIMIT:
                        ok_c, nb_f, fc, nu_f = _eval_feasible_for_pt(
                            eng, pt, tbl, active, req_arr, nr, ns, height_in, caps_vec
                        )
                        if ok_c:
                            nr, ns, nb_f, fc, nu_f, ok_t = _trim_and_swap_feasible(
                                eng, pt, tbl, active, req_arr, nr, ns, height_in, caps_vec,
                                search_mode, spec_discipline, rem_reg_max, rem_spec_max,
                            )
                            if ok_t:
                                ur = int(np.sum(nr))
                                us = int(np.sum(ns))
                                rk = (ur, -us, nu_f)
                                if best_pt_feas is None or rk < best_pt_feas[0]:
                                    best_pt_feas = (rk, nr, ns, nb_f, fc, nu_f)
                if best_pt_feas is not None:
                    break
        # fixed 模式下在束搜索最终层统一校验并精修，避免每层重复精修拖慢速度
        if search_mode != "min" and beam:
            for _nu, nr, ns in beam[:3]:
                ok_c, nb_f, fc, nu_f = _eval_feasible_for_pt(
                    eng, pt, tbl, active, req_arr, nr, ns, height_in, caps_vec
                )
                if ok_c:
                    nr, ns, nb_f, fc, nu_f, ok_t = _trim_and_swap_feasible(
                        eng, pt, tbl, active, req_arr, nr, ns, height_in, caps_vec,
                        search_mode, spec_discipline, rem_reg_max, rem_spec_max,
                    )
                    if ok_t:
                        ur = int(np.sum(nr))
                        us = int(np.sum(ns))
                        rk = (-us, nu_f, ur)
                        if best_pt_feas is None or rk < best_pt_feas[0]:
                            best_pt_feas = (rk, nr, ns, nb_f, fc, nu_f)
        if best_pt_feas is not None and (best_feasible is None or best_pt_feas[0] < best_feasible[0]):
            best_feasible = best_pt_feas

    if best_feasible is not None:
        _, rb_best, sb_best, base, final, unc = best_feasible
        return rb_best, sb_best, base, final, unc
    return f_reg, f_spec, f_base, f_fin, f_unc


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
    """Phase 2：利用批量向量化真实 15 原型 OVR，把剩余 99 OVR 空间按强化方向花到 98.9999 极限（同时守住破冒达标不回退）"""
    base = base_in.copy()
    reg_b = reg_b_in.copy()
    spec_b = spec_b_in.copy()
    tot_b = reg_b + spec_b
    has_breakers = bool(np.any(tot_b > 0))
    active = [i for i in range(21) if req_arr[i] > 25]
    _, cur_ovr, cur_pt = eng.calculate_ovr(base, height_in)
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
                # 防止补散点意外把获胜原型翻回低破冒原型，导致已达标目标回退
                if has_breakers:
                    _, _, cand_pt = eng.calculate_ovr(cand_vec, height_in)
                    if cand_pt != cur_pt:
                        ok_keep, _ = _targets_met_truly(eng, cand_vec, tot_b, active, req_arr, height_in, caps_vec)
                        if not ok_keep:
                            continue
                best_ratio = ratio
                best_pos = idx_in_batch

        if best_pos < 0:
            break
        base = mat[best_pos]
        _, cur_ovr, cur_pt = eng.calculate_ovr(base, height_in)

    if deep:
        cand_base = _local_swap_refine(eng, base, reg_b, spec_b, caps_vec, req_arr, height_in, w_arr, badge_th, pref_mult)
        if not has_breakers or _targets_met_truly(eng, cand_base, tot_b, active, req_arr, height_in, caps_vec)[0]:
            base = cand_base

    # 无论最少破冒模式还是指定数量模式，只要选了专长破冒且仍有剩余，一定用满专长破冒（优先本专长学科）
    final = eng.apply_breakers_on_vec(base, reg_b + spec_b, height_in, caps_vec)
    while rem_spec_extra > 0 or rem_reg_extra > 0:
        best_i = -1
        best_spec = False
        best_sc = 0.0
        use_spec_only = (rem_spec_extra > 0)
        for i in range(21):
            if reg_b[i] + spec_b[i] >= 5 or final[i] >= caps_vec[i]:
                continue
            can_sp = can_use_spec(i, spec_discipline)
            if use_spec_only and not can_sp:
                continue
            use_spec = rem_spec_extra > 0 and can_sp
            if not use_spec and rem_reg_extra <= 0:
                continue
            g = eng.cap_breaker_step(final, i, height_in, caps_vec)
            cat_bonus = 1.4 if (use_spec and ATTR_CAT[ATTR_KEYS[i]] == spec_discipline) else 1.0
            sc = g * float(w_arr[i]) * cat_bonus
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
        prev5 = eng.preview_5_breakers(base, i, height_in, caps_vec)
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

    max_reg_clamped = min(MAX_REG_BREAKERS, max(0, int(max_reg_breakers)))
    max_spec_clamped = min(MAX_SPEC_BREAKERS, max(0, int(max_spec_breakers))) if spec_discipline != "未选择" else 0

    is_deep = (depth == "deep")
    if is_deep:
        reg_b0, spec_b0, base0, final0, unc0 = _allocate_breakers_beam(
            eng, req_arr, height_in, caps_vec,
            search_mode=search_mode, max_reg=max_reg_clamped,
            spec_discipline=spec_discipline, max_spec=max_spec_clamped, beam_width=10,
        )
    else:
        reg_b0, spec_b0, base0, final0, unc0 = _allocate_breakers_coupled(
            eng, req_arr, height_in, caps_vec,
            search_mode=search_mode, max_reg=max_reg_clamped,
            spec_discipline=spec_discipline, max_spec=max_spec_clamped,
        )

    if unc0 > OVR_LIMIT:
        det0, _, pt0 = eng.calculate_ovr(base0, height_in)
        return [_build_plan_card(
            eng, base0, final0, reg_b0, spec_b0, caps_vec, req_arr, pos,
            height_in, weight_lb, wingspan_in, det0, unc0, pt0,
            "最接近达标方案（当前超 99 总评，建议增加破冒或微调目标）"
        )]

    rem_reg_extra = max(0, max_reg_clamped - int(np.sum(reg_b0))) if search_mode == "fixed" else 0
    # 只要用户选了专长学科与专长破冒数，无论哪种模式都把剩余专长破冒全部用上
    rem_spec_extra = max(0, max_spec_clamped - int(np.sum(spec_b0))) if max_spec_clamped > 0 else 0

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
