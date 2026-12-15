#!/usr/bin/env python3
"""Minimal RouterOS API client (TCP 8728). Grammar (verified empirically):
word = [len][bytes] (no trailing zero), sentence ends with a zero-length word (0x00)."""
import socket


def _enc_len(n):
    if n < 0x80:
        return bytes([n])
    if n < 0x4000:
        return bytes([0x80 | (n >> 8), n & 0xFF])
    return bytes([0xC0 | (n >> 16), (n >> 8) & 0xFF, n & 0xFF])


class RouterOS:
    def __init__(self, host, user="admin", password="labpass", port=8728, timeout=15):
        self.timeout = timeout
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.f = self.s.makefile("rb")
        self._login(user, password)

    def _read_exact(self, n):
        buf = b""
        while len(buf) < n:
            c = self.f.read(n - len(buf))
            if not c:
                raise ConnectionError("connection closed")
            buf += c
        return buf

    def _read_word(self):
        b = self._read_exact(1)
        if b[0] & 0x80 == 0:
            ln = b[0]
        elif b[0] & 0xC0 == 0xC0:
            rest = self._read_exact(2)
            ln = ((b[0] & 0x3F) << 16) | (rest[0] << 8) | rest[1]
        else:
            rest = self._read_exact(1)
            ln = ((b[0] & 0x3F) << 8) | rest[0]
        if ln == 0:
            return None
        return self._read_exact(ln)

    def _read_sentence(self):
        words = []
        while True:
            w = self._read_word()
            if w is None:
                return words
            words.append(w)

    def _send(self, words):
        buf = b""
        for w in words:
            if isinstance(w, str):
                w = w.encode()
            buf += _enc_len(len(w)) + w
        buf += b"\x00"
        self.s.sendall(buf)

    @staticmethod
    def _sentence_to_dict(words):
        item = {"_type": words[0].decode(errors="replace")}
        for w in words[1:]:
            w = w.decode(errors="replace")
            if w.startswith("="):
                k, _, v = w[1:].partition("=")
                item[k] = v
            elif w.startswith("."):
                item["_index"] = w
        return item

    def _read_all(self):
        out = []
        while True:
            sentence = self._read_sentence()
            if not sentence:
                continue
            item = self._sentence_to_dict(sentence)
            out.append(item)
            if item["_type"] in ("!done", "!trap", "!fatal"):
                if item["_type"] != "!done":
                    # RouterOS sends a trailing !done after !trap — consume it now
                    # or the next command reads this stale response (desync).
                    self.s.settimeout(0.7)
                    try:
                        self._read_sentence()
                    except Exception:
                        pass
                    finally:
                        self.s.settimeout(self.timeout)
                return out

    def _login(self, user, password):
        self._send(["/login", f"=name={user}", f"=password={password}"])
        replies = self._read_all()
        bad = [r for r in replies if r["_type"] in ("!trap", "!fatal")]
        if bad:
            raise PermissionError(bad)
        return replies

    def cmd(self, command, **attrs):
        words = [command]
        for k, v in attrs.items():
            words.append(f"={k}={v}")
        self._send(words)
        return self._read_all()

    def items(self, path, **query):
        """Run print, return list of !re items (without _type)."""
        q = ""
        if query:
            q = "?" + "&".join(f"{k}={v}" for k, v in query.items())
        rows = self.cmd(path + "/print" + q)
        return [r for r in rows if r["_type"] == "!re"]

    def add(self, path, **attrs):
        rows = self.cmd(path + "/add", **attrs)
        bad = [r for r in rows if r["_type"] in ("!trap", "!fatal")]
        if bad:
            raise RuntimeError(f"{path}/add failed: {bad}")
        return rows

    def remove(self, path, **attrs):
        rows = self.cmd(path + "/remove", **attrs)
        bad = [r for r in rows if r["_type"] in ("!trap", "!fatal")]
        if bad:
            raise RuntimeError(f"{path}/remove failed: {bad}")
        return rows


if __name__ == "__main__":
    import sys
    r = RouterOS(sys.argv[1])
    print("identity:", r.items("/system/identity"))
    for row in r.items("/interface"):
        print(" iface:", row.get("name"), row.get("type"), row.get("mac-address"))
    print(" addrs:", [(a.get("address"), a.get("interface")) for a in r.items("/ip/address")])
    print(" dhcp:", r.items("/ip/dhcp-client"))
