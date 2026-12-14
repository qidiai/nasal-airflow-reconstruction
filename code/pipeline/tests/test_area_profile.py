# -*- coding: utf-8 -*-
"""M8 最窄层（逐层截面积曲线）：payload 口径 / 舞台化注入 / 模板契约。

钉住的契约：
  1) 曲线只来自 step1 `area_per_slice_*.csv`，原样输出，不插值/不补点；
     首尾各 EDGE_SKIP 层是扫描截断，不参与"最细"判定。
  2) 曲线最细（min）与对照卡（card，metrics 的 0.1×max 门限口径）是两个口径，
     payload 必须分开给，不许把其中一个当另一个。
  3) 舞台化：有 CSV 才注入 area-curve-data；无 CSV 时 staged viewer.html 与改前逐字节相同；
     staged viewer_data.js 字节不变。
  4) 注入幂等、JSON 内联转义 <（防 </script> 截断）。
  5) 模板：卡片存在、不新增复选框（总数仍 10）。
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
if PIPELINE not in sys.path:
    sys.path.insert(0, PIPELINE)

import airway_area_profile as AAP  # noqa: E402
import server  # noqa: E402

WEBAPP = os.path.join(PIPELINE, "webapp")
TEMPLATE = os.path.join(WEBAPP, "viewer_template", "viewer.html")

VIEWER_STUB = (
    "window.VIEWER_DATA = {meta:{title:'t',caseBaseline:'b',units:'mm',"
    "metrics:{}},airwayMesh:{positions:[],indices:[]},streamlines:[],"
    "slices:[],placeholders:[],curve:{}};\n")

# 合成曲线：13 层、dz=0.5；首层人为压到 5 验证边界不参选，第 7 层（index 6）局部最细
ROWS = [
    (1, -10.0, 5.0),
    (2, -9.5, 900.0),
    (3, -9.0, 800.0),
    (4, -8.5, 700.0),
    (5, -8.0, 600.0),
    (6, -7.5, 520.0),
    (7, -7.0, 60.0),   # 曲线最细（index 6 → 第 7 层）
    (8, -6.5, 540.0),
    (9, -6.0, 620.0),
    (10, -5.5, 700.0),
    (11, -5.0, 780.0),
    (12, -4.5, 860.0),
    (13, -4.0, 940.0),
]

# 对照卡口径：metrics 的 min_layer/area 与曲线最细不在同一层（pX2 实况）
CARD = {"min_layer": 10, "min_z_mm": -5.5, "min_axial_area_mm2": 260.0}


def _write(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _write_csv(path, rows=ROWS, header="slice,z_mm,total_mm2,left_mm2,right_mm2"):
    lines = [header]
    for sl, z, a in rows:
        lines.append("%d,%s,%s,%s,%s" % (sl, z, a, round(a * 0.4, 1), round(a * 0.6, 1)))
    _write(path, "\n".join(lines) + "\n")
    return path


def _mk_web(tmp_path):
    web = os.path.join(str(tmp_path), "web")
    _write(os.path.join(web, "viewer_template", "viewer.html"),
           open(TEMPLATE, encoding="utf-8").read())
    return web


def _pin_shared(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "SHARED_STEP6", os.path.join(str(tmp_path), "s6"))
    monkeypatch.setattr(server, "SHARED_STEP7", os.path.join(str(tmp_path), "s7"))


# ------------------------------------------------------------------ payload 口径
def test_payload_uses_curve_for_min_and_metrics_for_card(tmp_path):
    csv = _write_csv(os.path.join(str(tmp_path), "area_per_slice_t1_v2.csv"))
    p = AAP.build_payload(csv, dict(CARD))
    assert p["n"] == len(ROWS)
    assert p["dz_mm"] == 0.5
    assert p["first_z_mm"] == -10.0 and p["last_z_mm"] == -4.0
    # 曲线最细来自 CSV，不是 metrics；layer 用 CSV 的 slice 列（1 基）
    assert p["slice"][0] == 1 and p["slice"][-1] == 13
    assert p["min"]["layer"] == 7 and p["min"]["index"] == 6
    assert p["min"]["area_mm2"] == 60.0
    # 对照卡原样照抄 metrics，绝不顶替曲线最细
    assert p["card"]["layer"] == 10 and p["card"]["index"] == 9
    assert p["card"]["area_mm2"] == 260.0
    assert p["card"]["layer"] != p["min"]["layer"]
    # 最宽层与门限
    assert p["max"]["layer"] == 13 and p["max"]["area_mm2"] == 940.0
    assert p["threshold_mm2"] == 94.0
    assert p["source"]["csv"] == "area_per_slice_t1_v2.csv"
    assert "不垂直" in p["caveat"]


def test_payload_without_metrics_has_no_card(tmp_path):
    csv = _write_csv(os.path.join(str(tmp_path), "area_per_slice_t2_v2.csv"))
    p = AAP.build_payload(csv)
    assert p["card"] is None
    assert p["min"]["layer"] == 7


def test_edge_layers_do_not_win_the_min(tmp_path):
    """首层人为 5.0 mm²（扫描截断）不得被当成最窄层。"""
    csv = _write_csv(os.path.join(str(tmp_path), "area_per_slice_t3_v2.csv"))
    p = AAP.build_payload(csv)
    assert p["min"]["layer"] != 1
    assert p["min"]["area_mm2"] > 5.0
    assert p["min"]["area_mm2"] == 60.0


def test_local_min_picks_deepest_local_valley(tmp_path):
    rows = [(i + 1, -10.0 + i * 0.5, 600.0) for i in range(15)]
    rows[4] = (5, -8.0, 200.0)   # 浅谷
    rows[10] = (11, -5.0, 80.0)  # 深谷
    csv = _write_csv(os.path.join(str(tmp_path), "area_per_slice_t4_v2.csv"), rows)
    p = AAP.build_payload(csv)
    assert p["min"]["layer"] == 11 and p["min"]["index"] == 10
    assert p["min"]["area_mm2"] == 80.0


def test_bad_csv_returns_none(tmp_path):
    bad = os.path.join(str(tmp_path), "bad.csv")
    _write(bad, "slice,z_mm\n1,0\n")
    assert AAP.build_payload(bad) is None
    assert AAP.build_payload(os.path.join(str(tmp_path), "nope.csv")) is None
    short = os.path.join(str(tmp_path), "short.csv")
    _write_csv(short, ROWS[:5])
    assert AAP.build_payload(short) is None, "层数不足（首尾各 3 层）不得出曲线"


def test_find_area_csv(tmp_path):
    root = os.path.join(str(tmp_path), "case")
    assert AAP.find_area_csv(root) is None
    p = _write_csv(os.path.join(root, "step1", "area_per_slice_c1_v2.csv"))
    assert AAP.find_area_csv(root) == p


# ------------------------------------------------------------------ 舞台化注入
def _mk_case(state_dir, case_id, rows=True, metrics=None):
    out_dir = os.path.join(state_dir, "cases", case_id)
    _write(os.path.join(out_dir, "step5", "viewer_data.js"), VIEWER_STUB)
    if rows:
        _write_csv(os.path.join(out_dir, "step1", "area_per_slice_%s_v2.csv" % case_id))
    if metrics is not None:
        _write(os.path.join(out_dir, "step1", "metrics_%s_v2.json" % case_id),
               json.dumps(metrics, ensure_ascii=False))
    return out_dir


def test_stage_with_csv_injects_and_keeps_viewer_data_bytes(tmp_path, monkeypatch):
    web = _mk_web(tmp_path)
    monkeypatch.setattr(server, "WEBAPP_DIR", web)
    monkeypatch.setattr(server, "VIEWER_TEMPLATE",
                        os.path.join(web, "viewer_template", "viewer.html"))
    _pin_shared(monkeypatch, tmp_path)
    state = os.path.join(str(tmp_path), "state")
    out_dir = _mk_case(state, "ap1", metrics=CARD)
    cfg = server.ServerConfig(mode="m1-local", state_dir=state)
    assert server.stage_viewer_if_exported(cfg, {"case_id": "ap1", "out_dir": out_dir}) is True

    case_web = os.path.join(web, "cases", "ap1")
    html = open(os.path.join(case_web, "viewer.html"), encoding="utf-8").read()
    assert '<script id="area-curve-data" type="application/json">' in html
    assert '"area_mm2"' in html and '"card"' in html and '"threshold_mm2"' in html
    # 两个口径必须同时在场且可区分
    assert '"min"' in html and "60.0" in html and "260.0" in html

    src = open(os.path.join(out_dir, "step5", "viewer_data.js"), "rb").read()
    staged = open(os.path.join(case_web, "viewer_data.js"), "rb").read()
    assert src == staged, "第一步产物 viewer_data.js 字节不得改变"

    prog = open(os.path.join(out_dir, "manifest-progress.json"), encoding="utf-8").read()
    assert "最窄层" in prog, "注入动作必须进进度日志（不得静默）"


def test_stage_without_csv_is_byte_identical(tmp_path, monkeypatch):
    web = _mk_web(tmp_path)
    monkeypatch.setattr(server, "WEBAPP_DIR", web)
    monkeypatch.setattr(server, "VIEWER_TEMPLATE",
                        os.path.join(web, "viewer_template", "viewer.html"))
    _pin_shared(monkeypatch, tmp_path)
    state = os.path.join(str(tmp_path), "state")
    out_dir = _mk_case(state, "ap2", rows=False)
    cfg = server.ServerConfig(mode="m1-local", state_dir=state)
    server.stage_viewer_if_exported(cfg, {"case_id": "ap2", "out_dir": out_dir})

    case_web = os.path.join(web, "cases", "ap2")
    html = open(os.path.join(case_web, "viewer.html"), encoding="utf-8").read()
    assert 'id="area-curve-data"' not in html, "无 CSV 时不得凭空注入"

    expect = open(TEMPLATE, encoding="utf-8").read()
    for name in ("volume_data.js", "skin_data.js"):
        tag = '<script src="%s"></script>' % name
        expect = expect.replace(tag + "\n", "").replace(tag, "")
    assert html == expect, "无 CSV 时舞台化输出必须与改前逐字节相同"


def test_area_payload_none_when_csv_missing(tmp_path):
    out_dir = os.path.join(str(tmp_path), "case")
    os.makedirs(os.path.join(out_dir, "step5"))
    assert server.area_profile_payload(out_dir) is None


def test_inject_area_is_idempotent_and_escapes_script_close():
    html = '<script src="viewer_data.js"></script>\n</body>'
    payload = {"source": {"csv": "</script><b>boom</b>"}, "z_mm": [-1, 0], "area_mm2": [1, 2]}
    out, done = server.inject_area_profile(html, payload)
    assert done is True
    assert out.count('id="area-curve-data"') == 1
    assert "</script><b>" not in out, "JSON 内联必须转义 < 防截断"
    again, done2 = server.inject_area_profile(out, payload)
    assert done2 is False and again == out, "重复注入必须幂等"
    assert server.inject_area_profile(html, None) == (html, False)


# ------------------------------------------------------------------ 模板契约
def test_template_has_narrow_card_without_new_checkbox():
    tpl = open(TEMPLATE, encoding="utf-8").read()
    for token in ('id="narrow-card"', 'id="btn-narrow"', 'id="na-body"',
                  'id="na-svg"', 'id="na-readout"', 'id="na-note"',
                  'id="btn-na-min"', 'id="btn-na-card"'):
        assert token in tpl, "缺 %s" % token
    assert "window.__narrow" in tpl
    assert "narrow: {" in tpl, "3D 侧必须暴露 __v2.narrow 钩子"
    n = tpl.count('<input type="checkbox"') + tpl.count("<input type='checkbox'")
    assert n == 10, "viewer 复选框总数必须仍是 10（_check_17features 硬断言），实为 %d" % n
    # 卡片不得是默认展开态：数据块缺失时整卡不出现（服务端注入才 ready）
    assert "#narrow-card{display:none}" in tpl


def test_template_ring_avoids_hardcoded_center():
    """CENTER[2] 必须由 viewer_data 现算（本轮硬约束：不写死 CT 的 50.8 之类常量）。"""
    tpl = open(TEMPLATE, encoding="utf-8").read()
    assert "var CENTER2 = sl.z_mm - sl.positions[2];" in tpl
    assert "50.8" not in tpl, "模型/CT 的 z 偏移必须现算，不得硬编码"


def test_template_no_section_layer_hides_ring_and_says_so():
    """第 100 层往上超出 airwayCavity：只有曲线、切不出截面。

    这时环必须收掉（不能停在上一层冒充），读数要明说；同时不再用
    「距入口 / 你最窄的地方」这类与口径不符的说法——横切片最小值不是
    气道最窄截面（本例最细层在后鼻孔，鼻阀那一段横切反而最大）。
    """
    tpl = open(TEMPLATE, encoding="utf-8").read()
    assert "var ok = api.setZ(meshZ(i));" in tpl
    assert "if (!ok && api.hide) { api.hide(); }" in tpl
    assert "这一层超出 3D 模型范围" in tpl
    assert "距模型底端" in tpl
    assert "距入口" not in tpl, "「距入口」是从模型下端量的，入口实际在曲线中段"
    assert "横切面空气最少的一层" in tpl
    assert "你最窄的地方" not in tpl, "横切片最小值不等于气道最窄截面，不得这样标"
    assert "横着切的一层不等于鼻阀截面" in tpl
