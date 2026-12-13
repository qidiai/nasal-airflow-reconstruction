# -*- coding: utf-8 -*-
"""对比正常人（CT 几何对照）：只读模块 + 参考带常量。

用途
----
把本例 step1 的三项几何值（容积 / 最窄截面 / 左右不对称）放到 27 例无症状成人
鼻窦 CT 的参考带上，给「患者点一下对比正常人」提供一屏可读的落点与一句结论。

数据来源（仓外原始文件，本模块只搬聚合统计量）
----------------------------------------------
`路演速览-20261016/数据/参考带27例/normal_reference_band_v0.json`
- `meta.caveat`      : "n=27 无症状成人鼻窦 CT 脱敏集 · 几何形态参考带 · 非人群临床参考区间 · 非诊断依据"
- `meta.authorized`  : "已授权（官方确认演示 2026-10-16，含本批 27 例）"（**不覆盖随公开仓库分发**）
- `meta.segmentation`: v5 模板 head=HU>-300 逐层2D填洞 -> head_int; air=HU<-400; 26-conn 最大3D连通域

本模块**只**内联 `stats_table` 的聚合分位数与 `reference_band` 两条带；
**不内联** `per_case` 27 例逐例值、`series_uid`、原始 CT。界面文案常驻
「n=27 脱敏聚合统计 · 非临床参考区间 · 非诊断依据」。

口径
----
- 容积正常带 = [P25, P75]；最窄截面正常带 = [P5, P50]（官方定义原话，非对称带）。
- 左右不对称只有 {P50, P95} 两点：不拼连续带，只标两点。
- 分位定位用分段线性插值；端点外不外推，返回 `<P5` / `>P95`。
- 三项本例值来自 `metrics_*_v2.json`（step1 权威产物，v5 同口径），不从前端
  显示网格估算。

只读约束：不写盘、不读 out/**、不依赖 numpy；CLI 输出 JSON 到 stdout。
"""
import argparse
import glob
import json
import os
import sys

SCHEMA = "normal-compare/v1"

# ---------------------------------------------------------------- 参考带常量
# 27 例无症状成人鼻窦 CT（脱敏）聚合分位；来源见模块头。
STATS_TABLE = {
    "airway_volume_cm3": {"5": 35.27, "25": 41.83, "50": 62.5, "75": 78.1, "95": 104.33},
    "min_axial_area_mm2": {"5": 132.54, "25": 143.05, "50": 174.3, "75": 247.45, "95": 287.71},
    "left_right_asymmetry": {"P50": 0.45, "P95": 1.0},
}
REFERENCE_BAND = {
    "volume_normal_cm3": [41.83, 78.1],
    "min_area_normal_mm2": [132.54, 174.3],
}
META = {
    "n_total": 27,
    "n_success": 27,
    "title": "正常参考带 v0（鼻腔气道几何形态）",
    "caveat": "n=27 无症状成人鼻窦 CT 脱敏集 · 几何形态参考带 · 非人群临床参考区间 · 非诊断依据",
    "percentile_method": "numpy linear, n=27",
    "segmentation": "v5：head=HU>-300 逐层2D填洞 → head_int；air=HU<-400；26-conn 最大连通域",
    "authorized_note": "原始集授权仅「官方确认演示 2026-10-16」；本模块只内联聚合统计量，不内联逐例值",
}
PROTOCOL_NOTE = ("27 例层厚/像素间距跨例混杂（0.625/0.6/0.75/1.0 mm；PS 0.347–0.488），"
                 "是否增强/设备协议/重建核/头位未采集 → 协议未对齐，仅作大致参照")

ITEMS = ("airway_volume_cm3", "min_axial_area_mm2", "left_right_asymmetry")

# J2 禁词：结论句里出现即为方向写死 / 越界
BANNED_IN_SUMMARY = ("下缘", "狭窄", "症状", "诊断", "严重", "病情", "治疗")


def _points(stat):
    """把 {'5':35.27,...} 变成按分位排序的 [(5,35.27), ...]。"""
    out = []
    for k, v in stat.items():
        try:
            out.append((float(k.lstrip("P").strip()), float(v)))
        except ValueError:
            continue
    out.sort()
    return out


