import hashlib
import hmac
import threading
import time

COOKIE = "sm_session"


def _sig(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


def make_token(key: bytes, now: float, hours: int) -> str:
    exp = str(int(now + hours * 3600))
    return f"{exp}.{_sig(key, exp)}"


def check_token(key: bytes, token: str | None, now: float) -> bool:
    if not token or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    if not exp.isdigit() or not hmac.compare_digest(sig, _sig(key, exp)):
        return False
    return int(exp) > now


def session_key(secret: bytes, password: str) -> bytes:
    return hmac.new(secret, password.encode(), hashlib.sha256).digest()


def check_password(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode(), expected.encode())


def safe_next(n: str | None) -> str:
    if not n or not n.startswith("/") or n.startswith("//") or n.startswith("/\\"):
        return "/"
    return n


class LoginThrottle:
    """Per-IP failed-login budget. attempt() reserves a slot atomically; reset() releases it on success."""

    def __init__(self, max_failures: int = 5, window_s: float = 300):
        self.max_failures, self.window_s = max_failures, window_s
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def attempt(self, ip: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock:
            for k in list(self._fails):
                self._fails[k] = [t for t in self._fails[k] if now - t < self.window_s]
                if not self._fails[k]:
                    del self._fails[k]
            fails = self._fails.setdefault(ip, [])
            if len(fails) >= self.max_failures:
                return False
            fails.append(now)
            return True

    def reset(self, ip: str) -> None:
        with self._lock:
            fails = self._fails.get(ip)
            if fails:
                fails.pop()
