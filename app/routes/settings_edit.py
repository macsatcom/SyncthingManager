import copy
import secrets
import time
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.diff import diff
from app.routes.config_edit import (
    COMPRESSION, DEVICE_COVERED, FOLDER_COVERED, FOLDER_TYPES, FormError, _advanced, _apply_advanced, _err,
    _fingerprint, _int, _lines, _listener, _raw_lines, apply_device_form, apply_folder_form,
)
from app.routes.instances import templates
from app.st_client import SyncthingError

router = APIRouter()

CONN_COVERED = {"listenAddresses", "globalAnnounceServers", "globalAnnounceEnabled", "localAnnounceEnabled",
                "relaysEnabled", "natEnabled"}
BW_COVERED = {"maxSendKbps", "maxRecvKbps", "limitBandwidthInLan"}
GUI_READONLY = ("address", "useTLS", "apiKey", "authMode")
THEMES = ["default", "dark", "black", "light"]
TOKEN_TTL = 600
TOKEN_CAP = 32
MASK = "\u2022\u2022\u2022"


def _build_general(old, form, ctx):
    new = copy.deepcopy(old)
    if "name" in form:
        new["name"] = form["name"]
    return new


def _build_connections(old, form, ctx):
    new = copy.deepcopy(old)
    for k in ("listenAddresses", "globalAnnounceServers"):
        if k in form and _lines(form[k]) != (old.get(k) or []):
            new[k] = _lines(form[k])
    for k in ("globalAnnounceEnabled", "localAnnounceEnabled", "relaysEnabled", "natEnabled"):
        if k in old:
            new[k] = k in form
    return new


def _build_bandwidth(old, form, ctx):
    new = copy.deepcopy(old)
    for k in ("maxSendKbps", "maxRecvKbps"):
        new[k] = _int(form, k, old.get(k, 0))
    if "limitBandwidthInLan" in old:
        new["limitBandwidthInLan"] = "limitBandwidthInLan" in form
    return new


def _build_gui(old, form, ctx):
    new = copy.deepcopy(old)
    if "user" in form:
        new["user"] = form["user"]
    if "theme" in form:
        new["theme"] = form["theme"]
    if ctx.get("pw"):
        new["password"] = ctx["pw"]
    return new


def _build_defaults_folder(old, form, ctx):
    return apply_folder_form(old, form, None)


def _build_defaults_device(old, form, ctx):
    return apply_device_form(old, form)


def _build_ignores(old, form, ctx):
    new = copy.deepcopy(old)
    if "lines" in form:
        new["lines"] = _raw_lines(form["lines"])
    return new


def _build_advanced(old, form, ctx):
    new = copy.deepcopy(old)
    _apply_advanced(new, form, CONN_COVERED | BW_COVERED)
    return new


SECTIONS = {
    "general": ("General", _build_general),
    "connections": ("Connections", _build_connections),
    "bandwidth": ("Bandwidth", _build_bandwidth),
    "gui": ("GUI", _build_gui),
    "defaults-folder": ("Default folder", _build_defaults_folder),
    "defaults-device": ("Default device", _build_defaults_device),
    "defaults-ignores": ("Default ignores", _build_ignores),
    "advanced": ("Advanced options", _build_advanced),
}


def _path(section: str, my_id: str | None) -> str:
    if section == "general":
        if not my_id:
            raise FormError("This instance's device ID is not known yet (is it online?); refusing to edit its device.")
        return f"/rest/config/devices/{quote(my_id, safe='')}"
    if section == "gui":
        return "/rest/config/gui"
    if section.startswith("defaults-"):
        return "/rest/config/defaults/" + section.split("-", 1)[1]
    return "/rest/config/options"


def _section(section: str):
    if section not in SECTIONS:
        raise HTTPException(404, "No such settings section")
    return SECTIONS[section]


