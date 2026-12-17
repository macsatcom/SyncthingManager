import hashlib
import json
import copy
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.diff import diff
from app.issues import collect_issues, count_issues
from app.routes.instances import templates
from app.st_client import SyncthingError

router = APIRouter()

FOLDER_COVERED = {"id", "label", "path", "type", "paused", "devices", "versioning"}
DEVICE_COVERED = {"deviceID", "name", "addresses", "compression", "introducer", "autoAcceptFolders", "paused",
                  "maxSendKbps", "maxRecvKbps"}
FOLDER_TYPES = ["sendreceive", "sendonly", "receiveonly", "receiveencrypted"]
VERSIONING_TYPES = ["", "simple", "trashcan", "staggered", "external"]
COMPRESSION = ["metadata", "always", "never"]


class FormError(Exception):
    pass


def _listener(request: Request, iid: int):
    l = request.app.state.listeners.get(iid)
    if not l or not request.app.state.store.get(iid):
        raise HTTPException(404, "No such instance")
    return l


def _lines(s: str) -> list[str]:
    return [x.strip() for x in (s or "").splitlines() if x.strip()]


def _raw_lines(s: str) -> list[str]:
    lines = (s or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _int(form, key: str, default):
    v = (form.get(key) or "").strip()
    if v == "":
        return default
    try:
        return int(v)
    except ValueError:
        raise FormError(f"{key}: '{v}' is not an integer")


def _scalar(v) -> bool:
    return isinstance(v, (str, int, float, bool))


def _advanced(obj: dict, covered: set, defaults: dict, skip=()) -> list[dict]:
    out = []
    for k, v in obj.items():
        if k in covered or k in skip or not _scalar(v):
            continue
        d = defaults.get(k)
        out.append({"name": k, "kind": "bool" if isinstance(v, bool) else "number" if isinstance(v, (int, float)) else "text",
                    "value": v, "changed": k in defaults and d != v, "default": d})
    return out


def _apply_advanced(new: dict, form, covered: set) -> None:
    for k in form.getlist("_adv"):
        if k in covered or k not in new or not _scalar(new[k]):
            continue
        old = new[k]
        if isinstance(old, bool):
            new[k] = f"adv__{k}" in form
            continue
        raw = form.get(f"adv__{k}")
        if raw is None:
            continue
        try:
            if isinstance(old, int):
                new[k] = int(raw)
            elif isinstance(old, float):
                new[k] = float(raw)
            else:
                new[k] = raw
        except ValueError:
            raise FormError(f"{k}: '{raw}' is not a number")


def apply_folder_form(old: dict, form, my_id: str | None) -> dict:
    new = copy.deepcopy(old)
    for k in ("label", "path", "type"):
        if k in form:
            new[k] = form[k]
    new["paused"] = "paused" in form
    wanted = form.getlist("devices")
    offered = set(form.getlist("share_candidates"))
    existing = {d["deviceID"] for d in old.get("devices", [])}
    devs = [d for d in old.get("devices", []) if d["deviceID"] not in offered or d["deviceID"] in wanted]
    devs += [{"deviceID": i} for i in dict.fromkeys(wanted) if i not in existing]
    new["devices"] = devs
    v = copy.deepcopy(old.get("versioning") or {})
    if "v_type" in form and form["v_type"] != v.get("type", ""):
        v["type"] = form["v_type"]
    if "v_params" in form:
        params = {}
        for line in _lines(form["v_params"]):
            if "=" not in line:
                raise FormError(f"Versioning param '{line}' must be key=value")
            pk, pv = line.split("=", 1)
            params[pk.strip()] = pv.strip()
        if params != (v.get("params") or {}):
            v["params"] = params
    if "v_cleanup" in form:
        c = _int(form, "v_cleanup", None)
        if c is not None and c != v.get("cleanupIntervalS", 0):
            v["cleanupIntervalS"] = c
    if v != (old.get("versioning") or {}):
        new["versioning"] = v
    _apply_advanced(new, form, FOLDER_COVERED)
    return new


def apply_device_form(old: dict, form) -> dict:
    new = copy.deepcopy(old)
    if "name" in form:
        new["name"] = form["name"]
    new["addresses"] = _lines(form.get("addresses", ""))
    if "compression" in form:
        new["compression"] = form["compression"]
    new["introducer"] = "introducer" in form
    new["autoAcceptFolders"] = "autoAcceptFolders" in form
    new["paused"] = "paused" in form
    for k in ("maxSendKbps", "maxRecvKbps"):
        new[k] = _int(form, k, old.get(k, 0))
    _apply_advanced(new, form, DEVICE_COVERED)
    return new


async def _defaults(client, kind: str) -> dict:
    try:
        return await client.get(f"/rest/config/defaults/{kind}") or {}
    except SyncthingError:
        return {}


async def _ignores(client, fid: str) -> list[str] | None:
    try:
        r = await client.get("/rest/db/ignores", folder=fid)
    except SyncthingError:
        return None
    return list((r or {}).get("ignore") or [])


def _err(request: Request, e: Exception, status: int = 502):
    kind = e.kind if isinstance(e, SyncthingError) else "form"
    return templates.TemplateResponse(
        request, "preview.html", {"active": "instances", "error": str(e), "kind": kind, "rows": [], "back": None, "hidden": []},
        status_code=status,
    )


TABS = ["overview", "folders", "devices", "settings", "connection"]
SETTINGS_SECTIONS = [("general", "General"), ("connections", "Connections"), ("bandwidth", "Bandwidth"),
                     ("gui", "GUI"), ("defaults-folder", "Default folder"), ("defaults-device", "Default device"),
                     ("defaults-ignores", "Default ignores"), ("advanced", "Advanced")]


@router.get("/i/{iid}", response_class=HTMLResponse)
def instance_detail(request: Request, iid: int, flash: str | None = None, tab: str = "overview"):
    l = _listener(request, iid)
    inst = request.app.state.store.get(iid)
    tab = tab if tab in TABS else "overview"
    s = l.state
    cfg = s.config or {}
    names = {d["deviceID"]: d.get("name") or d["deviceID"][:7] for d in cfg.get("devices", [])}
    folders = []
    for f in cfg.get("folders", []):
        fs = s.folder_status.get(f["id"]) or {}
        folders.append({
            "id": f["id"], "label": f.get("label") or f["id"], "path": f.get("path", ""),
            "state": fs.get("state") or "unknown", "need": fs.get("needBytes") or 0,
            "failed": sum(g.count for g in s.failed_items.get(f["id"], [])),
            "shared": [names.get(d["deviceID"], d["deviceID"][:7]) for d in f.get("devices", [])
                       if d["deviceID"] != s.my_id],
        })
    devices = [{"id": d["deviceID"], "name": names[d["deviceID"]], "self": d["deviceID"] == s.my_id,
                "connected": bool((s.connections.get(d["deviceID"]) or {}).get("connected")),
                "addresses": d.get("addresses") or []} for d in cfg.get("devices", [])]
    issues = [i for i in collect_issues([inst], {iid: s})]
    ne, nw = count_issues(issues)
    return templates.TemplateResponse(request, "instance_detail.html", {
        "active": "instances", "inst": inst, "st": s, "flash": flash, "tab": tab, "tabs": TABS,
        "folders": folders, "devices": devices, "errors": ne, "warnings": nw,
        "sections": SETTINGS_SECTIONS, "action": f"/instances/{iid}/edit",
        "next_url": f"/i/{iid}?tab=connection", "cancel_url": f"/i/{iid}",
    })


async def _fetch(request: Request, iid: int, kind: str, key: str):
    l = _listener(request, iid)
    try:
        obj = await l.client.get(f"/rest/config/{kind}s/{quote(key, safe='')}")
    except SyncthingError as e:
        if e.status == 404:
            raise HTTPException(404, f"No such {kind}")
        raise
    return l, obj


@router.get("/i/{iid}/folders/{fid}", response_class=HTMLResponse)
async def folder_form(request: Request, iid: int, fid: str):
    try:
        l, f = await _fetch(request, iid, "folder", fid)
        defaults = await _defaults(l.client, "folder")
        ignores = await _ignores(l.client, fid)
    except SyncthingError as e:
        return _err(request, e)
    cfg = l.state.config or {}
    known = {d["deviceID"]: d.get("name") or d["deviceID"][:7] for d in cfg.get("devices", [])}
    shared = {d["deviceID"] for d in f.get("devices", [])}
    cands = [{"id": i, "name": n, "checked": i in shared} for i, n in known.items() if i != l.state.my_id]
    cands += [{"id": i, "name": i[:7], "checked": True} for i in shared if i not in known and i != l.state.my_id]
    v = f.get("versioning") or {}
    return templates.TemplateResponse(request, "folder_edit.html", {
        "active": "instances", "iid": iid, "f": f, "defaults": defaults, "cands": cands,
        "types": FOLDER_TYPES, "vtypes": VERSIONING_TYPES,
        "vparams": "\n".join(f"{k}={x}" for k, x in (v.get("params") or {}).items()),
        "ignores": None if ignores is None else "\n".join(ignores),
        "adv": _advanced(f, FOLDER_COVERED, defaults),
        "changed": {k for k in ("type", "paused") if k in defaults and defaults[k] != f.get(k)},
        "default": defaults,
    })


@router.get("/i/{iid}/devices/{did}", response_class=HTMLResponse)
async def device_form(request: Request, iid: int, did: str):
    try:
        l, d = await _fetch(request, iid, "device", did)
        defaults = await _defaults(l.client, "device")
    except SyncthingError as e:
        return _err(request, e)
    return templates.TemplateResponse(request, "device_edit.html", {
        "active": "instances", "iid": iid, "d": d, "defaults": defaults, "compression": COMPRESSION,
        "adv": _advanced(d, DEVICE_COVERED, defaults),
        "changed": {k for k in ("compression", "introducer", "autoAcceptFolders", "paused", "maxSendKbps", "maxRecvKbps")
                    if k in defaults and defaults[k] != d.get(k)},
    })


async def _plan(request: Request, iid: int, kind: str, key: str):
    """Fetch fresh, build new object and diff rows. Returns (l, old, new, rows, old_ign, new_ign, form)."""
    form = await request.form()
    l, old = await _fetch(request, iid, kind, key)
    old_ign = new_ign = None
    if kind == "folder":
        if not l.state.my_id:
            raise FormError("This instance's device ID is not known yet (is it online?); refusing to edit folder sharing.")
        new = apply_folder_form(old, form, l.state.my_id)
        if "ignores" in form:
            old_ign = await _ignores(l.client, key)
            if old_ign is not None:
                new_ign = _raw_lines(form["ignores"])
    else:
        new = apply_device_form(old, form)
    rows = diff(old, new)
    if new_ign is not None and new_ign != old_ign:
        rows.append({"path": "ignores", "before": old_ign, "after": new_ign})
    else:
        new_ign = None
    return l, old, new, rows, new_ign, form


def _fingerprint(old, old_ign) -> str:
    return hashlib.sha256(json.dumps([old, old_ign], sort_keys=True).encode()).hexdigest()


async def _preview_or_apply(request: Request, iid: int, kind: str, key: str, apply: bool):
    base = f"/i/{iid}/{kind}s/{quote(key, safe='')}"
    notice = None
    try:
        l, old, new, rows, new_ign, form = await _plan(request, iid, kind, key)
        fp = _fingerprint(old, await _ignores(l.client, key) if kind == "folder" else None)
        if apply and form.get("fingerprint") != fp:
            apply, notice = False, "Configuration changed since preview \u2014 please review again."
        if apply and rows:
            if diff(old, new):
                await l.client.put(f"/rest/config/{kind}s/{quote(key, safe='')}", new)
            if new_ign is not None:
                await l.client.post("/rest/db/ignores", json={"ignore": new_ign}, folder=key)
    except FormError as e:
        return _err(request, e, 422)
    except SyncthingError as e:
        return _err(request, e)
    if apply:
        msg = "Saved." if rows else "No changes."
        return RedirectResponse(f"/i/{iid}?flash={quote(msg)}", status_code=303)
    hidden = [(k, v) for k, v in form.multi_items() if k != "fingerprint"] + [("fingerprint", fp)]
    return templates.TemplateResponse(request, "preview.html", {
        "active": "instances", "rows": rows, "error": None, "back": base, "action": base + "/apply",
        "hidden": hidden, "title": f"{kind} {key}", "notice": notice,
    })


@router.post("/i/{iid}/folders/{fid}/preview", response_class=HTMLResponse)
async def folder_preview(request: Request, iid: int, fid: str):
    return await _preview_or_apply(request, iid, "folder", fid, False)


@router.post("/i/{iid}/folders/{fid}/apply")
async def folder_apply(request: Request, iid: int, fid: str):
    return await _preview_or_apply(request, iid, "folder", fid, True)


@router.post("/i/{iid}/devices/{did}/preview", response_class=HTMLResponse)
async def device_preview(request: Request, iid: int, did: str):
    return await _preview_or_apply(request, iid, "device", did, False)


@router.post("/i/{iid}/devices/{did}/apply")
async def device_apply(request: Request, iid: int, did: str):
    return await _preview_or_apply(request, iid, "device", did, True)
