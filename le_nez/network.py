"""Read-only provider requests. Only operator-configured endpoints, no redirects."""

from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import simplejson as json

from .common import dump


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post(url, body, key=""):
    parts = urlsplit(url)
    local = parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost", "::1"}
    if not parts.hostname or parts.username or (parts.scheme != "https" and not local):
        raise ValueError("provider requires HTTPS or local loopback")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = Request(url, dump(body).encode(), headers)
    handlers = [NoRedirect, ProxyHandler({})] if local else [NoRedirect]
    try:
        with build_opener(*handlers).open(req, timeout=45) as response:
            buf = response.read(2_000_001)
            if len(buf) > 2_000_000:
                raise ValueError("oversize response")
            result = json.loads(buf, use_decimal=True)
            if not isinstance(result, dict):
                raise ValueError("expected an object")
            return result
    except HTTPError as e:
        code = e.code
        e.close()
        raise ValueError(f"{parts.hostname}: HTTP {code}") from None
    except (OSError, HTTPException, ValueError) as e:
        raise ValueError(f"{parts.hostname}: provider error ({type(e).__name__})") from None
