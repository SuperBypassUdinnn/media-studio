"""Playwright persistent-profile browser driver for Google Flow (``flow.google.com``).

Purpose:
    Replaces the non-existent ``flow.googleapis.com/v1`` REST calls with real
    authenticated Google Flow web sessions isolated per account under
    ``~/.local/state/media-studio/flow-profiles/<id>/``.

Data & Logic Flow:
    1. Interactive onboarding (``login_flow_account``): launches headed Chromium
       once per Google account; user signs in to ``flow.google.com``; profile
       cookies persist on disk (``0700``) and metadata registers in
       ``flow-accounts.json`` (``0600``).
    2. Session health (``check_flow_session``) & DOM probe (``probe_flow_dom``).
    3. Generation (``FlowBrowserDriver``): opens persistent context, detects auth
       expiry / quota exhaustion for waterfall failover, drives prompt + model
       selection, and saves generated image/video bytes.

Key Components:
    - ``has_valid_profile_dir``
    - ``login_flow_account``
    - ``check_flow_session``
    - ``probe_flow_dom``
    - ``FlowBrowserDriver``
"""

from __future__ import annotations

import contextlib
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from media_studio.gen.base import ProviderQuotaError, ProviderUnavailable
from media_studio.gen.flow_quota import FlowAccount, FlowAccountManager, default_profile_dir
from media_studio.gen.flow_selectors import MODAL_DISMISS_SELECTORS, MODEL_LABELS
from media_studio.gen.flow_selectors import (
    load_selectors as _load_selectors,
)

FLOW_APP_URL = "https://flow.google.com/"
DEBUG_DIR = Path("~/.local/state/media-studio/flow-debug").expanduser()


def _get_sync_playwright():
    try:
        from playwright.sync_api import sync_playwright

        return sync_playwright
    except ImportError as exc:
        raise ProviderUnavailable(
            "playwright is required for Google Flow browser sessions; "
            "install media-studio[render-html]"
        ) from exc


def has_valid_profile_dir(profile_dir: Path | str | None) -> bool:
    """True when ``profile_dir`` exists and holds Chromium session cookies/state."""

    if not profile_dir:
        return False
    root = Path(profile_dir).expanduser()
    if not root.is_dir():
        return False
    markers = (
        root / "Default" / "Cookies",
        root / "Default" / "Network" / "Cookies",
        root / "Local State",
        root / "Cookies",
    )
    return any(marker.is_file() for marker in markers)


def _is_authenticated_flow_url(url: str) -> bool:
    parsed = urlparse(url or "")
    host = parsed.netloc.lower()
    if "accounts.google.com" in host:
        return False
    if parsed.path.rstrip("/") == "/about":
        return False
    return "flow.google.com" in host or "labs.google" in host


def _has_signin_gate(page: Any, selectors: dict[str, list[str]]) -> bool:
    for sel in selectors["signin_gate"]:
        try:
            if page.locator(sel).count() > 0:
                return True
        except Exception:
            continue
    return False


def _first_visible(page: Any, candidates: list[str]):
    for sel in candidates:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0:
                return loc
        except Exception:
            continue
    return None


def _save_debug_screenshot(page: Any, label: str) -> Path | None:
    try:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        path = DEBUG_DIR / f"{label}-{int(time.time())}.png"
        page.screenshot(path=str(path))
        return path
    except Exception:
        return None


def _resolve_chromium_args() -> dict[str, Any]:
    return {
        "viewport": {"width": 1366, "height": 900},
        "args": ["--disable-blink-features=AutomationControlled"],
    }


def login_flow_account(
    account_id: str,
    *,
    email: str = "",
    tier: str = "free",
    profile_dir: Path | str | None = None,
    accounts_path: Path | str | None = None,
    timeout_sec: int = 300,
) -> FlowAccount:
    """Open Chromium once for interactive Google sign-in and register the account."""

    target_dir = Path(profile_dir or default_profile_dir(account_id)).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(target_dir, 0o700)

    selectors = _load_selectors()
    sync_pw = _get_sync_playwright()
    deadline = time.monotonic() + max(5, int(timeout_sec))

    with sync_pw() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(target_dir),
            headless=False,
            **_resolve_chromium_args(),
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(FLOW_APP_URL, wait_until="domcontentloaded", timeout=60000)
            while time.monotonic() < deadline:
                cur_url = getattr(page, "url", "")
                if _is_authenticated_flow_url(cur_url) and not _has_signin_gate(page, selectors):
                    page.wait_for_timeout(1500)
                    break
                page.wait_for_timeout(1000)
            else:
                raise ProviderUnavailable(
                    f"login timed out after {timeout_sec}s; complete sign-in on {FLOW_APP_URL}"
                )
        finally:
            ctx.close()

    manager = FlowAccountManager(accounts_path=accounts_path)
    entry = {
        "id": account_id,
        "email": email,
        "tier": tier,
        "enabled": True,
        "profile_dir": str(target_dir),
    }
    manager.upsert_entry(entry)
    return FlowAccount(
        id=account_id,
        email=email,
        tier=tier,
        enabled=True,
        token="",
        profile_dir=str(target_dir),
    )


