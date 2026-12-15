#!/usr/bin/env python3
"""Minimal DHCP server for the CHR lab stand.
Offers a fixed IP per interface (bound via SO_BINDTODEVICE)."""
import socket, struct, threading, sys

IFACES = {
    "tap-r1wan": {"ip": "11.11.11.12", "gw": "11.11.11.11", "mask": "255.255.255.0"},
    "tap-r2wan": {"ip": "22.22.22.23", "gw": "22.22.22.22", "mask": "255.255.255.0"},
}

def ip2b(s):
    return socket.inet_aton(s)

def parse_opts(data):
    opts, i = {}, 240
    while i < len(data):
        code = data[i]
        if code == 255:
            break
        if code == 0:
            i += 1
            continue
        ln = data[i + 1]
        opts[code] = data[i + 2:i + 2 + ln]
        i += 2 + ln
    return opts

def build_reply(req, msg_type, cfg):
    op, htype, hlen, hops = req[0], req[1], req[2], req[3]
    xid = struct.unpack("!I", req[4:8])[0]
    secs, flags = struct.unpack("!HH", req[8:12])
    ciaddr, yiaddr, siaddr, giaddr = req[16:20], b"\x00" * 4, b"\x00" * 4, req[24:28]
    chaddr = req[28:44]
    sname = req[44:108]
    file = req[108:236]
    cookie = b"\x63\x82\x53\x63"
    yi = ip2b(cfg["ip"])
    opts = bytes([
        53, 1, msg_type,          # message type
        54, 4]) + ip2b(cfg["gw"]) + bytes([   # server id
        1, 4]) + ip2b(cfg["mask"]) + bytes([  # subnet mask
        3, 4]) + ip2b(cfg["gw"]) + bytes([    # router
        6, 4]) + ip2b("8.8.8.8") + bytes([   # dns
        51, 4]) + struct.pack("!I", 3600) + bytes([  # lease
        255])
    hdr = struct.pack("!BBBBIHH", 2, htype, hlen, hops, xid, 0, flags)
    hdr += ciaddr + yi + siaddr + giaddr
    hdr += chaddr + sname + file
    return hdr + cookie + opts

def serve(ifname, cfg):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode() + b"\x00")
    s.bind(("", 67))
    print(f"[dhcpd] listening on {ifname} -> {cfg['ip']} gw {cfg['gw']}", flush=True)
    while True:
        data, addr = s.recvfrom(4096)
        if len(data) < 240 or data[236:240] != b"\x63\x82\x53\x63":
            continue
        opts = parse_opts(data)
        mtype = opts.get(53, b"\x00")[0]
        if mtype == 1:      # discover
            rtype = 2       # offer
        elif mtype == 3:    # request
            rtype = 5       # ack
        else:
            continue
        try:
            reply = build_reply(data, rtype, cfg)
            s.sendto(reply, ("255.255.255.255", 68))
            print(f"[dhcpd] {ifname}: {mtype} -> {rtype} ({cfg['ip']})", flush=True)
        except Exception as e:
            print(f"[dhcpd] {ifname}: error {e!r}", flush=True)

if __name__ == "__main__":
    threads = []
    for ifn, cf in IFACES.items():
        t = threading.Thread(target=serve, args=(ifn, cf), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join()
