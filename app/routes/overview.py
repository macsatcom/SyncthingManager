from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.issues import collect_issues, count_issues
from app.mesh import build_mesh
from app.routes.instances import templates
from app.st_client import SyncthingError

router = APIRouter()


def _human(n) -> str:
    if not n:
        return ""
    n = float(n)
    for u in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or u == "TiB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


templates.env.filters["human_bytes"] = _human


def _mesh(request: Request):
    app = request.app
    states = {iid: l.state for iid, l in app.state.listeners.items()}
    return build_mesh(states, app.state.store.list())


def _cards(request: Request, error: str | None = None):
    rows = []
    for i in request.app.state.store.list():
        l = request.app.state.listeners.get(i.id)
        rows.append({"inst": i, "st": l.state if l else None})
    insts = request.app.state.store.list()
    states = {iid: l.state for iid, l in request.app.state.listeners.items()}
    issues = collect_issues(insts, states)
    counts = {i.id: count_issues([x for x in issues if x.instance_id == i.id]) for i in insts}
    return templates.TemplateResponse(request, "overview_instances.html", {"rows": rows, "error": error, "counts": counts})


@router.get("/", response_class=HTMLResponse)
def overview(request: Request):
    return templates.TemplateResponse(request, "overview.html", {"active": "overview"})


@router.get("/overview/instances", response_class=HTMLResponse)
def instances_fragment(request: Request):
    return _cards(request)


@router.get("/overview/folders", response_class=HTMLResponse)
def folders_fragment(request: Request):
    m = _mesh(request)
    nodes = m["nodes"]
    rows = []
    for f in m["folders"]:
        mem = {x["device_id"]: x for x in f["members"]}
        rows.append({"folder": f, "cells": [mem.get(n["device_id"]) for n in nodes]})
    return templates.TemplateResponse(request, "overview_folders.html", {"nodes": nodes, "rows": rows})


@router.get("/overview/mesh.json")
def mesh_json(request: Request):
    m = _mesh(request)
    return {"nodes": m["nodes"], "edges": m["edges"]}


@router.post("/instances/{iid}/restart", response_class=HTMLResponse)
async def restart(request: Request, iid: int):
    l = request.app.state.listeners.get(iid)
    if not l:
        raise HTTPException(404, "No such instance")
    err = None
    try:
        await l.client.post("/rest/system/restart")
    except SyncthingError as e:
        err = f"Restart failed: {e}"
    return _cards(request, err)
