"""夹具共用台架：拉起真实后端（独立临时库、开启测试钩子），走真实 HTTP 接口。"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"

FAILS: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  PASS {label}")
    else:
        print(f"  FAIL {label} :: {detail}")
        FAILS.append(label)


def finish(title: str) -> None:
    if FAILS:
        print(f"\n[{title}] {len(FAILS)} 项未过：{FAILS}")
        sys.exit(1)
    print(f"\n[{title}] 全部通过")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _req(method: str, url: str, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        urllib.parse.quote(url, safe=":/?=&"),
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return res.status, json.loads(res.read().decode() or "null")
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"raw": raw}


class Server:
    """独立临时库的后端进程；NETBOND_TEST_HOOKS=1 使 X-Test-Fault 头生效。"""

    def __init__(self, name: str):
        self.tmpdir = tempfile.TemporaryDirectory(prefix=f"netbond-{name}-")
        self.port = _free_port()
        env = dict(os.environ, NETBOND_DB=os.path.join(self.tmpdir.name, "t.db"), NETBOND_TEST_HOOKS="1")
        self.log = open(os.path.join(self.tmpdir.name, "server.log"), "w")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(self.port)],
            cwd=str(BACKEND), env=env, stdout=self.log, stderr=subprocess.STDOUT,
        )
        self.base = f"http://127.0.0.1:{self.port}"
        for _ in range(150):
            if self.proc.poll() is not None:
                self.log.flush()
                raise RuntimeError(f"后端未能启动，日志见 {self.log.name}")
            try:
                st, _ = self.get("/api/健康")
                if st == 200:
                    return
            except Exception:
                pass
            time.sleep(0.1)
        raise RuntimeError("后端健康检查超时")

    def get(self, path: str):
        return _req("GET", self.base + path)

    def post(self, path: str, body=None, headers=None):
        return _req("POST", self.base + path, body, headers)

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()
        self.tmpdir.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def onboard_full(srv: Server, name: str, serial: str):
    """满步入网：登记→开闸→下发→握手满三步（亮灯、有效证、会话已入网）。"""
    st, d = srv.post("/api/待入网册", {"name": name, "serial": serial})
    assert st == 200, d
    did = d["id"]
    st, s = srv.post("/api/配网闸/开闸", {"device_id": did})
    assert st == 200, s
    sid = s["id"]
    st, c = srv.post("/api/凭证匣/下发", {"device_id": did, "session_id": sid})
    assert st == 200, c
    for _ in range(3):
        st, _ = srv.post("/api/握手轨/推进一步", {"session_id": sid})
        assert st == 200
    return did, sid, c["id"]


def snapshot(srv: Server, did: int, sid: int) -> dict:
    """可核水位：会话归档态、在线灯、有效证、待入网册入网态、摘要计数。"""
    _, sessions = srv.get("/api/配网闸")
    _, lamps = srv.get("/api/在线灯")
    _, creds = srv.get("/api/凭证匣")
    _, devs = srv.get("/api/待入网册")
    _, summ = srv.get("/api/核读廊/摘要")
    sess = next(r for r in sessions if r["id"] == sid)
    lamp = next((r for r in lamps if r["device_id"] == did), None)
    valid = [c["id"] for c in creds if c["device_id"] == did and c["status"] == "有效"]
    dev = next(r for r in devs if r["id"] == did)
    return {
        "会话状态": sess["status"], "归档结果": sess.get("archive_result"),
        "灯": lamp["lamp"] if lamp else "熄", "有效证": sorted(valid),
        "入网态": dev["join_state"], "摘要": summ,
    }


def side_reads(srv: Server, label: str) -> dict:
    """旁读全走到：配网规、握手轨、回退痕、轮换口、核读廊关闸行。"""
    _, rules = srv.get("/api/配网规")
    _, steps = srv.get("/api/握手轨")
    _, marks = srv.get("/api/回退痕")
    _, jobs = srv.get("/api/轮换口")
    _, close_rows = srv.get("/api/核读廊?kind=关闸")
    print(f"  旁读[{label}] 配网规.close_mode={rules.get('close_mode')} "
          f"握手轨{len(steps)}行 回退痕{len(marks)}行 轮换口{len(jobs)}行 核读廊关闸行{len(close_rows)}行")
    return {"配网规": rules, "握手轨": steps, "回退痕": marks, "轮换口": jobs, "关闸行": close_rows}
