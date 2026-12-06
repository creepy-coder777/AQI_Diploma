"""Run Airmenia and forward documented public AirQuality.am requests."""
import argparse
import json
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from accounts import handle

ROUTE = re.compile(r"/api/airquality/(hy|en)/(stations\.json|(?:region/[a-z0-9-]{1,100}|station/[0-9]{1,12})(?:-history)?\.json)")
CACHE = {}
LOCK = Lock()
LIMIT = 4 * 1024 * 1024


class Handler(SimpleHTTPRequestHandler):
    def do_POST(self):
        return handle(self, 'POST')

    def do_PATCH(self):
        return handle(self, 'PATCH')

    def do_GET(self):
        if self.path.startswith('/api/auth/'):
            return handle(self, 'GET')
        if not self.path.startswith("/api/airquality/"):
            return super().do_GET()
        match = ROUTE.fullmatch(self.path)
        if not match:
            return self.send_error(404)
        locale, resource = match.groups()
        with LOCK:
            cached = CACHE.get(self.path)
        if cached and cached[0] > monotonic():
            return self.respond(cached[1])
        request = Request(
            f"https://airquality.am/{locale}/air-quality-app/v1/{resource}",
            headers={"User-Agent": "Airmenia-AQI-Diploma/1.0", "Accept": "application/json"},
        )
        try:
            with urlopen(request, timeout=8) as response:
                payload = response.read(LIMIT + 1)
            if len(payload) > LIMIT or not isinstance(json.loads(payload), dict):
                raise ValueError("Invalid AirQuality.am payload")
        except HTTPError as exc:
            return self.send_error(404 if exc.code == 404 else 502)
        except (URLError, OSError, ValueError):
            return self.send_error(502, "AirQuality.am unavailable")
        with LOCK:
            if len(CACHE) >= 256:
                CACHE.pop(next(iter(CACHE)))
            CACHE[self.path] = (monotonic() + (300 if "-history" in resource else 60), payload)
        self.respond(payload)

    def respond(self, payload, status=200, cookie=None):
        self.send_response(status)
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    options = parser.parse_args()
    handler = partial(Handler, directory=str(Path(__file__).resolve().parent))
    with ThreadingHTTPServer((options.bind, options.port), handler) as server:
        print(f"Airmenia: http://{options.bind}:{options.port}/", flush=True)
        server.serve_forever()
