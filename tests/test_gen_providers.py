"""Tests for generative provider adapters with mocked HTTP / SDK transports."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_studio.gen.base import ProviderQuotaError, ProviderUnavailable
from media_studio.gen.providers.huggingface import HuggingFaceProvider
from media_studio.gen.providers.keyless import KeylessProvider
from media_studio.gen.providers.plugins import (
    FalProvider,
    KlingProvider,
    ReplicateProvider,
    SeedanceProvider,
)

FAKE_IMAGE_BYTES = b"fake-image-payload"
FAKE_KEY = "fake-key-1234567890abcdef"


class FakeHfResponse:
    def __init__(self, status_code: int, content: bytes = FAKE_IMAGE_BYTES, headers=None):
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}


def test_huggingface_available_with_key_and_not_without(monkeypatch) -> None:
    monkeypatch.setattr(
        "media_studio.gen.providers.huggingface.key_for",
        lambda name: FAKE_KEY if name == "HF_TOKEN" else None,
    )
    assert HuggingFaceProvider().available() is True
    monkeypatch.setattr("media_studio.gen.providers.huggingface.key_for", lambda name: None)
    assert HuggingFaceProvider().available() is False


def test_huggingface_generates_image_only() -> None:
    provider = HuggingFaceProvider(api_key=FAKE_KEY)
    assert provider.generates("image") is True
    assert provider.generates("video") is False


def test_huggingface_image_posts_prompt_and_writes_bytes(monkeypatch, tmp_path) -> None:
    captured: dict = {}

    def fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["json"] = json
        assert "Bearer" in headers.get("Authorization", "")
        return FakeHfResponse(200)

    monkeypatch.setattr("media_studio.gen.providers.huggingface.httpx.post", fake_post)
    provider = HuggingFaceProvider(api_key=FAKE_KEY)
    output = tmp_path / "out.png"
    result = provider.generate_image(
        "a red apple", output=output, size="512x512", seed=3, references=[]
    )

    assert output.read_bytes() == FAKE_IMAGE_BYTES
    assert result.model == "stabilityai/stable-diffusion-xl-base-1.0"
    assert result.seed == 3
    assert captured["json"]["inputs"] == "a red apple"


def test_huggingface_429_raises_provider_quota_error(monkeypatch) -> None:
    def fake_post(url, headers, json, timeout):
        return FakeHfResponse(429, headers={"Retry-After": "30"})

    monkeypatch.setattr("media_studio.gen.providers.huggingface.httpx.post", fake_post)
    provider = HuggingFaceProvider(api_key=FAKE_KEY)
    with pytest.raises(ProviderQuotaError) as exc_info:
        provider.generate_image(
            "prompt", output=Path("/tmp/x.png"), size="512x512", seed=None, references=[]
        )
    assert exc_info.value.retry_after == 30


class FakeKeylessResponse:
    def __init__(self, status_code: int, content: bytes = FAKE_IMAGE_BYTES):
        self.status_code = status_code
        self.content = content


def test_keyless_is_always_available_without_key() -> None:
    assert KeylessProvider().available() is True
    assert KeylessProvider().generates("image") is True
    assert KeylessProvider().generates("video") is False


def test_keyless_image_gets_pollinations_url(monkeypatch, tmp_path) -> None:
    captured: dict = {}

    def fake_get(url, timeout):
        captured["url"] = url
        return FakeKeylessResponse(200)

    monkeypatch.setattr("media_studio.gen.providers.keyless.httpx.get", fake_get)
    provider = KeylessProvider()
    output = tmp_path / "out.png"
    result = provider.generate_image(
        "sunset over mountains", output=output, size="800x600", seed=9, references=[]
    )

    assert output.read_bytes() == FAKE_IMAGE_BYTES
    assert result.model == "pollinations"
    assert result.seed == 9
    assert "pollinations.ai/prompt/" in captured["url"]
    assert "width=800" in captured["url"] and "height=600" in captured["url"]
    assert "seed=9" in captured["url"]


def test_keyless_requests_native_resolution_for_1080x1920(monkeypatch, tmp_path) -> None:
    """Keyless must request width/height matching the target aspect's native resolution."""
    captured: dict = {}

    def fake_get(url, timeout):
        captured["url"] = url
        return FakeKeylessResponse(200)

    monkeypatch.setattr("media_studio.gen.providers.keyless.httpx.get", fake_get)
    provider = KeylessProvider()
    output = tmp_path / "out.png"
    provider.generate_image(
        "sunset over mountains", output=output, size="1080x1920", seed=9, references=[]
    )

    assert "width=1080" in captured["url"] and "height=1920" in captured["url"]


def test_plugins_are_unavailable_without_key(monkeypatch) -> None:
    for provider in (FalProvider(), ReplicateProvider(), KlingProvider(), SeedanceProvider()):
        assert provider.available() is False
        with pytest.raises(ProviderUnavailable):
            provider.generate_image(
                "prompt", output=Path("/tmp/x.png"), size="512x512", seed=None, references=[]
            )
        with pytest.raises(ProviderUnavailable):
            provider.generate_video(
                "prompt",
                output=Path("/tmp/x.mp4"),
                duration=5.0,
                fps=30,
                resolution="1920x1080",
                seed=None,
            )


def test_plugins_available_with_key(monkeypatch) -> None:
    monkeypatch.setattr("media_studio.gen.providers.plugins.key_for", lambda name: FAKE_KEY)
    assert FalProvider().available() is True
    assert ReplicateProvider().available() is True
    assert KlingProvider().available() is True
    assert SeedanceProvider().available() is True
    assert FalProvider().generates("image") and FalProvider().generates("video")
    assert KlingProvider().generates("video") and not KlingProvider().generates("image")
