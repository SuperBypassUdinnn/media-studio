"""Built-in AMV and SaaS promo motion preset definitions and brand token helpers.

Purpose:
    Stores ``AMV_MOTION_PRESETS``, ``PROMO_MOTION_PRESETS``, and palette/font
    token resolvers consumed by ``effectcraft_motion``.

Data & Logic Flow:
    Project brand palette/fonts + preset name -> ``_promo_palette`` /
    ``_resolve_token`` / ``_resolve_font_role`` -> resolved preset style values.

Key Components:
    - ``AMV_MOTION_PRESETS`` / ``PROMO_MOTION_PRESETS``
    - ``PROMO_DEFAULT_PALETTE`` / ``PROMO_DEFAULT_FONT``
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# AMV motion & typography presets (Task 5)
# ---------------------------------------------------------------------------

#: AMV-tailored motion graphics presets, all 1920x1080 at 60 fps.
#: Each entry is a motion spec understood by :func:`build_ecp` / :func:`render`
#: (composition geometry plus a list of text/solid layers). render_amv_preset
#: deep-copies the chosen preset and injects text, duration, fps, width and
#: height before rendering it as transparent ProRes 4444 RGBA.
AMV_MOTION_PRESETS: dict[str, dict[str, Any]] = {
    "amv-title-cyber": {
        "fps": 60.0,
        "width": 1920,
        "height": 1080,
        "duration": 3.0,
        "layers": [
            {
                "type": "text",
                "name": "title",
                "params": {
                    "text": "",
                    "font": "Noto Sans",
                    "font_size": 120.0,
                    "color": "#00FFFF",
                    "glow": True,
                    "glow_intensity": 0.8,
                    "tracking": 6.0,
                    "position": [960.0, 540.0],
                    "transparent": True,
                },
            },
        ],
    },
    "amv-hud-accent": {
        "fps": 60.0,
        "width": 1920,
        "height": 1080,
        "duration": 3.0,
        "layers": [
            {
                "type": "solid",
                "name": "grid-horizontal-1",
                "params": {
                    "color": "#00FFFF",
                    "width": 1920,
                    "height": 1,
                    "opacity": 0.25,
                    "position": [0.0, 270.0],
                },
            },
            {
                "type": "solid",
                "name": "grid-horizontal-2",
                "params": {
                    "color": "#00FFFF",
                    "width": 1920,
                    "height": 1,
                    "opacity": 0.25,
                    "position": [0.0, 810.0],
                },
            },
            {
                "type": "solid",
                "name": "grid-vertical-1",
                "params": {
                    "color": "#00FFFF",
                    "width": 1,
                    "height": 1080,
                    "opacity": 0.25,
                    "position": [640.0, 0.0],
                },
            },
            {
                "type": "solid",
                "name": "grid-vertical-2",
                "params": {
                    "color": "#00FFFF",
                    "width": 1,
                    "height": 1080,
                    "opacity": 0.25,
                    "position": [1280.0, 0.0],
                },
            },
            {
                "type": "text",
                "name": "crosshair-top-left",
                "params": {
                    "text": "[ + ]",
                    "font": "Noto Sans",
                    "font_size": 24.0,
                    "color": "#00FFFF",
                    "position": [40.0, 40.0],
                    "transparent": True,
                },
            },
            {
                "type": "text",
                "name": "crosshair-top-right",
                "params": {
                    "text": "[ + ]",
                    "font": "Noto Sans",
                    "font_size": 24.0,
                    "color": "#00FFFF",
                    "position": [1840.0, 40.0],
                    "transparent": True,
                },
            },
            {
                "type": "text",
                "name": "crosshair-bottom-left",
                "params": {
                    "text": "[ + ]",
                    "font": "Noto Sans",
                    "font_size": 24.0,
                    "color": "#00FFFF",
                    "position": [40.0, 1020.0],
                    "transparent": True,
                },
            },
            {
                "type": "text",
                "name": "crosshair-bottom-right",
                "params": {
                    "text": "[ + ]",
                    "font": "Noto Sans",
                    "font_size": 24.0,
                    "color": "#00FFFF",
                    "position": [1840.0, 1020.0],
                    "transparent": True,
                },
            },
        ],
    },
    "amv-drop-shutter": {
        "fps": 60.0,
        "width": 1920,
        "height": 1080,
        "duration": 3.0,
        "layers": [
            {
                "type": "solid",
                "name": "shutter-left",
                "params": {
                    "color": "#000000",
                    "width": 960,
                    "height": 1080,
                    "position": [0.0, 0.0],
                    "animation": "shutter_open",
                },
            },
            {
                "type": "solid",
                "name": "shutter-right",
                "params": {
                    "color": "#000000",
                    "width": 960,
                    "height": 1080,
                    "position": [960.0, 0.0],
                    "animation": "shutter_open",
                },
            },
            {
                "type": "text",
                "name": "title",
                "params": {
                    "text": "",
                    "font": "Noto Sans",
                    "font_size": 140.0,
                    "color": "#FFFFFF",
                    "position": [960.0, 540.0],
                    "transparent": True,
                },
            },
        ],
    },
}


#: Default colour tokens used when no project brand is supplied.
PROMO_DEFAULT_PALETTE: dict[str, str] = {
    "primary": "#3b82f6",
    "accent": "#22d3ee",
    "ink": "#f8fafc",
}
PROMO_DEFAULT_FONT = "Noto Sans"

#: Promo-tailored motion graphics presets. Geometry is expressed as fractions of
#: the canvas (positions, widths, heights and font sizes in ``[0, 1]``) so every
#: preset scales cleanly from ``width`` and ``height`` for both 1080x1920 (9:16)
#: and 1920x1080 (16:9). Colours and fonts reference brand tokens
#: (``{primary}``, ``{accent}``, ``{ink}``, ``{heading}``, ``{body}``) which
#: :func:`render_promo_preset` resolves from ``project.brand`` when a project is
#: supplied, falling back to the defaults above otherwise.
PROMO_MOTION_PRESETS: dict[str, dict[str, Any]] = {
    "promo-hook-slam": {
        "fps": 30.0,
        "width": 1080,
        "height": 1920,
        "duration": 3.0,
        "layers": [
            {
                "type": "solid",
                "name": "hook-pill",
                "params": {
                    "color": "{accent}",
                    "opacity": 0.16,
                    "width": 0.92,
                    "height": 0.06,
                    "position": [0.5, 0.65],
                    "keyframes": {
                        "scale": [
                            {"t": 0.0, "v": 0.2, "ease": "back-out"},
                            {"t": 0.30, "v": 1.0, "ease": "back-out"},
                            {"t": 2.80, "v": 1.03, "ease": "linear"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.15, "v": 0.22, "ease": "expo-out"},
                            {"t": 2.80, "v": 0.22, "ease": "linear"},
                            {"t": 3.00, "v": 0.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
            {
                "type": "text",
                "name": "title",
                "text_role": "title",
                "params": {
                    "text": "{text}",
                    "font": "{heading}",
                    "font_size": 0.075,
                    "color": "{ink}",
                    "position": [0.5, 0.42],
                    "keyframes": {
                        "scale": [
                            {"t": 0.0, "v": 1.45, "ease": "back-out"},
                            {"t": 0.15, "v": 0.97, "ease": "back-out"},
                            {"t": 0.35, "v": 1.0, "ease": "back-out"},
                            {"t": 2.80, "v": 1.04, "ease": "linear"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "linear"},
                            {"t": 0.10, "v": 1.0, "ease": "linear"},
                            {"t": 2.80, "v": 1.0, "ease": "linear"},
                            {"t": 3.00, "v": 0.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
        ],
    },
    "promo-kinetic-callout": {
        "fps": 30.0,
        "width": 1080,
        "height": 1920,
        "duration": 3.0,
        "layers": [
            {
                "type": "solid",
                "name": "accent-rule",
                "params": {
                    "color": "{accent}",
                    "width": 0.006,
                    "height": 0.28,
                    "position": [0.15, 0.45],
                    "keyframes": {
                        "scale": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.25, "v": 1.0, "ease": "expo-out"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.25, "v": 1.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
            {
                "type": "text",
                "name": "title",
                "text_role": "title",
                "params": {
                    "text": "{text}",
                    "font": "{heading}",
                    "font_size": 0.045,
                    "color": "{ink}",
                    "justify": "left",
                    "position": [0.18, 0.40],
                    "keyframes": {
                        "position": [
                            {"t": 0.0, "v": [0.14, 0.40], "ease": "expo-out"},
                            {"t": 0.30, "v": [0.18, 0.40], "ease": "expo-out"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.30, "v": 1.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
            {
                "type": "text",
                "name": "subhead",
                "text_role": "subtext",
                "params": {
                    "text": "{subtext}",
                    "font": "{body}",
                    "font_size": 0.026,
                    "color": "{accent}",
                    "justify": "left",
                    "position": [0.18, 0.54],
                    "keyframes": {
                        "position": [
                            {"t": 0.0, "v": [0.14, 0.54], "ease": "expo-out"},
                            {"t": 0.30, "v": [0.18, 0.54], "ease": "expo-out"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.30, "v": 1.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
        ],
    },
    "promo-metric-badge": {
        "fps": 30.0,
        "width": 1080,
        "height": 1920,
        "duration": 3.0,
        "layers": [
            {
                "type": "solid",
                "name": "badge-pill",
                "params": {
                    "color": "{primary}",
                    "opacity": 0.92,
                    "width": 0.70,
                    "height": 0.17,
                    "position": [0.5, 0.40],
                    "keyframes": {
                        "scale": [
                            {"t": 0.0, "v": 0.0, "ease": "back-out"},
                            {"t": 0.30, "v": 1.0, "ease": "back-out"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.30, "v": 0.92, "ease": "expo-out"},
                        ],
                    },
                },
            },
            {
                "type": "text",
                "name": "counter",
                "text_role": "title",
                "params": {
                    "text": "{text}",
                    "font": "{heading}",
                    "font_size": 0.130,
                    "color": "{ink}",
                    "position": [0.5, 0.40],
                    "keyframes": {
                        "scale": [
                            {"t": 0.0, "v": 0.0, "ease": "back-out"},
                            {"t": 0.30, "v": 1.0, "ease": "back-out"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.35, "v": 1.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
            {
                "type": "text",
                "name": "unit",
                "text_role": "subtext",
                "params": {
                    "text": "{subtext}",
                    "font": "{body}",
                    "font_size": 0.040,
                    "color": "{ink}",
                    "position": [0.5, 0.57],
                    "keyframes": {
                        "opacity": [
                            {"t": 0.05, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.45, "v": 1.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
        ],
    },
    "promo-lower-third-clean": {
        "fps": 30.0,
        "width": 1080,
        "height": 1920,
        "duration": 4.0,
        "layers": [
            {
                "type": "solid",
                "name": "accent-bar",
                "params": {
                    "color": "{accent}",
                    "width": 0.014,
                    "height": 0.15,
                    "position": [0.12, 0.78],
                    "keyframes": {
                        "position": [
                            {"t": 0.0, "v": [0.0, 0.78], "ease": "expo-out"},
                            {"t": 0.30, "v": [0.12, 0.78], "ease": "expo-out"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.30, "v": 1.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
            {
                "type": "text",
                "name": "name",
                "text_role": "title",
                "params": {
                    "text": "{text}",
                    "font": "{heading}",
                    "font_size": 0.050,
                    "color": "{ink}",
                    "position": [0.18, 0.74],
                    "keyframes": {
                        "opacity": [
                            {"t": 0.30, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.60, "v": 1.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
            {
                "type": "text",
                "name": "role",
                "text_role": "subtext",
                "params": {
                    "text": "{subtext}",
                    "font": "{body}",
                    "font_size": 0.030,
                    "color": "{primary}",
                    "position": [0.18, 0.81],
                    "keyframes": {
                        "opacity": [
                            {"t": 0.45, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.75, "v": 1.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
        ],
    },
    "promo-cta-endcard": {
        "fps": 30.0,
        "width": 1080,
        "height": 1920,
        "duration": 4.0,
        "layers": [
            {
                "type": "solid",
                "name": "cta-pill",
                "params": {
                    "color": "{accent}",
                    "opacity": 0.96,
                    "width": 0.72,
                    "height": 0.12,
                    "position": [0.5, 0.62],
                    "keyframes": {
                        "scale": [
                            {"t": 0.0, "v": 0.0, "ease": "back-out"},
                            {"t": 0.25, "v": 1.0, "ease": "back-out"},
                            {"t": 0.30, "v": 1.0, "ease": "linear"},
                            {"t": 0.80, "v": 1.03, "ease": "expo-out"},
                            {"t": 1.80, "v": 1.0, "ease": "expo-out"},
                            {"t": 2.80, "v": 1.03, "ease": "expo-out"},
                            {"t": 3.80, "v": 1.0, "ease": "expo-out"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.25, "v": 0.96, "ease": "expo-out"},
                            {"t": 3.80, "v": 0.96, "ease": "linear"},
                            {"t": 4.00, "v": 0.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
            {
                "type": "text",
                "name": "cta",
                "text_role": "title",
                "params": {
                    "text": "{text}",
                    "font": "{heading}",
                    "font_size": 0.060,
                    "color": "{ink}",
                    "position": [0.5, 0.62],
                    "keyframes": {
                        "scale": [
                            {"t": 0.0, "v": 0.0, "ease": "back-out"},
                            {"t": 0.25, "v": 1.0, "ease": "back-out"},
                            {"t": 0.30, "v": 1.0, "ease": "linear"},
                            {"t": 0.80, "v": 1.02, "ease": "expo-out"},
                            {"t": 1.30, "v": 1.0, "ease": "expo-out"},
                        ],
                        "opacity": [
                            {"t": 0.0, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.25, "v": 1.0, "ease": "expo-out"},
                            {"t": 3.80, "v": 1.0, "ease": "linear"},
                            {"t": 4.00, "v": 0.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
            {
                "type": "text",
                "name": "url",
                "text_role": "subtext",
                "params": {
                    "text": "{subtext}",
                    "font": "{body}",
                    "font_size": 0.035,
                    "color": "{ink}",
                    "position": [0.5, 0.72],
                    "keyframes": {
                        "opacity": [
                            {"t": 0.30, "v": 0.0, "ease": "expo-out"},
                            {"t": 0.60, "v": 1.0, "ease": "expo-out"},
                            {"t": 3.80, "v": 1.0, "ease": "linear"},
                            {"t": 4.00, "v": 0.0, "ease": "expo-out"},
                        ],
                    },
                },
            },
        ],
    },
}
