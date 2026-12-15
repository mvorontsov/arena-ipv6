#!/usr/bin/env python3
"""Persistent RouterOS API session per host, NO server-side '?' queries
(filter in Python). One login per host, reused across commands."""
import socket

_conns = {}

class LoginBlocked(Exception):
    """Login already failed once for this host — never retry automatically."""

class DeadConn:
    """Cached failure: raises without touching the network."""
    def __init__(self, err):
        self.err = err
    def cmd(self, *a, **k):
        raise LoginBlocked(f"previous login failed ({self.err}) — not retrying")

class Conn:
    def __init__(self, host, port=8728, timeout=10):
        self.host = host
        self.timeout = timeout
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.s.settimeout(timeout)

    def _read_len(self):
        b = self.s.recv(1)
        if not b: raise ConnectionError("closed")
        l = b[0]
        if l < 0x80: return l
        if l < 0xC0: return ((l & 0x3F) << 8) | self.s.recv(1)[0]
        n = l & 0x1F
        val = 0
        for _ in range(n):
            val = (val << 8) | self.s.recv(1)[0]
        return val

    def _read_word(self):
        l = self._read_len()
        if l == 0: return b""
        buf = b""
        while len(buf) < l:
            c = self.s.recv(l - len(buf))
            if not c: raise ConnectionError("closed")
            buf += c
        return buf

    def cmd(self, *words):
        data = b""
        for w in words:
            wb = str(w).encode(); l = len(wb)
            if l < 0x80: data += bytes([l])
            elif l < 0x4000: data += bytes([0x80 | (l >> 8), l & 0xFF])
            else: data += bytes([0xC0 | (l >> 16), (l >> 8) & 0xFF, l & 0xFF])
            data += wb
        data += b"\x00"
        self.s.sendall(data)
        out = []
        while True:
            w = self._read_word()
            if w == b"":
                return out
            row = {"_type": w.decode()}
            while True:
                a = self._read_word()
                if a == b"":
                    break
                s = a.decode(errors="replace")
                if s.startswith("="):
                    k, _, v = s[1:].partition("=")
                    row[k] = v
                elif s.startswith("."):
                    row["_index"] = s
                else:
                    row.setdefault("_extra", []).append(s)
            out.append(row)
            # response ends with !done / !trap / !fatal — no more sentences follow
            if row["_type"] in ("!done", "!trap", "!fatal"):
                if row["_type"] != "!done":
                    # RouterOS sends a trailing !done after !trap; consume it now or
                    # the NEXT command will read this stale response (desync).
                    self.s.settimeout(0.7)
                    try:
                        self._read_word(); self._read_word()
                    except Exception:
                        pass
                    finally:
                        self.s.settimeout(self.timeout)
                return out


def conn(host):
    c = _conns.get(host)
    if c is None:
        c = Conn(host)
        try:
            for row in c.cmd("/login", "=name=admin", "=password=labpass"):
                if row["_type"] == "!trap":
                    raise PermissionError(row.get("message"))
        except Exception as e:
            _conns[host] = DeadConn(e)
            raise
        _conns[host] = c
    return c


def _check(resp):
    for r in resp:
        if r["_type"] == "!trap":
            raise RuntimeError(r.get("message"))
    return resp


def rows(host, path):
    return [r for r in _check(conn(host).cmd(path + "/print")) if r["_type"] == "!re"]


def add(host, path, **attrs):
    return _check(conn(host).cmd(path + "/add", *[f"={k}={v}" for k, v in attrs.items()]))


def remove(host, path, row_id):
    return _check(conn(host).cmd(path + "/remove", f"=.id={row_id}"))


def ensure(host, path, pred, **attrs):
    if any(pred(r) for r in rows(host, path)):
        return False
    add(host, path, **attrs)
    return True


def remove_where(host, path, pred):
    n = 0
    for r in rows(host, path):
        if pred(r):
            remove(host, path, r[".id"]); n += 1
    return n

def set_row(host, path, row_id, **attrs):
    """Set properties on an existing item (RouterOS sends a trailing !done after
    a !trap — cmd() stops at the first terminal sentence, so drain the extra one)."""
    c = conn(host)
    out = c.cmd(path + "/set", f"=.id={row_id}", *[f"={k}={v}" for k, v in attrs.items()])
    if out and out[-1]["_type"] in ("!trap", "!fatal"):
        # consume the trailing !done so the next command doesn't read a stale response
        c.s.settimeout(0.7)
        try:
            c._read_word(); c._read_word()
        except Exception:
            pass
        finally:
            c.s.settimeout(10)
        raise RuntimeError(out[-1].get("message"))
    return out
