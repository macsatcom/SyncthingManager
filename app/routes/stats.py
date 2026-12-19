import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.routes.instances import templates
from app.stats.fmt import mib, per_s, size
from app.stats.series import downsample, gauge, rate, split_gaps
from app.stats.svg import sparkline

router = APIRouter()
RANGES = {"24h": (86400, None, 900), "7d": (604800, 3600, 7200)}


@router.get("/i/{iid}/stats", response_class=HTMLResponse)
def stats(request: Request, iid: int, range: str = "24h"):
    if request.app.state.store.get(iid) is None:
        raise HTTPException(404)
    rng = range if range in RANGES else "24h"
    span, bucket, max_gap = RANGES[rng]
    now = time.time()
    st = request.app.state.stats
    samples = st.samples(iid, now - span)
    rows = []
    if len(samples) >= 2:
        def graph(points, fmt, label):
            if bucket:
                points = downsample(points, bucket)
            return sparkline(split_gaps(points, max_gap), now - span, now, fmt=fmt, label=label)

        mem, rin, rout = gauge(samples, "rss_mib"), rate(samples, "in_bytes"), rate(samples, "out_bytes")
        glob, need = gauge(samples, "global_bytes"), gauge(samples, "need_bytes")
        last = lambda pts, fmt: fmt(pts[-1][1]) if pts else "–"
        rows = [
            ("Syncthing memory", last(mem, mib), [graph(mem, mib, "Syncthing memory")]),
            ("Traffic in / out", f"{last(rin, per_s)} / {last(rout, per_s)}",
             [graph(rin, per_s, "Traffic in"), graph(rout, per_s, "Traffic out")]),
            ("Data synced", last(glob, size), [graph(glob, size, "Data synced")]),
            ("Still to sync", last(need, size), [graph(need, size, "Still to sync")]),
        ]
    info = st.get_info(iid)
    return templates.TemplateResponse(request, "_stats.html", {
        "iid": iid, "range": rng, "ranges": list(RANGES), "rows": rows, "info": info,
        "ram": size((info.memory_mib or 0) * 1048576) if info else None})
