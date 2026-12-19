"""Live performance benchmark command `pokepet bench` (#64)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from .ipc import send_ipc


def _read_proc_cpu_ticks(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        # Fields after closing ')' of comm
        after = stat.rsplit(")", 1)[1].split()
        utime = int(after[11])
        stime = int(after[12])
        return utime + stime
    except Exception:
        return None


def _read_proc_rss_mb(pid: int) -> float | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                return kb / 1024.0
    except Exception:
        pass
    return None


def measure_running_instance(duration_s: float = 5.0) -> dict[str, Any] | None:
    """Measure CPU %, RAM RSS, queue_draw_area/s, and cached surfaces on a running engine."""
    m0 = send_ipc({"cmd": "metrics"}, timeout=1.0)
    if not m0 or not m0.get("ok"):
        return None

    pid = int(m0["pid"])
    clk_tck = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    t0 = time.monotonic()
    cpu0 = _read_proc_cpu_ticks(pid)
    rss_samples: list[float] = []
    first_rss = _read_proc_rss_mb(pid)
    if first_rss is not None:
        rss_samples.append(first_rss)

    # Sample RSS periodically over duration_s without busy-waiting
    step = 0.5
    elapsed = 0.0
    while elapsed < duration_s:
        rem = min(step, duration_s - elapsed)
        if rem > 0:
            time.sleep(rem)
        elapsed = time.monotonic() - t0
        rss = _read_proc_rss_mb(pid)
        if rss is not None:
            rss_samples.append(rss)

    t1 = time.monotonic()
    cpu1 = _read_proc_cpu_ticks(pid)
    m1 = send_ipc({"cmd": "metrics"}, timeout=1.0)
    if not m1 or not m1.get("ok"):
        return None

    dt = max(0.01, t1 - t0)
    cpu_pct = 0.0
    if cpu0 is not None and cpu1 is not None:
        cpu_secs = max(0, cpu1 - cpu0) / float(clk_tck)
        cpu_pct = (cpu_secs / dt) * 100.0

    redraw_delta = max(0, int(m1["redraw_area_calls"]) - int(m0["redraw_area_calls"]))
    redraws_per_sec = redraw_delta / dt
    rss_avg = sum(rss_samples) / len(rss_samples) if rss_samples else 0.0
    rss_peak = max(rss_samples) if rss_samples else 0.0

    return {
        "pid": pid,
        "duration_s": round(dt, 2),
        "cpu_pct": round(cpu_pct, 2),
        "rss_mb": round(rss_avg, 2),
        "rss_peak_mb": round(rss_peak, 2),
        "redraw_areas_per_s": round(redraws_per_sec, 1),
        "cached_surfaces": int(m1["cached_surfaces"]),
        "cached_packs": int(m1["cached_packs"]),
        "active_pets": int(m1["active_pets"]),
        "windows": int(m1["windows"]),
    }