def percentile_of(value, stat):
    """分段线性分位定位。返回 dict(percentile, label, extrapolated)。

    端点外不外推：低于最小分位 → label='<P5'，高于最大分位 → label='>P95'。
    """
    pts = _points(stat)
    if not pts:
        return {"percentile": None, "label": "—", "extrapolated": False}
    lo_p, lo_v = pts[0]
    hi_p, hi_v = pts[-1]
    v = float(value)
    if v < lo_v:
        return {"percentile": None, "label": "<P%g" % lo_p, "extrapolated": True}
    if v > hi_v:
        return {"percentile": None, "label": ">P%g" % hi_p, "extrapolated": True}
    for (p0, v0), (p1, v1) in zip(pts, pts[1:]):
        if v0 <= v <= v1:
            if v1 == v0:
                p = p0
            else:
                p = p0 + (p1 - p0) * (v - v0) / (v1 - v0)
            return {"percentile": round(p, 1),
                    "label": "≈P%g" % round(p), "extrapolated": False}
    return {"percentile": None, "label": "—", "extrapolated": False}


def position_of(value, band):
    """band=[lo,hi] → 'below' | 'in' | 'above'。"""
    v = float(value)
    if v < band[0]:
        return "below"
    if v > band[1]:
        return "above"
    return "in"


POS_TEXT = {
    "below": "低于正常带",
    "in": "落在正常带内",
    "above": "高于正常带上沿",
}


def _num(v, nd=2):
    """数字转紧凑字符串（去掉多余 0）。"""
    s = ("%." + str(nd) + "f") % float(v)
    s = s.rstrip("0").rstrip(".")
    return s or "0"


def _domain(stat):
    pts = _points(stat)
    return [pts[0][1], pts[-1][1]]


def _scale_labels(stat, picks):
    """标尺两端文字（只放两端，避免中段标签在 276px 面板里互相压字）。"""
    out = []
    for key, name in picks:
        if key in stat:
            out.append({"at": float(stat[key]), "text": "%s %s" % (name, _num(stat[key], 3))})
    return out


def _ticks(stat, keys):
    return [{"at": float(stat[k]), "label": "P%s" % k.lstrip("P")}
            for k in keys if k in stat]


def _volume_item(value):
    stat = STATS_TABLE["airway_volume_cm3"]
    band = REFERENCE_BAND["volume_normal_cm3"]
    p = percentile_of(value, stat)
    pos = position_of(value, band)
    dom = _domain(stat)
    return {
        "key": "airway_volume_cm3",
        "label": "气道总容积",
        "unit": "cm³",
        "value": round(float(value), 2),
        "domain": dom,
        "band": band,
        "band_text": "P25–P75",
        "ticks": _ticks(stat, ("25", "50", "75")),
        "scale_labels": _scale_labels(stat, (("5", "P5"), ("95", "P95"))),
        "band_label": "正常带 P25–P75 · %s–%s cm³" % (_num(band[0]), _num(band[1])),
        "percentile_text": p["label"],
        "position": pos,
        "position_text": POS_TEXT[pos],
        "overflow": ("low" if float(value) < dom[0] else
                     ("high" if float(value) > dom[1] else None)),
        "available": True,
    }


def _area_item(value):
    stat = STATS_TABLE["min_axial_area_mm2"]
    band = REFERENCE_BAND["min_area_normal_mm2"]
    p = percentile_of(value, stat)
    pos = position_of(value, band)
    dom = _domain(stat)
    return {
        "key": "min_axial_area_mm2",
        "label": "最窄截面",
        "unit": "mm²",
        "value": round(float(value), 1),
        "domain": dom,
        "band": band,
        "band_text": "P5–P50",
        "ticks": _ticks(stat, ("50", "75", "95")),
        "scale_labels": _scale_labels(stat, (("5", "P5"), ("95", "P95"))),
        "band_label": "正常带 P5–P50 · %s–%s mm²" % (_num(band[0]), _num(band[1])),
        "percentile_text": p["label"],
        "position": pos,
        "position_text": POS_TEXT[pos],
        "overflow": ("low" if float(value) < dom[0] else
                     ("high" if float(value) > dom[1] else None)),
        "available": True,
        "note": "上沿是中位数 P50（非对称带）",
    }


def _asym_item(value):
    stat = STATS_TABLE["left_right_asymmetry"]
    v = float(value)
    if v < stat["P50"]:
        ptxt, pos = "<P50", "below"
    elif v > stat["P95"]:
        ptxt, pos = ">P95", "above"
    else:
        ptxt, pos = "P50–P95", "in"
    return {
        "key": "left_right_asymmetry",
        "label": "左右差异",
        "unit": "",
        "value": round(v, 2),
        "domain": [0.0, float(stat["P95"])],
        "band": None,
        "band_text": None,
        "ticks": _ticks(stat, ("P50", "P95")),
        "scale_labels": [{"at": float(stat["P50"]), "text": "P50 %s" % _num(stat["P50"])},
                         {"at": float(stat["P95"]), "text": "P95 %s" % _num(stat["P95"])}],
        "band_label": "参考点 P50 %s · P95 %s" % (_num(stat["P50"]), _num(stat["P95"])),
        "percentile_text": ptxt,
        "position": pos,
        "position_text": {"below": "低于 P50", "in": "处于 P50–P95 之间",
                          "above": "高于 P95"}[pos],
        "overflow": None,
        "available": True,
        "note": "分位点不全（实测双峰），不拼连续带",
    }


