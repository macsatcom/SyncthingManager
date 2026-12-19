from app.stats.series import rate


def _human(n) -> str:
    if not n:
        return ""
    n = float(n)
    for u in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or u == "TiB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def size(v) -> str:
    return _human(v) or "0 B"


def per_s(v) -> str:
    return size(v) + "/s"


def mib(v) -> str:
    return f"{v:.0f} MiB"


def card_line(samples) -> str | None:
    if not samples:
        return None
    b = samples[-1]
    parts = [mib(b.rss_mib)] if b.rss_mib is not None else []
    rin, rout = rate(samples, "in_bytes"), rate(samples, "out_bytes")
    if rin and rout:
        parts.append(f"↓{per_s(rin[-1][1])} ↑{per_s(rout[-1][1])}")
    if b.global_bytes is not None:
        parts.append(size(b.global_bytes))
    return " · ".join(parts) or None
