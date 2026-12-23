"""

Cozmo simulator web server.

    python -m simulator.server            # serves on 0.0.0.0:3000 (HOST/PORT environment variables)

Needs the Cozmo resources (pycozmo_resources download, or PYCOZMO_DIR pointing at a directory that contains
them in assets/). SIM_CONTENT is a directory with extra sequence scripts and voice recordings, see catalog.py.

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
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .catalog import Catalog
from .timeline import Timeline


STATIC_DIR = pathlib.Path(__file__).parent / "static"
MAX_BODY = 10_000
logger = logging.getLogger("simulator")

catalog: Catalog | None = None


def parse_events(values: list[str]) -> list[tuple[float, str]]:
    """ Parse the inputs of a sequence, "<time in ms>:<event>" each. """
    events = []
    for value in values:
        t, _, name = value.partition(":")
        events.append((float(t), name))
    return events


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

    def _wav(self, wav: bytes | None) -> None:
        if wav is None:
            self._send(HTTPStatus.NOT_FOUND, b"no audio", "text/plain")
        else:
            self._send(HTTPStatus.OK, wav, "audio/wav")

    def do_GET(self) -> None:   # noqa: N802 - http.server API
        assert catalog is not None
        url = urlparse(self.path)
        path, query = unquote(url.path), parse_qs(url.query)
        seed = int(query["seed"][0]) if "seed" in query else None
        try:
            if path == "/healthz":
                self._send(HTTPStatus.OK, b"ok", "text/plain")
            elif path == "/api/catalog":
                self._json(encode(catalog.to_json()))
            elif path.startswith("/api/clip/") and path.endswith("/audio.wav"):
                name = path[len("/api/clip/"):-len("/audio.wav")]
                self._wav(catalog.clip_audio(name, seed))
            elif path.startswith("/api/voice/") and path.endswith(".wav"):
                self._wav(catalog.voice_audio(path[len("/api/voice/"):-len(".wav")]))
            elif path.startswith("/api/live/") and path.endswith(".wav"):
                sid, _, name = path[len("/api/live/"):-len(".wav")].partition("/sound/")
                self._wav(catalog.live_audio(sid, name))
            elif path.startswith("/api/clip/"):
                self._timeline(catalog.clip_timeline(path[len("/api/clip/"):]))
            elif path.startswith("/api/expression/"):
                self._timeline(catalog.expression_timeline(path[len("/api/expression/"):]))
            elif path.startswith("/api/group/"):
                self._timeline(catalog.group_timeline(path[len("/api/group/"):]))
            elif path.startswith("/api/sequence/"):
                if os.environ.get("SIM_RELOAD"):
                    catalog.reload_sequences()
                self._timeline(catalog.sequence_timeline(path[len("/api/sequence/"):],
                                                         parse_events(query.get("event", [])), seed))
            else:
                self._static(path)
        except Exception as e:   # noqa: E722 - report errors (e.g. in sequence scripts) to the browser
            logger.error(traceback.format_exc())
            body = json.dumps({"error": f"{type(e).__name__}: {e}"}).encode("utf-8")
            self._send(HTTPStatus.INTERNAL_SERVER_ERROR, body, "application/json")

    def do_POST(self) -> None:   # noqa: N802 - http.server API
        """
        /api/live/<script>             start a live script -> {"session": key}
        /api/session/<key>             {"n": number of the request, "frames": count, "inputs": [name]} -> timeline
        """
        assert catalog is not None
        path = unquote(urlparse(self.path).path)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, b"{}", "application/json")
                return
            body = json.loads(self.rfile.read(length) or b"{}")
            if path.startswith("/api/live/"):
                if os.environ.get("SIM_RELOAD"):
                    catalog.reload_sequences()
                key = catalog.start_live(path[len("/api/live/"):])
                self._json(encode({"session": key}) if key else None)
            else:
                session = catalog.sessions.get(path.removeprefix("/api/session/"))
                self._json(encode(session.advance(int(body["n"]), int(body["frames"]),
                                                  [str(name) for name in body.get("inputs", [])[:20]]))
                           if session else None)
        except Exception as e:   # noqa: E722 - report errors in live scripts to the browser
            logger.error(traceback.format_exc())
            self._send(HTTPStatus.INTERNAL_SERVER_ERROR,
                       json.dumps({"error": f"{type(e).__name__}: {e}"}).encode("utf-8"), "application/json")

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
    logger.info("Loaded %d clips, %d groups, %d sequences, %d live scripts, %d voice recordings in %.1f s (audio: %s).",
                len(catalog.clips), len(catalog.groups), len(catalog.sequences), len(catalog.live),
                len(catalog.voices.files),
                time.perf_counter() - start, "on" if catalog.mixer else "off")
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "3000"))
    server = ThreadingHTTPServer((host, port), Handler)
    logger.info("Serving on http://%s:%d", host, port)
    server.serve_forever()


if __name__ == "__main__":
    main()
