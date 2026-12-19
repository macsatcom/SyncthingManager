from app.stats.store import Sample

Point = tuple[float, float]


def gauge(samples: list[Sample], attr: str) -> list[Point]:
    return [(s.time, getattr(s, attr)) for s in samples if getattr(s, attr) is not None]


def rate(samples: list[Sample], attr: str) -> list[Point]:
    out = []
    for a, b in zip(samples, samples[1:]):
        va, vb = getattr(a, attr), getattr(b, attr)
        if va is None or vb is None or vb < va or b.time <= a.time:
            continue
        out.append((b.time, (vb - va) / (b.time - a.time)))
    return out


def downsample(points: list[Point], bucket_s: float) -> list[Point]:
    buckets: dict[float, list[float]] = {}
    for t, v in points:
        buckets.setdefault(t - t % bucket_s, []).append(v)
    return [(k, sum(vs) / len(vs)) for k, vs in sorted(buckets.items())]


def split_gaps(points: list[Point], max_gap: float) -> list[list[Point]]:
    segs: list[list[Point]] = []
    for p in points:
        if segs and p[0] - segs[-1][-1][0] <= max_gap:
            segs[-1].append(p)
        else:
            segs.append([p])
    return segs
