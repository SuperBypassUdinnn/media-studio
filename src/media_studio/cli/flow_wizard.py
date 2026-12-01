"""Interactive terminal wizard with arrow-key selection for Google Flow onboarding.

Purpose:
    Provides an OpenCode-style interactive arrow-key selector (``Up``/``Down`` +
    ``Enter``) for choosing account tier and onboarding flow without extra TUI
    dependencies, with clean numbered-input fallback on non-TTY streams.

Data & Logic Flow:
    ``interactive_flow_login`` -> displays existing accounts -> prompts account ID,
    arrow-selects tier (``free`` / ``pro``), prompts email -> invokes
    ``login_flow_account`` -> arrow-selects Finish vs Add Another.

Key Components:
    - ``select_option``
    - ``interactive_flow_login``
"""

from __future__ import annotations

import sys
import termios
import tty
from collections.abc import Callable
from pathlib import Path

from media_studio.gen.flow_browser import FLOW_APP_URL, login_flow_account
from media_studio.gen.flow_quota import FlowAccount, FlowAccountManager


def _read_single_key() -> str:
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            seq = sys.stdin.read(2)
            return ch + seq
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def select_option(
    title: str,
    options: list[tuple[str, str]],
    *,
    default: int = 0,
    read_key: Callable[[], str] | None = None,
) -> str:
    """Select an option using Up/Down arrow keys and Enter (falls back on non-TTY)."""

    if not options:
        raise ValueError("options must not be empty")

    is_tty = read_key is not None or (
        hasattr(sys.stdin, "isatty") and sys.stdin.isatty() and sys.stdout.isatty()
    )
    if not is_tty:
        print(title)
        for idx, (val, desc) in enumerate(options, start=1):
            marker = "*" if idx - 1 == default else " "
            print(f"  {marker} {idx}) {val} — {desc}")
        while True:
            raw = input(f"Select [1-{len(options)}] ({default + 1}): ").strip().lower()
            if not raw:
                return options[default][0]
            if raw.isdigit() and 1 <= int(raw) <= len(options):
                return options[int(raw) - 1][0]
            for val, _desc in options:
                if raw == val.lower():
                    return val
            print(f"Please choose 1-{len(options)}.")

    reader = read_key or _read_single_key
    idx = max(0, min(default, len(options) - 1))
    use_ansi = read_key is None

    def _render(first: bool = False) -> None:
        if use_ansi and not first:
            sys.stdout.write(f"\x1b[{len(options)}A\x1b[J")
        for i, (val, desc) in enumerate(options):
            pointer = ">" if i == idx else " "
            prefix = f"  {pointer} {val:6s}  {desc}"
            if use_ansi and i == idx:
                sys.stdout.write(f"\x1b[1;36m{prefix}\x1b[0m\n")
            else:
                sys.stdout.write(f"{prefix}\n")
        sys.stdout.flush()

    print(f"{title} (use Up/Down arrows, Enter to confirm)")
    _render(first=True)
    while True:
        key = reader()
        if key in ("\x1b[A", "k", "K"):
            idx = (idx - 1) % len(options)
            _render()
        elif key in ("\x1b[B", "j", "J"):
            idx = (idx + 1) % len(options)
            _render()
        elif key in ("\r", "\n"):
            return options[idx][0]
        elif key in ("\x03", "q", "Q"):
            raise KeyboardInterrupt


def _next_suggested_id(existing_ids: set[str]) -> str:
    idx = 1
    while f"flow-{idx}" in existing_ids:
        idx += 1
    return f"flow-{idx}"


def interactive_flow_login(
    *,
    accounts_path: Path | str | None = None,
    timeout_sec: int = 300,
    login_fn=None,
) -> list[FlowAccount]:
    """Run an interactive wizard with arrow-key tier selection for Google Flow."""

    runner = login_fn or login_flow_account
    manager = FlowAccountManager(accounts_path=accounts_path)
    logged_in: list[FlowAccount] = []

    while True:
        existing = manager.raw_entries()
        existing_ids = {str(e.get("id", "")) for e in existing if e.get("id")}
        if existing:
            print("Configured Google Flow accounts:")
            for pos, entry in enumerate(existing, start=1):
                print(
                    f"  {pos}. {entry.get('id')} ({entry.get('tier', 'free')}, "
                    f"{entry.get('email') or 'no-email'})"
                )

        suggested = _next_suggested_id(existing_ids)
        try:
            raw_id = input(f"Account ID [{suggested}]: ").strip()
            account_id = raw_id or suggested
            tier = select_option(
                "Select account tier:",
                [
                    ("free", "Free tier (60 daily credits)"),
                    ("pro", "Pro tier (60 daily + 1,000 monthly bank)"),
                ],
                default=0,
            )
            email = input("Email label (optional): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled.")
            break

        print(f"Opening Chromium for '{account_id}' ({tier}) -> {FLOW_APP_URL}")
        print("Complete Google sign-in in the browser window; it will close automatically.")
        acct = runner(
            account_id,
            email=email,
            tier=tier,
            accounts_path=accounts_path,
            timeout_sec=timeout_sec,
        )
        logged_in.append(acct)
        print(f"flow-account: logged in {acct.id} ({acct.tier}) -> {acct.profile_dir}")

        try:
            next_action = select_option(
                "Next step:",
                [
                    ("done", "Finish and save"),
                    ("add", "Add another Google Flow account"),
                ],
                default=0,
            )
        except (EOFError, KeyboardInterrupt):
            break
        if next_action != "add":
            break

    return logged_in
