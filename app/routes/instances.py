from pathlib import Path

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


def _short(my_id: str | None) -> str:
    return my_id.split("-")[0] if my_id else ""


@router.get("/instances", response_class=HTMLResponse)
def list_instances(request: Request):
    rows = []
    for i in request.app.state.store.list():
        l = request.app.state.listeners.get(i.id)
        rows.append({"inst": i, "st": l.state if l else None, "short_id": _short(l.state.my_id) if l else ""})
    return templates.TemplateResponse(request, "instances.html", {"rows": rows, "active": "instances"})


@router.get("/instances/new", response_class=HTMLResponse)
def new_form(request: Request):
    return templates.TemplateResponse(
        request, "instance_form.html",
        {"inst": Instance(None, "", "http://localhost:8384", ""), "action": "/instances/new", "active": "instances"},
    )


@router.post("/instances/new")
async def create(request: Request, f: dict = Depends(_form)):
    inst = request.app.state.store.add(_build(**f))
    await start_listener(request.app, inst)
    return RedirectResponse("/instances", status_code=303)


@router.post("/instances/test", response_class=HTMLResponse)
async def test_connection(request: Request, f: dict = Depends(_form)):
    client = SyncthingClient(_build(**f))
    ctx = {}
    try:
        v = await client.get("/rest/system/version")
        ctx["version"] = (v or {}).get("version", "?")
    except SyncthingError as e:
        ctx["kind"], ctx["message"] = e.kind, str(e)
    finally:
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
async def edit(request: Request, iid: int, f: dict = Depends(_form)):
    _get_or_404(request, iid)
    inst = _build(**f, id=iid)
    request.app.state.store.update(inst)
    await start_listener(request.app, inst)
    return RedirectResponse("/instances", status_code=303)


@router.post("/instances/{iid}/delete")
async def delete(request: Request, iid: int):
    await stop_listener(request.app, iid)
    request.app.state.store.delete(iid)
    return RedirectResponse("/instances", status_code=303)