def check_flow_session(
    profile_dir: Path | str,
    *,
    timeout_sec: int = 30,
) -> tuple[bool, str]:
    """Verify headlessly whether ``profile_dir`` still holds an authenticated Flow session."""

    target_dir = Path(profile_dir).expanduser()
    if not has_valid_profile_dir(target_dir):
        return False, f"uninitialized profile directory: {target_dir}"

    selectors = _load_selectors()
    sync_pw = _get_sync_playwright()
    with sync_pw() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(target_dir),
            headless=True,
            **_resolve_chromium_args(),
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(FLOW_APP_URL, wait_until="domcontentloaded", timeout=timeout_sec * 1000)
            page.wait_for_timeout(2000)
            cur_url = getattr(page, "url", "")
            if not _is_authenticated_flow_url(cur_url) or _has_signin_gate(page, selectors):
                return False, f"signed out or redirected ({cur_url})"
            return True, f"authenticated on {cur_url}"
        finally:
            ctx.close()


def probe_flow_dom(profile_dir: Path | str, *, timeout_sec: int = 30) -> dict[str, Any]:
    """Capture interactive DOM labels from an authenticated ``flow.google.com`` page."""

    target_dir = Path(profile_dir).expanduser()
    sync_pw = _get_sync_playwright()
    with sync_pw() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(target_dir),
            headless=os.environ.get("MEDIA_STUDIO_FLOW_HEADFUL") != "1",
            **_resolve_chromium_args(),
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(FLOW_APP_URL, wait_until="domcontentloaded", timeout=timeout_sec * 1000)
            page.wait_for_timeout(3000)
            url = getattr(page, "url", "")
            snapshot = page.evaluate(
                """() => {
                    const pick = (els) => Array.from(els).slice(0, 40).map(el => ({
                        tag: el.tagName.toLowerCase(),
                        role: el.getAttribute('role') || '',
                        aria: el.getAttribute('aria-label') || '',
                        placeholder: el.getAttribute('placeholder') || '',
                        text: (el.innerText || '').trim().slice(0, 80),
                    }));
                    return {
                        title: document.title,
                        buttons: pick(
                            document.querySelectorAll('button, [role="button"]')
                        ),
                        inputs: pick(
                            document.querySelectorAll(
                                'textarea, input, [contenteditable="true"]'
                            )
                        ),
                    };
                }"""
            )
            return {"url": url, "authenticated": _is_authenticated_flow_url(url), **snapshot}
        finally:
            ctx.close()


