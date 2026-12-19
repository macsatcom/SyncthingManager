from pathlib import Path

from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.db import Instance
from app.listener import start_listener, stop_listener
from app.st_client import SyncthingClient, SyncthingError

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))


def _build(name, base_url, api_key, host_header, verify_tls, peer_address, base_folder, id=None) -> Instance:
    return Instance(
        id=id,
        name=name.strip(),
        base_url=base_url.strip().rstrip("/"),
        api_key=api_key.strip(),
        host_header=host_header.strip() or "localhost",
        verify_tls=bool(verify_tls),
        peer_address=peer_address.strip() or None,
        base_folder=base_folder.strip() or None,
    )


def _form(
    name: str = Form(...),
    base_url: str = Form(...),
    api_key: str = Form(...),
    host_header: str = Form("localhost"),
    verify_tls: str | None = Form(None),
    peer_address: str = Form(""),
    base_folder: str = Form(""),
) -> dict:
    return dict(
        name=name, base_url=base_url, api_key=api_key, host_header=host_header,
        verify_tls=verify_tls, peer_address=peer_address, base_folder=base_folder,
    )


def _valid_url(url: str) -> bool:
    try:
        u = urlparse(url)
        return u.scheme in ("http", "https") and bool(u.hostname)
    except ValueError:
        return False


def _short(my_id: str | None) -> str:
    return my_id.split("-")[0] if my_id else ""


def _invalid(request: Request, inst: Instance, action: str):
    return templates.TemplateResponse(
        request, "instance_form.html",
        {"inst": inst, "action": action, "active": "instances",
         "error": "Invalid base URL: must start with http:// or https:// and include a host."},
        status_code=422,
    )


@router.get("/instances", response_class=HTMLResponse)
def list_instances(request: Request):
    rows = []
    for i in request.app.state.store.list():
        l = request.app.state.listeners.get(i.id)
        st = l.state if l else None
        folders = []
        for f in ((st.config or {}).get("folders", []) if st else []):
            fs = st.folder_status.get(f["id"]) or {}
            folders.append({"id": f["id"], "label": f.get("label") or f["id"], "path": f.get("path", ""),
                            "state": fs.get("state") or "unknown",
                            "failed": sum(g.count for g in st.failed_items.get(f["id"], []))})
        rows.append({"inst": i, "st": st, "short_id": _short(st.my_id) if st else "", "folders": folders})
    return templates.TemplateResponse(request, "instances.html", {"rows": rows, "active": "instances"})


@router.get("/instances/new", response_class=HTMLResponse)
def new_form(request: Request):
    return templates.TemplateResponse(
        request, "instance_form.html",
        {"inst": Instance(None, "", "http://localhost:8384", ""), "action": "/instances/new", "active": "instances"},
    )


@router.post("/instances/new")
async def create(request: Request, f: dict = Depends(_form)):
    inst = _build(**f)
    if not _valid_url(inst.base_url):
        return _invalid(request, inst, "/instances/new")
    inst = request.app.state.store.add(inst)
    await start_listener(request.app, inst)
    return RedirectResponse("/instances", status_code=303)


@router.post("/instances/test", response_class=HTMLResponse)
async def test_connection(request: Request, f: dict = Depends(_form)):
    ctx = {}
    client = None
    try:
        inst = _build(**f)
        if not _valid_url(inst.base_url):
            raise SyncthingError("Invalid base URL", "unreachable")
        client = SyncthingClient(inst)
        v = await client.get("/rest/system/version")
        ctx["version"] = (v or {}).get("version", "?")
    except SyncthingError as e:
        ctx["kind"], ctx["message"] = e.kind, str(e)
    except Exception as e:
        ctx["kind"], ctx["message"] = "error", f"{type(e).__name__}: {e}"
    finally:
        if client:
            await client.aclose()
    return templates.TemplateResponse(request, "test_result.html", ctx)


def _get_or_404(request: Request, iid: int) -> Instance:
    inst = request.app.state.store.get(iid)
    if not inst:
        raise HTTPException(404, "No such instance")
    return inst


@router.get("/instances/{iid}/edit", response_class=HTMLResponse)
def edit_form(request: Request, iid: int):
    inst = _get_or_404(request, iid)
    return templates.TemplateResponse(
        request, "instance_form.html", {"inst": inst, "action": f"/instances/{iid}/edit", "active": "instances"}
    )


@router.post("/instances/{iid}/edit")
async def edit(request: Request, iid: int, f: dict = Depends(_form), next: str = Form("")):
    _get_or_404(request, iid)
    inst = _build(**f, id=iid)
    if not _valid_url(inst.base_url):
        return _invalid(request, inst, f"/instances/{iid}/edit")
    request.app.state.store.update(inst)
    await start_listener(request.app, inst)
    dest = next if next.startswith(f"/i/{iid}") and not next.startswith("//") else "/instances"
    return RedirectResponse(dest, status_code=303)


@router.post("/instances/{iid}/delete")
async def delete(request: Request, iid: int):
    await stop_listener(request.app, iid)
    request.app.state.store.delete(iid)
    request.app.state.stats.delete_instance(iid)
    return RedirectResponse("/instances", status_code=303)
