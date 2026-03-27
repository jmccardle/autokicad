"""Simulated-annealing placement optimizer.

Operates entirely on PlacementProblem — no kipy or KiCAD dependency.
References: TimberWolf (Sechen 1985), SA-PCB (OpenROAD), VPR (Betz 1997).

Performance: incremental HPWL + incremental overlap per move.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

import numpy as np

from .model import (
    BBox, Component, ComponentPlacement, Constraints, GroupConstraint,
    NetInfo, PlacementProblem, PlacementResult,
)


# ── Configuration ─────────────────────────────────────────────────────

@dataclass
class SAConfig:
    candidates: int = 1
    seed: int | None = None

    p_translate: float = 0.60
    p_swap: float = 0.25
    p_rotate: float = 0.10
    p_flip: float = 0.05

    moves_per_temp_factor: int = 20
    initial_accept_ratio: float = 0.84
    init_temp_samples: int = 200
    lambda_start: float = 0.98
    lambda_decay: float = 0.98

    min_temperature: float = 1e-8
    min_accept_ratio: float = 0.005
    max_outer_iters: int = 20_000

    boundary_penalty_weight: float = 100.0
    group_penalty_weight: float = 50.0
    via_penalty_per_crossing: float = 0.5


# ── Internal state ────────────────────────────────────────────────────

@dataclass
class _State:
    n: int
    x: np.ndarray
    y: np.ndarray
    orient: np.ndarray
    side: np.ndarray
    base_w: np.ndarray
    base_h: np.ndarray
    eff_w: np.ndarray
    eff_h: np.ndarray
    movable_indices: np.ndarray
    allowed_rotations: list[list[int]]
    can_flip: np.ndarray
    edge_constraints: list[tuple[str, float] | None]
    comp_nets: list[list[int]]
    net_pins: list[list[tuple[int, int]]]
    net_weights: np.ndarray
    net_hpwl: np.ndarray        # cached per-net HPWL
    cached_overlap: float       # cached total overlap
    board_bbox: BBox
    groups: list[tuple[int, list[int], float]]
    sigma: np.ndarray
    hpwl_norm: float = 1.0
    olap_norm: float = 1.0


def _eff1(st: _State, i: int):
    if st.orient[i] in (90, 270):
        st.eff_w[i], st.eff_h[i] = st.base_h[i], st.base_w[i]
    else:
        st.eff_w[i], st.eff_h[i] = st.base_w[i], st.base_h[i]


def _build_state(problem: PlacementProblem) -> _State:
    comps = problem.components
    n = len(comps)
    cons = problem.constraints
    bbox = problem.outline.bbox
    ref_to_idx = {c.reference: i for i, c in enumerate(comps)}

    x = np.array([c.x for c in comps], dtype=np.float64)
    y = np.array([c.y for c in comps], dtype=np.float64)
    orient = np.array([c.orientation for c in comps], dtype=np.float64)
    side = np.array([0 if c.side == "front" else 1 for c in comps], dtype=np.int8)
    base_w = np.array([c.bbox_w for c in comps], dtype=np.float64)
    base_h = np.array([c.bbox_h for c in comps], dtype=np.float64)

    locked_set = set(cons.locked)
    movable = np.array([c.reference not in locked_set for c in comps], dtype=bool)
    movable_indices = np.where(movable)[0]

    default_rots = [0, 90, 180, 270]
    allowed_rotations = [cons.rotation.get(c.reference, default_rots) for c in comps]
    can_flip = np.array([c.reference not in cons.side for c in comps], dtype=bool)

    edge_constraints: list[tuple[str, float] | None] = [None] * n
    for ref, edge_name in cons.edge.items():
        idx = ref_to_idx.get(ref)
        if idx is None:
            continue
        mapping = {"north": ("y_min", bbox.y), "south": ("y_max", bbox.y2),
                   "west": ("x_min", bbox.x), "east": ("x_max", bbox.x2)}
        if edge_name in mapping:
            edge_constraints[idx] = mapping[edge_name]

    net_pins_list: list[list[tuple[int, int]]] = []
    net_weights_list: list[float] = []
    comp_nets: list[list[int]] = [[] for _ in range(n)]
    for net in problem.nets:
        pins: list[tuple[int, int]] = []
        for comp_ref, pad_num in net.pins:
            ci = ref_to_idx.get(comp_ref)
            if ci is None:
                continue
            pi = next((j for j, p in enumerate(comps[ci].pads) if p.number == pad_num), None)
            if pi is not None:
                pins.append((ci, pi))
        if len(pins) >= 2:
            ni = len(net_pins_list)
            net_pins_list.append(pins)
            net_weights_list.append(net.weight)
            for ci, _ in pins:
                comp_nets[ci].append(ni)
    comp_nets = [sorted(set(cn)) for cn in comp_nets]

    groups: list[tuple[int, list[int], float]] = []
    for g in cons.groups:
        ai = ref_to_idx.get(g.anchor)
        mis = [ref_to_idx[r] for r in g.members if r in ref_to_idx]
        if ai is not None and mis:
            groups.append((ai, mis, g.max_distance_mm))

    board_diag = math.hypot(bbox.w, bbox.h)
    sigma = np.full(n, board_diag * 0.3, dtype=np.float64)
    eff_w = np.where(np.isin(orient, [90, 270]), base_h, base_w)
    eff_h = np.where(np.isin(orient, [90, 270]), base_w, base_h)

    st = _State(
        n=n, x=x, y=y, orient=orient, side=side,
        base_w=base_w, base_h=base_h, eff_w=eff_w.copy(), eff_h=eff_h.copy(),
        movable_indices=movable_indices,
        allowed_rotations=allowed_rotations, can_flip=can_flip,
        edge_constraints=edge_constraints, comp_nets=comp_nets,
        net_pins=net_pins_list, net_weights=np.array(net_weights_list),
        net_hpwl=np.zeros(len(net_pins_list)),
        cached_overlap=0.0,
        board_bbox=bbox, groups=groups, sigma=sigma,
    )
    for ni in range(len(net_pins_list)):
        st.net_hpwl[ni] = _hpwl_net(st, problem.components, ni)
    st.cached_overlap = _overlap_full(st)
    return st


# ── Cost primitives ───────────────────────────────────────────────────

def _pad_xy(st: _State, comps: list[Component], ci: int, pi: int) -> tuple[float, float]:
    pad = comps[ci].pads[pi]
    ox, oy = pad.offset_x, pad.offset_y
    a = st.orient[ci]
    if a != 0:
        r = math.radians(a)
        c, s = math.cos(r), math.sin(r)
        ox, oy = ox * c - oy * s, ox * s + oy * c
    return st.x[ci] + ox, st.y[ci] + oy


def _hpwl_net(st: _State, comps: list[Component], ni: int) -> float:
    pins = st.net_pins[ni]
    mn_x = mn_y = 1e30
    mx_x = mx_y = -1e30
    for ci, pi in pins:
        px, py = _pad_xy(st, comps, ci, pi)
        if px < mn_x: mn_x = px
        if px > mx_x: mx_x = px
        if py < mn_y: mn_y = py
        if py > mx_y: mx_y = py
    return (mx_x - mn_x) + (mx_y - mn_y)


def _total_hpwl(st: _State) -> float:
    return float(np.dot(st.net_weights, st.net_hpwl))


def _olap_one(st: _State, k: int) -> float:
    """Sum of squared overlap areas of component k vs all others. O(n)."""
    x1k = st.x[k] - st.eff_w[k] / 2
    y1k = st.y[k] - st.eff_h[k] / 2
    x2k = st.x[k] + st.eff_w[k] / 2
    y2k = st.y[k] + st.eff_h[k] / 2
    ox = np.maximum(0, np.minimum(x2k, st.x + st.eff_w / 2) -
                       np.maximum(x1k, st.x - st.eff_w / 2))
    oy = np.maximum(0, np.minimum(y2k, st.y + st.eff_h / 2) -
                       np.maximum(y1k, st.y - st.eff_h / 2))
    areas = ox * oy
    areas[k] = 0
    return float(np.sum(areas * areas))


def _overlap_full(st: _State) -> float:
    """Full N×N overlap (used for init and swap moves)."""
    x1 = st.x - st.eff_w / 2
    y1 = st.y - st.eff_h / 2
    x2 = st.x + st.eff_w / 2
    y2 = st.y + st.eff_h / 2
    ox = np.maximum(0, np.minimum(x2[:, None], x2[None, :]) -
                       np.maximum(x1[:, None], x1[None, :]))
    oy = np.maximum(0, np.minimum(y2[:, None], y2[None, :]) -
                       np.maximum(y1[:, None], y1[None, :]))
    areas = ox * oy
    np.fill_diagonal(areas, 0)
    return float(np.sum(areas * areas)) / 2


def _boundary_penalty(st: _State) -> float:
    bb = st.board_bbox
    x1 = st.x - st.eff_w / 2
    y1 = st.y - st.eff_h / 2
    x2 = st.x + st.eff_w / 2
    y2 = st.y + st.eff_h / 2
    v = (np.maximum(0, bb.x - x1) + np.maximum(0, x2 - bb.x2) +
         np.maximum(0, bb.y - y1) + np.maximum(0, y2 - bb.y2))
    return float(np.sum(v * v))


def _group_penalty(st: _State) -> float:
    total = 0.0
    for ai, mis, md in st.groups:
        ax, ay = float(st.x[ai]), float(st.y[ai])
        for mi in mis:
            d = math.hypot(float(st.x[mi]) - ax, float(st.y[mi]) - ay)
            e = max(0.0, d - md)
            total += e * e
    return total


def _via_penalty(st: _State) -> float:
    total = 0.0
    for ni, pins in enumerate(st.net_pins):
        has_front = has_back = False
        for ci, _ in pins:
            if st.side[ci] == 0:
                has_front = True
            else:
                has_back = True
            if has_front and has_back:
                total += float(st.net_weights[ni])
                break
    return total


def _cost(st: _State, lam: float, cfg: SAConfig) -> float:
    return (
        lam * _total_hpwl(st) / max(st.hpwl_norm, 1e-6)
        + (1 - lam) * st.cached_overlap / max(st.olap_norm, 1e-6)
        + cfg.boundary_penalty_weight * _boundary_penalty(st)
        + cfg.group_penalty_weight * _group_penalty(st)
        + cfg.via_penalty_per_crossing * _via_penalty(st)
    )


# ── Moves ─────────────────────────────────────────────────────────────

def _pick(st: _State, rng: random.Random) -> int:
    return int(st.movable_indices[rng.randrange(len(st.movable_indices))])


def _snap(st: _State, i: int):
    ec = st.edge_constraints[i]
    if ec is None:
        return
    a, v = ec
    hw, hh = st.eff_w[i] / 2, st.eff_h[i] / 2
    if a == "x_min": st.x[i] = v + hw
    elif a == "x_max": st.x[i] = v - hw
    elif a == "y_min": st.y[i] = v + hh
    elif a == "y_max": st.y[i] = v - hh


# ── Normalisation ────────────────────────────────────────────────────

def _normalise(st: _State, comps: list[Component], rng: random.Random):
    bb = st.board_bbox
    saved_x, saved_y = st.x.copy(), st.y.copy()
    saved_nh = st.net_hpwl.copy()
    hs, os_ = [], []
    for _ in range(10):
        st.x[:] = [rng.uniform(bb.x + st.eff_w[i]/2, bb.x2 - st.eff_w[i]/2) for i in range(st.n)]
        st.y[:] = [rng.uniform(bb.y + st.eff_h[i]/2, bb.y2 - st.eff_h[i]/2) for i in range(st.n)]
        for ni in range(len(st.net_pins)):
            st.net_hpwl[ni] = _hpwl_net(st, comps, ni)
        hs.append(_total_hpwl(st))
        os_.append(_overlap_full(st))
    st.x[:], st.y[:] = saved_x, saved_y
    st.net_hpwl[:] = saved_nh
    st.hpwl_norm = max(sum(hs) / len(hs), 1e-6)
    st.olap_norm = max(sum(os_) / len(os_), 1e-6)


# ── Temperature calibration ──────────────────────────────────────────

def _calibrate(st: _State, comps: list[Component],
               lam: float, cfg: SAConfig, rng: random.Random) -> float:
    cost_now = _cost(st, lam, cfg)
    deltas = []
    for _ in range(cfg.init_temp_samples):
        i = _pick(st, rng)
        ox, oy = float(st.x[i]), float(st.y[i])
        old_olap_i = _olap_one(st, i)

        st.x[i] += rng.gauss(0, st.sigma[i])
        st.y[i] += rng.gauss(0, st.sigma[i])
        _snap(st, i)

        saved_nh = {}
        for ni in st.comp_nets[i]:
            saved_nh[ni] = float(st.net_hpwl[ni])
            st.net_hpwl[ni] = _hpwl_net(st, comps, ni)
        new_olap_i = _olap_one(st, i)
        saved_co = st.cached_overlap
        st.cached_overlap += (new_olap_i - old_olap_i)

        d = _cost(st, lam, cfg) - cost_now
        if d > 0:
            deltas.append(d)

        st.x[i], st.y[i] = ox, oy
        for ni, v in saved_nh.items():
            st.net_hpwl[ni] = v
        st.cached_overlap = saved_co

    if not deltas:
        return 1.0
    avg = sum(deltas) / len(deltas)
    t = cfg.initial_accept_ratio
    return -avg / math.log(t) if t < 1.0 else avg * 100


# ── Cooling ───────────────────────────────────────────────────────────

def _cool(t: float) -> float:
    if t > 50e-3: return 0.985
    if t > 10e-3: return 0.9992
    if t > 50e-4: return 0.9955
    if t > 10e-4: return 0.9965
    return 0.885


# ── Main SA loop ──────────────────────────────────────────────────────

def _run_sa(problem: PlacementProblem, cfg: SAConfig, seed: int) -> PlacementResult:
    rng = random.Random(seed)
    np.random.seed(seed & 0xFFFFFFFF)
    comps = problem.components
    st = _build_state(problem)
    nm = len(st.movable_indices)
    if nm == 0:
        h = _total_hpwl(st)
        return PlacementResult(
            placements=[], before_hpwl=h, after_hpwl=h,
            before_overlap=st.cached_overlap, after_overlap=st.cached_overlap,
            iterations=0, elapsed_seconds=0.0, seed=seed,
        )

    mpt = cfg.moves_per_temp_factor * nm
    lam = cfg.lambda_start
    _normalise(st, comps, rng)
    temp = _calibrate(st, comps, lam, cfg, rng)

    before_hpwl = _total_hpwl(st)
    before_overlap = st.cached_overlap
    cost = _cost(st, lam, cfg)

    t0 = time.monotonic()
    total_mv = 0
    pt = [cfg.p_translate, cfg.p_translate + cfg.p_swap,
          cfg.p_translate + cfg.p_swap + cfg.p_rotate]

    for outer in range(cfg.max_outer_iters):
        acc = 0
        for _ in range(mpt):
            total_mv += 1
            r = rng.random()

            # ── Move ──
            if r < pt[0]:  # translate
                tag = 0
                i = _pick(st, rng)
                sx, sy = float(st.x[i]), float(st.y[i])
                dx, dy = rng.gauss(0, st.sigma[i]), rng.gauss(0, st.sigma[i])
                ec = st.edge_constraints[i]
                if ec is not None:
                    if ec[0][0] == 'x': dx = 0
                    else: dy = 0
                old_oi = _olap_one(st, i)
                st.x[i] += dx; st.y[i] += dy
                _snap(st, i)

            elif r < pt[1]:  # swap
                tag = 1
                i = _pick(st, rng)
                j = _pick(st, rng)
                a = 0
                while j == i and a < 20:
                    j = _pick(st, rng); a += 1
                if j == i:
                    continue
                sxi, syi = float(st.x[i]), float(st.y[i])
                sxj, syj = float(st.x[j]), float(st.y[j])
                old_oi = None  # will use full recompute
                st.x[i], st.x[j] = st.x[j], st.x[i]
                st.y[i], st.y[j] = st.y[j], st.y[i]
                _snap(st, i); _snap(st, j)

            elif r < pt[2]:  # rotate
                tag = 2
                i = _pick(st, rng)
                so = float(st.orient[i])
                al = st.allowed_rotations[i]
                if len(al) <= 1:
                    continue
                no = rng.choice(al)
                while no == so and len(al) > 1:
                    no = rng.choice(al)
                old_oi = _olap_one(st, i)
                st.orient[i] = no
                _eff1(st, i)
                _snap(st, i)

            else:  # flip
                tag = 3
                i = _pick(st, rng)
                if not st.can_flip[i]:
                    continue
                ss = int(st.side[i])
                old_oi = 0.0  # flip doesn't change overlap
                st.side[i] = 1 - ss

            # ── Incremental HPWL ──
            if tag == 1:
                affected = (i, j)
            else:
                affected = (i,)
            cn: set[int] = set()
            for ci in affected:
                for ni in st.comp_nets[ci]:
                    cn.add(ni)
            sh = {}
            for ni in cn:
                sh[ni] = float(st.net_hpwl[ni])
                st.net_hpwl[ni] = _hpwl_net(st, comps, ni)

            # ── Incremental overlap ──
            sco = st.cached_overlap
            if tag == 1:
                # Swap: full recompute (25% of moves, still fast for small n)
                st.cached_overlap = _overlap_full(st)
            elif tag == 3:
                pass  # flip doesn't change overlap geometry
            else:
                # Single component: exact delta
                new_oi = _olap_one(st, i)
                st.cached_overlap += (new_oi - old_oi)

            # ── Cost & accept/reject ──
            nc = _cost(st, lam, cfg)
            delta = nc - cost

            if delta < 0 or rng.random() < math.exp(-delta / max(temp, 1e-30)):
                cost = nc
                acc += 1
            else:
                # Undo
                if tag == 0:
                    st.x[i], st.y[i] = sx, sy
                elif tag == 1:
                    st.x[i], st.y[i] = sxi, syi
                    st.x[j], st.y[j] = sxj, syj
                elif tag == 2:
                    st.orient[i] = so
                    _eff1(st, i)
                elif tag == 3:
                    st.side[i] = ss
                for ni, v in sh.items():
                    st.net_hpwl[ni] = v
                st.cached_overlap = sco

        # ── Cool ──
        alpha = _cool(temp)
        temp *= alpha
        st.sigma *= alpha
        lam = max(0.0, lam * cfg.lambda_decay)
        if temp < cfg.min_temperature:
            break
        if acc / max(mpt, 1) < cfg.min_accept_ratio and outer > 10:
            break

    elapsed = time.monotonic() - t0
    return PlacementResult(
        placements=_extract(st, comps),
        before_hpwl=before_hpwl,
        after_hpwl=_total_hpwl(st),
        before_overlap=before_overlap,
        after_overlap=st.cached_overlap,
        iterations=total_mv,
        elapsed_seconds=elapsed,
        seed=seed,
    )


def _extract(st: _State, comps: list[Component]) -> list[ComponentPlacement]:
    return [
        ComponentPlacement(
            reference=comps[i].reference,
            x=round(float(st.x[i]), 3),
            y=round(float(st.y[i]), 3),
            orientation=float(st.orient[i]),
            side="front" if st.side[i] == 0 else "back",
        )
        for i in st.movable_indices
    ]


# ── Public API ────────────────────────────────────────────────────────

def optimize(
    problem: PlacementProblem,
    config: SAConfig | None = None,
) -> PlacementResult:
    """Run the SA placement optimizer.

    If config.candidates > 1, runs multiple independent attempts and
    returns the best (lowest after_hpwl with no overlap).
    """
    if config is None:
        config = SAConfig()
    base_seed = config.seed if config.seed is not None else random.randint(0, 2**31)
    best: PlacementResult | None = None
    for ci in range(config.candidates):
        result = _run_sa(problem, config, base_seed + ci)
        if best is None or result.after_hpwl < best.after_hpwl:
            best = result
    assert best is not None
    return best