class FlowBrowserDriver:
    """Drives ``flow.google.com`` through Playwright persistent account contexts."""

    def __init__(self, *, headless: bool | None = None, timeout_sec: int = 180):
        env_headful = os.environ.get("MEDIA_STUDIO_FLOW_HEADFUL") == "1"
        self.headless = (not env_headful) if headless is None else headless
        self.timeout_sec = timeout_sec

    def _dismiss_modals(self, page: Any) -> None:
        for _ in range(6):
            page.evaluate(
                "() => { for (const el of document.querySelectorAll('.cdk-overlay-container *')) "
                "{ if (el.scrollHeight > el.clientHeight + 10) el.scrollTop = el.scrollHeight; } }"
            )
            page.wait_for_timeout(300)
            clicked = False
            for sel in MODAL_DISMISS_SELECTORS:
                with contextlib.suppress(Exception):
                    loc = page.locator(sel).first
                    if loc.count() > 0 and loc.is_visible() and loc.is_enabled():
                        loc.click()
                        page.wait_for_timeout(1100)
                        clicked = True
                        break
            if not clicked:
                break

    def _enter_project_editor(self, page: Any, selectors: dict[str, list[str]]) -> None:
        if _first_visible(page, selectors["prompt_input"]) is not None:
            return
        for sel in (
            "button.new-project-button",
            "button:has-text('Project baru')",
            "button:has-text('New project')",
        ):
            with contextlib.suppress(Exception):
                loc = page.locator(sel).first
                if loc.count() > 0 and loc.is_visible():
                    loc.click()
                    page.wait_for_timeout(3500)
                    break
        self._dismiss_modals(page)

    def _configure_settings(
        self, page: Any, *, kind: str, model_name: str, aspect: str = "16:9"
    ) -> None:
        try:
            tune = page.locator("button:has-text('tune')").last
            if tune.count() == 0 or not tune.is_visible():
                return
            tune.click()
            page.wait_for_timeout(800)

            for sel in ("text=Jangan pernah", "text=Never"):
                loc = page.locator(sel).first
                if loc.count() > 0 and loc.is_visible():
                    loc.click()
                    break

            batch_idx = 0 if kind == "image" else 1
            x1_locs = page.locator("button:has-text('x1'), [role='radio']:has-text('x1')")
            if x1_locs.count() > batch_idx:
                x1_locs.nth(batch_idx).click()

            aspect_locs = page.locator(f"button:has-text('{aspect}')")
            if aspect_locs.count() > 0:
                target_idx = 0 if kind == "image" else min(1, aspect_locs.count() - 1)
                aspect_locs.nth(target_idx).click()

            self._select_model(page, model_name, kind=kind)

            save_btn = page.locator("button:has-text('Simpan'), button:has-text('Save')").last
            if save_btn.count() > 0 and save_btn.is_visible():
                save_btn.click()
                page.wait_for_timeout(700)
        except Exception:
            with contextlib.suppress(Exception):
                page.keyboard.press("Escape")

    def _run_generation(
        self,
        account: FlowAccount,
        *,
        kind: str,
        prompt: str,
        model_name: str,
        aspect: str = "16:9",
        references: list[str] | None = None,
    ) -> bytes:
        profile = Path(account.profile_dir).expanduser()
        if not has_valid_profile_dir(profile):
            raise ProviderUnavailable(
                f"google_flow account {account.id!r} needs login: "
                f"run `ms gen flow-account login --id {account.id}`"
            )

        selectors = _load_selectors()
        sync_pw = _get_sync_playwright()
        with sync_pw() as pw:
            ctx = pw.chromium.launch_persistent_context(
                str(profile),
                headless=self.headless,
                accept_downloads=True,
                **_resolve_chromium_args(),
            )
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                try:
                    page.goto(FLOW_APP_URL, wait_until="domcontentloaded", timeout=60000)
                except Exception:
                    page.wait_for_timeout(1500)
                    page.goto(FLOW_APP_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2000)

                cur_url = getattr(page, "url", "")
                if not _is_authenticated_flow_url(cur_url) or _has_signin_gate(page, selectors):
                    raise ProviderUnavailable(
                        f"google_flow session expired for {account.id!r}; "
                        f"re-run `ms gen flow-account login --id {account.id}`"
                    )

                self._dismiss_modals(page)
                self._enter_project_editor(page, selectors)

                if _first_visible(page, selectors["quota_banner"]) is not None:
                    raise ProviderQuotaError(f"google_flow quota exhausted for {account.id!r}")

                self._configure_settings(page, kind=kind, model_name=model_name, aspect=aspect)

                if references:
                    file_inp = _first_visible(page, selectors["file_input"])
                    if file_inp is not None:
                        file_inp.set_input_files(references)

                prompt_box = _first_visible(page, selectors["prompt_input"])
                if prompt_box is None:
                    snap = _save_debug_screenshot(page, f"missing-prompt-{account.id}")
                    raise ProviderUnavailable(
                        f"google_flow prompt input not found (run `ms gen flow-account probe "
                        f"--id {account.id}` to calibrate selectors; debug={snap})"
                    )

                before_srcs = self._snapshot_media_srcs(page)
                prompt_box.click()
                prompt_box.fill(prompt)
                page.wait_for_timeout(300)

                gen_btn = _first_visible(page, selectors["generate_button"])
                if gen_btn is None:
                    snap = _save_debug_screenshot(page, f"missing-generate-{account.id}")
                    raise ProviderUnavailable(
                        f"google_flow generate button not found (debug={snap})"
                    )
                gen_btn.click()

                return self._collect_media_bytes(
                    page, account, kind=kind, selectors=selectors, before_srcs=before_srcs
                )
            finally:
                ctx.close()

    def _snapshot_media_srcs(self, page: Any) -> set[str]:
        try:
            srcs = page.evaluate(
                "() => Array.from(document.querySelectorAll('img, video, video source'))"
                ".map(e => e.getAttribute('src') || e.currentSrc || '').filter(Boolean)"
            )
            return set(srcs or [])
        except Exception:
            return set()

    def _select_model(self, page: Any, model_name: str, *, kind: str = "image") -> None:
        trigger_sel = "text=Nano Banana" if kind == "image" else "text=/Omni|Veo/"
        try:
            dd = page.locator(trigger_sel).first
            if dd.count() > 0 and dd.is_visible():
                dd.click()
                page.wait_for_timeout(500)
        except Exception:
            return
        labels = MODEL_LABELS.get(model_name, (model_name,))
        for label in labels:
            try:
                opt = page.locator(f".cdk-overlay-container :text('{label}')").first
                if opt.count() > 0:
                    opt.click()
                    return
            except Exception:
                continue
        with contextlib.suppress(Exception):
            page.keyboard.press("Escape")

    def _download_from_video_card(
        self, page: Any, card_loc: Any, selectors: dict[str, list[str]]
    ) -> bytes | None:
        with contextlib.suppress(Exception):
            card_loc.click()
            page.wait_for_timeout(2200)
            dl_btn = _first_visible(page, selectors["download_button"])
            if dl_btn is None:
                return None
            dl_btn.click()
            page.wait_for_timeout(800)
            for q in ("720p", "1080p", "270p"):
                opt = page.locator(f".cdk-overlay-container button:has-text('{q}')").first
                if opt.count() > 0 and opt.is_visible() and opt.is_enabled():
                    with page.expect_download(timeout=30000) as dl_info:
                        opt.click()
                    download = dl_info.value
                    tmp_path = Path(download.path())
                    if tmp_path.is_file() and tmp_path.stat().st_size > 1024:
                        return tmp_path.read_bytes()
        return None

    def _collect_media_bytes(
        self,
        page: Any,
        account: FlowAccount,
        *,
        kind: str,
        selectors: dict[str, list[str]],
        before_srcs: set[str] | None = None,
    ) -> bytes:
        deadline = time.monotonic() + self.timeout_sec
        media_key = "result_video" if kind == "video" else "result_image"
        seen = before_srcs or set()

        while time.monotonic() < deadline:
            if _first_visible(page, selectors["quota_banner"]) is not None:
                raise ProviderQuotaError(f"google_flow quota hit for {account.id!r}")
            if _first_visible(page, selectors.get("error_banner", [])) is not None:
                snap = _save_debug_screenshot(page, f"error-{kind}-{account.id}")
                raise ProviderUnavailable(
                    f"google_flow {kind} returned UI error on {account.id!r} (debug={snap})"
                )

            if kind == "video":
                still_processing = False
                with contextlib.suppress(Exception):
                    proc_loc = page.locator("text=/currently processing|sedang diproses/i").first
                    still_processing = proc_loc.count() > 0 and proc_loc.is_visible()
                if not still_processing:
                    for sel in selectors[media_key]:
                        with contextlib.suppress(Exception):
                            locs = page.locator(sel)
                            for idx in range(locs.count()):
                                loc = locs.nth(idx)
                                src = loc.get_attribute("src") or ""
                                if not src or src in seen:
                                    continue
                                if loc.evaluate("el => el.tagName") == "IMG":
                                    data = self._download_from_video_card(page, loc, selectors)
                                    if data:
                                        return data
                                elif src.startswith("http"):
                                    resp = page.request.get(src)
                                    if resp.ok and len(resp.body()) > 1024:
                                        return resp.body()
            else:
                for sel in selectors[media_key]:
                    try:
                        locs = page.locator(sel)
                        for idx in range(locs.count()):
                            src = locs.nth(idx).get_attribute("src") or ""
                            if not src or src in seen:
                                continue
                            if src.startswith("http"):
                                resp = page.request.get(src)
                                if resp.ok and len(resp.body()) > 1024:
                                    return resp.body()
                    except Exception:
                        continue

            page.wait_for_timeout(2500)

        snap = _save_debug_screenshot(page, f"timeout-{kind}-{account.id}")
        raise ProviderUnavailable(
            f"google_flow {kind} generation timed out after {self.timeout_sec}s (debug={snap})"
        )

    def generate_image(
        self,
        account: FlowAccount,
        prompt: str,
        *,
        size: str,
        seed: int | None,
        references: list[str],
        model_name: str = "nano-banana-pro",
    ) -> bytes:
        """Generate an image on ``flow.google.com`` using ``account``'s browser session."""

        del seed
        aspect = (
            "9:16"
            if "1080x1920" in size or "9:16" in size
            else ("1:1" if "1024x1024" in size else "16:9")
        )
        return self._run_generation(
            account,
            kind="image",
            prompt=f"Generate an image: {prompt}",
            model_name=model_name,
            aspect=aspect,
            references=references,
        )

    def generate_video(
        self,
        account: FlowAccount,
        prompt: str,
        *,
        model_name: str,
        duration: float,
        fps: int,
        resolution: str,
        seed: int | None,
    ) -> bytes:
        """Generate a video on ``flow.google.com`` using ``account``'s browser session."""

        del duration, fps, seed
        aspect = "9:16" if "1080x1920" in resolution or "9:16" in resolution else "16:9"
        return self._run_generation(
            account,
            kind="video",
            prompt=f"Generate a video: {prompt}",
            model_name=model_name,
            aspect=aspect,
        )
