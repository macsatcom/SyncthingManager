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


STALE_S = 900


def card_line(samples, now: float | None = None) -> str | None:
    if not samples or (now is not None and now - samples[-1].time > STALE_S):
        return None
    b = samples[-1]
    parts = [mib(b.rss_mib)] if b.rss_mib is not None else []
    recent = [x for x in samples if b.time - x.time <= STALE_S]
    rin, rout = rate(recent, "in_bytes"), rate(recent, "out_bytes")
    if rin and rout:
        parts.append(f"↓{per_s(rin[-1][1])} ↑{per_s(rout[-1][1])}")
    if b.global_bytes is not None:
        parts.append(size(b.global_bytes))
    return " · ".join(parts) or None
