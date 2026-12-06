"""FastAPI server: one WebSocket per browser, plus the built dashboard.

Protocol
--------
Server -> browser, binary frames:
    [uint32 LE header length][header JSON][JPEG][JPEG]...
    header.images = [{name, offset, length, w, h}] (offsets into the JPEG block)
Server -> browser, text: {"type": "state" | "toast" | "hover" | ...}
Browser -> server, text: {"type": "subscribe" | "hover" | "pins" | "settings" |
    "preset" | "source" | "camera" | "record" | "snapshot" | "calib" | "eval" | "pause", ...}
"""
from __future__ import annotations

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from ..config import ROOT
from .. import experiments as ex
from ..engine import ClientState, Engine, dumps

WEB_DIST = ROOT / "web" / "dist"


class Client:
    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.state = ClientState()
        self.new_frame = asyncio.Event()
        self.last_index = -1


def create_app(engine: Engine) -> FastAPI:
    clients: set[Client] = set()
    encode_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="encode")

    async def broadcast_text(payload: dict):
        text = dumps(payload)
        for c in list(clients):
            try:
                await c.ws.send_text(text)
            except Exception:
                clients.discard(c)

    async def broadcast_state():
        await broadcast_text(engine.state())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        loop = asyncio.get_running_loop()

        def on_result(_res):
            def wake():
                for c in clients:
                    c.new_frame.set()
            loop.call_soon_threadsafe(wake)

        def on_event(kind: str, payload: dict):
            if kind == "toast":
                msg = {"type": "toast", **payload}
            elif kind == "calib_capture":
                msg = {"type": "calib_capture", **payload}
            elif kind == "eval_done":
                msg = {"type": "eval_done", **payload}
            else:
                msg = {"type": kind, **payload}
            asyncio.run_coroutine_threadsafe(broadcast_text(msg), loop)
            if kind in ("eval_done", "toast", "bench_done", "figures_done"):
                asyncio.run_coroutine_threadsafe(broadcast_state(), loop)

        engine.pipeline.on_result.append(on_result)
        engine.pipeline.on_event.append(on_event)

        async def periodic_state():
            while True:
                await asyncio.sleep(2.0)
                if clients:
                    await broadcast_state()

        task = asyncio.create_task(periodic_state())
        yield
        task.cancel()
        engine.stop()
        encode_pool.shutdown(wait=False)

    app = FastAPI(title="BatsEye", lifespan=lifespan)

    @app.middleware("http")
    async def no_stale_html(request, call_next):
        resp = await call_next(request)
        # hashed assets can be cached; the page that names them must not be
        if not request.url.path.startswith("/assets/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    async def sender(c: Client):
        loop = asyncio.get_running_loop()
        while True:
            await c.new_frame.wait()
            c.new_frame.clear()
            res = engine.pipeline.latest_result()
            if res is None or res.index == c.last_index:
                continue
            c.last_index = res.index
            data = await loop.run_in_executor(encode_pool, engine.build_frame, res, c.state)
            await c.ws.send_bytes(data)

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        c = Client(ws)
        clients.add(c)
        await ws.send_text(dumps(engine.state()))
        send_task = asyncio.create_task(sender(c))
        try:
            while True:
                msg = await ws.receive_json()
                replies, changed = await asyncio.get_running_loop().run_in_executor(
                    None, engine.handle, msg, c.state)
                for r in replies:
                    await ws.send_text(dumps(r))
                if changed:
                    await broadcast_state()
        except (WebSocketDisconnect, RuntimeError, asyncio.CancelledError):
            pass
        finally:
            send_task.cancel()
            clients.discard(c)

    @app.get("/api/version")
    def api_version():
        from .. import __version__
        return {"version": __version__}

    @app.post("/api/shutdown")
    def api_shutdown(request: Request):
        """Lets a newer BatsEye take over (localhost only)."""
        if request.client is None or request.client.host not in ("127.0.0.1", "::1", "localhost"):
            return Response(status_code=403)
        stop = getattr(app.state, "request_exit", None)
        if stop is None:
            return Response(status_code=501)
        engine.pipeline.emit("toast", {"level": "info", "message": "A newer BatsEye is starting; this one is closing."})
        stop()
        return {"ok": True}

    @app.get("/api/state")
    def api_state():
        return Response(dumps(engine.state()), media_type="application/json")

    @app.get("/api/eval.csv")
    def api_eval_csv():
        p = ex.TRIALS_CSV
        if not p.exists():
            return Response("no results yet\n", media_type="text/plain", status_code=404)
        return FileResponse(p, filename="batseye_trials.csv")

    @app.get("/api/report.zip")
    def api_report():
        pl = engine.pipeline
        calib = pl.calibration.summary() if pl.calibration is not None else {"loaded": False}
        data = ex.build_report_zip(calib, pl.calibration_path)
        name = f"batseye_report_{time.strftime('%Y%m%d-%H%M')}.zip"
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/board.png")
    def api_board():
        from ..calib.board import Board
        from ..tools_board import board_png_bytes
        return Response(board_png_bytes(Board(engine.store.cfg.board)), media_type="image/png",
                        headers={"Content-Disposition": "attachment; filename=batseye_charuco_board.png"})

    @app.get("/api/board.pdf")
    def api_board_pdf():
        from ..calib.board import Board
        from ..tools_board import board_pdf_bytes
        return Response(board_pdf_bytes(Board(engine.store.cfg.board)), media_type="application/pdf",
                        headers={"Content-Disposition": "attachment; filename=batseye_charuco_board.pdf"})

    if WEB_DIST.exists():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    else:
        @app.get("/")
        def no_ui():
            return HTMLResponse("<h1>BatsEye</h1><p>The dashboard hasn't been built. Run <code>npm run build</code> "
                                "in <code>web/</code>.</p>")

    return app
