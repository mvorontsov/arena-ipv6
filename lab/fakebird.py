#!/usr/bin/env python3
"""Fake bird3 speaker (stand-in for the Debian host's bird daemon).

Emulates the document's /etc/bird/bird.conf:
  - local 172.16.0.10 as 65100, listens on :179 (MikroTik dials: connect=yes)
  - to_r1 (neighbor 172.16.0.1 as 65001): import all, export filter export_to_r1
      -> announces 192.0.2.0/24 next-hop 10.10.0.1  (list "via R2")
      -> announces 198.51.100.0/24 next-hop 11.11.11.11 (list "via R1")
  - to_r2 (neighbor 10.10.0.1 as 65002): export none (monitoring only)
"""
import socket, struct, threading, time, sys

MY_AS = 65100
MY_ID = 0xAC10000A          # 172.16.0.10
HOLD = 180
KEEPALIVE = 60
ANNOUNCE = [               # (prefix_bytes, plen, next_hop_str) — export_to_r1
    (bytes([192, 0, 2, 0]), 24, "10.10.0.1"),
    (bytes([198, 51, 100, 0]), 24, "11.11.11.11"),
]
log = lambda m: print(f"[fakebird] {m}", flush=True)


def hdr(msg_type, body):
    return b"\xff" * 16 + struct.pack("!HB", 19 + len(body), msg_type) + body


def make_open():
    # Version(1) MyAS(2) HoldTime(2) BGPID(4) OptParmLen(1)
    import os
    variant = os.environ.get("BGP_V", "full")
    body = struct.pack("!BHHI", 4, MY_AS, HOLD, MY_ID)
    if variant == "as4open":
        # advertise Support for 4-byte ASN (cap code 3) so AS_PATH uses 4-byte ASNs
        cap = bytes([3, 4]) + struct.pack("!I", MY_AS)
        params = bytes([2, len(cap)]) + cap          # Capabilities parameter (type 2)
        body += bytes([len(params)]) + params
    else:
        body += b"\x00"
    return hdr(1, body)


def make_keepalive():
    # BGP message types: 1=OPEN, 2=UPDATE, 3=NOTIFICATION, 4=KEEPALIVE
    return hdr(4, b"")


def ip4(s):
    return bytes(int(x) for x in s.split("."))


def make_updates():
    """One UPDATE per prefix: single path-attribute block + its NLRI.

    BGP_V env bisects RouterOS (3,11) reject:
      full (default) | nhself (NEXT_HOP=172.16.0.10) | empty (no attrs/prefixes)
      origin (only ORIGIN) | noas (ORIGIN+NEXT_HOP, no AS_PATH)
    """
    import os
    variant = os.environ.get("BGP_V", "full")
    if variant == "empty":
        return [hdr(2, struct.pack("!HH", 0, 0))]
    msgs = []
    for pfx, plen, nh in ANNOUNCE:
        if variant == "nhself":
            nh = "172.16.0.10"
        attrs = b""
        if variant not in ("noas",):
            attrs += bytes([0x40, 1, 1, 0])                            # ORIGIN=IGP
        if variant not in ("origin",):
            if variant == "as4open":
                # AS_PATH with 4-byte ASNs (AS4 negotiated via OPEN capability)
                attrs += bytes([0x40, 2, 6, 0, 1]) + struct.pack("!I", MY_AS)
            else:
                attrs += bytes([0x40, 2, 4, 0, 1]) + struct.pack("!H", MY_AS)  # AS_PATH (65100)
            attrs += bytes([0x40, 3, 4]) + ip4(nh)                     # NEXT_HOP
        body = struct.pack("!H", 0)                                # withdrawn = none
        body += struct.pack("!H", len(attrs)) + attrs              # total path attrs
        nbytes = (plen + 7) // 8                                   # NLRI: prefix in ceil(plen/8) bytes
        body += bytes([plen]) + pfx[:nbytes]
        msgs.append(hdr(2, body))
    return msgs


class Peer(threading.Thread):
    def __init__(self, sock, addr):
        super().__init__(daemon=True)
        self.s = sock
        self.addr = addr
        self.peer_as = None
        self.state = "open_sent"

    def run(self):
        self.s.settimeout(1.0)
        buf = b""
        established = False
        last_ka = time.time()
        deadline = time.time() + HOLD + 30
        try:
            while time.time() < deadline:
                # send keepalives / initial open
                if self.state == "open_sent" and not established:
                    pass
                try:
                    data = self.s.recv(4096)
                    if not data:
                        log(f"{self.addr}: FIN received (buf={len(buf)}B pending)")
                        break
                    log(f"{self.addr}: recv {len(data)}B: {data[:60].hex()}")
                    buf += data
                except socket.timeout:
                    data = b""
                # parse complete messages
                while len(buf) >= 19:
                    if buf[:16] != b"\xff" * 16:
                        log(f"{self.addr}: bad marker, drop")
                        return
                    mlen = struct.unpack("!H", buf[16:18])[0]
                    if mlen < 19 or len(buf) < mlen:
                        break
                    mtype = buf[18]
                    payload = buf[19:mlen]
                    buf = buf[mlen:]
                    self.on_msg(mtype, payload)
                    if mtype == 1 and not established:
                        # reply OPEN + KEEPALIVE, announce if peer is R1
                        self.s.sendall(make_open() + make_keepalive())
                        if self.peer_as == 65001:
                            time.sleep(0.3)
                            for upd in make_updates():
                                log(f"{self.addr}: send UPDATE {len(upd)}B: {upd[19:].hex()}")
                                self.s.sendall(upd)
                            log(f"{self.addr}: established (R1) -> announced {len(ANNOUNCE)} prefixes")
                        else:
                            log(f"{self.addr}: established (AS{self.peer_as}) -> export none")
                        established = True
                        self.state = "established"
                if established and time.time() - last_ka >= KEEPALIVE:
                    self.s.sendall(make_keepalive())
                    last_ka = time.time()
                if not established and time.time() > deadline:
                    break
        except Exception as e:
            import traceback
            log(f"{self.addr}: error {e}\n{traceback.format_exc()}")
        finally:
            try: self.s.close()
            except Exception: pass
            log(f"{self.addr}: closed")

    def on_msg(self, mtype, payload):
        if mtype == 1:
            log(f"{self.addr}: OPEN raw ({len(payload)}B): {payload[:20].hex()}")
            if len(payload) >= 10:
                ver, myas, hold, bgpid = struct.unpack_from("!BHHI", payload)
                self.peer_as = myas
                log(f"{self.addr}: OPEN v{ver} from AS{myas} hold={hold}")
        elif mtype == 4:
            pass  # keepalive
        elif mtype == 3:
            log(f"{self.addr}: NOTIFICATION full payload: {payload.hex()}")


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("172.16.0.10", 179))
    srv.listen(5)
    log("listening on 172.16.0.10:179 (AS65100)")
    while True:
        c, a = srv.accept()
        log(f"connection from {a}")
        Peer(c, a).start()


if __name__ == "__main__":
    main()