_BUILDERS = {
    "airway_volume_cm3": _volume_item,
    "min_axial_area_mm2": _area_item,
    "left_right_asymmetry": _asym_item,
}


def _summary(items, missing):
    parts = []
    if "airway_volume_cm3" in items:
        it = items["airway_volume_cm3"]
        parts.append("气道总容积 %s cm³ %s" % (_num(it["value"]), it["position_text"]))
    if "min_axial_area_mm2" in items:
        it = items["min_axial_area_mm2"]
        parts.append("最窄截面 %s mm² %s" % (_num(it["value"]), it["position_text"]))
    if "left_right_asymmetry" in items:
        it = items["left_right_asymmetry"]
        parts.append("左右差异 %s %s" % (_num(it["value"]), it["position_text"]))
    if not parts:
        return "本例三项几何均未就绪，暂无可对照的落点。"
    # 注意：这里不能写「无症状」——J2 禁词含「症状」，该限定语放在 reference.caveat 里
    head = "与 27 例成人鼻窦 CT 参考带相比："
    tail = "（几何参照）" if not missing else "（部分项未就绪）"
    return head + "；".join(parts) + "。" + tail


def compare_metrics(metrics, reference=None, case_id=None, source=None):
    """metrics（metrics_*_v2.json 内容）→ 对照结果 dict。

    缺失字段不编值：该项进 missing，界面显示「待就绪」。
    """
    ref = reference or {"stats_table": STATS_TABLE, "reference_band": REFERENCE_BAND}
    items = {}
    missing = []
    for key in ITEMS:
        if key not in metrics:
            missing.append(key)
            continue
        try:
            items[key] = _BUILDERS[key](metrics[key])
        except (TypeError, ValueError):
            missing.append(key)
    summary = _summary(items, missing)
    for bad in BANNED_IN_SUMMARY:
        if bad in summary:  # 防御：常量写错也要立刻暴露，不能把禁词发到界面
            raise AssertionError("结论句含禁词 %r：%s" % (bad, summary))
    return {
        "schema": SCHEMA,
        "case_id": case_id,
        "source": source or {},
        "reference": {
            "n_total": int(ref.get("meta", META).get("n_total", META["n_total"])),
            "title": META["title"],
            "caveat": META["caveat"],
            "percentile_method": META["percentile_method"],
            "segmentation": META["segmentation"],
            "protocol_note": PROTOCOL_NOTE,
            "band_note": "体积正常带=[P25,P75]；最窄截面正常带=[P5,P50]",
        },
        "items": items,
        "summary": summary,
        "missing": missing,
    }


def build_payload(metrics, case_id=None, source=None):
    """舞台化内联用：与 compare_metrics 同源，多带一个 schema 版本。"""
    return compare_metrics(metrics, case_id=case_id, source=source)


def find_metrics_file(out_root):
    """本例产物根下找 step1 的 metrics*_v2.json（run_all.py:1242/1261 落点）。

    quick 档调用方传的已是 <out_root>/quick，因此这里统一只看 <root>/step1。
    """
    if not out_root:
        return None
    d = os.path.join(out_root, "step1")
    if not os.path.isdir(d):
        return None
    cands = sorted(glob.glob(os.path.join(d, "metrics*_v2.json")))
    return cands[0] if cands else None


def main(argv=None):
    p = argparse.ArgumentParser(
        description="对比正常人：本例三项几何 vs 27 例无症状参考带（JSON → stdout）")
    p.add_argument("--metrics", required=True, help="metrics*_v2.json 路径")
    p.add_argument("--case-id", default=None, help="可选病例号（仅回显）")
    p.add_argument("--compact", action="store_true", help="单行 JSON 输出")
    a = p.parse_args(argv)
    with open(a.metrics, "r", encoding="utf-8") as f:
        m = json.load(f)
    out = compare_metrics(m, case_id=a.case_id,
                          source={"metrics_file": os.path.basename(a.metrics)})
    if a.compact:
        json.dump(out, sys.stdout, ensure_ascii=False, separators=(",", ":"))
    else:
        json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
