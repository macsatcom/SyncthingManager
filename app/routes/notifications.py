import time

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.notify.types import DEFAULT_HOURLY_CAP, TYPES
from app.notify.runner import channel_keys
from app.routes.instances import templates

router = APIRouter()
templates.env.filters.setdefault(
    "timestamp", lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)))
PAGE = 100
DEFAULT_RETENTION_DAYS = 30
FORM_TYPES = [t for t in TYPES.values() if t.key != "suppressed"]


def _feed(request: Request, page: int) -> dict:
    page = max(page, 1)
    rows = request.app.state.notify.list_notifications(limit=PAGE + 1, offset=(page - 1) * PAGE)
    return {"rows": rows[:PAGE], "page": page, "more": len(rows) > PAGE, "types": TYPES}


@router.get("/notifications", response_class=HTMLResponse)
def feed_page(request: Request, page: int = Query(1)):
    return templates.TemplateResponse(request, "notifications.html",
                                      {"active": "notifications", **_feed(request, page)})


@router.get("/notifications/fragment", response_class=HTMLResponse)
def feed_fragment(request: Request, page: int = Query(1)):
    return templates.TemplateResponse(request, "notifications_list.html", _feed(request, page))


def _form_values(s) -> dict:
    return {
        "delay": {k: v // 60 for k, v in s.delay_s.items()},
        "reminder": {k: v // 3600 for k, v in s.reminder_s.items()},
        "cap": dict(s.hourly_cap), "retention": s.retention_days,
        "enabled": {k: set(v) for k, v in s.enabled.items()},
    }


def _settings_ctx(request: Request, values: dict, error=None, flash=None) -> dict:
    return {"active": "notifications", "form_types": FORM_TYPES, "channels": channel_keys(request.app.state.notify), "v": values,
            "default_cap": DEFAULT_HOURLY_CAP, "default_retention": DEFAULT_RETENTION_DAYS,
            "error": error, "flash": flash}


@router.get("/notifications/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: int = 0):
    s = request.app.state.notify.load_settings()
    return templates.TemplateResponse(request, "notification_settings.html", _settings_ctx(
        request, _form_values(s), flash="Settings saved." if saved else None))


def _nonneg(form, name: str, errors: list, label: str, current: int, minimum: int = 0) -> int:
    raw = form.get(name)
    if raw is None:
        return current
    raw = str(raw).strip()
    if not (raw.isascii() and raw.isdigit()):
        errors.append(label)
        return current
    v = int(raw)
    if v < minimum:
        errors.append(label)
        return current
    return v


@router.post("/notifications/settings", response_class=HTMLResponse)
async def settings_save(request: Request):
    form = await request.form()
    store = request.app.state.notify
    s = store.load_settings()
    errors: list[str] = []
    for t in FORM_TYPES:
        k = t.key
        s.delay_s[k] = _nonneg(form, f"delay_{k}", errors, f"{t.label}: delay", s.delay_s[k] // 60) * 60
        s.reminder_s[k] = _nonneg(form, f"reminder_{k}", errors, f"{t.label}: reminder", s.reminder_s[k] // 3600) * 3600
        s.hourly_cap[k] = _nonneg(form, f"cap_{k}", errors, f"{t.label}: hourly cap", s.hourly_cap[k], 1)
        s.enabled[k] = {ch for ch in channel_keys(store) if form.get(f"en_{k}_{ch}")}
    s.retention_days = _nonneg(form, "retention_days", errors, "Retention days", s.retention_days, 1)
    if errors:
        msg = "Values must be non-negative whole numbers (hourly cap and retention at least 1): " + "; ".join(errors)
        return templates.TemplateResponse(request, "notification_settings.html",
                                          _settings_ctx(request, _form_values(s), error=msg), status_code=422)
    store.save_settings(s)
    return RedirectResponse("/notifications/settings?saved=1", status_code=303)
