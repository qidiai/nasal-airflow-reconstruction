# -*- coding: utf-8 -*-
"""M8 最窄层：逐层截面积曲线 payload（只读本例 step1 产物，不写盘、不造数）。

口径（与「对比正常人」卡同源，但**两处明确分开**，不互相替代）：

1. 曲线 = step1 `area_per_slice_*.csv` 的逐层轴向截面积（`total/left/right_mm2`），
   原样输出：不插值、不滤波、不补点。x 轴是扫描层序（入口 → 越往里），
   y 轴是轴向截面积。**轴向不等于垂直于中线**（step1 的 caveat 原话）。
2. `min` = 曲线内部的局部极小（±3 层窗口内最小，掐掉首尾各 3 层扫描边界截断），
   即"真的出现一圈收窄"的那一层。它是**曲线口径**，不是对照卡口径。
3. `card` = metrics 的 `min_layer / min_z_mm / min_axial_area_mm2`。
   step1 用 `0.1×max_area` 门限筛层后再取最小，所以它**不是曲线最小值**
   （pX2 实测：卡 188.4 @ 第 23 层；曲线最细 95.1 @ 第 31 层，差 5 mm）。
   面板同时标这两点，并写清两者不是同一处。

本模块只做"读 CSV → 算 payload"，不含任何 HTTP / 前端逻辑；
无 CSV / 格式不对 → 返回 None，调用方整步跳过（舞台化产物逐字节不变）。
"""
import csv
import glob
import json
import os
import sys

# 检测局部极小时掐掉的首尾层数（扫描两端是截断面，不是解剖收窄）
EDGE_SKIP = 3
# 局部极小的比较窗口半径（层）
MIN_WIN = 3


def find_area_csv(out_root):
    """本例产物根下找 step1 的 area_per_slice_*.csv；没有 → None。"""
    if not out_root:
        return None
    d = os.path.join(out_root, "step1")
    if not os.path.isdir(d):
        return None
    cands = sorted(glob.glob(os.path.join(d, "area_per_slice_*.csv")))
    return cands[0] if cands else None


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _r(v, nd=1):
    return round(float(v), nd)


def _read_rows(csv_path):
    """→ (z_mm[], total[], left[], right[])；列不齐 → None。"""
    try:
        with open(csv_path, "r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    except (OSError, UnicodeDecodeError):
        return None
    if not rows or "z_mm" not in rows[0] or "total_mm2" not in rows[0]:
        return None
    zs, tot, lft, rgt, sl = [], [], [], [], []
    for j, r in enumerate(rows):
        z = _f(r.get("z_mm"))
        a = _f(r.get("total_mm2"))
        if z is None or a is None:
            continue
        zs.append(z)
        tot.append(a)
        lft.append(_f(r.get("left_mm2")))
        rgt.append(_f(r.get("right_mm2")))
        s = _f(r.get("slice"))
        sl.append(int(round(s)) if s is not None else (j + 1))
    if len(zs) < 2 * EDGE_SKIP + 3:
        return None
    return zs, tot, lft, rgt, sl


def local_min_index(areas):
    """曲线内部（掐首尾 EDGE_SKIP 层）的局部极小 → (index, area)。

    先取每层在 ±MIN_WIN 窗口内是否为最小（并列取更靠入口的一层），
    再在这些候选里取面积最小的一个。候选为空 → None。
    """
    n = len(areas)
    best_i, best_a = None, None
    for i in range(EDGE_SKIP, n - EDGE_SKIP):
        a = areas[i]
        if a is None or a <= 0:
            continue
        lo = max(0, i - MIN_WIN)
        hi = min(n, i + MIN_WIN + 1)
        win = [x for x in areas[lo:hi] if x is not None]
        if not win or a > min(win) + 1e-9:
            continue
        if best_a is None or a < best_a - 1e-9:
            best_i, best_a = i, a
    if best_i is None:
        return None
    return best_i, best_a


def build_payload(csv_path, metrics=None):
    """→ payload dict；读不出 → None。metrics 仅用于标"对照卡那一层"，缺失允许。"""
    rows = _read_rows(csv_path)
    if not rows:
        return None
    zs, tot, lft, rgt, sl = rows
    n = len(zs)

    imin = local_min_index(tot)
    imax = max(range(n), key=lambda i: tot[i])
    payload = {
        "source": {"csv": os.path.basename(csv_path)},
        "unit": "mm²",
        "n": n,
        "slice": sl,
        "z_mm": [_r(z) for z in zs],
        "area_mm2": [_r(a) for a in tot],
        "left_mm2": [_r(a) if a is not None else None for a in lft],
        "right_mm2": [_r(a) if a is not None else None for a in rgt],
        "first_z_mm": _r(zs[0]),
        "last_z_mm": _r(zs[-1]),
        "dz_mm": _r((zs[-1] - zs[0]) / (n - 1), 3),
        "max": {"layer": sl[imax], "index": imax, "z_mm": _r(zs[imax]),
                "area_mm2": _r(tot[imax])},
        "min": None,
        "card": None,
        "threshold_mm2": None,
        "caveat": "轴向层切面积，不垂直于中线；曲线两端是扫描截断，不是解剖收窄。",
    }
    if imin:
        payload["min"] = {
            "layer": sl[imin[0]], "index": imin[0],
            "z_mm": _r(zs[imin[0]]), "area_mm2": _r(imin[1]),
        }
    payload["threshold_mm2"] = _r(0.1 * max(tot))

    if isinstance(metrics, dict):
        layer = metrics.get("min_layer")
        area = metrics.get("min_axial_area_mm2")
        z = metrics.get("min_z_mm")
        if layer is not None and area is not None:
            layer = int(round(float(layer)))
            payload["card"] = {
                "layer": layer,
                "index": sl.index(layer) if layer in sl else -1,
                "z_mm": _r(z) if z is not None else None,
                "area_mm2": _r(area),
                "threshold_mm2": payload["threshold_mm2"],
            }
            payload["source"]["metrics"] = metrics.get("_source_file")
    return payload


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description="M8 最窄层面积曲线 payload（CSV → JSON stdout）")
    p.add_argument("--csv", required=True, help="area_per_slice_*.csv 路径")
    p.add_argument("--metrics", default=None, help="可选 metrics*_v2.json（标对照卡那层）")
    p.add_argument("--compact", action="store_true")
    a = p.parse_args(argv)
    m = None
    if a.metrics:
        with open(a.metrics, "r", encoding="utf-8") as f:
            m = json.load(f)
        m["_source_file"] = os.path.basename(a.metrics)
    out = build_payload(a.csv, m)
    if out is None:
        raise SystemExit("无法读取曲线：%s" % a.csv)
    if a.compact:
        json.dump(out, sys.stdout, ensure_ascii=False, separators=(",", ":"))
    else:
        json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
