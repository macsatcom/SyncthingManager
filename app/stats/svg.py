import time
from typing import Callable

from markupsafe import Markup, escape


def sparkline(segments, t0: float, t1: float, width: int = 320, height: int = 48,
              fmt: Callable[[float], str] = str, label: str = "") -> Markup:
    pts = [p for s in segments for p in s]
    vmin, vmax = (min(v for _, v in pts), max(v for _, v in pts)) if pts else (0.0, 0.0)
    pad, span_t = 3, (t1 - t0) or 1

    def xy(t, v):
        x = (t - t0) / span_t * width
        y = height / 2 if vmax == vmin else pad + (1 - (v - vmin) / (vmax - vmin)) * (height - 2 * pad)
        return f"{x:.1f}", f"{y:.1f}"

    parts = [f'<svg class="spark" viewBox="0 0 {width} {height}" preserveAspectRatio="none" role="img" '
             f'aria-label="{escape(label)}">']
    for seg in segments:
        parts.append('<polyline points="%s"/>' % " ".join(",".join(xy(t, v)) for t, v in seg))
    for t, v in pts:
        x, y = xy(t, v)
        when = time.strftime("%a %H:%M %Z", time.localtime(t))
        parts.append(f'<circle cx="{x}" cy="{y}" r="4"><title>{escape(fmt(v))} · {when}</title></circle>')
    parts.append("</svg>")
    return Markup("".join(parts))
