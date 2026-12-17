from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.routes.config_edit import FOLDER_TYPES, FormError, _defaults
from app.routes.instances import templates
from app.st_client import SyncthingError
from app.wizard import suggest_path

router = APIRouter()


def pending_count(request: Request) -> int:
    n = 0
    for l in request.app.state.listeners.values():
        n += len(l.state.pending_devices or {})
        n += sum(len((f or {}).get("offeredBy") or {}) for f in (l.state.pending_folders or {}).values())
    return n


templates.env.globals["pending_count"] = pending_count


def _listener(request: Request, iid: int):
    l = request.app.state.listeners.get(iid)
    if not l or not request.app.state.store.get(iid):
        raise HTTPException(404, "No such instance")
    return l


def _short(i: str) -> str:
    return i.split("-")[0]


async def _page(request: Request, flash: str | None = None, error: str | None = None, status: int = 200):
    groups = []
    for inst in request.app.state.store.list():
        l = request.app.state.listeners.get(inst.id)
        if not l:
            continue
        st = l.state
        pd, pf = st.pending_devices or {}, st.pending_folders or {}
        if not pd and not pf:
            groups.append({"inst": inst, "st": st, "devices": [], "folders": [], "error": None})
            continue
        names = {d["deviceID"]: d.get("name") for d in (st.config or {}).get("devices", [])}
        defaults, derr = {}, None
        if pf:
            try:
                defaults = await l.client.get("/rest/config/defaults/folder") or {}
            except SyncthingError as e:
                derr = f"Could not fetch folder defaults ({e.kind}): {e}"
        devices = [{"id": i, "short": _short(i), "name": d.get("name") or "", "address": d.get("address") or "",
                    "time": d.get("time") or ""} for i, d in pd.items()]
        folders = []
        for fid, f in pf.items():
            for dev, o in ((f or {}).get("offeredBy") or {}).items():
                label = o.get("label") or fid
                folders.append({"id": fid, "label": label, "dev": dev, "by": names.get(dev) or _short(dev),
                                "time": o.get("time") or "", "path": suggest_path(inst, defaults, label),
                                "type": defaults.get("type") or "sendreceive",
                                "encrypted": bool(o.get("receiveEncrypted") or o.get("remoteEncrypted"))})
        groups.append({"inst": inst, "st": st, "devices": devices, "folders": folders, "error": derr})
    return templates.TemplateResponse(request, "pending.html", {
        "active": "pending", "groups": groups, "flash": flash, "error": error, "types": FOLDER_TYPES, "q": quote,
    }, status_code=status)


@router.get("/pending", response_class=HTMLResponse)
async def pending(request: Request, flash: str | None = None):
    return await _page(request, flash)


def _done(msg: str):
    return RedirectResponse(f"/pending?flash={quote(msg)}", status_code=303)


async def _wrap(request: Request, coro):
    try:
        return await coro
    except FormError as e:
        return await _page(request, error=str(e), status=422)
    except SyncthingError as e:
        return await _page(request, error=f"{e.kind}: {e}", status=502)


@router.post("/pending/{iid}/devices/{did}/accept")
async def accept_device(request: Request, iid: int, did: str):
    l = _listener(request, iid)

    async def go():
        url = f"/rest/config/devices/{quote(did, safe='')}"
        try:
            await l.client.get(url)
        except SyncthingError as e:
            if e.status != 404:
                raise
        else:
            await l.client.delete("/rest/cluster/pending/devices", device=did)
            l.state.pending_devices.pop(did, None)
            return _done("Device already configured; pending request removed.")
        pend = (l.state.pending_devices or {}).get(did) or {}
        d = await _defaults(l.client, "device")
        d.update({"deviceID": did, "name": pend.get("name") or _short(did), "addresses": ["dynamic"]})
        await l.client.post("/rest/config/devices", json=d)
        l.state.pending_devices.pop(did, None)
        return _done("Device accepted.")
    return await _wrap(request, go())


@router.post("/pending/{iid}/devices/{did}/dismiss")
async def dismiss_device(request: Request, iid: int, did: str):
    l = _listener(request, iid)

    async def go():
        await l.client.delete("/rest/cluster/pending/devices", device=did)
        l.state.pending_devices.pop(did, None)
        return _done("Device dismissed.")
    return await _wrap(request, go())


def _drop_offer(l, fid: str, dev: str) -> None:
    f = (l.state.pending_folders or {}).get(fid)
    if f:
        (f.get("offeredBy") or {}).pop(dev, None)
        if not f.get("offeredBy"):
            l.state.pending_folders.pop(fid, None)


@router.post("/pending/{iid}/folders/{fid:path}/{dev}/accept")
async def accept_folder(request: Request, iid: int, fid: str, dev: str):
    l = _listener(request, iid)
    form = await request.form()

    async def go():
        path = (form.get("path") or "").strip()
        if not path:
            raise FormError("Path is required to accept a folder.")
        ftype = form.get("type") or ""
        if ftype and ftype not in FOLDER_TYPES:
            raise FormError(f"Unknown folder type '{ftype}'.")
        if not l.state.my_id:
            raise FormError("This instance's device ID is not known yet (is it online?).")
        if "/" in fid:
            raise FormError("Folder IDs containing '/' are not supported (Syncthing's REST API cannot address them safely).")
        url = f"/rest/config/folders/{quote(fid, safe='')}"
        try:
            cur = await l.client.get(url)
        except SyncthingError as e:
            if e.status != 404:
                raise
            cur = None
        if cur is not None:
            if dev not in {d["deviceID"] for d in cur.get("devices", [])}:
                cur["devices"] = list(cur.get("devices", [])) + [{"deviceID": dev}]
                await l.client.put(url, cur)
            _drop_offer(l, fid, dev)
            return _done("Folder already exists; offerer added.")
        d = await _defaults(l.client, "folder")
        label = (form.get("label") or "").strip() or fid
        d.update({"id": fid, "label": label, "path": path, "devices": [{"deviceID": l.state.my_id}, {"deviceID": dev}]})
        if ftype:
            d["type"] = ftype
        await l.client.post("/rest/config/folders", json=d)
        _drop_offer(l, fid, dev)
        return _done("Folder accepted.")
    return await _wrap(request, go())


@router.post("/pending/{iid}/folders/{fid:path}/{dev}/dismiss")
async def dismiss_folder(request: Request, iid: int, fid: str, dev: str):
    l = _listener(request, iid)

    async def go():
        await l.client.delete("/rest/cluster/pending/folders", folder=fid, device=dev)
        _drop_offer(l, fid, dev)
        return _done("Offer dismissed.")
    return await _wrap(request, go())
