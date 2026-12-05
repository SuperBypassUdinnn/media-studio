"""Legacy media-studio pipelines isolated from the active Promo v2 path.

Purpose:
    Groups legacy MLT/Kdenlive timeline builders and Promo v1 rendering helpers
    while preserving backward-compatible re-exports on top-level modules.

Data & Logic Flow:
    Top-level ``mlt`` and ``promo`` modules re-export symbols from ``legacy``.

Key Components:
    - ``legacy.mlt``: Modularized MLT / Kdenlive XML builders.
    - ``legacy.promo_v1``: Legacy Promo v1 clip rendering & composition.
"""
