"""Local mock ATS portals for automated tests. Records every submission so tests can prove that nothing
is submitted without approval."""
from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

HERE = Path(__file__).parent
SUBMISSIONS: list[dict] = []

PAGES = {
    "/greenhouse/acme/jobs/123": "greenhouse.html",
    "/greenhouse/acme/jobs/456": "greenhouse.html",
    "/lever/acme/ba-1": "lever_posting.html",
    "/lever/acme/ba-1/apply": "lever_apply.html",
    "/lever/acme/ba-1/thanks": "lever_thanks.html",
    "/workday/en-US/careers/job/Mumbai/Data-Scientist_R-1": "workday.html",
    "/captcha/job/1": "captcha.html",
    "/closed/job/1": "closed.html",
    "/generic/job/1": "generic_unknown.html",
    "/silent/acme/jobs/9": "greenhouse_silent.html",
}


async def page(request: Request):
    return FileResponse(HERE / PAGES[request.url.path], media_type="text/html")


async def submit(request: Request):
    body = await request.json()
    ref = f"REF-{len(SUBMISSIONS) + 1:04d}"
    SUBMISSIONS.append({"kind": request.path_params["kind"], "body": body, "ref": ref})
    return JSONResponse({"ref": ref})


async def submissions(_request: Request):
    return JSONResponse(SUBMISSIONS)


app = Starlette(routes=[Route(p, page) for p in PAGES] + [
    Route("/api/submit/{kind}", submit, methods=["POST"]), Route("/_submissions", submissions)])


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class MockServer:
    def __init__(self) -> None:
        self.port = free_port()
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> MockServer:
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                return self
            time.sleep(0.05)
        raise RuntimeError("mock server did not start")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)
