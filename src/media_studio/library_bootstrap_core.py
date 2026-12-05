"""Shared helpers for media_studio.library_bootstrap modules.

Purpose:
  Hold the BootstrapReport dataclass and the small, shared utilities used by the
  asset-category modules (``library_bootstrap_assets`` and
  ``library_bootstrap_audio``) so every module stays under 600 lines.

Data & Logic Flow:
  1. ``BootstrapReport`` accumulates per-category counts and the number of assets
     added/skipped during one bootstrap run.
  2. ``_sha256_of_file`` digests a staging file for idempotency keying.
  3. ``_existing_signatures`` reads (name, sha256) pairs already cataloged so reruns
     skip duplicates.
  4. ``_register`` copies a validated staging file into ``root / <type>`` and appends a
     catalog entry, skipping any (name, sha256) already present.
  5. ``_validate_wav`` and ``_write_wav_pc16_stereo`` guarantee PCM-16 48 kHz WAV output.

Key Components:
  - ``BootstrapReport``: counts per category plus ``added`` for idempotency checks.
  - ``_sha256_of_file``, ``_existing_signatures``, ``_register``: idempotent registration.
  - ``_validate_wav``, ``_write_wav_pc16_stereo``: WAV validation and writing.

"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from media_studio import library

LIBRARY_ROOT: Path = library.LIBRARY_ROOT

IMAGE = "image"
AUDIO = "audio"
PRESET = "preset"

SAMPLE_RATE = 48000
CHANNELS = 2
BITS = 16


@dataclass
class BootstrapReport:
    """Outcome of one bootstrap run."""

    svg_count: int = 0
    bgm_count: int = 0
    sfx_count: int = 0
    lut_count: int = 0
    added: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def _sha256_of_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _existing_signatures(root: Path) -> set[tuple[str, str]]:
    """Return (name, sha256) pairs already cataloged so reruns skip duplicates."""

    signatures: set[tuple[str, str]] = set()
    try:
        for entry in library.load_catalog(root):
            signatures.add((entry.name, entry.sha256))
    except Exception:
        pass
    return signatures


def _register(root, source, *, name, type, tags, signatures, report, license="CC0", source_url=""):
    """Register ``source`` unless its (name, sha256) is already cataloged."""

    digest = _sha256_of_file(source)
    key = (name, digest)
    if key in signatures:
        report.skipped += 1
        return
    try:
        library.register_asset(
            source,
            name=name,
            type=type,
            tags=tags,
            license=license,
            source_url=source_url,
            root=root,
        )
    except Exception as error:  # pragma: no cover - registration should not fail
        report.errors.append(f"{name}: {error}")
        return
    signatures.add(key)
    report.added += 1


def _validate_wav(path: Path) -> bool:
    """True when ``path`` is a PCM-16 48 kHz WAV readable by ffprobe."""

    import json
    import subprocess

    try:
        data = path.read_bytes()
        if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
            return False
    except OSError:
        return False
    try:
        completed = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_entries",
                "stream=codec_name,sample_rate,channels",
                str(path),
            ],
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            return False
        payload = json.loads(completed.stdout or "{}")
        streams = payload.get("streams") or []
        if not streams:
            return False
        stream = streams[0]
        return (
            stream.get("codec_name") == "pcm_s16le"
            and str(stream.get("sample_rate")) == "48000"
            and int(stream.get("channels", 0)) >= 1
        )
    except Exception:
        return False


def _write_wav_pc16_stereo(path: Path, samples: np.ndarray) -> None:
    """Write ``samples`` (frames x 2, float -1..1) as PCM-16 stereo 48 kHz WAV."""

    import struct

    interleaved = np.clip(samples, -1.0, 1.0)
    pcm = (interleaved * 32767.0).astype("<i2").tobytes()
    byte_rate = SAMPLE_RATE * CHANNELS * (BITS // 8)
    block_align = CHANNELS * (BITS // 8)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm),
        b"WAVE",
        b"fmt ",
        16,
        1,
        CHANNELS,
        SAMPLE_RATE,
        byte_rate,
        block_align,
        BITS,
        b"data",
        len(pcm),
    )
    path.write_bytes(header + pcm)
