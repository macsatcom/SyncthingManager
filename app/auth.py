import hashlib
import hmac
import time
from collections import defaultdict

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
    def __init__(self, max_failures: int = 5, window_s: float = 300):
        self.max_failures, self.window_s = max_failures, window_s
        self._fails: dict[str, list[float]] = defaultdict(list)

    def _recent(self, ip: str, now: float) -> list[float]:
        self._fails[ip] = [t for t in self._fails[ip] if now - t < self.window_s]
        return self._fails[ip]

    def blocked(self, ip: str, now: float | None = None) -> bool:
        return len(self._recent(ip, now or time.time())) >= self.max_failures

    def fail(self, ip: str, now: float | None = None) -> None:
        now = now or time.time()
        self._recent(ip, now).append(now)

    def reset(self, ip: str) -> None:
        self._fails.pop(ip, None)
