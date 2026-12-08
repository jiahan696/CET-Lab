"""CET Glass Lab design system — Apple-minimalist, live-token theming.

v1.3.0 起：

* 设计语言换成苹果简易风：纯色面（solid surface）、hairline 分割线、
  iOS 系统色、大圆角、克制的阴影。
* 令牌（TOKEN_NAMES）与界面状态（appearance / accent / 字体 / 字号 /
  表面强度）解耦：``apply(...)`` 会把新令牌同步回写进 theme 模块以及
  **所有已加载的 cetapp 视图模块**，视图里的 ``from ..theme import INK``
  在下次 build() 时就能拿到新值 —— 运行时换肤、无需重启。
* 亮 / 暗两套中性色 + 6 组强调色（苹果蓝 / 青 / 靛 / 粉 / 橙 / 石墨）。
* 字号 ``font_scale`` 通过对 ``ft.Text`` / ``ft.TextField`` /
  ``ft.Dropdown`` 的轻量构造补丁实现全局缩放。
"""
from __future__ import annotations

import re
import sys
from collections.abc import Callable
from typing import Any

import flet as ft

# ------------------------------------------------------------- live state
state: dict[str, Any] = {
    "appearance": "light",   # light | dark | system | custom（custom = Desk-tool 自定义玻璃）
    "render_mode": "glass",  # glass | solid（Desk-tool 渲染模式）
    "accent": "blue",        # 预设名 | "#RRGGBB" 自定义色
    "font_family": "",       # "" = 系统默认
    "font_scale": 1.0,       # 0.9 / 1.0 / 1.15 / 1.3
    "surface": 0.84,         # 面板不透明度 0.5 - 1.0（浅/深模式）
    # ---- Desk-tool GlassCustom（glass + custom 生效） ----
    "glass_opacity": 58.0,        # 0-100
    "glass_blur": 18.0,          # 0-60（作用于背景图，等效壁纸毛玻璃）
    "glass_radius": 20.0,        # 12-60（自定义玻璃卡片圆角）
    "glass_contrast": 82.0,      # 30-100（文字四级透明度基准）
    "glass_border_width": 1.0,   # 0-4
    "glass_border_opacity": 35.0,  # 0-100
    # ---- Desk-tool SolidTheme（solid 渲染生效） ----
    "solid_preset": "black",     # black | white | custom
    "solid_bg": "#000000",
    "solid_bg_opacity": 100.0,    # 0-100（卡片面板底色透明度）
    "solid_text": "#FFFFFF",
    "solid_text_opacity": 100.0,  # 0-100
    "solid_text_contrast": 100.0,  # 30-100（低对比时文字向背景色混合）
    # ---- 背景图 ----
    "bg_image": "",           # 背景图绝对路径（空 = 默认渐变）
    "bg_image_fit": "cover",  # cover | contain | fill | none
    "bg_image_blur": 0,       # 图片模糊 sigma：0 | 6 | 14 | 24
    "bg_image_dim": 1.0,      # 图片不透明度 0.35 - 1.0（越小越淡）
}

TOKEN_NAMES = (
    "INK", "INK_SOFT", "MUTED", "FAINT",
    "TEAL", "TEAL_DARK", "TEAL_LIGHT",
    "INDIGO", "INDIGO_LIGHT", "MINT", "SKY", "SAND", "BLUSH",
    "SUCCESS", "SUCCESS_BG", "DANGER", "DANGER_BG", "WARNING", "WARNING_BG",
    "LINE", "LINE_SOFT", "WHITE",
    "APP_BG", "SURFACE", "SURFACE_2", "DIALOG_BG", "SHADOW_COLOR",
)

APPEARANCE_OPTIONS = (
    ("system", "跟随系统"),
    ("light", "浅色"),
    ("dark", "深色"),
    ("custom", "自定义玻璃"),
)
RENDER_MODE_OPTIONS = (("glass", "玻璃"), ("solid", "纯色"))
SOLID_PRESET_OPTIONS = (("black", "柔黑"), ("white", "柔白"), ("custom", "自定义"))
BG_FIT_OPTIONS = (("cover", "填充"), ("contain", "适应"), ("fill", "拉伸"), ("none", "原始"))
BG_BLUR_OPTIONS = ((0, "无"), (6, "轻"), (14, "中"), (24, "重"))
BG_DIM_OPTIONS = ((1.0, "原图"), (0.75, "淡"), (0.55, "较淡"), (0.35, "很淡"))
SCALE_OPTIONS = ((0.9, "紧凑"), (1.0, "标准"), (1.15, "大"), (1.3, "特大"))

# Desk-tool 默认玻璃参数（SettingsSheet.tsx DEFAULT_GLASS_CUSTOM）
GLASS_DEFAULTS = {
    "glass_opacity": 58.0,
    "glass_blur": 18.0,
    "glass_radius": 20.0,
    "glass_contrast": 82.0,
    "glass_border_width": 1.0,
    "glass_border_opacity": 35.0,
}
# Desk-tool 默认纯色参数（DEFAULT_SOLID_THEME）
SOLID_DEFAULTS = {
    "solid_preset": "black",
    "solid_bg": "#000000",
    "solid_bg_opacity": 100.0,
    "solid_text": "#FFFFFF",
    "solid_text_opacity": 100.0,
    "solid_text_contrast": 100.0,
}
SOLID_PRESETS = {
    "black": {"solid_bg": "#17181C", "solid_text": "#D7D7DE"},
    "white": {"solid_bg": "#E9E9EB", "solid_text": "#39393C"},
}
FONT_OPTIONS = (
    ("", "系统默认"),
    ("Microsoft YaHei UI", "微软雅黑"),
    ("DengXian", "等线"),
    ("SimSun", "宋体"),
    ("LXGW WenKai", "LXGW 文楷"),
)
ACCENT_OPTIONS = (
    ("blue", "苹果蓝"), ("teal", "青绿"), ("indigo", "靛紫"),
    ("pink", "粉红"), ("orange", "橙黄"), ("graphite", "石墨"),
)

