"""Static Design Token & WCAG 2.1 AA contrast regression guard.

Zero third-party dependencies (Python standard library only).
Run directly from repository root:
    python3 project/app/tests/test_design_tokens_wcag.py
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APP_CSS = ROOT / "project" / "app" / "web" / "static" / "css" / "app.css"
BASE_HTML = ROOT / "project" / "app" / "web" / "templates" / "base.html"
STOCKER_HTML = ROOT / "project" / "app" / "web" / "templates" / "stocker.html"
MANAGER_HTML = ROOT / "project" / "app" / "web" / "templates" / "manager.html"
MANAGER_JS = ROOT / "project" / "app" / "web" / "static" / "js" / "manager.js"

COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
ROOT_BLOCK_RE = re.compile(r":root\s*\{([^}]*)\}", re.DOTALL)
TOKEN_DECL_RE = re.compile(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;]+);")
BARE_COLOR_RE = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|"
    r"\brgba?\s*\((?!\s*var\()[^)]*\)|"
    r"--bs-btn-focus-shadow-rgb\s*:\s*\d+\s*,\s*\d+\s*,\s*\d+"
)
HARDCODED_ZINDEX_RE = re.compile(r"\bz-index\s*:\s*(?!var\(--z-)[0-9]+\b")
SCRIPT_BLOCK_RE = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE)
JS_COLOR_LITERAL_RE = re.compile(
    r"""(["'])(?:#[0-9a-fA-F]{3,8}|rgba?\(\s*\d+\s*,\s*\d+\s*,\s*\d+[^"']*)\1"""
)


def strip_css_comments(css_text: str) -> str:
    return COMMENT_RE.sub("", css_text)


def parse_root_tokens(css_text: str) -> dict[str, str]:
    clean = strip_css_comments(css_text)
    tokens: dict[str, str] = {}
    for block in ROOT_BLOCK_RE.findall(clean):
        for name, value in TOKEN_DECL_RE.findall(block):
            tokens[name.strip()] = value.strip()
    return tokens


def find_hardcoded_colors_outside_root(css_text: str) -> list[str]:
    clean = strip_css_comments(css_text)
    without_root = ROOT_BLOCK_RE.sub("", clean)
    return BARE_COLOR_RE.findall(without_root)


def find_hardcoded_z_index(css_text: str) -> list[str]:
    clean = strip_css_comments(css_text)
    without_root = ROOT_BLOCK_RE.sub("", clean)
    return HARDCODED_ZINDEX_RE.findall(without_root)


def find_hardcoded_chart_colors(html_text: str) -> list[str]:
    findings: list[str] = []
    for script in SCRIPT_BLOCK_RE.findall(html_text):
        if "Chart" not in script:
            continue
        # Remove single-line comments before scanning
        no_comments = re.sub(r"//.*", "", script)
        for match in JS_COLOR_LITERAL_RE.finditer(no_comments):
            findings.append(match.group(0))
    return findings


def _srgb_to_linear(channel: float) -> float:
    c = channel / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        raise ValueError(f"Unsupported hex color: {hex_color!r}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def relative_luminance(rgb: tuple[float, float, float]) -> float:
    r, g, b = (_srgb_to_linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg_hex: str, bg_hex: str, fg_alpha: float = 1.0) -> float:
    fg = hex_to_rgb(fg_hex)
    bg = hex_to_rgb(bg_hex)
    if fg_alpha < 1.0:
        fg_blended = tuple(fg[i] * fg_alpha + bg[i] * (1.0 - fg_alpha) for i in range(3))
    else:
        fg_blended = fg
    l1 = relative_luminance(fg_blended)
    l2 = relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def extract_rule_body(css_text: str, selector_pattern: str) -> str:
    clean = strip_css_comments(css_text)
    m = re.search(selector_pattern + r"\s*\{([^}]*)\}", clean, re.DOTALL)
    return m.group(1) if m else ""


class DesignTokensAndWcagTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.css_text = APP_CSS.read_text(encoding="utf-8")
        cls.tokens = parse_root_tokens(cls.css_text)
        cls.base_html = BASE_HTML.read_text(encoding="utf-8")
        cls.stocker_html = STOCKER_HTML.read_text(encoding="utf-8")
        cls.manager_html = MANAGER_HTML.read_text(encoding="utf-8")
        cls.manager_js = MANAGER_JS.read_text(encoding="utf-8")

    def test_required_root_tokens_present(self) -> None:
        required_tokens = [
            # Color & RGB channels
            "--md-primary",
            "--md-primary-dark",
            "--md-primary-rgb",
            "--md-primary-dark-rgb",
            "--md-on-primary",
            "--md-primary-container",
            "--md-on-primary-container",
            "--md-secondary-container",
            "--md-surface",
            "--md-surface-dim",
            "--md-surface-variant",
            "--md-surface-variant-hover",
            "--md-inverse-surface",
            "--md-inverse-on-surface",
            "--md-outline",
            "--md-outline-strong",
            "--md-outline-variant",
            "--md-on-surface",
            "--md-on-surface-variant",
            "--md-on-surface-variant-rgb",
            "--md-error",
            "--md-error-dark",
            "--md-error-rgb",
            "--md-on-error",
            "--md-error-container",
            "--md-error-border",
            "--md-on-error-container",
            "--md-warning",
            "--md-warning-container",
            "--md-warning-border",
            "--md-on-warning-container",
            "--md-success",
            "--md-success-rgb",
            "--md-success-container",
            "--md-success-border",
            "--md-on-success-container",
            "--md-info",
            "--md-info-rgb",
            "--md-info-container",
            "--md-info-container-rgb",
            "--md-info-border",
            "--md-on-info-container",
            "--md-chart-gap-tick",
            "--md-state-hover",
            "--md-focus-ring",
            "--md-link-underline",
            "--md-disabled-surface",
            "--md-disabled-on-surface",
            "--md-e1",
            "--md-e2",
            "--md-e3",
            "--md-e-bar",
            # Spacing scale
            "--space-1",
            "--space-2",
            "--space-3",
            "--space-4",
            "--space-5",
            "--space-6",
            # Radius scale
            "--radius-xs",
            "--radius-sm",
            "--radius-md",
            "--radius-lg",
            "--radius-xl",
            "--radius-2xl",
            "--radius-pill",
            # Font size scale
            "--font-size-xs",
            "--font-size-sm",
            "--font-size-md",
            "--font-size-base",
            "--font-size-lg",
            "--font-size-xl",
            # Brand coupon stub tokens
            "--brand-amber",
            "--brand-amber-stub-start",
            "--brand-amber-stub-end",
            "--brand-on-amber-container",
            "--brand-cream-surface",
            "--brand-cream-border",
            "--brand-cream-border-rgb",
            # Bootstrap 5.3 global semantic variable mappings
            "--bs-primary",
            "--bs-primary-rgb",
            "--bs-success",
            "--bs-success-rgb",
            "--bs-danger",
            "--bs-danger-rgb",
            "--bs-info",
            "--bs-info-rgb",
            "--bs-link-color",
            "--bs-link-color-rgb",
            "--bs-link-hover-color",
            "--bs-link-hover-color-rgb",
            "--bs-border-color",
            "--bs-border-color-translucent",
            # Z-index stack
            "--z-sticky-toolbar",
            "--z-sticky-nav",
            "--z-cart-bar",
            "--z-drawer-backdrop",
            "--z-drawer",
        ]
        missing = [t for t in required_tokens if t not in self.tokens]
        self.assertEqual(missing, [], f"Missing required :root tokens: {missing}")

    def test_zero_hardcoded_colors_outside_root(self) -> None:
        findings = find_hardcoded_colors_outside_root(self.css_text)
        self.assertEqual(
            findings,
            [],
            f"Found hardcoded color values outside :root in app.css: {findings}",
        )

    def test_zero_hardcoded_z_index(self) -> None:
        findings = find_hardcoded_z_index(self.css_text)
        self.assertEqual(
            findings,
            [],
            f"Found hardcoded numeric z-index in app.css: {findings}",
        )

    def test_manager_chartjs_uses_css_tokens_only(self) -> None:
        findings = find_hardcoded_chart_colors(self.manager_html)
        self.assertEqual(
            findings,
            [],
            f"Found hardcoded color literals in manager.html Chart.js script: {findings}",
        )
        no_comments = re.sub(r"//.*", "", self.manager_js)
        # Verify any hex fallback passed to cssToken("--token", "#hex") matches :root
        css_token_hex_re = re.compile(
            r"""cssToken\(\s*(["'])(--[a-zA-Z0-9_-]+)\1\s*,\s*(["'])(#[0-9a-fA-F]{3,8})\3\s*\)"""
        )
        for match in css_token_hex_re.finditer(no_comments):
            token_name = match.group(2)
            fallback_hex = match.group(4)
            self.assertIn(token_name, self.tokens, f"manager.js references unknown token {token_name}")
            self.assertEqual(
                fallback_hex.lower(),
                self.tokens[token_name].lower(),
                f"manager.js fallback {fallback_hex} for {token_name} does not match :root ({self.tokens[token_name]})",
            )
        # Strip validated cssToken(..., "#hex") fallbacks before scanning for bare hardcoded colors
        without_token_fallbacks = css_token_hex_re.sub(r'cssToken("\2", "")', no_comments)
        js_findings = [m.group(0) for m in JS_COLOR_LITERAL_RE.finditer(without_token_fallbacks)]
        self.assertEqual(
            js_findings,
            [],
            f"Found hardcoded color literals in manager.js: {js_findings}",
        )
        # Canvas 2D does not accept "currentColor" as a valid color fallback
        self.assertNotIn('"currentColor"', no_comments)
        self.assertNotIn("'currentColor'", no_comments)
        self.assertIn("js/manager.js", self.manager_html)
        self.assertIn("getComputedStyle(document.documentElement)", self.manager_js)
        for token in (
            "--md-primary",
            "--md-primary-rgb",
            "--md-outline-variant",
            "--md-inverse-surface",
            "--md-inverse-on-surface",
            "--md-on-surface",
            "--md-on-surface-variant",
            "--md-surface",
            "--md-chart-gap-tick",
            "--radius-md",
        ):
            self.assertIn(token, self.manager_js, f"manager.js missing token read for {token}")

        # Verify Chart.defaults.font.family stays synced with body font-family in app.css
        body_rule = extract_rule_body(self.css_text, r"(?:^|\n)body")
        body_font_match = re.search(r"font-family\s*:\s*([^;]+);", body_rule)
        self.assertIsNotNone(body_font_match, "Missing body font-family in app.css")
        chart_font_match = re.search(
            r"""Chart\.defaults\.font\.family\s*=\s*(["'])(.+?)\1\s*;""",
            no_comments,
        )
        self.assertIsNotNone(chart_font_match, "Missing Chart.defaults.font.family assignment in manager.js")
        norm = lambda s: re.sub(r"\s+", " ", s.replace('"', "'").strip())
        self.assertEqual(
            norm(chart_font_match.group(2)),
            norm(body_font_match.group(1)),
            "Chart.defaults.font.family in manager.js must match body font-family in app.css",
        )

        # Verify trendChart bar fill & hover alphas keep warm-amber line contrast >= 3.0:1 on surface
        primary_rgb = hex_to_rgb(self.tokens["--md-primary"])
        surface_rgb = hex_to_rgb(self.tokens["--md-surface"])
        amber_rgb = hex_to_rgb(self.tokens["--brand-amber"])
        for prop in ("trendBar", "trendBarHover"):
            m = re.search(rf"""{prop}\s*:\s*"rgba\("\s*\+\s*primaryRgb\s*\+\s*",\s*(0?\.[0-9]+)\)""", no_comments)
            self.assertIsNotNone(m, f"Missing {prop} alpha in manager.js")
            alpha = float(m.group(1))
            blended = tuple(primary_rgb[i] * alpha + surface_rgb[i] * (1.0 - alpha) for i in range(3))
            l1, l2 = relative_luminance(amber_rgb), relative_luminance(blended)
            ratio = (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)
            self.assertGreaterEqual(
                ratio,
                3.0,
                f"trendChart {prop} alpha={alpha} drops amber line contrast to {ratio:.2f}:1 (< 3.0:1)",
            )

    def test_wcag_aa_contrast_pairs(self) -> None:
        # (label, fg_token, bg_token, min_ratio)
        pairs = [
            # Text contrast >= 4.5:1
            ("body text on surface", "--md-on-surface", "--md-surface", 4.5),
            ("body text on surface-dim", "--md-on-surface", "--md-surface-dim", 4.5),
            ("secondary text on surface", "--md-on-surface-variant", "--md-surface", 4.5),
            ("secondary text on surface-dim", "--md-on-surface-variant", "--md-surface-dim", 4.5),
            ("placeholder on surface-variant", "--md-on-surface-variant", "--md-surface-variant", 4.5),
            ("placeholder on surface-variant-hover", "--md-on-surface-variant", "--md-surface-variant-hover", 4.5),
            ("inline code on surface-variant", "--md-primary-dark", "--md-surface-variant", 4.5),
            ("primary button text", "--md-on-primary", "--md-primary", 4.5),
            ("primary dark button hover text", "--md-on-primary", "--md-primary-dark", 4.5),
            ("primary container text", "--md-on-primary-container", "--md-primary-container", 4.5),
            ("danger button text", "--md-on-error", "--md-error", 4.5),
            ("danger button hover text", "--md-on-error", "--md-error-dark", 4.5),
            ("soldout badge & alert-danger text", "--md-on-error-container", "--md-error-container", 4.5),
            ("badge-danger text", "--md-error", "--md-error-container", 4.5),
            ("ledger loss text", "--md-error-dark", "--md-error-container", 4.5),
            ("warning container text", "--md-on-warning-container", "--md-warning-container", 4.5),
            ("success container text", "--md-on-success-container", "--md-success-container", 4.5),
            ("info container text", "--md-on-info-container", "--md-info-container", 4.5),
            ("dark badge text", "--md-inverse-on-surface", "--md-inverse-surface", 4.5),
            ("disabled button text", "--md-disabled-on-surface", "--md-disabled-surface", 4.5),
            ("stocktake inactive row text", "--md-disabled-on-surface", "--md-surface-dim", 4.5),
            ("cup-seg active count", "--md-primary", "--md-surface", 4.5),
            ("chart gap tick on surface", "--md-chart-gap-tick", "--md-surface", 4.5),
            # Bootstrap semantic text colors on surfaces >= 4.5:1
            ("primary text/link on surface", "--md-primary", "--md-surface", 4.5),
            ("primary text/link on surface-dim", "--md-primary", "--md-surface-dim", 4.5),
            ("primary text/link on cream surface", "--md-primary", "--brand-cream-surface", 4.5),
            ("primary link hover on surface", "--md-primary-dark", "--md-surface", 4.5),
            ("danger text on surface", "--md-error", "--md-surface", 4.5),
            ("danger text on surface-dim", "--md-error", "--md-surface-dim", 4.5),
            ("danger text on cream surface", "--md-error", "--brand-cream-surface", 4.5),
            ("success text on surface", "--md-success", "--md-surface", 4.5),
            ("success text on cream surface", "--md-success", "--brand-cream-surface", 4.5),
            # Coupon warm-amber stub & threshold pill >= 4.5:1
            ("coupon stub start white text", "--md-on-primary", "--brand-amber-stub-start", 4.5),
            ("coupon stub end white text", "--md-on-primary", "--brand-amber-stub-end", 4.5),
            ("coupon threshold pill white text", "--md-on-primary", "--brand-on-amber-container", 8.5),
            # Non-text UI control boundaries >= 3.0:1
            ("interactive outline on surface", "--md-outline", "--md-surface", 3.0),
            ("interactive outline on surface-dim", "--md-outline", "--md-surface-dim", 3.0),
            ("filled input bottom border on surface-variant", "--md-outline-strong", "--md-surface-variant", 3.0),
            ("filled input bottom border on surface", "--md-outline-strong", "--md-surface", 3.0),
            ("warning alert left border on warning-container", "--md-warning", "--md-warning-container", 3.0),
            ("success alert left border on success-container", "--md-success", "--md-success-container", 3.0),
            ("info alert left border on info-container", "--md-info", "--md-info-container", 3.0),
        ]
        for label, fg_tok, bg_tok, min_ratio in pairs:
            fg_hex = self.tokens[fg_tok]
            bg_hex = self.tokens[bg_tok]
            ratio = contrast_ratio(fg_hex, bg_hex)
            self.assertGreaterEqual(
                ratio,
                min_ratio,
                f"WCAG AA failure for {label} ({fg_tok}={fg_hex} on {bg_tok}={bg_hex}): "
                f"{ratio:.2f}:1 < {min_ratio:.1f}:1",
            )

    def test_no_opacity_degradation_on_critical_controls(self) -> None:
        code_body = extract_rule_body(self.css_text, r"(?:^|\n)code")
        self.assertIn("var(--md-primary-dark)", code_body)
        self.assertNotIn("var(--md-active)", code_body)

        placeholder_body = extract_rule_body(self.css_text, r"\.form-control::placeholder")
        self.assertNotRegex(placeholder_body, r"opacity\s*:\s*0?\.[0-9]+")

        soldout_body = extract_rule_body(self.css_text, r"(?:^|\n)\.is-soldout")
        self.assertNotRegex(soldout_body, r"opacity\s*:\s*0?\.[0-9]+")
        self.assertIn("var(--md-outline)", soldout_body)

        chip_soldout_body = extract_rule_body(
            self.css_text, r"\.chip\.is-soldout,\s*\.chip:has\(input:disabled\)"
        )
        self.assertNotRegex(chip_soldout_body, r"opacity\s*:\s*0?\.[0-9]+")
        self.assertIn("var(--md-outline)", chip_soldout_body)

        badge_soldout_body = extract_rule_body(self.css_text, r"\.badge-soldout")
        self.assertIn("var(--md-on-error-container)", badge_soldout_body)

        cup_count_body = extract_rule_body(self.css_text, r"\.cup-seg-count")
        self.assertNotRegex(cup_count_body, r"opacity\s*:\s*0?\.[0-9]+")

        btn_disabled_body = extract_rule_body(self.css_text, r"\.btn:disabled,\s*\.btn\.disabled")
        self.assertNotRegex(btn_disabled_body, r"opacity\s*:\s*0?\.[0-9]+")

        cart_submit_disabled = extract_rule_body(self.css_text, r"\.cart-bar-submit:disabled")
        self.assertNotRegex(cart_submit_disabled, r"opacity\s*:\s*0?\.[0-9]+")
        self.assertIn("var(--md-disabled-surface)", cart_submit_disabled)
        self.assertIn("var(--md-disabled-on-surface)", cart_submit_disabled)

        option_pill_disabled = extract_rule_body(self.css_text, r"\.option-pill:disabled")
        self.assertNotRegex(option_pill_disabled, r"opacity\s*:\s*0?\.[0-9]+")
        self.assertIn("var(--md-disabled-surface)", option_pill_disabled)
        self.assertIn("var(--md-disabled-on-surface)", option_pill_disabled)
        self.assertIn("var(--md-outline)", option_pill_disabled)

        stocktake_inactive = extract_rule_body(self.css_text, r"\.stocktake-row-inactive")
        self.assertNotRegex(stocktake_inactive, r"opacity\s*:\s*0?\.[0-9]+")
        self.assertIn("var(--md-surface-dim)", stocktake_inactive)
        self.assertIn("var(--md-disabled-on-surface)", stocktake_inactive)

        stocktake_badge_inactive = extract_rule_body(self.css_text, r"\.stocktake-badge-inactive")
        self.assertIn("var(--md-disabled-surface)", stocktake_badge_inactive)
        self.assertIn("var(--md-disabled-on-surface)", stocktake_badge_inactive)

    def test_bootstrap_semantic_mappings_and_component_overrides(self) -> None:
        expected_mappings = {
            "--bs-primary": "var(--md-primary)",
            "--bs-primary-rgb": "var(--md-primary-rgb)",
            "--bs-success": "var(--md-success)",
            "--bs-success-rgb": "var(--md-success-rgb)",
            "--bs-danger": "var(--md-error)",
            "--bs-danger-rgb": "var(--md-error-rgb)",
            "--bs-info": "var(--md-info)",
            "--bs-info-rgb": "var(--md-info-rgb)",
            "--bs-link-color": "var(--md-primary)",
            "--bs-link-color-rgb": "var(--md-primary-rgb)",
            "--bs-link-hover-color": "var(--md-primary-dark)",
            "--bs-link-hover-color-rgb": "var(--md-primary-dark-rgb)",
            "--bs-border-color": "var(--brand-cream-border)",
        }
        for bs_var, expected_val in expected_mappings.items():
            self.assertEqual(
                self.tokens.get(bs_var),
                expected_val,
                f"Expected {bs_var} to map to {expected_val}, got {self.tokens.get(bs_var)!r}",
            )

        self.assertIn(
            "var(--brand-cream-border-rgb)",
            self.tokens.get("--bs-border-color-translucent", ""),
            "Expected --bs-border-color-translucent to derive from --brand-cream-border-rgb",
        )

        hr_body = extract_rule_body(self.css_text, r"(?:^|\n)hr")
        self.assertIn("var(--bs-border-color)", hr_body)

        alert_base_body = extract_rule_body(self.css_text, r"(?:^|\n)\.alert")
        self.assertNotRegex(
            alert_base_body,
            r"display\s*:\s*flex",
            "Base .alert must stay block-level so [hidden] and inline <strong> alerts remain intact",
        )

        alert_flash_body = extract_rule_body(self.css_text, r"(?:^|\n)\.alert-flash")
        self.assertRegex(alert_flash_body, r"display\s*:\s*flex")
        self.assertRegex(alert_flash_body, r"align-items\s*:\s*flex-start")
        self.assertIn("alert-flash", self.base_html)
        self.assertIn('<span class="alert-flash-text">{{ message }}</span>', self.base_html)

        for variant, border_tok, accent_tok in (
            ("success", "--md-success-border", "--md-success"),
            ("danger", "--md-error-border", "--md-error"),
            ("info", "--md-info-border", "--md-info"),
            ("warning", "--md-warning-border", "--md-warning"),
        ):
            body = extract_rule_body(self.css_text, rf"(?:^|\n)\.alert-{variant}")
            border_idx = body.find(f"border-color: var({border_tok})")
            left_idx = body.find(f"border-left-color: var({accent_tok})")
            self.assertNotEqual(border_idx, -1, f".alert-{variant} missing border-color: var({border_tok})")
            self.assertNotEqual(left_idx, -1, f".alert-{variant} missing border-left-color: var({accent_tok})")
            self.assertLess(
                border_idx,
                left_idx,
                f".alert-{variant} must declare border-color before border-left-color",
            )

        ticket_footer_body = extract_rule_body(self.css_text, r"(?:^|\n)\.pickup-ticket-footer")
        min_h_match = re.search(r"min-height\s*:\s*([0-9]*\.?[0-9]+)(rem|px)", ticket_footer_body)
        self.assertIsNotNone(min_h_match, ".pickup-ticket-footer must declare min-height")
        min_h_px = float(min_h_match.group(1)) * (16.0 if min_h_match.group(2) == "rem" else 1.0)
        self.assertGreaterEqual(
            min_h_px,
            56.0,
            f".pickup-ticket-footer min-height must cover .btn-sm (>= 56px), got {min_h_px}px",
        )

        badge_info_body = extract_rule_body(self.css_text, r"\.badge\.bg-info")
        self.assertIn("var(--md-info-container-rgb)", badge_info_body)
        self.assertIn("var(--md-on-info-container)", badge_info_body)
        self.assertNotIn("badge bg-info text-dark", self.stocker_html)

        indeterminate_body = extract_rule_body(
            self.css_text,
            r'\.form-check-input:checked,\s*\.form-check-input:indeterminate,\s*\.form-check-input\[type="checkbox"\]:indeterminate',
        )
        self.assertIn("var(--md-primary)", indeterminate_body)

        coupon_stub_body = extract_rule_body(self.css_text, r"\.coupon-stub")
        self.assertIn("var(--brand-amber-stub-start)", coupon_stub_body)
        self.assertIn("var(--brand-amber-stub-end)", coupon_stub_body)

        coupon_threshold_body = extract_rule_body(self.css_text, r"\.coupon-threshold")
        self.assertIn("var(--md-on-primary)", coupon_threshold_body)
        self.assertIn("var(--brand-on-amber-container)", coupon_threshold_body)

        self.assertNotRegex(
            self.base_html,
            r'class="[^"]*nav-link[^"]*bg-transparent[^"]*"',
            "Navbar logout button should not carry .bg-transparent which blocks :hover feedback",
        )

    def test_guard_catches_injected_regressions(self) -> None:
        bad_css = ":root { --md-primary: #146b56; }\n.foo { color: #ff0000; background: rgba(1, 2, 3, .5); }"
        self.assertEqual(
            find_hardcoded_colors_outside_root(bad_css),
            ["#ff0000", "rgba(1, 2, 3, .5)"],
        )

        bad_js = '<script>new Chart(el, { color: "#a8c2b7" });</script>'
        self.assertEqual(find_hardcoded_chart_colors(bad_js), ['"#a8c2b7"'])

        # Old failing contrast: #a8c2b7 on #fbfdfc is ~1.86:1 (< 3.0:1)
        self.assertLess(contrast_ratio("#a8c2b7", "#fbfdfc"), 3.0)
        # Old failing inline code: #1a8a6f on #dfeee8 is ~3.57:1 (< 4.5:1)
        self.assertLess(contrast_ratio("#1a8a6f", "#dfeee8"), 4.5)

    def test_select_arrow_right_padding_preserved(self) -> None:
        def _to_px(length_token: str) -> float:
            tok = length_token.strip()
            m_rem = re.match(r"^([0-9]*\.?[0-9]+)(?:rem|em)$", tok)
            if m_rem:
                return float(m_rem.group(1)) * 16.0
            m_px = re.match(r"^([0-9]*\.?[0-9]+)px$", tok)
            if m_px:
                return float(m_px.group(1))
            return 0.0

        def _right_padding_px(body: str) -> float:
            pr = re.search(r"padding-(?:right|inline-end)\s*:\s*([^;]+);", body)
            if pr:
                return _to_px(pr.group(1))
            shorthand = re.search(r"(?<![a-z-])padding\s*:\s*([^;]+);", body)
            if not shorthand:
                return 0.0
            parts = shorthand.group(1).strip().split()
            right_val = parts[1] if len(parts) >= 2 else parts[0]
            return _to_px(right_val)

        table_select = extract_rule_body(self.css_text, r"(?:^|\n)\.table\s+\.form-select")
        self.assertTrue(table_select, "Missing dedicated .table .form-select rule")
        self.assertGreaterEqual(
            _right_padding_px(table_select),
            32.0,
            f".table .form-select right padding must be >= 2rem (32px), got: {table_select!r}",
        )

        recipe_select = extract_rule_body(self.css_text, r"(?:^|\n)\.recipe-ing-select")
        self.assertTrue(recipe_select, "Missing .recipe-ing-select rule")
        self.assertGreaterEqual(
            _right_padding_px(recipe_select),
            32.0,
            f".recipe-ing-select right padding must be >= 2rem (32px), got: {recipe_select!r}",
        )

    def test_zero_hardcoded_px_border_radius_outside_root(self) -> None:
        clean = strip_css_comments(self.css_text)
        without_root = ROOT_BLOCK_RE.sub("", clean)
        findings = re.findall(r"border-radius\s*:\s*[^;]*\b\d+(?:\.\d+)?px\b[^;]*;", without_root)
        self.assertEqual(
            findings,
            [],
            f"Found hardcoded pixel border-radius outside :root in app.css: {findings}",
        )

    def test_no_duplicate_selectors_or_conflicting_member_tier_progress(self) -> None:
        clean = strip_css_comments(self.css_text)
        depth = 0
        buf = ""
        top_selectors: list[str] = []
        for ch in clean:
            if ch == "{":
                if depth == 0:
                    sel = " ".join(buf.split())
                    if sel and not sel.startswith("@"):
                        top_selectors.append(sel)
                    buf = ""
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    buf = ""
            elif depth == 0:
                buf += ch

        for sel in (".coupon-action", ".stocktake-actual-input"):
            self.assertEqual(
                top_selectors.count(sel),
                1,
                f"Expected exactly 1 top-level rule for {sel}, found {top_selectors.count(sel)}",
            )

        self.assertNotIn(".member-tier-progress", top_selectors)
        self.assertNotIn(".member-tier-progress-bar", top_selectors)
        self.assertIn("progress.member-tier-progress", top_selectors)

    def test_form_disabled_states_and_hover_exclusion(self) -> None:
        self.assertEqual(
            self.tokens.get("--bs-secondary-bg"),
            "var(--md-disabled-surface)",
            "Expected --bs-secondary-bg to map to var(--md-disabled-surface)",
        )

        disabled_body = extract_rule_body(
            self.css_text,
            r"\.form-control:disabled,\s*\.form-select:disabled",
        )
        self.assertTrue(disabled_body, "Missing .form-control:disabled, .form-select:disabled rule")
        self.assertIn("var(--md-disabled-surface)", disabled_body)
        self.assertIn("var(--md-disabled-on-surface)", disabled_body)
        self.assertIn("cursor: not-allowed", disabled_body)
        self.assertNotRegex(disabled_body, r"opacity\s*:\s*0?\.[0-9]+")

        hover_body = extract_rule_body(
            self.css_text,
            r"\.form-control:hover:not\(:disabled\),\s*\.form-select:hover:not\(:disabled\)",
        )
        self.assertTrue(
            hover_body,
            "Missing .form-control:hover:not(:disabled), .form-select:hover:not(:disabled) rule",
        )
        clean = strip_css_comments(self.css_text)
        self.assertNotRegex(
            clean,
            r"\.form-(?:control|select):hover(?!:not\(:disabled\))",
            "Found bare .form-control:hover or .form-select:hover without :not(:disabled)",
        )

        stocktake_disabled = extract_rule_body(
            self.css_text,
            r"\.stocktake-row-inactive\s+input:disabled",
        )
        self.assertNotIn(
            "var(--md-surface-variant)",
            stocktake_disabled,
            ".stocktake-row-inactive input:disabled must not reset background to var(--md-surface-variant)",
        )

    def test_form_focus_single_underline_and_compact_padding_compensation(self) -> None:
        focus_body = extract_rule_body(
            self.css_text,
            r"\.form-control:focus,\s*\.form-select:focus",
        )
        self.assertTrue(focus_body, "Missing .form-control:focus, .form-select:focus rule")
        self.assertNotIn("inset 0 -1px 0", focus_body)
        self.assertRegex(focus_body, r"box-shadow\s*:\s*none\s*;")
        self.assertRegex(focus_body, r"border-bottom\s*:\s*2px\s+solid\s+var\(--md-primary\)\s*;")

        table_focus = extract_rule_body(
            self.css_text,
            r"\.table\s+\.form-control:focus,\s*\.table\s+\.form-select:focus",
        )
        self.assertTrue(table_focus, "Missing .table .form-control:focus, .table .form-select:focus rule")
        self.assertRegex(table_focus, r"padding-bottom\s*:\s*calc\(\s*0?\.2rem\s*-\s*1px\s*\)\s*;")

        recipe_focus = extract_rule_body(
            self.css_text,
            r"\.recipe-editor-table\s+\.recipe-ing-select:focus,\s*\.recipe-editor-table\s+\.recipe-qty-input:focus(?:[^{]*)",
        )
        self.assertTrue(
            recipe_focus,
            "Missing .recipe-editor-table .recipe-ing-select:focus, .recipe-editor-table .recipe-qty-input:focus rule",
        )
        self.assertRegex(recipe_focus, r"padding-bottom\s*:\s*calc\(\s*0?\.15rem\s*-\s*1px\s*\)\s*;")

    def test_manager_drawer_select_and_toolbar_button_alignment(self) -> None:
        self.assertRegex(
            self.manager_html,
            r'<select\b[^>]*class="[^"]*\bform-select\b[^"]*\bdrawer-field-select\b[^"]*"[^>]*id="drawer-category-id"',
            "#drawer-category-id in manager.html must mount .form-select and .drawer-field-select",
        )

        drawer_select_body = extract_rule_body(self.css_text, r"\.form-select\.drawer-field-select")
        self.assertTrue(drawer_select_body, "Missing .form-select.drawer-field-select rule")
        self.assertRegex(drawer_select_body, r"min-height\s*:\s*24px\s*;")
        self.assertRegex(drawer_select_body, r"height\s*:\s*auto\s*;")

        search_input_body = extract_rule_body(self.css_text, r"\.manager-search-input")
        self.assertTrue(search_input_body, "Missing .manager-search-input rule")
        self.assertRegex(search_input_body, r"height\s*:\s*32px\s*;")
        self.assertRegex(search_input_body, r"font-size\s*:\s*(?:var\(--font-size-sm\)|0?\.8125rem)\s*;")

        fix_btn_body = extract_rule_body(self.css_text, r"\.manager-fix-btn")
        self.assertTrue(fix_btn_body, "Missing .manager-fix-btn rule")
        self.assertNotRegex(fix_btn_body, r"\bheight\s*:", ".manager-fix-btn should inherit 32px height from .btn-sm")
        self.assertNotRegex(
            fix_btn_body,
            r"\bfont-size\s*:",
            ".manager-fix-btn should inherit 0.8125rem font-size from .btn-sm",
        )


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    sys.exit(0 if result.result.wasSuccessful() else 1)
