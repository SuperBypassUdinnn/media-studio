"""Selector tables and model display labels for ``flow.google.com`` automation.

Purpose:
    Keeps Google Flow DOM selector lists and optional user overrides cleanly
    separated from Playwright driver execution in ``flow_browser.py``.

Data & Logic Flow:
    Built-in ``DEFAULT_FLOW_SELECTORS`` merged with optional JSON overrides from
    ``~/.config/media-studio/flow-selectors.json`` or ``MEDIA_STUDIO_FLOW_SELECTORS_PATH``.

Key Components:
    - ``DEFAULT_FLOW_SELECTORS``
    - ``MODEL_LABELS``
    - ``MODAL_DISMISS_SELECTORS``
    - ``load_selectors``
"""

from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULT_SELECTORS_PATH = Path("~/.config/media-studio/flow-selectors.json").expanduser()

DEFAULT_FLOW_SELECTORS: dict[str, list[str]] = {
    "prompt_input": [
        "div.ProseMirror[role='textbox']",
        "[contenteditable='true'][role='textbox']",
        "textarea[placeholder*='prompt' i]",
        "textarea[placeholder*='describe' i]",
    ],
    "generate_button": [
        "button[aria-label='Mulai pembuatan']",
        "button[aria-label*='Generate' i]",
        "button[aria-label*='Create' i]",
        "button[type='submit']:has-text('arrow_forward')",
        "button:has-text('Generate')",
        "button[type='submit']",
    ],
    "file_input": ["input[type='file']"],
    "download_button": [
        "button[aria-label='Download media']",
        "button[aria-label='Download']",
        "a[download]",
        "button[aria-label*='Download' i]",
        "button[aria-label*='Unduh' i]",
        "button:has-text('Download')",
    ],
    "result_image": [
        "img[src*='/asb/']",
        "img[src*='googleusercontent.com']",
        "img[src^='blob:']",
    ],
    "result_video": [
        "img.video-thumbnail[src*='/asb/']",
        "video[src*='/asb/']",
        "video source[src*='/asb/']",
        "video[src^='blob:']",
        "video source",
        "main video",
    ],
    "error_banner": [
        "text=/terjadi error|coba lagi|something went wrong|try again|failed to generate/i",
    ],
    "quota_banner": [
        "text=/out of credits|insufficient credits|daily limit|quota exceeded|rate limit|"
        "kredit tidak cukup/i",
    ],
    "signin_gate": [
        "a:has-text('Sign in')",
        "button:has-text('Sign in')",
    ],
}

MODEL_LABELS: dict[str, tuple[str, ...]] = {
    "nano-banana-pro": ("Nano Banana Pro", "GEM_PIX_2"),
    "nano-banana-2.1": ("Nano Banana 2.1", "BELUGA"),
    "nano-banana-2-lite": ("Nano Banana 2 Lite", "HARBOR_SEAL"),
    "veo-3.1-lite": ("Veo 3.1 - Lite", "Veo 3.1 Lite", "Veo 3.1"),
    "omni-1.2-flash": ("Omni 1.2 Flash", "Omni"),
}

MODAL_DISMISS_SELECTORS: tuple[str, ...] = (
    ".cdk-overlay-container button:has-text('Berikutnya')",
    ".cdk-overlay-container button:has-text('Lanjutkan')",
    ".cdk-overlay-container button:has-text('Next')",
    ".cdk-overlay-container button:has-text('Continue')",
    ".cdk-overlay-container button:has-text('Mulai')",
    ".cdk-overlay-container button:has-text('Get started')",
    ".cdk-overlay-container button:has-text('Selesai')",
    ".cdk-overlay-container button:has-text('Done')",
    ".cdk-overlay-container button:has-text('Tutup')",
    ".cdk-overlay-container button:has-text('Close')",
)


def load_selectors() -> dict[str, list[str]]:
    """Return ``DEFAULT_FLOW_SELECTORS`` merged with any user JSON override."""

    merged = {key: list(vals) for key, vals in DEFAULT_FLOW_SELECTORS.items()}
    override_path = Path(
        os.environ.get("MEDIA_STUDIO_FLOW_SELECTORS_PATH", str(DEFAULT_SELECTORS_PATH))
    ).expanduser()
    if override_path.is_file():
        try:
            custom = json.loads(override_path.read_text(encoding="utf-8"))
            if isinstance(custom, dict):
                for key, vals in custom.items():
                    if isinstance(vals, list) and all(isinstance(v, str) for v in vals):
                        merged[key] = vals
        except (json.JSONDecodeError, OSError):
            pass
    return merged
