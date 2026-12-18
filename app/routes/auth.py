import time

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import COOKIE, check_password, check_token, make_token, safe_next
from app.routes.instances import templates

router = APIRouter()


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _form(request: Request, next: str, error: str | None = None, status: int = 200):
    return templates.TemplateResponse(request, "login.html", {"next": next, "error": error}, status_code=status)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    if check_token(request.app.state.session_key, request.cookies.get(COOKIE), time.time()):
        return RedirectResponse(safe_next(next), status_code=303)
    return _form(request, safe_next(next))


@router.post("/login")
def login(request: Request, password: str = Form(""), next: str = Form("/")):
    s, throttle, ip = request.app.state.settings, request.app.state.login_throttle, _ip(request)
    nxt = safe_next(next)
    if throttle.blocked(ip):
        return _form(request, nxt, "Too many attempts. Try again in a few minutes.", 429)
    if not s.password or not check_password(password, s.password):
        throttle.fail(ip)
        return _form(request, nxt, "Wrong password")
    throttle.reset(ip)
    r = RedirectResponse(nxt, status_code=303)
    r.set_cookie(COOKIE, make_token(request.app.state.session_key, time.time(), s.session_hours),
                 max_age=s.session_hours * 3600, httponly=True, samesite="lax", secure=s.cookie_secure, path="/")
    return r


@router.post("/logout")
def logout():
    r = RedirectResponse("/login", status_code=303)
    r.delete_cookie(COOKIE, path="/")
    return r
