from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.issues import collect_issues, count_issues
from app.routes.instances import templates
from app.st_client import SyncthingError

router = APIRouter()


def _issues(request: Request):
    app = request.app
    states = {iid: l.state for iid, l in app.state.listeners.items()}
    return collect_issues(app.state.store.list(), states)


def issue_counts(request: Request) -> tuple[int, int]:
    return count_issues(_issues(request))


def _view(request: Request, error: str | None = None, error_iid: int | None = None) -> dict:
    issues = _issues(request)
    by: dict[int, list] = {}
    for i in issues:
        by.setdefault(i.instance_id, []).append(i)
    sections, good = [], []
    for inst in request.app.state.store.list():
        items = sorted(by.get(inst.id, []), key=lambda i: i.severity != "error")
        if not items:
            good.append(inst.name)
            continue
        l = request.app.state.listeners.get(inst.id)
        folders = {f["id"]: f.get("label") or f["id"] for f in ((l.state.config or {}).get("folders", []) if l else [])}
        sections.append({"inst": inst, "issues": items, "labels": folders})
    return {"sections": sections, "good": good, "error": error, "error_iid": error_iid}


@router.get("/errors", response_class=HTMLResponse)
def errors_page(request: Request):
    return templates.TemplateResponse(request, "errors.html", {"active": "errors", **_view(request)})


@router.get("/errors/fragment", response_class=HTMLResponse)
def errors_fragment(request: Request):
    return templates.TemplateResponse(request, "errors_list.html", _view(request))


@router.get("/errors/badge", response_class=HTMLResponse)
def errors_badge(request: Request):
    e, w = issue_counts(request)
    return templates.TemplateResponse(request, "errors_badge.html", {"e": e, "w": w})


@router.post("/instances/{iid}/errors/clear", response_class=HTMLResponse)
async def clear_errors(request: Request, iid: int):
    l = request.app.state.listeners.get(iid)
    if not l or not request.app.state.store.get(iid):
        raise HTTPException(404, "No such instance")
    err = None
    try:
        await l.client.post("/rest/system/error/clear")
    except SyncthingError as e:
        err = f"Clear failed ({e.kind}): {e}"
    else:
        l.state.system_errors = []
        request.app.state.bus.publish({"instance_id": iid, "type": "state", "data": {}})
    if err is None and "hx-request" not in request.headers:
        return RedirectResponse("/errors", status_code=303)
    if "hx-request" in request.headers:
        return templates.TemplateResponse(request, "errors_list.html", _view(request, err, iid))
    return templates.TemplateResponse(request, "errors.html", {"active": "errors", **_view(request, err, iid)})
