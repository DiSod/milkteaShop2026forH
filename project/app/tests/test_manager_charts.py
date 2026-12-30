"""Static contract tests for manager dashboard charts responsive layout & formatting."""

import json
import pathlib
import re
import shutil
import subprocess

import pytest

APP_DIR = pathlib.Path(__file__).resolve().parent.parent
WEB_DIR = APP_DIR / "web"
TEMPLATES_DIR = WEB_DIR / "templates"
APP_CSS_PATH = WEB_DIR / "static" / "css" / "app.css"
MANAGER_JS_PATH = WEB_DIR / "static" / "js" / "manager.js"
MANAGER_HTML_PATH = TEMPLATES_DIR / "manager.html"


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"(?<!:)//[^\n]*", "", text)
    return text


def test_manager_html_simplifies_trend_subtitle_and_keeps_chart_variants():
    html = MANAGER_HTML_PATH.read_text(encoding="utf-8")

    # Trend chart subtitle removes redundant legend copy & full-width space
    trend_card_match = re.search(
        r'<h3 class="subsection-title mb-1">近 7 天趋势</h3>\s*<p class="chart-sub">(.*?)</p>',
        html,
        flags=re.S,
    )
    assert trend_card_match, "Missing trend chart subtitle in manager.html"
    subtitle = trend_card_match.group(1)
    assert "断档处断开不连线" in subtitle
    assert "薄荷青柱＝" not in subtitle
    assert "暖茶琥珀线＝" not in subtitle
    assert "\u3000" not in subtitle

    # Chart holder semantic variants & preserved canvas / empty-state hooks
    assert 'class="chart-holder chart-holder--trend"' in html
    assert 'class="chart-holder chart-holder--top"' in html
    assert 'id="trendChart"' in html
    assert 'id="topChart"' in html
    assert 'data-chart-empty="trend"' in html
    assert 'data-chart-empty="top"' in html


def test_app_css_replaces_fixed_chart_holder_height_with_responsive_variants():
    css = _strip_comments(APP_CSS_PATH.read_text(encoding="utf-8"))

    base_holder = re.search(r"\.chart-holder\s*\{([^}]*)\}", css)
    assert base_holder, "Missing .chart-holder rule in app.css"
    assert "min-height: 260px" in base_holder.group(1)
    assert not re.search(r"(?<![a-z-])height\s*:\s*260px", base_holder.group(1)), (
        ".chart-holder must not hardcode a fixed height: 260px"
    )

    assert re.search(r"\.chart-holder--trend\s*\{[^}]*min-height\s*:", css), (
        "Missing .chart-holder--trend rule"
    )
    assert re.search(r"\.chart-holder--top\s*\{[^}]*min-height\s*:", css), (
        "Missing .chart-holder--top rule"
    )

    # Responsive breakpoint overrides for trend chart holder
    assert re.search(
        r"@media\s*\(max-width:\s*767\.98px\)[^{]*\{.*?\.chart-holder--trend\s*\{",
        css,
        flags=re.S,
    ), "Missing tablet/mobile .chart-holder--trend override under 767.98px breakpoint"
    assert re.search(
        r"@media\s*\(max-width:\s*575\.98px\)[^{]*\{.*?\.chart-holder--trend\s*\{",
        css,
        flags=re.S,
    ), "Missing mobile .chart-holder--trend override under 575.98px breakpoint"


def test_manager_js_enforces_integer_precision_and_unified_formatting():
    js = _strip_comments(MANAGER_JS_PATH.read_text(encoding="utf-8"))

    # Shared zh-CN Intl.NumberFormat helpers
    assert 'Intl.NumberFormat("zh-CN"' in js
    assert "minimumFractionDigits: 2" in js
    assert "maximumFractionDigits: 2" in js
    assert "function formatCurrency(" in js
    assert "function formatAxisCurrency(" in js
    assert "function formatCount(" in js

    # Both count axes (trendChart y1 and topChart x) must set precision: 0
    precision_matches = re.findall(r"precision\s*:\s*0\b", js)
    assert len(precision_matches) >= 2, (
        f"Expected precision: 0 on both trendChart y1 and topChart x axes, found {len(precision_matches)}"
    )

    # Unified tooltip formatting & null gap filtering
    assert "item.parsed.y !== null" in js
    assert '"实收："' in js
    assert '"订单数："' in js
    assert '"单"' in js
    assert '"销量："' in js
    assert '"杯"' in js
    assert '"销售额："' in js


