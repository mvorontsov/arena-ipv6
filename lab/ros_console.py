#!/usr/bin/env python3
"""Type commands into a QEMU guest console via QMP send-key."""
import socket, json, time, sys

QCODE = {}
for c in "abcdefghijklmnopqrstuvwxyz":
    QCODE[c] = c
for c in "0123456789":
    QCODE[c] = c
QCODE.update({
    "/": "slash", "-": "minus", ".": "dot", "=": "equal", "?": "question",
    " ": "spc", "\n": "ret", "\t": "tab", ",": "comma", ":": "semicolon",
    "[": "bracket_left", "]": "bracket_right", "_": "shift-minus",
    "!": "shift-1", "@": "shift-2", "#": "shift-3", "$": "shift-4",
    "&": "shift-7", "*": "shift-8", "(": "shift-9", ")": "shift-0",
    "'": "apostrophe", '"': "shift-apostrophe", "+": "shift-equal",
})

class QMP:
    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(10)
        self.s.connect(path)
        self.s.recv(4096)
        self.cmd("qmp_capabilities")

    def cmd(self, name, **args):
        msg = {"execute": name}
        if args:
            msg["arguments"] = args
        self.s.sendall((json.dumps(msg) + "\n").encode())
        while True:
            data = b""
            while not data.endswith(b"\n"):
                data += self.s.recv(4096)
            r = json.loads(data)
            if "return" in r or "error" in r:
                return r

    def type_str(self, text, delay=0.04):
        for ch in text:
            q = QCODE.get(ch)
            if q is None:
                raise ValueError(f"no qcode for {ch!r}")
            if q.startswith("shift-"):
                self.cmd("send-key", keys=[
                    {"type": "qcode", "data": "shift"},
                    {"type": "qcode", "data": q[6:]},
                ])
            else:
                self.cmd("send-key", keys=[{"type": "qcode", "data": q}])
            time.sleep(delay)

    def screendump(self, png_path):
        self.cmd("screendump", filename="/tmp/_dump.ppm")
        import zlib, struct
        with open("/tmp/_dump.ppm", "rb") as f:
            assert f.readline().strip() == b"P6"
            line = f.readline()
            while line.startswith(b"#"):
                line = f.readline()
            w, h = map(int, line.split())
            f.readline()
            data = f.read(w * h * 3)
        raw = b"".join(b"\x00" + data[y * w * 3:(y + 1) * w * 3] for y in range(h))
        def chunk(t, d):
            c = t + d
            return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c))
        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(raw, 6))
               + chunk(b"IEND", b""))
        with open(png_path, "wb") as f:
            f.write(png)

if __name__ == "__main__":
    # usage: ros_console.py /tmp/qmp-r1.sock "command\n" [out.png]
    q = QMP(sys.argv[1])
    time.sleep(0.3)
    q.type_str(sys.argv[2])
    time.sleep(1.0)
    out = sys.argv[3] if len(sys.argv) > 3 else "/tmp/console.png"
    q.screendump(out)
    print("wrote", out)
