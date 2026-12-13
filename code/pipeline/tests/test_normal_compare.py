# -*- coding: utf-8 -*-
"""对比正常人（v3）：参考带常量 / 对照方向 / 舞台化注入 / 模板契约。

钉住的契约（方案 v3 §6/§7）：
  1) 参考带只有聚合分位（P5–P95 + P25/P75 带 + asym 的 P50/P95），不含逐例值。
  2) 分位定位分段线性、端点外不外推；pX2（正常人）与 pA（ENS 患者）方向不同。
  3) 结论句不含 J2 禁词；缺字段不编值。
  4) 舞台化：有 metrics 才注入；无 metrics 时 staged viewer.html 与改前逐字节相同；
     staged viewer_data.js 字节不变；sha256 档案与落盘文件一致。
  5) 模板：卡片存在、复选框总数仍为 10（_check_17features 的口径）。
  6) 单文件构建：内联数据块后不留 <script src="viewer_data.js">。
"""
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
if PIPELINE not in sys.path:
    sys.path.insert(0, PIPELINE)

import airway_normal_compare as ANC  # noqa: E402
import server  # noqa: E402

WEBAPP = os.path.join(PIPELINE, "webapp")
TEMPLATE = os.path.join(WEBAPP, "viewer_template", "viewer.html")
BUILD_SINGLE = os.path.join(WEBAPP, "tools", "build_single_file.py")

VIEWER_STUB = (
    "window.VIEWER_DATA = {meta:{title:'t',caseBaseline:'b',units:'mm',"
    "metrics:{}},airwayMesh:{positions:[],indices:[]},streamlines:[],"
    "slices:[],placeholders:[],curve:{}};\n")

# 参考带例 1（无症状正常人）的 step1 metrics 实测值（metrics_pX2_v2.json）
PX2 = {
    "airway_volume_cm3": 61.1,
    "min_axial_area_mm2": 188.4,
    "left_right_asymmetry": 0.77,
    "min_layer": 23,
    "n_slices_with_air": 143,
}
# ENS 患者 pA（参考带 pA_pB_positioning：vol 90.0 / minA 244.2）
PA = {"airway_volume_cm3": 90.0, "min_axial_area_mm2": 244.2,
      "left_right_asymmetry": 0.6}


