# -*- coding: utf-8 -*-
"""T-VIS5 契约测试：方位小盘 / 视角预设 / 分侧-剖开。

这些能力全部在前端模板内实现：不新增数据字段、不改 step5 产物、不改上传判定。
本测试只做静态契约断言，防止后续重构把入口或"不新增复选框"的边界悄悄改掉。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(ROOT, "webapp", "viewer_template", "viewer.html")


def _tpl():
    with open(TEMPLATE, encoding="utf-8") as f:
        return f.read()


def test_orient_widget_and_front_preset():
    t = _tpl()
    for ident in ("orient", "orient-dial", "orient-dot", "orient-text"):
        assert 'id="%s"' % ident in t, "缺少方位小盘节点 #%s" % ident
    assert 'id="btn-front"' in t, "缺少「正面」视角预设按钮"
    # 读数必须按患者自身左右（定向铁律：+x = 患者左），不能写成镜像的"画面左右"
    assert "患者左侧" in t and "患者右侧" in t
    assert "从头顶看" in t


def test_clip_card_and_modes():
    t = _tpl()
    assert 'id="clip-card"' in t
    assert 'id="clip-seg"' in t
    for mode in ("all", "left", "right", "cut"):
        assert 'data-clip="%s"' % mode in t, "缺少分侧/剖开模式 %s" % mode
    # 实现走全局裁剪面，且剖开按镜头方位切近侧（中线来自模型包围盒）
    assert "renderer.clippingPlanes" in t
    assert "new THREE.Plane(" in t
    assert "clipMidX" in t and "updateCutPlane" in t


def test_no_new_checkbox_and_no_remote_dependency():
    t = _tpl()
    n = len(re.findall(r"<input\b[^>]*\btype=[\"']checkbox[\"']", t, re.I))
    assert n == 10, "viewer 复选框必须仍是 10（_check_17features 硬断言），实为 %d" % n
    # 内联 three.js 的离线承诺：新增 UI 不得引入外部脚本/样式（库内注释里的 URL 不算）
    low = t.lower()
    for bad in ('<script src="http', "<script src='http", '<link rel="stylesheet" href="http',
                "cdnjs.cloudflare.com", "unpkg.com", "jsdelivr.net"):
        assert bad not in low, "viewer 模板不得引用外部静态资源：%s" % bad


def test_self_test_hooks_exposed():
    t = _tpl()
    assert "orient: function ()" in t
    assert "clip: function ()" in t
    assert "setClip: function (m)" in t
