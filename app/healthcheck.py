import os
import sys
import urllib.request


def url(env) -> str:
    host = env.get("SM_HOST", "0.0.0.0")
    host = {"0.0.0.0": "127.0.0.1", "::": "::1", "": "127.0.0.1"}.get(host, host)
    if ":" in host:
        host = f"[{host}]"
    return f"http://{host}:{env.get('SM_PORT', '8400')}/healthz"


if __name__ == "__main__":
    try:
        urllib.request.urlopen(url(os.environ), timeout=4)
    except Exception as e:
        sys.exit(f"unhealthy: {e}")
