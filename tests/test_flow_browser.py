"""Offline unit tests for Google Flow Option A browser-session integration."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from media_studio.cli import main
from media_studio.gen.base import ProviderQuotaError, ProviderUnavailable
from media_studio.gen.flow_quota import FlowAccount, FlowAccountManager, FlowCreditStore
from media_studio.gen.providers.google_flow import GoogleFlowProvider


def _make_profile(base: Path, account_id: str, *, valid: bool = True) -> Path:
    prof = base / account_id
    prof.mkdir(parents=True, exist_ok=True)
    if valid:
        (prof / "Default").mkdir(exist_ok=True)
        (prof / "Default" / "Cookies").write_bytes(b"SQLite format 3\x00")
    return prof


def test_credit_store_ledger_path_follows_credits_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cr_path = tmp_path / "custom" / "flow-credits.json"
    monkeypatch.setenv("MEDIA_STUDIO_FLOW_CREDITS_PATH", str(cr_path))
    store = FlowCreditStore()
    assert store.credits_path == cr_path
    assert store.ledger_path == cr_path.with_suffix(".jsonl")


def test_provider_available_with_profile_dir_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_studio.gen.flow_browser import has_valid_profile_dir

    prof = _make_profile(tmp_path / "profiles", "flow-1", valid=True)
    empty_prof = _make_profile(tmp_path / "profiles", "flow-empty", valid=False)
    assert has_valid_profile_dir(prof) is True
    assert has_valid_profile_dir(empty_prof) is False

    acc_path = tmp_path / "flow-accounts.json"
    acc_path.write_text(
        json.dumps(
            [
                {
                    "id": "flow-1",
                    "email": "user@gmail.com",
                    "tier": "free",
                    "enabled": True,
                    "profile_dir": str(prof),
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("MEDIA_STUDIO_FLOW_ACCOUNTS_PATH", str(acc_path))
    provider = GoogleFlowProvider()
    assert provider.available() is True

    # Empty profile without cookies does not mark provider available.
    acc_path.write_text(
        json.dumps(
            [
                {
                    "id": "flow-empty",
                    "email": "u2@gmail.com",
                    "tier": "free",
                    "enabled": True,
                    "profile_dir": str(empty_prof),
                }
            ]
        ),
        encoding="utf-8",
    )
    assert GoogleFlowProvider().available() is False


def test_provider_routes_profile_account_through_browser_driver_and_rotates_on_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prof1 = _make_profile(tmp_path / "profiles", "acct-1", valid=True)
    prof2 = _make_profile(tmp_path / "profiles", "acct-2", valid=True)
    acc_path = tmp_path / "flow-accounts.json"
    cr_path = tmp_path / "flow-credits.json"
    acc_path.write_text(
        json.dumps(
            [
                {
                    "id": "acct-1",
                    "email": "a1@gmail.com",
                    "tier": "free",
                    "enabled": True,
                    "profile_dir": str(prof1),
                },
                {
                    "id": "acct-2",
                    "email": "a2@gmail.com",
                    "tier": "free",
                    "enabled": True,
                    "profile_dir": str(prof2),
                },
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("MEDIA_STUDIO_FLOW_ACCOUNTS_PATH", str(acc_path))
    monkeypatch.setenv("MEDIA_STUDIO_FLOW_CREDITS_PATH", str(cr_path))

    seen_accounts: list[str] = []

    class _FakeDriver:
        def generate_image(self, account: FlowAccount, prompt: str, **_kwargs) -> bytes:
            seen_accounts.append(account.id)
            if account.id == "acct-1":
                raise ProviderQuotaError("acct-1 out of credits")
            return b"PNG_DATA"

        def generate_video(self, account: FlowAccount, prompt: str, **_kwargs) -> bytes:
            seen_accounts.append(account.id)
            return b"MP4_DATA"

    monkeypatch.setattr(
        "media_studio.gen.providers.google_flow.FlowBrowserDriver",
        lambda: _FakeDriver(),
    )

    provider = GoogleFlowProvider()
    out_img = tmp_path / "out.png"
    res = provider.generate_image(
        "cinematic studio light",
        output=out_img,
        size="1080x1920",
        seed=42,
        references=[],
    )
    assert out_img.read_bytes() == b"PNG_DATA"
    assert res.model == "nano-banana-pro"
    assert seen_accounts == ["acct-1", "acct-2"]


def test_login_flow_account_saves_0600_registry_and_0700_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_studio.gen.flow_browser import login_flow_account

    acc_path = tmp_path / "cfg" / "flow-accounts.json"
    prof_root = tmp_path / "profiles"

    class _FakePage:
        url = "https://flow.google.com/"

        def goto(self, *_a, **_kw):
            return None

        def locator(self, _sel: str):
            return type("Loc", (), {"count": lambda self: 0})()

        def wait_for_timeout(self, _ms: int):
            return None

    class _FakeContext:
        def __init__(self):
            self.pages = [_FakePage()]

        def close(self):
            return None

    class _FakePlaywright:
        chromium = type(
            "Chromium",
            (),
            {"launch_persistent_context": lambda self, *a, **kw: _FakeContext()},
        )()

    class _FakeSyncPW:
        def __enter__(self):
            return _FakePlaywright()

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr("media_studio.gen.flow_browser._get_sync_playwright", lambda: _FakeSyncPW)

    acct = login_flow_account(
        "main-free",
        email="main@gmail.com",
        tier="free",
        profile_dir=prof_root / "main-free",
        accounts_path=acc_path,
        timeout_sec=5,
    )
    assert acct.id == "main-free"
    assert acct.profile_dir == str(prof_root / "main-free")
    assert acc_path.is_file()
    mode = acc_path.stat().st_mode & 0o777
    assert mode == 0o600
    loaded = FlowAccountManager(accounts_path=acc_path).accounts()
    assert len(loaded) == 1
    assert loaded[0].profile_dir == str(prof_root / "main-free")


def test_cli_flow_account_login_and_check_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    acc_path = tmp_path / "flow-accounts.json"
    monkeypatch.setenv("MEDIA_STUDIO_FLOW_ACCOUNTS_PATH", str(acc_path))

    prof = _make_profile(tmp_path / "profiles", "pro-main", valid=True)
    monkeypatch.setattr(
        "media_studio.cli.gen.login_flow_account",
        lambda account_id, **_kw: FlowAccount(
            id=account_id,
            email="pro@gmail.com",
            tier="pro",
            enabled=True,
            token="",
            profile_dir=str(prof),
        ),
    )

    rc = main(
        [
            "gen",
            "flow-account",
            "--path",
            str(acc_path),
            "login",
            "--id",
            "pro-main",
            "--email",
            "pro@gmail.com",
            "--tier",
            "pro",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "pro-main" in out

    acc_path.write_text(
        json.dumps(
            [
                {
                    "id": "pro-main",
                    "email": "pro@gmail.com",
                    "tier": "pro",
                    "enabled": True,
                    "profile_dir": str(prof),
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "media_studio.cli.gen.check_flow_session",
        lambda _p, **_kw: (True, "authenticated on flow.google.com"),
    )
    rc2 = main(["gen", "flow-account", "--path", str(acc_path), "check"])
    assert rc2 == 0
    out2 = capsys.readouterr().out
    assert "authenticated" in out2


def test_flow_browser_driver_raises_unavailable_when_session_expired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_studio.gen.flow_browser import FlowBrowserDriver

    prof = _make_profile(tmp_path / "profiles", "acct-expired", valid=True)
    acct = FlowAccount(
        id="acct-expired",
        email="x@gmail.com",
        tier="free",
        enabled=True,
        token="",
        profile_dir=str(prof),
    )

    class _RedirectedPage:
        url = "https://accounts.google.com/ServiceLogin?continue=https://flow.google.com/"

        def goto(self, *_a, **_kw):
            return None

        def wait_for_timeout(self, _ms: int):
            return None

    class _FakeContext:
        def __init__(self):
            self.pages = [_RedirectedPage()]

        def close(self):
            return None

    class _FakePlaywright:
        chromium = type(
            "Chromium",
            (),
            {"launch_persistent_context": lambda self, *a, **kw: _FakeContext()},
        )()

    class _FakeSyncPW:
        def __enter__(self):
            return _FakePlaywright()

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr("media_studio.gen.flow_browser._get_sync_playwright", lambda: _FakeSyncPW)

    driver = FlowBrowserDriver()
    with pytest.raises(ProviderUnavailable, match="login"):
        driver.generate_image(acct, "test prompt", size="1024x1024", seed=None, references=[])
    assert os.path.exists(prof)


def test_flow_browser_driver_fails_fast_on_ui_error_banner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_studio.gen.flow_browser import FlowBrowserDriver

    prof = _make_profile(tmp_path / "profiles", "acct-err", valid=True)
    acct = FlowAccount(
        id="acct-err",
        email="err@gmail.com",
        tier="free",
        enabled=True,
        token="",
        profile_dir=str(prof),
    )

    class _Loc:
        def __init__(self, count_val: int = 0):
            self._count = count_val

        @property
        def first(self):
            return self

        def count(self):
            return self._count

        def is_visible(self):
            return self._count > 0

        def is_enabled(self):
            return self._count > 0

        def click(self):
            return None

        def fill(self, _v: str):
            return None

    class _ErrPage:
        url = "https://flow.google.com/project/abc"

        def goto(self, *_a, **_kw):
            return None

        def wait_for_timeout(self, _ms: int):
            return None

        def evaluate(self, _js: str):
            return []

        def screenshot(self, **_kw):
            return None

        def locator(self, sel: str):
            if "ProseMirror" in sel or "Mulai pembuatan" in sel or "terjadi error" in sel:
                return _Loc(1)
            return _Loc(0)

    class _FakeContext:
        def __init__(self):
            self.pages = [_ErrPage()]

        def close(self):
            return None

    class _FakePlaywright:
        chromium = type(
            "Chromium",
            (),
            {"launch_persistent_context": lambda self, *a, **kw: _FakeContext()},
        )()

    class _FakeSyncPW:
        def __enter__(self):
            return _FakePlaywright()

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr("media_studio.gen.flow_browser._get_sync_playwright", lambda: _FakeSyncPW)

    driver = FlowBrowserDriver(timeout_sec=180)
    with pytest.raises(ProviderUnavailable, match="UI error"):
        driver.generate_video(
            acct,
            "test video",
            model_name="veo-3.1-lite",
            duration=4.0,
            fps=30,
            resolution="1920x1080",
            seed=None,
        )


def test_cli_flow_account_login_interactive_wizard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    acc_path = tmp_path / "flow-accounts.json"
    monkeypatch.setenv("MEDIA_STUDIO_FLOW_ACCOUNTS_PATH", str(acc_path))

    logged: list[tuple[str, str, str]] = []

    def _fake_login(account_id: str, *, email: str = "", tier: str = "free", **_kw):
        logged.append((account_id, email, tier))
        prof = _make_profile(tmp_path / "profiles", account_id, valid=True)
        return FlowAccount(
            id=account_id,
            email=email,
            tier=tier,
            enabled=True,
            token="",
            profile_dir=str(prof),
        )

    monkeypatch.setattr("media_studio.cli.flow_wizard.login_flow_account", _fake_login)
    monkeypatch.setattr("media_studio.cli.gen.login_flow_account", _fake_login)

    answers = iter(["", "2", "main@gmail.com", "2", "flow-free-2", "1", "", "1"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(answers))

    rc = main(["gen", "flow-account", "--path", str(acc_path), "login"])
    assert rc == 0
    assert logged == [("flow-1", "main@gmail.com", "pro"), ("flow-free-2", "", "free")]
    out = capsys.readouterr().out
    assert "flow-1" in out
    assert "flow-free-2" in out


def test_arrow_key_selector_navigates_with_down_arrow_and_enter() -> None:
    from media_studio.cli.flow_wizard import select_option

    keys = iter(["\x1b[B", "\r"])
    chosen = select_option(
        "Select tier:",
        [("free", "Free tier"), ("pro", "Pro tier")],
        read_key=lambda: next(keys),
    )
    assert chosen == "pro"

    keys_wrap = iter(["\x1b[A", "\r"])
    chosen_wrap = select_option(
        "Select tier:",
        [("free", "Free tier"), ("pro", "Pro tier")],
        read_key=lambda: next(keys_wrap),
    )
    assert chosen_wrap == "pro"