# 中性色板（不含强调色三件套，应用时由 ACCENT_MAP 注入 TEAL 三元组）
_NEUTRALS: dict[str, dict[str, str]] = {
    "light": {
        "INK": "#2B2B2E",
        "INK_SOFT": "#48484B",
        "MUTED": "#77777C",
        "FAINT": "#A2A2A8",
        "INDIGO": "#5856D6",
        "INDIGO_LIGHT": "#ECECF7",
        "MINT": "#E4F1E8",
        "SKY": "#EFEFF2",
        "SAND": "#F5ECDD",
        "BLUSH": "#F5E7E8",
        "SUCCESS": "#267A50",
        "SUCCESS_BG": "#E3F0E7",
        "DANGER": "#C43C44",
        "DANGER_BG": "#F5E7E8",
        "WARNING": "#94601D",
        "WARNING_BG": "#F4ECDE",
        "LINE": "#D8D8DD",
        "LINE_SOFT": "#E7E7EB",
        "WHITE": "#FFFFFF",
        "APP_BG": "#F0F0F2",
        "SURFACE": "#F8F8FA",
        "SURFACE_2": "#E8E8EC",
        "DIALOG_BG": "#FCFCFD",
        "SHADOW_COLOR": "#44464D",
    },
    "dark": {
        "INK": "#F5F5F7",
        "INK_SOFT": "#D8D8DE",
        "MUTED": "#A4A4AC",
        "FAINT": "#74747E",
        "INDIGO": "#7D7AFF",
        "INDIGO_LIGHT": "#2A2A52",
        "MINT": "#152B1D",
        "SKY": "#2A2A2E",
        "SAND": "#332711",
        "BLUSH": "#3A1C1C",
        "SUCCESS": "#4DC97E",
        "SUCCESS_BG": "#12301D",
        "DANGER": "#FF6B6B",
        "DANGER_BG": "#3E1A1A",
        "WARNING": "#EFA93F",
        "WARNING_BG": "#37290F",
        "LINE": "#3A3A3E",
        "LINE_SOFT": "#2C2C30",
        "WHITE": "#FFFFFF",
        "APP_BG": "#0B0B0D",
        "SURFACE": "#1C1C1E",
        "SURFACE_2": "#2A2A2E",
        "DIALOG_BG": "#26262A",
        "SHADOW_COLOR": "#000000",
    },
}

# 强调色三件套：(主色, 深主色/文字色, 浅底色) × (亮色, 暗色)
_ACCENT_MAP: dict[str, dict[str, tuple[str, str, str]]] = {
    "blue": {
        "light": ("#0A7AFF", "#0060D6", "#E3F0FF"),
        "dark": ("#4DA3FF", "#9CC8FF", "#10263F"),
    },
    "teal": {
        "light": ("#0E9E8F", "#087A6E", "#DFF4F1"),
        "dark": ("#40C4B4", "#9CE3D8", "#0F2E2A"),
    },
    "indigo": {
        "light": ("#5856D6", "#433FD1", "#E9E9FB"),
        "dark": ("#8F8DFF", "#C0BFFF", "#252548"),
    },
    "pink": {
        "light": ("#E4447C", "#C22C63", "#FDE6EE"),
        "dark": ("#FF7AAB", "#FFB8D2", "#3D1626"),
    },
    "orange": {
        "light": ("#E8810C", "#C26600", "#FCEEDB"),
        "dark": ("#FFA84D", "#FFCE9E", "#3B270C"),
    },
    "graphite": {
        "light": ("#5B5B66", "#3F3F49", "#EAEAEF"),
        "dark": ("#B9B9C4", "#DCDCE4", "#2E2E34"),
    },
}

ACCENT_SWATCH = {
    "blue": "#0A7AFF",
    "teal": "#0E9E8F",
    "indigo": "#5856D6",
    "pink": "#E4447C",
    "orange": "#E8810C",
    "graphite": "#5B5B66",
}


# 自定义强调色（#RRGGBB）与跟随系统深浅色的支持 -------------------------
_HEX_RE = re.compile(r"^#?[0-9A-Fa-f]{6}$")


def is_hex_accent(value: Any) -> bool:
    return isinstance(value, str) and _HEX_RE.match(value) is not None


def _hex_rgb(color: str) -> tuple[int, int, int]:
    h = color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, int(r))):02X}{max(0, min(255, int(g))):02X}{max(0, min(255, int(b))):02X}"


def _mix(c1: str, c2: str, ratio: float) -> str:
    """c1 向 c2 混合，ratio 为 c2 的占比（0-1）。"""
    a, b = _hex_rgb(c1), _hex_rgb(c2)
    return _rgb_hex(a[0] + (b[0] - a[0]) * ratio, a[1] + (b[1] - a[1]) * ratio, a[2] + (b[2] - a[2]) * ratio)


def _system_prefers_dark() -> bool:
    """读 Windows 主题（AppsUseLightTheme）：0 = 系统深色。"""
    try:
        import winreg  # Windows 标准库，本地只读查询，无网络

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
    except (OSError, ValueError):
        return False


