"""Compatibility module for replay focus diagnostics. No window manipulation."""

from __future__ import annotations


def audit_focus(meter, desktop):
    data = meter.summary()
    status = desktop.summary()
    data.update(
        observed_tksoft_focus=data["tksoft_observed_foreground"],
        input_separate=status["input_separate"],
        desktop_mode=status["mode"],
        sample_valid=data["verified_input_desktop"],
    )
    return data


def session_focus(launch, events):
    start = launch.get("startup", {})
    obs = [launch.get("startup_observation", {})] + [e.get("interaction", {}) for e in events]
    valid = bool(events) and all(o.get("verified_input_desktop") for o in obs)
    hits = any(o.get("tksoft_observed_foreground") for o in obs)
    return dict(
        sends_desktop_input=False,
        uses_installed_TKSoft=True,
        requires_interactive_windows_session=True,
        startup=start,
        focus_observed=True if hits else False if valid else None,
        steps_observed_in_foreground=[
            e["number"] for e in events if e.get("interaction", {}).get("observed_tksoft_focus")
        ],
        desktop_mode="private_win32_desktop",
        input_separate=bool(start.get("input_separate")),
        input_observations=sum(o.get("samples", 0) for o in obs),
        observations_valid=valid,
        note="使用本登录会话内单独的非输入桌面。程序不切换输入桌面，不发送全局键鼠。监测只反映实际采样时段。",
    )