def test_manager_js_handles_adaptive_axes_truncation_and_dynamic_top_height():
    js = _strip_comments(MANAGER_JS_PATH.read_text(encoding="utf-8"))

    # Dynamic topChart height with >= 260px baseline
    assert "function calcTopChartHeight(" in js
    assert "Math.max(260," in js
    assert "topHolder.style.height = calcTopChartHeight(" in js

    # Adaptive topChart Y-axis label truncation & full-name tooltip title
    assert "function getTopLabelMaxChars(" in js
    assert "function truncateLabel(" in js
    assert '"…"' in js
    assert "data.top.labels[idx]" in js

    # Trend chart X-axis rotation cap, autoSkip, compact gap label & resize sync
    max_rot_match = re.search(r"maxRotation\s*:\s*(\d+)", js)
    assert max_rot_match, "Missing maxRotation on trendChart X-axis"
    assert int(max_rot_match.group(1)) <= 30, "trendChart X-axis maxRotation must be <= 30"
    assert re.search(r"autoSkip\s*:\s*true\b", js)
    assert re.search(r"autoSkipPadding\s*:\s*\d+", js)
    assert "function formatTrendXLabel(" in js
    assert "function wrapTooltipTitle(" in js
    assert 'window.addEventListener("resize"' in js


def test_manager_js_helpers_behavior_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    script = r"""
const fs = require("fs");
const vm = require("vm");
const src = fs.readFileSync(process.argv[1], "utf8");
const chartInstances = [];
function FakeChart(el, cfg) {
  this.el = el;
  this.cfg = cfg;
  this.options = cfg.options;
  this.update = () => {};
  chartInstances.push(this);
}
FakeChart.defaults = { font: {}, color: "" };
const els = {
  "manager-charts-data": { textContent: JSON.stringify({
    trend: { labels: ["12-20~12-21"], net: [120.5], orders: [3] },
    top: { labels: ["桂花乌龙鲜奶厚乳波波芝士奶盖超大杯限定联名款春季特调饮品测试标题"], cups: [10], amount: [180] }
  }) },
  trendChart: { parentElement: { clientWidth: 360, style: {} } },
  topChart: { parentElement: { clientWidth: 360, style: {} } }
};
const sandbox = {
  console,
  Intl,
  Math,
  Number,
  String,
  Array,
  Object,
  JSON,
  Chart: FakeChart,
  document: {
    documentElement: {},
    getElementById: (id) => els[id] || null,
    querySelector: () => null
  },
  window: {
    innerWidth: 375,
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    addEventListener: () => {},
    setTimeout,
    clearTimeout
  }
};
// Extract helper function declarations and evaluate cleanly
const helperSlice = src.slice(src.indexOf("var currencyFormatter"), src.indexOf("var trendChart = null;"));
const fn = new Function("window", "document", "Chart", "Intl", "Math", "Number", "String", "Array", "Object", "JSON",
  helperSlice + "\nreturn { formatCurrency, formatAxisCurrency, formatCount, isCompactChartWidth, getTopLabelMaxChars, truncateLabel, formatTrendXLabel, calcTopChartHeight, wrapTooltipTitle };"
);
const h = fn(sandbox.window, sandbox.document, FakeChart, Intl, Math, Number, String, Array, Object, JSON);
vm.runInNewContext(src, sandbox);
const topCfg = chartInstances.find((c) => c.el === els.topChart).cfg;
const titleResult = topCfg.options.plugins.tooltip.callbacks.title([{ dataIndex: 0 }]);
console.log(JSON.stringify({
  negZero: h.formatCount(-0.001, "单"),
  currency: h.formatCurrency(1234.5),
  axisInt: h.formatAxisCurrency(200),
  compact480: h.isCompactChartWidth({ clientWidth: 480 }),
  topMax480: h.getTopLabelMaxChars({ clientWidth: 480 }),
  topMax479: h.getTopLabelMaxChars({ clientWidth: 479 }),
  height0: h.calcTopChartHeight(0),
  height10: h.calcTopChartHeight(10),
  trendGapCompact: h.formatTrendXLabel("12-20~12-21", true),
  wrappedTitle: titleResult,
  truncated: h.truncateLabel("一二三四五六七八", 7)
}));
"""
    proc = subprocess.run(
        [node, "-e", script, str(MANAGER_JS_PATH)],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    out = json.loads(proc.stdout.strip())
    assert out["negZero"] == "0 单"
    assert out["currency"] == "¥1,234.50"
    assert out["axisInt"] == "¥200"
    assert out["compact480"] is False
    assert out["topMax480"] == 12
    assert out["topMax479"] == 10
    assert out["height0"] == 260
    assert out["height10"] == 396
    assert out["trendGapCompact"] == "12-20~…"
    assert isinstance(out["wrappedTitle"], list) and len(out["wrappedTitle"]) >= 2
    assert all(len(line) <= 15 for line in out["wrappedTitle"])
    assert out["truncated"] == "一二三四五六…"
