"""Run rebuilds in bounded child processes.

Each job runs in its own child with RLIMIT_AS and a wall-clock timeout, so a
malformed or pathological job cannot stall the worker or the API. To keep
preview latency low, the next child is started ahead of time and has already
imported the kernel when a job arrives ("warm, single-use").
"""
from __future__ import annotations

import json
import os
import resource
import selectors
import subprocess
import sys
import time

DEFAULT_TIMEOUT_S = float(os.environ.get("SHOPFORGE_CAD_TIMEOUT_S", "60"))
DEFAULT_MEM_MB = int(os.environ.get("SHOPFORGE_CAD_MEM_MB", "2048"))
STARTUP_TIMEOUT_S = 120.0


def _limits(mem_mb: int):
    def apply():
        lim = mem_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (lim, lim))
    return apply


def _fail(code: str, message: str, **timings) -> dict:
    return {"status": "failed", "errors": [{"code": code, "message": message}], "checks": [], "conflicts": [], "files": {}, "timings_ms": timings}


def _readline(proc: subprocess.Popen, timeout_s: float) -> str | None:
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    try:
        if not sel.select(timeout_s):
            return None
        return proc.stdout.readline()
    finally:
        sel.close()


class WarmRunner:
    """A small pool of warm, single-use children (default 4)."""

    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S, mem_mb: int = DEFAULT_MEM_MB,
                 pool: int = int(os.environ.get("SHOPFORGE_CAD_WARM_POOL", "4"))):
        self.timeout_s, self.mem_mb, self.pool = timeout_s, mem_mb, max(1, pool)
        self._children: list[list] = []  # [proc, ready]
        self._retired: list[subprocess.Popen] = []

    def _spawn(self) -> None:
        env = {**os.environ, "PYTHONHASHSEED": "0"}
        proc = subprocess.Popen([sys.executable, "-m", "shopforge_cad.rebuild", "--serve-one"], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1, env=env,
                                preexec_fn=_limits(self.mem_mb))
        self._children.append([proc, False])

    def _fill(self) -> None:
        self._retired = [p for p in self._retired if p.poll() is None]
        while len(self._children) < self.pool:
            self._spawn()

    def _take_ready(self, timeout_s: float) -> subprocess.Popen | None:
        self._fill()
        child = self._children[0]
        if not child[1]:
            child[1] = _readline(child[0], timeout_s) == "READY\n"
        if not child[1]:
            child[0].kill(); self._children.pop(0)
            return None
        self._children.pop(0)
        return child[0]

    def warm(self) -> float:
        t0 = time.perf_counter()
        self._fill()
        for child in self._children:
            if not child[1]:
                child[1] = _readline(child[0], STARTUP_TIMEOUT_S) == "READY\n"
        return round((time.perf_counter() - t0) * 1000, 2)

    def run(self, req: dict) -> dict:
        t0 = time.perf_counter()
        proc = self._take_ready(STARTUP_TIMEOUT_S)
        if proc is None:
            return _fail("WORKER_STARTUP_FAILED", "CAD child did not become ready")
        t_ready = time.perf_counter()
        try:
            proc.stdin.write(json.dumps(req) + "\n"); proc.stdin.flush()
            line = _readline(proc, self.timeout_s)
            if line is None:
                proc.kill(); proc.wait()
                return _fail("REBUILD_TIMEOUT", f"rebuild exceeded {self.timeout_s}s")
            if not line.strip():
                rc = proc.wait()
                return _fail("REBUILD_CRASHED", f"child exited with {rc} (memory limit {self.mem_mb} MB)")
            res = json.loads(line)
        finally:
            self._retired.append(proc)  # let it exit on its own; reaped on next fill
            self._fill()                # pre-start a replacement while results are stored
        res.setdefault("timings_ms", {}).update({"wait_for_child_ms": round((t_ready - t0) * 1000, 2),
                                                 "process_wall": round((time.perf_counter() - t0) * 1000, 2)})
        return res

    def close(self) -> None:
        for proc, _ in self._children:
            if proc.poll() is None:
                proc.kill(); proc.wait()
        for proc in self._retired:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._children, self._retired = [], []
