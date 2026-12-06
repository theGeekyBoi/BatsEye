"""The WebSocket protocol through FastAPI's test client."""
import json

from fastapi.testclient import TestClient

from batseye.config import ConfigStore
from batseye.engine import Engine
from batseye.server.app import create_app


def test_websocket_state_and_frames():
    e = Engine(ConfigStore(persist=False))
    e.start("synthetic")
    app = create_app(e)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            state = json.loads(ws.receive_text())
            assert state["type"] == "state" and state["source"]["kind"] == "synthetic"
            got_frame = False
            for _ in range(50):
                m = ws.receive()
                if m.get("bytes"):
                    data = m["bytes"]
                    hl = int.from_bytes(data[:4], "little")
                    header = json.loads(data[4 : 4 + hl])
                    assert header["type"] == "frame"
                    got_frame = True
                    break
            assert got_frame
        r = client.get("/api/board.pdf")
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
