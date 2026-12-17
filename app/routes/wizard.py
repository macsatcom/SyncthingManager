import hashlib
import json
import re
import secrets
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.mesh import build_mesh
from app.routes.config_edit import FOLDER_TYPES, FormError, _defaults
from app.routes.instances import templates
from app.st_client import SyncthingError
from app.state import InstanceState
from app.wizard import Participant, build_plan, execute, suggest_path

router = APIRouter()
_ALNUM = "abcdefghijklmnopqrstuvwxyz234567"


def random_folder_id() -> str:
    r = "".join(secrets.choice(_ALNUM) for _ in range(10))
    return f"{r[:5]}-{r[5:]}"


def _mesh(request: Request) -> dict:
    states = {iid: l.state for iid, l in request.app.state.listeners.items()}
    return build_mesh(states, request.app.state.store.list())


@router.get("/wizard", response_class=HTMLResponse)
async def wizard(request: Request, label: str = "", folder_id: str = ""):
    nodes = _mesh(request)["nodes"]
    rows = []
    for n in nodes:
        row = dict(n, path="", ftype="sendreceive")
        if n["managed"]:
            l = request.app.state.listeners[n["instance_id"]]
            defaults = await _defaults(l.client, "folder")
            row["path"] = suggest_path(request.app.state.store.get(n["instance_id"]), defaults, label)
            row["ftype"] = defaults.get("type") or "sendreceive"
        rows.append(row)
    return templates.TemplateResponse(request, "wizard.html", {
        "active": "wizard", "rows": rows, "label": label, "folder_id": folder_id or random_folder_id(), "types": FOLDER_TYPES,
    })


@router.get("/wizard/browse", response_class=HTMLResponse)
async def browse(request: Request, instance_id: int, current: str = ""):
    l = request.app.state.listeners.get(instance_id)
    if not l:
        raise HTTPException(404, "No such instance")
    try:
        items = await l.client.get("/rest/system/browse", current=current) or []
    except SyncthingError:
        items = []
    return templates.TemplateResponse(request, "wizard_browse.html", {"items": items})


def _err(request: Request, msg: str, status: int):
    return templates.TemplateResponse(request, "wizard_result.html", {"error": msg, "steps": [], "warnings": [], "mode": "error"},
                                      status_code=status)


async def _plan(request: Request, form):
    fid = (form.get("folder_id") or "").strip()
    label = (form.get("label") or "").strip() or fid
    if not fid or re.search(r"\s", fid):
        raise FormError("Folder ID is required and must not contain whitespace.")
    if "/" in fid:
        raise FormError("Folder ID must not contain '/'.")
    ids = list(dict.fromkeys(form.getlist("participants")))
    if len(ids) < 2:
        raise FormError("Select at least two participants.")
    mesh = {n["device_id"]: n for n in _mesh(request)["nodes"]}
    parts = []
    for d in ids:
        n = mesh.get(d)
        if not n:
            raise FormError(f"Unknown device {d}.")
        if not n["managed"]:
            parts.append(Participant(None, d, None, "sendreceive"))
            continue
        if not n["online"]:
            raise FormError(f"Instance '{n['name']}' is offline.")
        path = (form.get(f"path__{d}") or "").strip()
        if not path:
            raise FormError(f"Path is required for '{n['name']}'.")
        ftype = form.get(f"type__{d}") or "sendreceive"
        if ftype not in FOLDER_TYPES:
            raise FormError(f"Unknown folder type '{ftype}'.")
        parts.append(Participant(n["instance_id"], d, path, ftype))
    if not any(p.instance_id is not None for p in parts):
        raise FormError("At least one participant must be a managed instance.")
    states, defaults = {}, {}
    for p in parts:
        if p.instance_id is None:
            continue
        l = request.app.state.listeners[p.instance_id]
        cfg = await l.client.get("/rest/config")
        states[p.instance_id] = InstanceState(online=True, my_id=l.state.my_id, config=cfg or {})
        defaults[p.instance_id] = {"folder": await _defaults(l.client, "folder"), "device": await _defaults(l.client, "device")}
    steps, warnings = build_plan(fid, label, parts, states, request.app.state.store.list(), defaults)
    return steps, warnings


def fingerprint(steps) -> str:
    data = [[s.instance_id, s.action, s.payload, s.status] for s in steps]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _store(request: Request, pid: str, steps) -> None:
    plans = request.app.state.wizard_plans
    plans[pid] = steps
    while len(plans) > 50:
        plans.pop(next(iter(plans)))


def _clients(request: Request) -> dict:
    return {iid: l.client for iid, l in request.app.state.listeners.items()}


def _view(request: Request, steps, warnings, mode, pid=None, notice=None):
    names = {i.id: i.name for i in request.app.state.store.list()}
    return templates.TemplateResponse(request, "wizard_result.html", {
        "steps": steps, "warnings": warnings, "mode": mode, "pid": pid, "names": names, "error": None,
        "notice": notice, "fp": fingerprint(steps),
        "failed": any(s.status == "failed" for s in steps),
    })


async def _guard(request: Request, go):
    try:
        return await go()
    except (FormError, ValueError) as e:
        return _err(request, str(e), 422)
    except SyncthingError as e:
        return _err(request, f"{e.kind}: {e}", 502)


@router.post("/wizard/preview", response_class=HTMLResponse)
async def preview(request: Request):
    form = await request.form()

    async def go():
        steps, warnings = await _plan(request, form)
        pid = str(uuid.uuid4())
        _store(request, pid, steps)
        return _view(request, steps, warnings, "preview", pid)
    return await _guard(request, go)


@router.post("/wizard/apply", response_class=HTMLResponse)
async def apply(request: Request):
    form = await request.form()

    async def go():
        steps, warnings = await _plan(request, form)
        if form.get("fingerprint") != fingerprint(steps):
            pid = str(uuid.uuid4())
            _store(request, pid, steps)
            return _view(request, steps, warnings, "preview", pid,
                         notice="Configuration changed since preview — please review again.")
        pid = form.get("plan_id")
        if pid not in request.app.state.wizard_plans:
            pid = str(uuid.uuid4())
        _store(request, pid, steps)
        await execute(steps, _clients(request))
        return _view(request, steps, warnings, "result", pid)
    return await _guard(request, go)


@router.post("/wizard/retry/{pid}", response_class=HTMLResponse)
async def retry(request: Request, pid: str):
    steps = request.app.state.wizard_plans.get(pid)
    if steps is None:
        return _err(request, "Unknown or expired plan.", 404)
    await execute(steps, _clients(request))
    return _view(request, steps, [], "result", pid)
