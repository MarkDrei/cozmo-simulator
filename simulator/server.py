"""

Cozmo simulator web server.

    python -m simulator.server            # serves on 0.0.0.0:3000 (HOST/PORT environment variables)

Needs the Cozmo resources (pycozmo_resources.py download, or PYCOZMO_DIR pointing at a directory that contains
them in assets/).

"""

from __future__ import annotations

import gzip
import json
import logging
import mimetypes
import os
import pathlib
import time
import traceback
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlparse

from .catalog import Catalog
from .timeline import Timeline


STATIC_DIR = pathlib.Path(__file__).parent / "static"
logger = logging.getLogger("simulator")

catalog: Catalog | None = None


@lru_cache(maxsize=256)
def cached_clip_json(name: str) -> bytes | None:
    assert catalog is not None
    timeline = catalog.clip_timeline(name)
    return encode(timeline.to_json()) if timeline else None


def encode(obj: Any) -> bytes:
    return gzip.compress(json.dumps(obj, separators=(",", ":")).encode("utf-8"), compresslevel=6)


class Handler(BaseHTTPRequestHandler):
    server_version = "CozmoSim/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        logger.info("%s %s", self.address_string(), fmt % args)

    def _send(self, status: int, body: bytes, content_type: str, gzipped: bool = False,
              cache: str = "no-cache") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        if gzipped:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, body: bytes | None) -> None:
        if body is None:
            self._send(HTTPStatus.NOT_FOUND, b'{"error":"not found"}', "application/json")
        else:
            self._send(HTTPStatus.OK, body, "application/json", gzipped=True)

    def _timeline(self, timeline: Timeline | None) -> None:
        self._json(encode(timeline.to_json()) if timeline else None)

    def do_GET(self) -> None:   # noqa: N802 - http.server API
        assert catalog is not None
        path = unquote(urlparse(self.path).path)
        try:
            if path == "/healthz":
                self._send(HTTPStatus.OK, b"ok", "text/plain")
            elif path == "/api/catalog":
                self._json(encode(catalog.to_json()))
            elif path.startswith("/api/clip/") and path.endswith("/audio.wav"):
                name = path[len("/api/clip/"):-len("/audio.wav")]
                wav = catalog.clip_audio(name)
                if wav is None:
                    self._send(HTTPStatus.NOT_FOUND, b"no audio", "text/plain")
                else:
                    self._send(HTTPStatus.OK, wav, "audio/wav")
            elif path.startswith("/api/clip/"):
                self._json(cached_clip_json(path[len("/api/clip/"):]))
            elif path.startswith("/api/expression/"):
                self._timeline(catalog.expression_timeline(path[len("/api/expression/"):]))
            elif path.startswith("/api/group/"):
                self._timeline(catalog.group_timeline(path[len("/api/group/"):]))
            elif path.startswith("/api/sequence/"):
                if os.environ.get("SIM_RELOAD"):
                    catalog.reload_sequences()
                self._timeline(catalog.sequence_timeline(path[len("/api/sequence/"):]))
            else:
                self._static(path)
        except Exception as e:   # noqa: E722 - report errors (e.g. in sequence scripts) to the browser
            logger.error(traceback.format_exc())
            body = json.dumps({"error": f"{type(e).__name__}: {e}"}).encode("utf-8")
            self._send(HTTPStatus.INTERNAL_SERVER_ERROR, body, "application/json")

    def _static(self, path: str) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        fspec = (STATIC_DIR / rel).resolve()
        if STATIC_DIR.resolve() not in fspec.parents or not fspec.is_file():
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            return
        content_type = mimetypes.guess_type(str(fspec))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "image/svg+xml"):
            content_type += "; charset=utf-8"
        self._send(HTTPStatus.OK, fspec.read_bytes(), content_type)


def main() -> None:
    global catalog
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    start = time.perf_counter()
    catalog = Catalog()
    logger.info("Loaded %d clips, %d groups, %d sequences in %.1f s (audio: %s).", len(catalog.clips),
                len(catalog.groups), len(catalog.sequences), time.perf_counter() - start,
                "on" if catalog.vgmstream else "off")
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "3000"))
    server = ThreadingHTTPServer((host, port), Handler)
    logger.info("Serving on http://%s:%d", host, port)
    server.serve_forever()


if __name__ == "__main__":
    main()