@router.get("/i/{iid}/settings/{section}", response_class=HTMLResponse)
async def settings_form(request: Request, iid: int, section: str):
    title, _ = _section(section)
    l = _listener(request, iid)
    try:
        old = await l.client.get(_path(section, l.state.my_id)) or {}
    except FormError as e:
        return _err(request, e, 422)
    except SyncthingError as e:
        return _err(request, e)
    ctx = {"active": "instances", "iid": iid, "section": section, "title": title, "o": old,
           "action": f"/i/{iid}/settings/{section}/preview"}
    if section == "connections":
        ctx["lists"] = {k: "\n".join(old.get(k) or []) for k in ("listenAddresses", "globalAnnounceServers")}
    elif section == "gui":
        ctx["themes"] = THEMES + ([old["theme"]] if old.get("theme") and old["theme"] not in THEMES else [])
        ctx["readonly"] = [(k, MASK if k == "apiKey" and old.get(k) else old.get(k)) for k in GUI_READONLY]
    elif section == "defaults-folder":
        ctx["types"] = FOLDER_TYPES
        ctx["adv"] = _advanced(old, FOLDER_COVERED, {})
    elif section == "defaults-device":
        ctx["compression"] = COMPRESSION
        ctx["adv"] = _advanced(old, DEVICE_COVERED, {})
    elif section == "defaults-ignores":
        ctx["text"] = "\n".join(old.get("lines") or [])
    elif section == "advanced":
        ctx["adv"] = _advanced(old, CONN_COVERED | BW_COVERED, {})
    return templates.TemplateResponse(request, "settings_form.html", ctx)


async def _run(request: Request, iid: int, section: str, apply: bool):
    title, build = _section(section)
    l = _listener(request, iid)
    base = f"/i/{iid}/settings/{section}"
    pending = request.app.state.__dict__.setdefault("pending_pw", {})
    notice = None
    try:
        form = await request.form()
        pw = None
        if form.get("password_token"):
            ent = pending.pop(form["password_token"], None)
            if ent and ent[0] == iid and section == "gui" and time.monotonic() - ent[2] <= TOKEN_TTL:
                pw = ent[1]
            elif apply and not form.get("password"):
                raise FormError("The pending password expired or is invalid; please re-enter the password.")
        pw = form.get("password") or pw
        path = _path(section, l.state.my_id)
        old = await l.client.get(path) or {}
        new = build(old, form, {"pw": pw, "my_id": l.state.my_id})
        rows = diff(old, new)
        if section == "gui":
            for r in rows:
                if r["path"] == "password":
                    r["before"], r["after"] = MASK, MASK + " (changed)"
        fp = _fingerprint(old, None)
        if apply and form.get("fingerprint") != fp:
            apply, notice = False, "Configuration changed since preview \u2014 please review again."
        if apply and rows:
            try:
                await l.client.put(path, new)
            except SyncthingError as e:
                if pw and not form.get("password"):
                    raise SyncthingError(f"{e} (please re-enter the password and try again)", e.kind) from e
                raise
            restart = False
            try:
                restart = bool(((await l.client.get("/rest/config/restart-required")) or {}).get("requiresRestart"))
            except SyncthingError:
                pass
    except FormError as e:
        return _err(request, e, 422)
    except SyncthingError as e:
        return _err(request, e)
    if apply:
        msg = "No changes." if not rows else "Saved. Restart required." if restart else "Saved."
        return RedirectResponse(f"/i/{iid}?tab=settings&flash={quote(msg)}", status_code=303)
    hidden = [(k, v) for k, v in form.multi_items() if k not in ("fingerprint", "password", "password_token")]
    if pw:
        tok = secrets.token_urlsafe(16)
        now = time.monotonic()
        for k in [k for k, v in pending.items() if now - v[2] > TOKEN_TTL]:
            del pending[k]
        while len(pending) >= TOKEN_CAP:
            del pending[min(pending, key=lambda k: pending[k][2])]
        pending[tok] = (iid, pw, now)
        hidden.append(("password_token", tok))
    hidden.append(("fingerprint", fp))
    return templates.TemplateResponse(request, "preview.html", {
        "active": "instances", "rows": rows, "error": None, "back": base, "action": base + "/apply",
        "hidden": hidden, "title": title, "notice": notice,
    })


@router.post("/i/{iid}/settings/{section}/preview", response_class=HTMLResponse)
async def settings_preview(request: Request, iid: int, section: str):
    return await _run(request, iid, section, False)


@router.post("/i/{iid}/settings/{section}/apply")
async def settings_apply(request: Request, iid: int, section: str):
    return await _run(request, iid, section, True)