def _clamp(value: Any, low: float, high: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return low
    return max(low, min(high, v))


def _alpha(color: str, value: float) -> str:
    return ft.Colors.with_opacity(max(0.0, min(1.0, value)), color)


def _luminance(color: str) -> float:
    r, g, b = _hex_rgb(color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def _clampf(value: Any, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    if v < low or v > high:
        return None
    return v


def _accent_hex(accent: str) -> str:
    """预设名或 HEX → 纯 HEX（glass custom / solid 用）。"""
    if is_hex_accent(accent):
        return accent if str(accent).startswith("#") else f"#{accent}"
    return ACCENT_SWATCH.get(str(accent), "#0A7AFF")


def _glass_custom_tokens(accent: str) -> dict[str, str]:
    """Desk-tool GlassCustom 令牌（appearance.ts L40-52 + appearance.css L7-41 的移植）。

    * 面板底 = mix(#0F111B, accent, 13%) 再叠 glassOpacity；
    * 文字四级白透明度由 contrast 档位线性放大；
    * 边框 = 白色按 borderOpacity，宽度按 borderWidth（在 glass_card 应用）。
    """
    acc = _accent_hex(accent)
    level = (_clamp(state.get("glass_contrast", 82.0), 30, 100) - 30) / 70.0
    glass_alpha = 0.02 + 0.96 * _clamp(state.get("glass_opacity", 58.0), 0, 100) / 100.0
    border_alpha = _clamp(state.get("glass_border_opacity", 35.0), 0, 100) / 100.0
    capsule = _mix("#0F111B", acc, 0.13)
    tokens = dict(_NEUTRALS["dark"])  # 功能色用深色版
    tokens.update(
        {
            "INK": _alpha("#FFFFFF", 0.54 + 0.46 * level),
            "INK_SOFT": _alpha("#FFFFFF", 0.44 + 0.42 * level),
            "MUTED": _alpha("#FFFFFF", 0.36 + 0.36 * level),
            "FAINT": _alpha("#FFFFFF", 0.28 + 0.30 * level),
            "TEAL": acc,
            "TEAL_DARK": _mix(acc, "#FFFFFF", 0.35),
            "TEAL_LIGHT": _alpha(acc, 0.20),
            "LINE": _alpha("#FFFFFF", border_alpha),
            "LINE_SOFT": _alpha("#FFFFFF", border_alpha * 0.7),
            "APP_BG": _mix("#0F111B", acc, 0.06),
            "SURFACE": _alpha(capsule, glass_alpha),
            "SURFACE_2": _alpha(_mix("#0C0E18", acc, 0.16), glass_alpha * 0.92),
            "DIALOG_BG": _alpha(capsule, max(glass_alpha, 0.75)),
            "SHADOW_COLOR": "#000000",
        }
    )
    return tokens


def _solid_tokens() -> dict[str, str]:
    """Solid mode with soft elevation instead of pure black/white glare."""
    bg = state.get("solid_bg") if is_hex_accent(state.get("solid_bg")) else "#15161A"
    bg = bg if bg.startswith("#") else f"#{bg}"
    text_base = state.get("solid_text") if is_hex_accent(state.get("solid_text")) else "#ECECF1"
    text_base = text_base if text_base.startswith("#") else f"#{text_base}"
    contrast = _clamp(state.get("solid_text_contrast", 100.0), 30, 100) / 100.0
    # Never print pure white on pure black (or the inverse). Ease the text
    # toward the surface and keep the card fill one step above the canvas.
    text = _mix(text_base, bg, 0.16)
    text = _mix(text, bg, 1.0 - contrast)
    alpha_t = _clamp(state.get("solid_text_opacity", 100.0), 0, 100) / 100.0
    bg_alpha = _clamp(state.get("solid_bg_opacity", 100.0), 0, 100) / 100.0
    surface = _mix(bg, text_base, 0.055 if _luminance(bg) < 0.5 else 0.035)
    surface_2 = _mix(bg, text_base, 0.10 if _luminance(bg) < 0.5 else 0.07)
    tokens = dict(_NEUTRALS["dark" if _luminance(bg) < 0.5 else "light"])
    tokens.update(
        {
            "INK": _alpha(text, alpha_t),
            "INK_SOFT": _alpha(text, alpha_t * 0.74),
            "MUTED": _alpha(text, alpha_t * 0.54),
            "FAINT": _alpha(text, alpha_t * 0.34),
            "TEAL": _alpha(text, alpha_t),
            "TEAL_DARK": _alpha(text, alpha_t),
            "TEAL_LIGHT": _alpha(text, alpha_t * 0.14),
            "LINE": _alpha(text, max(0.10, alpha_t * 0.16)),
            "LINE_SOFT": _alpha(text, max(0.08, alpha_t * 0.11)),
            "APP_BG": bg,
            "SURFACE": _alpha(surface, max(0.4, bg_alpha)),
            "SURFACE_2": _alpha(surface_2, max(0.4, bg_alpha)),
            "DIALOG_BG": _alpha(surface, max(bg_alpha, 0.72)),
            "SHADOW_COLOR": "#000000",
        }
    )
    return tokens


def _palette(appearance: str, accent: str) -> dict[str, str]:
    """Desk-tool 主题引擎：render_mode 决定渲染链，appearance 决定玻璃主题。"""
    if state.get("render_mode") == "solid":
        return _solid_tokens()
    if appearance == "custom":
        return _glass_custom_tokens(accent)
    # ---- 常规 light/dark：既有体系不动 ----
    if is_hex_accent(accent):
        hexv = accent if accent.startswith("#") else f"#{accent}"
        if appearance == "dark":
            # 深色模式：亮化主色，文字色再亮，底色压暗
            base = _mix(hexv, "#FFFFFF", 0.30)
            dark = _mix(hexv, "#FFFFFF", 0.58)
            tint = _mix(hexv, "#101018", 0.80)
        else:
            base = hexv
            dark = _mix(hexv, "#000000", 0.24)
            tint = _mix(hexv, "#FFFFFF", 0.90)
    else:
        base, dark, tint = _ACCENT_MAP.get(
            accent, _ACCENT_MAP["blue"]
        ).get(appearance, _ACCENT_MAP["blue"]["light"])
    tokens = dict(_NEUTRALS.get(appearance, _NEUTRALS["light"]))
    tokens.update({"TEAL": base, "TEAL_DARK": dark, "TEAL_LIGHT": tint})
    return tokens


def current_tokens() -> dict[str, str]:
    resolved = _resolved_appearance()
    return _palette(resolved, state["accent"])


def _rebind_everywhere(tokens: dict[str, str]) -> None:
    """写入 theme 模块自身 + 所有已加载的 cetapp 子模块。"""
    for name, value in tokens.items():
        globals()[name] = value
    theme_mod = sys.modules[__name__]
    for mname, mod in list(sys.modules.items()):
        if not mname.startswith("cetapp") or mod is None:
            continue
        if mod is theme_mod:
            continue
        try:
            for name, value in tokens.items():
                if name in vars(mod):
                    setattr(mod, name, value)
        except Exception:
            continue


def _resolved_appearance() -> str:
    """appearance=system 解析为 light/dark（apply 时缓存一次）；custom 原样传递。"""
    appearance = state.get("appearance")
    if appearance == "system":
        return "dark" if state.get("_system_dark") else "light"
    if appearance == "custom":
        return "custom"
    return appearance if appearance in ("light", "dark") else "light"


def is_dark() -> bool:
    resolved = _resolved_appearance()
    if resolved == "custom":
        # 自定义玻璃 = 深底白字体系（Desk-tool 玻璃为暗玻璃）
        return True
    if state.get("render_mode") == "solid":
        bg = state.get("solid_bg") if is_hex_accent(state.get("solid_bg")) else "#000000"
        return _luminance(bg if bg.startswith("#") else f"#{bg}") < 0.5
    return resolved == "dark"


def is_glass_custom() -> bool:
    return state.get("render_mode") != "solid" and state.get("appearance") == "custom"


def is_solid_mode() -> bool:
    return state.get("render_mode") == "solid"


def apply(
    *,
    appearance: str | None = None,
    render_mode: str | None = None,
    accent: str | None = None,
    font_family: str | None = None,
    font_scale: float | None = None,
    surface: float | None = None,
    glass_opacity: float | None = None,
    glass_blur: float | None = None,
    glass_radius: float | None = None,
    glass_contrast: float | None = None,
    glass_border_width: float | None = None,
    glass_border_opacity: float | None = None,
    solid_preset: str | None = None,
    solid_bg: str | None = None,
    solid_bg_opacity: float | None = None,
    solid_text: str | None = None,
    solid_text_opacity: float | None = None,
    solid_text_contrast: float | None = None,
    bg_image: str | None = None,
    bg_image_fit: str | None = None,
    bg_image_blur: float | None = None,
    bg_image_dim: float | None = None,
) -> dict[str, str]:
    """应用新界面状态；返回最终令牌表。任何非法值都会被静默回退。"""
    if appearance in ("light", "dark", "system", "custom"):
        state["appearance"] = appearance
    if render_mode in ("glass", "solid"):
        state["render_mode"] = render_mode
    state["_system_dark"] = _system_prefers_dark()
    if accent in _ACCENT_MAP or is_hex_accent(accent):
        state["accent"] = accent
    if font_family is not None:
        state["font_family"] = str(font_family)
    if isinstance(font_scale, (int, float)) and 0.7 <= float(font_scale) <= 1.8:
        state["font_scale"] = float(font_scale)
    if isinstance(surface, (int, float)) and 0.4 <= float(surface) <= 1.0:
        state["surface"] = float(surface)
    # ---- Desk-tool GlassCustom（范围 clamp 与 appearance.ts 一致） ----
    if glass_opacity is not None:
        state["glass_opacity"] = _clamp(glass_opacity, 0, 100)
    if glass_blur is not None:
        state["glass_blur"] = _clamp(glass_blur, 0, 60)
    if glass_radius is not None:
        state["glass_radius"] = _clamp(glass_radius, 12, 60)
    if glass_contrast is not None:
        state["glass_contrast"] = _clamp(glass_contrast, 30, 100)
    if glass_border_width is not None:
        state["glass_border_width"] = _clamp(glass_border_width, 0, 4)
    if glass_border_opacity is not None:
        state["glass_border_opacity"] = _clamp(glass_border_opacity, 0, 100)
    # ---- Desk-tool SolidTheme ----
    if solid_preset in ("black", "white", "custom"):
        state["solid_preset"] = solid_preset
    if is_hex_accent(solid_bg):
        state["solid_bg"] = solid_bg if solid_bg.startswith("#") else f"#{solid_bg}"
    if solid_bg_opacity is not None:
        state["solid_bg_opacity"] = _clamp(solid_bg_opacity, 0, 100)
    if is_hex_accent(solid_text):
        state["solid_text"] = solid_text if solid_text.startswith("#") else f"#{solid_text}"
    if solid_text_opacity is not None:
        state["solid_text_opacity"] = _clamp(solid_text_opacity, 0, 100)
    if solid_text_contrast is not None:
        state["solid_text_contrast"] = _clamp(solid_text_contrast, 30, 100)
    # ---- 背景图 ----
    if bg_image is not None:
        state["bg_image"] = str(bg_image)
    if bg_image_fit in ("cover", "contain", "fill", "none"):
        state["bg_image_fit"] = bg_image_fit
    if isinstance(bg_image_blur, (int, float)) and 0 <= float(bg_image_blur) <= 40:
        state["bg_image_blur"] = int(bg_image_blur)
    if isinstance(bg_image_dim, (int, float)) and 0.2 <= float(bg_image_dim) <= 1.0:
        state["bg_image_dim"] = float(bg_image_dim)
    tokens = current_tokens()
    _rebind_everywhere(tokens)
    return tokens


def appearance_theme_mode() -> ft.ThemeMode:
    return ft.ThemeMode.DARK if is_dark() else ft.ThemeMode.LIGHT


def build_flet_theme() -> ft.Theme:
    theme = ft.Theme(
        use_material3=True,
        color_scheme_seed=TEAL,
        scaffold_bgcolor=APP_BG,
    )
    if state["font_family"]:
        theme.font_family = state["font_family"]
    return theme


# --------------------------------------------------------- font scaling
def _install_scale_patch() -> None:
    """全局字号缩放：轻量包装 Text / TextField / Dropdown 的 size 参数。"""
    scale = lambda value: round(value * state["font_scale"], 1)

    if not getattr(ft.Text, "_cet_scaled", False):
        _orig_text_init = ft.Text.__init__

        def _text_init(self: Any, *args: Any, **kwargs: Any) -> None:
            size = kwargs.get("size")
            if isinstance(size, (int, float)) and size:
                kwargs["size"] = scale(size)
            _orig_text_init(self, *args, **kwargs)

        ft.Text.__init__ = _text_init  # type: ignore[method-assign]
        ft.Text._cet_scaled = True  # type: ignore[attr-defined]

    for control_name in ("TextField", "Dropdown"):
        control = getattr(ft, control_name, None)
        if control is None or getattr(control, "_cet_scaled", False):
            continue
        _orig_init = control.__init__

        def _make_init(orig: Any) -> Any:
            def _init(self: Any, *args: Any, **kwargs: Any) -> None:
                size = kwargs.get("text_size")
                if isinstance(size, (int, float)) and size:
                    kwargs["text_size"] = scale(size)
                orig(self, *args, **kwargs)

            return _init

        control.__init__ = _make_init(_orig_init)  # type: ignore[method-assign]
        control._cet_scaled = True  # type: ignore[attr-defined]


_install_scale_patch()


# ------------------------------------------------------------------ util
def alpha(color: str, value: float) -> str:
    value = max(0.0, min(1.0, value))
    return ft.Colors.with_opacity(value, color)


def soft_shadow(spread: float = 0, blur: float = 16, dy: float = 4, opacity: float = 0.045) -> ft.BoxShadow:
    return ft.BoxShadow(
        spread_radius=spread,
        blur_radius=blur,
        color=ft.Colors.with_opacity(0.0 if is_dark() else opacity, SHADOW_COLOR),
        offset=ft.Offset(0, dy),
    )


def hovering_shadow(blur: float = 30, dy: float = 10) -> ft.BoxShadow:
    opacity = 0.0 if is_dark() else 0.10
    return ft.BoxShadow(
        blur_radius=blur,
        color=ft.Colors.with_opacity(opacity, SHADOW_COLOR),
        offset=ft.Offset(0, dy),
    )


# --------------------------------------------------------------- surfaces
def _surface_fill(fill: float) -> str:
    """卡片底色：常规模式 = SURFACE × surface 因子；solid/custom 玻璃模式的透明度已由令牌携带。"""
    if is_solid_mode() or is_glass_custom():
        # SURFACE 令牌本身已是带 alpha 的颜色（Desk-tool 语义）。
        # ft.Colors.with_opacity 会替换 alpha，故直接返回原色。
        return SURFACE
    factor = state.get("surface", 1.0)
    effective = max(0.35, min(1.0, fill * factor if factor < 1 else fill))
    return ft.Colors.with_opacity(effective, SURFACE)


def _card_border(border_color: str | None, radius: int) -> tuple[ft.Border | None, int]:
    """返回 (边框, 圆角)：自定义玻璃用 GlassCustom 边框宽/透明度与圆角覆盖。"""
    if is_glass_custom():
        width = int(_clamp(state.get("glass_border_width", 1.0), 0, 4))
        r = int(_clamp(state.get("glass_radius", 32.0), 12, 60))
        border = None if width <= 0 else ft.Border.all(width, border_color or LINE)
        return border, r
    return ft.Border.all(1, border_color or LINE_SOFT), radius


def glass_card(
    content: ft.Control,
    *,
    padding: int | float | ft.Padding = 16,
    radius: int = 16,
    fill: float = 1.0,
    border_color: str | None = None,
    shadow: bool = True,
    width: int | float | None = None,
    height: int | float | None = None,
    expand: bool | int | None = None,
    **kwargs: Any,
) -> ft.Container:
    border, effective_radius = _card_border(border_color, radius)
    return ft.Container(
        content=content,
        padding=padding,
        width=width,
        height=height,
        expand=expand,
        bgcolor=_surface_fill(fill),
        border=border,
        border_radius=effective_radius,
        shadow=soft_shadow() if shadow else None,
        **kwargs,
    )


def frosted_panel(
    content: ft.Control,
    *,
    padding: int | float | ft.Padding = 16,
    radius: int = 14,
    fill: float = 1.0,
    border_color: str | None = None,
    **kwargs: Any,
) -> ft.Container:
    border, effective_radius = _card_border(border_color, radius)
    if is_solid_mode() or is_glass_custom():
        bgcolor = SURFACE_2
    else:
        bgcolor = ft.Colors.with_opacity(max(0.5, fill * state.get("surface", 1.0)), SURFACE_2)
    return ft.Container(
        content=content,
        padding=padding,
        bgcolor=bgcolor,
        border=border,
        border_radius=effective_radius,
        **kwargs,
    )


def background() -> ft.Stack:
    image = str(state.get("bg_image", ""))
    if image:
        blur = int(state.get("bg_image_blur", 0) or 0)
        # 自定义玻璃：无显式背景模糊时用 GlassCustom.blur（等效 Desk-tool 壁纸毛玻璃）
        if blur <= 0 and is_glass_custom():
            blur = int(_clamp(state.get("glass_blur", 18.0), 0, 60))
        dim = max(0.2, min(1.0, float(state.get("bg_image_dim", 1.0) or 1.0)))
        fit = str(state.get("bg_image_fit", "cover") or "cover")
        layers: list[ft.Control] = [
            # 底色兑底：图片失效 / 加载间隙时仍有干净背景
            ft.Container(expand=True, bgcolor=APP_BG)
        ]
        # DecorationImage fills the whole container; a child Image with
        # fit=cover can leave a letterboxed strip at the bottom on some
        # Windows/Flet combinations.
        picture = ft.Container(
            expand=True,
            image=ft.DecorationImage(src=image, fit=fit, opacity=dim),
        )
        if blur > 0:
            picture.blur = ft.Blur(blur, blur, tile_mode=ft.BlurTileMode.CLAMP)
        layers.append(picture)
        # 轻遮罩：无论淡图深图都保证前景卡片/文字的可读性
        layers.append(ft.Container(expand=True, bgcolor=ft.Colors.with_opacity(0.10, APP_BG)))
        return ft.Stack(expand=True, controls=layers)
    if is_solid_mode():
        # Desk-tool solid：纯色画布（无渐变、无模糊）
        return ft.Stack(
            expand=True,
            controls=[ft.Container(expand=True, bgcolor=APP_BG)],
        )
    if not is_solid_mode():
        # A pre-blurred ambient wallpaper gives Flet a real frosted-glass
        # substrate. Flet cannot do backdrop-filter per card, so the blur is
        # baked into the wallpaper and the translucent cards sample it.
        wallpaper = "glass-dark.png" if (_resolved_appearance() == "dark" or is_glass_custom()) else "glass-light.png"
        image_box = ft.Container(
            expand=True,
            image=ft.DecorationImage(src=wallpaper, fit="cover", opacity=0.92),
        )
        if is_glass_custom():
            blur_amount = int(_clamp(state.get("glass_blur", 18.0), 0, 60))
            if blur_amount > 0:
                image_box.blur = ft.Blur(blur_amount, blur_amount, tile_mode=ft.BlurTileMode.CLAMP)
        layers: list[ft.Control] = [
            ft.Container(expand=True, bgcolor=APP_BG),
            image_box,
            ft.Container(expand=True, bgcolor=ft.Colors.with_opacity(0.06, APP_BG)),
        ]
        if is_glass_custom():
            acc = _accent_hex(state.get("accent", "blue"))
            layers.append(ft.Container(expand=True, bgcolor=_alpha(acc, 0.10)))
        return ft.Stack(expand=True, controls=layers)
    if is_glass_custom():
        # 自定义玻璃：accent 染色的深色渐变（无背景图时）
        acc = _accent_hex(state.get("accent", "blue"))
        return ft.Stack(
            expand=True,
            controls=[
                ft.Container(
                    expand=True,
                    gradient=ft.LinearGradient(
                        begin=ft.Alignment(-1, -1),
                        end=ft.Alignment(1, 1),
                        colors=[
                            _mix("#101014", acc, 0.08),
                            _mix("#07070A", acc, 0.04),
                            _mix("#0B0B0F", acc, 0.06),
                        ],
                        stops=[0.0, 0.55, 1.0],
                    ),
                ),
            ],
        )
    if _resolved_appearance() == "dark":
        return ft.Stack(
            expand=True,
            controls=[
                ft.Container(
                    expand=True,
                    gradient=ft.LinearGradient(
                        begin=ft.Alignment(-1, -1),
                        end=ft.Alignment(1, 1),
                        colors=["#101014", "#07070A", "#0B0B0F"],
                        stops=[0.0, 0.55, 1.0],
                    ),
                ),
            ],
        )
    return ft.Stack(
        expand=True,
        controls=[
            ft.Container(
                expand=True,
                gradient=ft.LinearGradient(
                    begin=ft.Alignment(0, -1),
                    end=ft.Alignment(0, 1),
                    colors=["#FDFDFE", APP_BG, "#F1F1F5"],
                    stops=[0.0, 0.5, 1.0],
                ),
            ),
        ],
    )


# ------------------------------------------------------------------- type
def eyebrow(text: str, color: str | None = None) -> ft.Text:
    return ft.Text(
        text,
        size=11.5,
        weight=ft.FontWeight.W_700,
        color=color or TEAL,
        no_wrap=True,
    )


def heading(text: str, size: int = 26, color: str | None = None) -> ft.Text:
    return ft.Text(
        text,
        size=size,
        weight=ft.FontWeight.W_700,
        color=color or INK,
        style=ft.TextStyle(height=1.2),
    )


def body(text: str, size: int = 13.5, color: str | None = None, **kwargs: Any) -> ft.Text:
    return ft.Text(text, size=size, color=color or MUTED, style=ft.TextStyle(height=1.5), **kwargs)


# --------------------------------------------------------------- controls
def pill(
    text: str,
    *,
    icon: ft.IconData | None = None,
    bg: str | None = None,
    fg: str | None = None,
    size: int = 12,
    padding: int | float | ft.Padding = 10,
    border: str | None = None,
) -> ft.Container:
    controls: list[ft.Control] = []
    if icon:
        controls.append(ft.Icon(icon, size=13, color=fg or TEAL_DARK))
    controls.append(
        ft.Text(text, size=size, color=fg or TEAL_DARK, weight=ft.FontWeight.W_600, no_wrap=True)
    )
    return ft.Container(
        content=ft.Row(controls, spacing=5, tight=True, alignment=ft.MainAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=padding, vertical=5),
        bgcolor=bg or TEAL_LIGHT,
        border=ft.Border.all(1, border) if border else None,
        border_radius=999,
    )


def icon_box(
    icon: ft.IconData,
    *,
    color: str | None = None,
    bg: str | None = None,
    size: int = 34,
    icon_size: int = 16,
    radius: int = 10,
) -> ft.Container:
    return ft.Container(
        width=size,
        height=size,
        border_radius=radius,
        bgcolor=bg or TEAL_LIGHT,
        alignment=ft.Alignment(0, 0),
        content=ft.Icon(icon, size=icon_size, color=color or TEAL),
    )


def action_button(
    label: str,
    *,
    on_click: Callable[[], Any] | None = None,
    icon: ft.IconData | None = None,
    variant: str = "primary",
    height: int = 38,
    expand: bool = False,
    width: int | float | None = None,
    icon_size: int = 15,
    font_size: int = 13,
) -> ft.Container:
    if variant == "primary":
        bg = TEAL
        fg = "#FFFFFF"
        border = None
        shadow = None
    elif variant == "secondary":
        bg = SURFACE_2
        fg = INK
        border = None
        shadow = None
    elif variant == "ghost":
        bg = None
        fg = TEAL_DARK if not is_dark() else TEAL
        border = None
        shadow = None
    else:  # danger: iOS tinted style
        bg = DANGER_BG
        fg = DANGER
        border = None
        shadow = None
    controls: list[ft.Control] = []
    if icon:
        controls.append(ft.Icon(icon, size=icon_size, color=fg))
    controls.append(
        ft.Text(label, size=font_size, color=fg, weight=ft.FontWeight.W_600, no_wrap=True)
    )
    clickable = on_click is not None
    return ft.Container(
        content=ft.Row(
            controls,
            spacing=6,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        height=height,
        width=width,
        expand=expand or None,
        padding=ft.Padding.symmetric(horizontal=16),
        bgcolor=bg,
        border=border,
        border_radius=12,
        shadow=shadow,
        ink=clickable,
        on_click=(lambda _e: on_click()) if clickable else None,
        animate=ft.Animation(140, ft.AnimationCurve.EASE_OUT),
    )


def text_action(
    label: str,
    on_click: Callable[[], Any],
    *,
    icon: ft.IconData | None = None,
    color: str | None = None,
    size: int = 12.5,
) -> ft.Container:
    fg = color or (TEAL_DARK if not is_dark() else TEAL)
    controls: list[ft.Control] = []
    if icon:
        controls.append(ft.Icon(icon, size=14, color=fg))
    controls.append(ft.Text(label, size=size, color=fg, weight=ft.FontWeight.W_600))
    return ft.Container(
        content=ft.Row(controls, spacing=5, tight=True),
        padding=ft.Padding.symmetric(horizontal=4, vertical=4),
        on_click=lambda _e: on_click(),
    )


def nav_item(
    label: str,
    icon: ft.IconData,
    active: bool,
    on_click: Callable[[], Any],
    *,
    compact: bool = False,
) -> ft.Container:
    fg = TEAL if active else MUTED
    content: ft.Control
    if compact:
        content = ft.Icon(icon, size=18, color=fg)
    else:
        content = ft.Row(
            [
                ft.Icon(icon, size=15, color=fg),
                ft.Text(
                    label,
                    size=12.5,
                    color=fg,
                    weight=ft.FontWeight.W_600 if active else ft.FontWeight.W_500,
                    no_wrap=True,
                ),
            ],
            spacing=6,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
        )
    return ft.Container(
        content=content,
        padding=ft.Padding.symmetric(horizontal=11 if compact else 13, vertical=8),
        bgcolor=SURFACE_2 if active else None,
        border_radius=999,
        on_click=lambda _e: on_click(),
        animate=ft.Animation(140, ft.AnimationCurve.EASE_OUT),
        tooltip=label,
    )


def seg_control(
    options: list[tuple[str, str]],
    active_key: str,
    on_select: Callable[[str], Any],
    *,
    expand: bool = False,
) -> ft.Container:
    """iOS segmented control 风格的分段选择器。"""
    pills: list[ft.Control] = []
    for key, label in options:
        is_active = key == active_key
        pills.append(
            ft.Container(
                content=ft.Text(
                    label,
                    size=12,
                    weight=ft.FontWeight.W_600 if is_active else ft.FontWeight.W_500,
                    color=TEAL if is_active else MUTED,
                    no_wrap=True,
                ),
                bgcolor=SURFACE if is_active else None,
                border=None if is_active else ft.Border.all(0, "#00000000"),
                border_radius=9,
                padding=ft.Padding.symmetric(horizontal=14, vertical=7),
                on_click=lambda _e, k=key: on_select(k),
                animate=ft.Animation(140, ft.AnimationCurve.EASE_OUT),
                shadow=ft.BoxShadow(
                    blur_radius=6,
                    color=ft.Colors.with_opacity(0.0 if is_dark() else 0.10, SHADOW_COLOR),
                    offset=ft.Offset(0, 2),
                ) if is_active else None,
            )
        )
    return ft.Container(
        content=ft.Row(pills, spacing=3, tight=True),
        bgcolor=SURFACE_2,
        border_radius=12,
        padding=3,
        expand=expand or None,
    )


def divider(color: str | None = None) -> ft.Container:
    return ft.Container(height=1, bgcolor=color or LINE_SOFT, border_radius=1)


def progress_track(
    value: float,
    *,
    height: int = 6,
    color: str | None = None,
    bg: str | None = None,
) -> ft.ProgressBar:
    return ft.ProgressBar(
        value=max(0.0, min(1.0, value)),
        height=height,
        bar_height=height,
        color=color or TEAL,
        bgcolor=bg or SURFACE_2,
        border_radius=999,
    )


def empty_state(
    title: str,
    subtitle: str,
    *,
    icon: ft.IconData = ft.Icons.INBOX_ROUNDED,
    action: ft.Control | None = None,
) -> ft.Container:
    children: list[ft.Control] = [
        icon_box(icon, size=54, icon_size=25, bg=SURFACE_2, color=FAINT),
        ft.Text(title, size=17, weight=ft.FontWeight.W_700, color=INK, text_align=ft.TextAlign.CENTER),
        body(subtitle, size=12.5, text_align=ft.TextAlign.CENTER),
    ]
    if action:
        children.append(ft.Container(height=4))
        children.append(action)
    return ft.Container(
        content=ft.Column(children, spacing=9, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
        alignment=ft.Alignment(0, 0),
        padding=ft.Padding.symmetric(vertical=44, horizontal=20),
    )


def selectable_text(
    value: str,
    *,
    size: float = 13.5,
    color: str | None = None,
    line_height: float = 1.72,
    on_select=None,
    weight: ft.FontWeight | None = None,
    on_tap=None,
) -> ft.TextField:
    """A read-only, borderless TextField used for selectable passages.

    Flet's Text control reports the whole paragraph as ``selected_text``;
    TextField reports the actual dragged substring, which is what 划词翻译 needs.
    v1.4.1: ``weight`` 保持题干/选项字重；``on_tap`` 把点击转回答题动作，
    使 TextField 化的选项仍可单击作答（划词与点选互不干扰）。
    注意：Flet 1.0.5 的 TextField 没有 ``on_tap`` 参数（传了会 TypeError 崩溃），
    点击事件应使用 ``on_click``；只读态需 ``always_call_on_tap=True`` 才会触发。
    """
    return ft.TextField(
        value=value,
        multiline=True,
        read_only=True,
        border=ft.InputBorder.NONE,
        filled=False,
        bgcolor=ft.Colors.TRANSPARENT,
        content_padding=ft.Padding.all(0),
        text_size=size,
        color=color or INK_SOFT,
        text_style=ft.TextStyle(height=line_height, weight=weight),
        show_cursor=False,
        on_selection_change=(
            (lambda e: on_select(e.selected_text)) if on_select else None
        ),
        on_click=on_tap,
        always_call_on_tap=bool(on_tap),
    )


# 初始令牌（导入即生效；app 启动时会按用户设置重新 apply）
_appearance = state["appearance"]
_base, _dark, _tint = _ACCENT_MAP["blue"]["light"]
INK = _NEUTRALS["light"]["INK"]
INK_SOFT = _NEUTRALS["light"]["INK_SOFT"]
MUTED = _NEUTRALS["light"]["MUTED"]
FAINT = _NEUTRALS["light"]["FAINT"]
TEAL = _base
TEAL_DARK = _dark
TEAL_LIGHT = _tint
INDIGO = _NEUTRALS["light"]["INDIGO"]
INDIGO_LIGHT = _NEUTRALS["light"]["INDIGO_LIGHT"]
MINT = _NEUTRALS["light"]["MINT"]
SKY = _NEUTRALS["light"]["SKY"]
SAND = _NEUTRALS["light"]["SAND"]
BLUSH = _NEUTRALS["light"]["BLUSH"]
SUCCESS = _NEUTRALS["light"]["SUCCESS"]
SUCCESS_BG = _NEUTRALS["light"]["SUCCESS_BG"]
DANGER = _NEUTRALS["light"]["DANGER"]
DANGER_BG = _NEUTRALS["light"]["DANGER_BG"]
WARNING = _NEUTRALS["light"]["WARNING"]
WARNING_BG = _NEUTRALS["light"]["WARNING_BG"]
LINE = _NEUTRALS["light"]["LINE"]
LINE_SOFT = _NEUTRALS["light"]["LINE_SOFT"]
WHITE = _NEUTRALS["light"]["WHITE"]
APP_BG = _NEUTRALS["light"]["APP_BG"]
SURFACE = _NEUTRALS["light"]["SURFACE"]
SURFACE_2 = _NEUTRALS["light"]["SURFACE_2"]
DIALOG_BG = _NEUTRALS["light"]["DIALOG_BG"]
SHADOW_COLOR = _NEUTRALS["light"]["SHADOW_COLOR"]