def _write(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


# ------------------------------------------------------------------ 参考带常量
def test_reference_constants_are_aggregates_only():
    assert ANC.REFERENCE_BAND["volume_normal_cm3"] == [41.83, 78.1]
    assert ANC.REFERENCE_BAND["min_area_normal_mm2"] == [132.54, 174.3]
    assert ANC.STATS_TABLE["airway_volume_cm3"]["50"] == 62.5
    assert ANC.STATS_TABLE["left_right_asymmetry"] == {"P50": 0.45, "P95": 1.0}
    # 必须不搬逐例值：运行时常量里不允许出现 series_uid / per_case 结构
    blob = json.dumps({"stats": ANC.STATS_TABLE, "band": ANC.REFERENCE_BAND}, ensure_ascii=False)
    assert "series_uid" not in blob
    assert "1.2.826" not in blob, "不得内联 DICOM Series UID"
    assert set(ANC.STATS_TABLE) == {"airway_volume_cm3", "min_axial_area_mm2",
                                    "left_right_asymmetry"}


def test_percentile_is_piecewise_linear_and_clamped():
    stat = ANC.STATS_TABLE["airway_volume_cm3"]
    assert ANC.percentile_of(35.27, stat)["percentile"] == 5
    assert ANC.percentile_of(62.5, stat)["percentile"] == 50
    assert ANC.percentile_of(104.33, stat)["percentile"] == 95
    mid = ANC.percentile_of((41.83 + 62.5) / 2, stat)
    assert 25 < mid["percentile"] < 50
    assert ANC.percentile_of(1.0, stat)["label"] == "<P5"
    assert ANC.percentile_of(1e9, stat)["label"] == ">P95"
    # 单调：沿 P5→P95 采样，分位不减
    prev = -1
    for v in (35.27, 40, 50, 62.5, 70, 78.1, 90, 104.33):
        p = ANC.percentile_of(v, stat)["percentile"]
        assert p >= prev
        prev = p


# ------------------------------------------------------------------ 对照方向（J2）
def test_px2_normal_case_directions():
    out = ANC.compare_metrics(PX2)
    vol = out["items"]["airway_volume_cm3"]
    area = out["items"]["min_axial_area_mm2"]
    asym = out["items"]["left_right_asymmetry"]
    assert vol["value"] == 61.1 and vol["position"] == "in"
    assert area["value"] == 188.4 and area["position"] == "above"
    assert asym["percentile_text"] == "P50–P95"
    assert out["missing"] == []
    assert "落在正常带内" in out["summary"]
    assert "高于正常带上沿" in out["summary"]
    assert vol["band_label"].startswith("正常带 P25–P75")
    assert area["band_label"].startswith("正常带 P5–P50")
    # 标尺只放两端文字，避免 276px 面板里中段标签互相压字
    assert len(vol["scale_labels"]) == 2
    assert len(area["scale_labels"]) == 2


def test_pa_patient_directions_are_data_driven():
    out = ANC.compare_metrics(PA)
    assert out["items"]["airway_volume_cm3"]["position"] == "above"
    assert out["items"]["min_axial_area_mm2"]["position"] == "above"
    assert "高于正常带上沿" in out["summary"]


@pytest.mark.parametrize("metrics", [PX2, PA, {}, {"airway_volume_cm3": 10}])
def test_summary_has_no_banned_words(metrics):
    out = ANC.compare_metrics(metrics)
    for bad in ANC.BANNED_IN_SUMMARY:
        assert bad not in out["summary"], "结论句出现禁词 %r" % bad


def test_missing_metric_is_not_invented():
    out = ANC.compare_metrics({"airway_volume_cm3": 61.1})
    assert "min_axial_area_mm2" in out["missing"]
    assert "left_right_asymmetry" in out["missing"]
    assert "min_axial_area_mm2" not in out["items"]
    assert "部分项未就绪" in out["summary"]


def test_empty_metrics_says_not_ready():
    out = ANC.compare_metrics({})
    assert out["items"] == {}
    assert len(out["missing"]) == 3
    assert "未就绪" in out["summary"]


# ------------------------------------------------------------------ 舞台化注入
def _mk_web(tmp_path):
    web = os.path.join(str(tmp_path), "web")
    _write(os.path.join(web, "viewer_template", "viewer.html"),
           open(TEMPLATE, encoding="utf-8").read())
    return web


def _mk_case(state_dir, case_id, metrics=None, viewer_js=VIEWER_STUB):
    out_dir = os.path.join(state_dir, "cases", case_id)
    _write(os.path.join(out_dir, "step5", "viewer_data.js"), viewer_js)
    if metrics is not None:
        _write(os.path.join(out_dir, "step1", "metrics_%s_v2.json" % case_id),
               json.dumps(metrics, ensure_ascii=False))
    return out_dir


def _pin_shared(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "SHARED_STEP6", os.path.join(str(tmp_path), "s6"))
    monkeypatch.setattr(server, "SHARED_STEP7", os.path.join(str(tmp_path), "s7"))


def test_stage_with_metrics_injects_and_keeps_viewer_data_bytes(tmp_path, monkeypatch):
    web = _mk_web(tmp_path)
    monkeypatch.setattr(server, "WEBAPP_DIR", web)
    monkeypatch.setattr(server, "VIEWER_TEMPLATE",
                        os.path.join(web, "viewer_template", "viewer.html"))
    _pin_shared(monkeypatch, tmp_path)
    state = os.path.join(str(tmp_path), "state")
    out_dir = _mk_case(state, "nc1", metrics=PX2)
    cfg = server.ServerConfig(mode="m1-local", state_dir=state)
    assert server.stage_viewer_if_exported(cfg, {"case_id": "nc1", "out_dir": out_dir}) is True

    case_web = os.path.join(web, "cases", "nc1")
    html = open(os.path.join(case_web, "viewer.html"), encoding="utf-8").read()
    assert 'id="normal-compare-data"' in html, "有 metrics 时必须内联对照数据块"
    assert '<script id="normal-compare-data" type="application/json">' in html
    assert "61.1" in html and "188.4" in html and "0.77" in html
    assert "落在正常带内" in html, "结论句由数据生成并随注入下发"

    # viewer_data.js 必须逐字节不变
    src = open(os.path.join(out_dir, "step5", "viewer_data.js"), "rb").read()
    staged = open(os.path.join(case_web, "viewer_data.js"), "rb").read()
    assert src == staged, "第一步产物 viewer_data.js 字节不得改变"

    # sha256 档案由舞台化运行时写出，并与落盘文件一致
    import hashlib
    doc = json.load(open(os.path.join(out_dir, "viewer_stage_sha256.json"), encoding="utf-8"))
    for name in ("viewer_data.js", "viewer.html", "viewer_single.html"):
        p = os.path.join(case_web, name)
        assert os.path.isfile(p)
        assert doc["sha256"][name] == hashlib.sha256(open(p, "rb").read()).hexdigest()

    prog = open(os.path.join(out_dir, "manifest-progress.json"), encoding="utf-8").read()
    assert "对比正常人" in prog, "注入动作必须进进度日志（不得静默）"


def test_stage_without_metrics_is_byte_identical(tmp_path, monkeypatch):
    web = _mk_web(tmp_path)
    monkeypatch.setattr(server, "WEBAPP_DIR", web)
    monkeypatch.setattr(server, "VIEWER_TEMPLATE",
                        os.path.join(web, "viewer_template", "viewer.html"))
    _pin_shared(monkeypatch, tmp_path)
    state = os.path.join(str(tmp_path), "state")
    out_dir = _mk_case(state, "nc2", metrics=None)
    cfg = server.ServerConfig(mode="m1-local", state_dir=state)
    server.stage_viewer_if_exported(cfg, {"case_id": "nc2", "out_dir": out_dir})

    case_web = os.path.join(web, "cases", "nc2")
    html = open(os.path.join(case_web, "viewer.html"), encoding="utf-8").read()
    assert '<script id="normal-compare-data"' not in html, "无 metrics 时不得凭空注入"

    # 与改前行为逐字节相同：模板减去两个缺位层的标签
    expect = open(TEMPLATE, encoding="utf-8").read()
    for name in ("volume_data.js", "skin_data.js"):
        tag = '<script src="%s"></script>' % name
        expect = expect.replace(tag + "\n", "").replace(tag, "")
    assert html == expect, "无 metrics 时舞台化输出必须与改前逐字节相同"


def test_inject_is_idempotent_and_escapes_script_close(tmp_path):
    html = '<script src="viewer_data.js"></script>\n</body>'
    payload = {"schema": "x", "note": "</script><b>boom</b>", "items": {}}
    out, done = server.inject_normal_compare(html, payload)
    assert done is True
    assert out.count('id="normal-compare-data"') == 1
    assert "</script><b>" not in out, "JSON 内联必须转义 < 防截断"
    again, done2 = server.inject_normal_compare(out, payload)
    assert done2 is False and again == out, "重复注入必须幂等"


def test_find_metrics_file_quick_layout(tmp_path):
    root = os.path.join(str(tmp_path), "quick")
    d = os.path.join(root, "step1")
    os.makedirs(d)
    assert ANC.find_metrics_file(root) is None
    p = os.path.join(d, "metrics_q1_v2.json")
    _write(p, "{}")
    assert ANC.find_metrics_file(root) == p


# ------------------------------------------------------------------ 模板契约
def test_template_has_card_without_new_checkbox():
    tpl = open(TEMPLATE, encoding="utf-8").read()
    assert 'id="normal-card"' in tpl
    assert 'id="btn-normal"' in tpl
    assert 'id="cmp-body"' in tpl
    assert 'id="cmp-items"' in tpl
    n = tpl.count('<input type="checkbox"') + tpl.count("<input type='checkbox'")
    assert n == 10, "viewer 复选框总数必须仍是 10（_check_17features 硬断言），实为 %d" % n


def test_build_single_inlines_compare_block(tmp_path, monkeypatch):
    web = _mk_web(tmp_path)
    monkeypatch.setattr(server, "WEBAPP_DIR", web)
    monkeypatch.setattr(server, "VIEWER_TEMPLATE",
                        os.path.join(web, "viewer_template", "viewer.html"))
    _pin_shared(monkeypatch, tmp_path)
    state = os.path.join(str(tmp_path), "state")
    out_dir = _mk_case(state, "nc3", metrics=PX2)
    cfg = server.ServerConfig(mode="m1-local", state_dir=state)
    server.stage_viewer_if_exported(cfg, {"case_id": "nc3", "out_dir": out_dir})
    case_web = os.path.join(web, "cases", "nc3")
    single = open(os.path.join(case_web, "viewer_single.html"), encoding="utf-8").read()
    assert 'id="normal-compare-data"' in single, "单文件版也必须带对照数据"
    assert '<script src="viewer_data.js">' not in single, "数据必须已内联"
