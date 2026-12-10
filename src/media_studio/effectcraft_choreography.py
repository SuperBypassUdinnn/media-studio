"""Native EffectCraft Bezier easing and choreographed segment sampling.

Purpose:
    Eases sampled property keyframes into native EffectCraft Bezier commands
    (``keys.select`` + ``keys.interpolation`` + ``keys.setEase``) and provides
    the smooth ``speed_ramp`` S-curve used across promo beats.

Data & Logic Flow:
    Easing spec (linear / spring / expo / speed_ramp) -> sampled keyframes ->
    Bezier interpolation conversion with per-endpoint speed & influence.

Key Components:
    - ``_ease_progress``
    - ``_ease_endpoints``
    - ``_emit_segment_samples``
"""

from __future__ import annotations

from typing import Any

from media_studio import effectcraft_3d


def _ease_progress(u: float, ease: str) -> float:
    """Ease a normalized progress ``u`` in ``[0, 1]`` by named easing curve."""

    u = max(0.0, min(1.0, float(u)))
    if ease == "linear":
        return u
    if ease == "expo_out":
        return 1.0 if u >= 1.0 else 1.0 - pow(2.0, -10.0 * u)
    if ease == "expo_in":
        return 0.0 if u <= 0.0 else pow(2.0, 10.0 * (u - 1.0))
    if ease in ("expo_in_out", "speed_ramp"):
        if u <= 0.0:
            return 0.0
        if u >= 1.0:
            return 1.0
        if ease == "speed_ramp":
            # Smooth symmetric S-curve preserving continuous mid-beat velocity.
            return 6.0 * u**5 - 15.0 * u**4 + 10.0 * u**3
        if u < 0.5:
            return pow(2.0, 20.0 * u - 10.0) / 2.0
        return (2.0 - pow(2.0, -20.0 * u + 10.0)) / 2.0
    # Smooth cubic ease in-out fallback
    return 3.0 * u * u - 2.0 * u * u * u


def _ease_endpoints(ease: str) -> list[tuple[str, float, int]]:
    """Return ``(side, speed, influence)`` endpoint easing for a Bezier segment.

    In EffectCraft, ``side="out"`` belongs to the segment start key (``t0``) and
    ``side="in"`` belongs to the segment end key (``t1``). Thus ``expo_out``
    decelerates smoothly into ``t1`` (``in`` at ``t1``), ``expo_in`` departs
    gently out of ``t0`` (``out`` at ``t0``), and ``speed_ramp`` / ``expo_in_out``
    ease both interior handles.
    """

    if ease == "expo_out":
        return [("in", 55.0, 82)]
    if ease == "expo_in":
        return [("out", 55.0, 82)]
    if ease == "speed_ramp":
        return [("out", 25.0, 65), ("in", 25.0, 65)]
    if ease == "expo_in_out":
        return [("out", 55.0, 82), ("in", 55.0, 82)]
    return []


def _emit_segment_samples(
    layer_name: str,
    prop_path: str,
    start_v: Any,
    end_v: Any,
    *,
    t0: float,
    t1: float,
    ease: str,
    fps: float,
    damping: float = 13.0,
    stiffness: float = 190.0,
    multi_segment: bool = False,
) -> list[dict[str, Any]]:
    """Emit sampled keyframes for one segment, then convert to native Bezier.

    Spring segments emit ``sample_spring_3d`` samples as ``prop.addKey`` only.
    Linear segments emit two endpoint keys. Every other (non-linear, non-spring)
    eased segment emits sampled keys followed by ``keys.select``,
    ``keys.interpolation`` (``bezier`` or ``continuousBezier``) and per-endpoint
    ``keys.setEase`` commands.
    """

    cmds: list[dict[str, Any]] = []
    seg_dur = max(0.05, t1 - t0)
    is_list = isinstance(start_v, (list, tuple))
    s_list = [float(x) for x in start_v] if is_list else [float(start_v)]
    e_list = [float(x) for x in end_v] if is_list else [float(end_v)]

    if ease == "spring":
        samples = effectcraft_3d.sample_spring_3d(
            s_list,
            e_list,
            duration=seg_dur,
            fps=min(fps, 30.0),
            damping=damping,
            stiffness=stiffness,
        )
        for sample in samples:
            val = sample["v"] if is_list else sample["v"][0]
            cmds.append(
                {
                    "id": "prop.addKey",
                    "params": {
                        "layer": layer_name,
                        "path": prop_path,
                        "time": round(t0 + float(sample["t"]), 4),
                        "value": val,
                    },
                }
            )
        return cmds

    if ease == "linear":
        cmds.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": layer_name,
                    "path": prop_path,
                    "time": round(t0, 4),
                    "value": start_v,
                },
            }
        )
        cmds.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": layer_name,
                    "path": prop_path,
                    "time": round(t1, 4),
                    "value": end_v,
                },
            }
        )
        return cmds

    steps = max(4, min(24, round(seg_dur * min(fps, 24.0))))
    keys_times: list[float] = []
    for step in range(steps + 1):
        u = step / steps
        e = _ease_progress(u, ease)
        interp = [round(sv + (ev - sv) * e, 4) for sv, ev in zip(s_list, e_list, strict=True)]
        t = round(t0 + seg_dur * u, 4)
        cmds.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": layer_name,
                    "path": prop_path,
                    "time": t,
                    "value": interp if is_list else interp[0],
                },
            }
        )
        keys_times.append(t)

    # Native Bezier emission: select the just-emitted keyframes, switch them to
    # Bezier (or continuous-Bezier for multi-segment paths) interpolation, then
    # configure per-endpoint easing (speed + influence).
    cmds.append(
        {
            "id": "keys.select",
            "params": {
                "keys": [
                    {"layer": layer_name, "path": prop_path, "time": time} for time in keys_times
                ],
            },
        }
    )
    cmds.append(
        {
            "id": "keys.interpolation",
            "params": {
                "interpolation": "continuousBezier" if multi_segment else "bezier",
            },
        }
    )
    for side, speed, influence in _ease_endpoints(ease):
        cmds.append(
            {
                "id": "keys.setEase",
                "params": {
                    "layer": layer_name,
                    "path": prop_path,
                    "time": keys_times[0] if side == "out" else keys_times[-1],
                    "side": side,
                    "speed": speed,
                    "influence": influence,
                },
            }
        )
    return cmds
