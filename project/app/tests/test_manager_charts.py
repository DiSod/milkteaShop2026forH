"""Static contract tests for manager dashboard charts responsive layout & formatting."""

import pathlib
import re

APP_DIR = pathlib.Path(__file__).resolve().parent.parent
WEB_DIR = APP_DIR / "web"
TEMPLATES_DIR = WEB_DIR / "templates"
APP_CSS_PATH = WEB_DIR / "static" / "css" / "app.css"
MANAGER_JS_PATH = WEB_DIR / "static" / "js" / "manager.js"
MANAGER_HTML_PATH = TEMPLATES_DIR / "manager.html"


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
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
    assert 'window.addEventListener("resize"' in js
