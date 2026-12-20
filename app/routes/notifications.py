import html
import re
import time
from urllib.parse import unquote, urlsplit

import apprise
from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.notify.channels import (KAFKA_MECHANISMS, KAFKA_SECURITY, ChannelDef, _kafka_split, kafka_parse, kafka_url, make_channel,
                                 mask_url, mqtt_parse, mqtt_url, signal_url, sms_parse, sms_url, telegram_url)

from app.notify.types import DEFAULT_HOURLY_CAP, DEFAULT_RESOLVE_AFTER_S, TYPES
from app.notify.runner import channel_keys
from app.notify.engine import format_duration
from app.routes.instances import templates

router = APIRouter()
templates.env.filters.setdefault(
    "timestamp", lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)))
templates.env.filters.setdefault("duration", format_duration)
PAGE = 100
DEFAULT_RETENTION_DAYS = 30
FORM_TYPES = [t for t in TYPES.values() if t.key != "suppressed"]


def _feed(request: Request, page: int) -> dict:
    page = max(page, 1)
    rows = request.app.state.notify.list_notifications(limit=PAGE + 1, offset=(page - 1) * PAGE)
    return {"rows": rows[:PAGE], "page": page, "more": len(rows) > PAGE, "types": TYPES,
            "chan_names": {f"ch:{c.id}": c.name for c in request.app.state.notify.list_channels()}}


@router.get("/notifications", response_class=HTMLResponse)
def feed_page(request: Request, page: int = Query(1)):
    return templates.TemplateResponse(request, "notifications.html",
                                      {"active": "notifications", **_feed(request, page)})


@router.get("/notifications/fragment", response_class=HTMLResponse)
def feed_fragment(request: Request, page: int = Query(1)):
    return templates.TemplateResponse(request, "notifications_list.html", _feed(request, page))


def _form_values(s) -> dict:
    return {
        "resolve": {k: v // 60 for k, v in s.resolve_after_s.items()},
        "delay": {k: v // 60 for k, v in s.delay_s.items()},
        "reminder": {k: v // 3600 for k, v in s.reminder_s.items()},
        "cap": dict(s.hourly_cap), "retention": s.retention_days,
        "enabled": {k: set(v) for k, v in s.enabled.items()},
    }


def _chan_cols(request: Request) -> list[dict]:
    return [{"key": "ui", "name": "ui", "enabled": True}] + [
        {"key": f"ch:{c.id}", "name": c.name, "enabled": c.enabled}
        for c in request.app.state.notify.list_channels()]


def _settings_ctx(request: Request, values: dict, error=None, flash=None) -> dict:
    return {"active": "notifications", "form_types": FORM_TYPES, "channels": _chan_cols(request), "v": values,
            "default_resolve": DEFAULT_RESOLVE_AFTER_S // 60, "default_cap": DEFAULT_HOURLY_CAP, "default_retention": DEFAULT_RETENTION_DAYS,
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
        s.resolve_after_s[k] = _nonneg(form, f"resolve_{k}", errors, f"{t.label}: resolve after",
                                       s.resolve_after_s.get(k, DEFAULT_RESOLVE_AFTER_S) // 60) * 60
        s.hourly_cap[k] = _nonneg(form, f"cap_{k}", errors, f"{t.label}: hourly cap", s.hourly_cap[k], 1)
        s.enabled[k] = {ch for ch in channel_keys(store) if form.get(f"en_{k}_{ch}")}
    s.retention_days = _nonneg(form, "retention_days", errors, "Retention days", s.retention_days, 1)
    if errors:
        msg = "Values must be non-negative whole numbers (hourly cap and retention at least 1): " + "; ".join(errors)
        return templates.TemplateResponse(request, "notification_settings.html",
                                          _settings_ctx(request, _form_values(s), error=msg), status_code=422)
    store.save_settings(s)
    return RedirectResponse("/notifications/settings?saved=1", status_code=303)


TG_TOKEN = re.compile(r"^\d+:[A-Za-z0-9_-]+$")
PHONE = re.compile(r"^\+\d{6,15}$")
TG_CHAT = re.compile(r"^(-?\d+|@\w+)(:\d+)?$")
MQTT_HOST = re.compile(r"^[A-Za-z0-9.-]+$")
KAFKA_SERVER = re.compile(r"^[A-Za-z0-9.-]+:(\d{1,5})$")
KAFKA_TOPIC = re.compile(r"^[A-Za-z0-9._-]{1,249}$")
SIGNAL_GROUP = re.compile(r"^(group\.)?[a-z0-9_=-]+$", re.I)
KINDS = {"telegram": "Telegram", "signal": "Signal", "sms_gateway": "SMS gateway", "mqtt": "MQTT", "kafka": "Kafka", "apprise": "Custom (Apprise URL)"}


@router.get("/notifications/channels", response_class=HTMLResponse)
def channels_page(request: Request):
    chans = request.app.state.notify.list_channels()
    return templates.TemplateResponse(request, "notification_channels.html", {
        "active": "notifications", "channels": [(c, mask_url(c.url)) for c in chans], "kinds": KINDS})


def _prefill(ch: ChannelDef | None) -> dict:
    if ch is None:
        return {}
    u = urlsplit(ch.url)
    if ch.kind == "telegram":
        return {"chat_id": unquote(u.path.lstrip("/"))}
    if ch.kind == "signal":
        parts = [unquote(x) for x in u.path.split("/") if x]
        host = u.netloc.rsplit("@", 1)[-1]
        return {"api": f"{'https' if u.scheme == 'signals' else 'http'}://{host}",
                "from_no": parts[0] if parts else "", "to": "\n".join(parts[1:])}
    if ch.kind == "sms_gateway":
        return sms_parse(ch.url)
    if ch.kind == "mqtt":
        return mqtt_parse(ch.url)
    if ch.kind == "kafka":
        d = kafka_parse(ch.url)
        d["has_ca"] = bool(d.pop("ca"))
        return d
    return {}


FIELDS = ("chat_id", "api", "from_no", "to", "host", "port", "tls", "user", "topic", "qos", "servers", "security",
          "mechanism")


def _build(kind: str, form, old: ChannelDef | None) -> tuple[str | None, list[str], dict]:
    errors: list[str] = []
    g = lambda k: str(form.get(k) or "").strip()  # noqa: E731
    vals = {k: g(k) for k in FIELDS}
    url = None
    if kind == "telegram":
        token = g("token")
        if not token and old:
            token = unquote(urlsplit(old.url).netloc)
        if not TG_TOKEN.match(token):
            errors.append("Bot token looks invalid (expected 123456:ABC...).")
        if not TG_CHAT.match(vals["chat_id"]):
            errors.append("Chat id is required.")
        if not errors:
            url = telegram_url(token, vals["chat_id"])
    elif kind == "signal":
        api = urlsplit(vals["api"])
        if api.scheme not in ("http", "https") or not api.hostname or api.path not in ("", "/"):
            errors.append("API URL must be http(s)://host[:port].")
        ok_id = lambda x: bool(PHONE.match(x) or (x.lower().startswith("group.") and SIGNAL_GROUP.match(x)))  # noqa: E731
        if not PHONE.match(vals["from_no"]):
            errors.append("From must be a number like +4512345678.")
        to = [x.strip() for x in vals["to"].splitlines() if x.strip()]
        if not to or not all(ok_id(x) for x in to):
            errors.append("To needs one or more numbers (+...) or group ids, one per line.")
        if not errors:
            url = signal_url(vals["api"], vals["from_no"], to)
            if old and "@" in urlsplit(old.url).netloc:
                ui = urlsplit(old.url).netloc.rsplit("@", 1)[0]
                url = url.replace("://", f"://{ui}@", 1)
    elif kind == "sms_gateway":
        api = urlsplit(vals["api"])
        try:
            api.port
            bad_port = False
        except ValueError:
            bad_port = True
        if (api.scheme not in ("http", "https") or not api.hostname or api.path not in ("", "/")
                or bad_port or "@" in api.netloc or api.query or api.fragment):
            errors.append("Gateway URL must be http(s)://host[:port].")
        key = g("key")
        if not key and old:
            key = unquote(urlsplit(old.url).netloc.rpartition("@")[0])
        if not key:
            errors.append("API key is required.")
        to = [x.strip() for x in vals["to"].splitlines() if x.strip()]
        if not to or not all(PHONE.match(x) for x in to):
            errors.append("Recipients need one or more numbers like +4512345678, one per line.")
        if not errors:
            url = sms_url(f"{api.scheme}://{api.netloc}", key, to)
    elif kind == "kafka":
        servers = [x.strip() for x in vals["servers"].split(",") if x.strip()]
        ok = lambda x: (m := KAFKA_SERVER.match(x)) and 0 < int(m.group(1)) < 65536  # noqa: E731
        if not servers or not all(ok(x) for x in servers):
            errors.append("Bootstrap servers must be host:port, separated by commas.")
        if not KAFKA_TOPIC.match(vals["topic"]):
            errors.append("Topic is required: letters, digits, '.', '_' and '-' only (max 249).")
        sec = vals["security"]
        if sec not in KAFKA_SECURITY:
            errors.append("Choose a security protocol.")
        old_cfg = _kafka_split(old.url) if old and old.kind == "kafka" else None
        user, password = vals["user"], str(form.get("password") or "")
        if sec.startswith("sasl"):
            if vals["mechanism"] not in KAFKA_MECHANISMS:
                errors.append("Choose a SASL mechanism.")
            if not user:
                errors.append("Username is required for SASL.")
            if not password and old_cfg and old_cfg["user"] == user:
                password = old_cfg["password"]
            if not password:
                errors.append("Password is required for SASL.")
        ca = str(form.get("ca") or "").strip()
        if ca and "-----BEGIN CERTIFICATE-----" not in ca:
            errors.append("CA certificate must be PEM (-----BEGIN CERTIFICATE-----).")
        if not ca and old_cfg and not form.get("clear_ca"):
            ca = old_cfg["ca"]
        if not errors:
            url = kafka_url(servers, vals["topic"], sec, vals["mechanism"], user, password, ca + "\n" if ca and not
                            ca.endswith("\n") else ca)
    elif kind == "mqtt":
        if not MQTT_HOST.match(vals["host"]):
            errors.append("Broker host is required (name or IP address).")
        port = int(vals["port"]) if vals["port"].isdigit() else 0
        if not 0 < port < 65536:
            errors.append("Port must be a number between 1 and 65535.")
        topic = vals["topic"]
        if not topic or any(ch in topic for ch in "+#\0"):
            errors.append("Topic is required and can't contain the wildcards + or #.")
        if vals["qos"] not in ("0", "1"):
            errors.append("QoS must be 0 or 1.")
        password = str(form.get("password") or "")
        if not password and old and old.kind == "mqtt":
            ou = urlsplit(old.url)
            if unquote(ou.username or "") == vals["user"]:
                password = unquote(ou.password or "")
        if not errors:
            url = mqtt_url(vals["host"], port, bool(vals["tls"]), vals["user"], password if vals["user"] else "",
                           topic, int(vals["qos"]))
    else:
        url = g("url") or (old.url if old else "")
        if not url or not apprise.Apprise().add(url):
            errors.append("Not a valid Apprise URL.")
            url = None
    return url, errors, vals


def _form_page(request, kind, ch, errors, form, status=200):
    pre = _prefill(ch)
    if form is not None:
        for k in FIELDS:
            if k == "tls":
                pre[k] = bool(form.get(k))
            elif k in form:
                pre[k] = str(form.get(k) or "")
    name = str(form.get("name") or "") if form is not None else (ch.name if ch else "")
    return templates.TemplateResponse(request, "notification_channel_form.html", {
        "active": "notifications", "kind": kind, "kind_label": KINDS[kind], "ch": ch, "name": name,
        "pre": pre, "errors": errors}, status_code=status)


async def _save(request: Request, kind: str, ch: ChannelDef | None):
    form = await request.form()
    name = str(form.get("name") or "").strip()
    url, errors, _ = _build(kind, form, ch)
    if not name:
        errors.insert(0, "Name is required.")
    if errors:
        return _form_page(request, kind, ch, errors, form, 422)
    store = request.app.state.notify
    if ch is None:
        store.add_channel(ChannelDef(None, name, kind, url))
    else:
        ch.name, ch.url = name, url
        store.update_channel(ch)
    return RedirectResponse("/notifications/channels", status_code=303)


def _kind(kind: str) -> str:
    return kind if kind in KINDS else "telegram"


@router.get("/notifications/channels/new", response_class=HTMLResponse)
def channel_new(request: Request, kind: str = Query("telegram")):
    return _form_page(request, _kind(kind), None, [], None)


@router.post("/notifications/channels/new", response_class=HTMLResponse)
async def channel_create(request: Request, kind: str = Query("telegram")):
    return await _save(request, _kind(kind), None)


def _get(request: Request, id: int) -> ChannelDef:
    from fastapi import HTTPException
    ch = request.app.state.notify.get_channel(id)
    if ch is None:
        raise HTTPException(404, "Channel not found")
    return ch


@router.get("/notifications/channels/{id}/edit", response_class=HTMLResponse)
def channel_edit(request: Request, id: int):
    ch = _get(request, id)
    return _form_page(request, ch.kind, ch, [], None)


@router.post("/notifications/channels/{id}/edit", response_class=HTMLResponse)
async def channel_update(request: Request, id: int):
    ch = _get(request, id)
    return await _save(request, ch.kind, ch)


@router.post("/notifications/channels/{id}/delete")
def channel_delete(request: Request, id: int):
    request.app.state.notify.delete_channel(id)
    return RedirectResponse("/notifications/channels", status_code=303)


@router.post("/notifications/channels/{id}/toggle")
def channel_toggle(request: Request, id: int):
    ch = _get(request, id)
    ch.enabled = not ch.enabled
    request.app.state.notify.update_channel(ch)
    return RedirectResponse("/notifications/channels", status_code=303)


@router.post("/notifications/channels/{id}/test", response_class=HTMLResponse)
async def channel_test(request: Request, id: int):
    ch = _get(request, id)
    ok, msg = await make_channel(ch).test()
    cls = "ok" if ok else "err"
    return HTMLResponse(f'<span class="{cls}">{"✓" if ok else "✗"} {html.escape(msg)}</span>')
