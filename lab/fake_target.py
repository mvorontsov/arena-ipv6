#!/usr/bin/env python3
"""Fake internet targets answering ICMP echo on the WAN taps.
Replaces the lo addresses: packets must ROUTE through R1/R2 to reach targets,
replies come back over the same path (real end-to-end validation)."""
import socket, struct, threading, sys

# tap -> set of fake target IPs answering there
TARGETS = {
    "tap-r1wan": {"198.51.100.1", "8.8.8.8"},
    "tap-r2wan": {"192.0.2.1"},
}
ETH_P_IP = 0x0800


def checksum(data):
    if len(data) % 2:
        data += b"\x00"
    s = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return ~s & 0xFFFF


def handle(ifname, targets):
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETH_P_IP))
    s.bind((ifname, 0))
    print(f"[fake-target] {ifname}: answers for {sorted(targets)}", flush=True)
    while True:
        try:
            frame, _ = s.recvfrom(65535)
        except Exception:
            continue
        if len(frame) < 42:
            continue
        eth_dst, eth_src, eth_type = frame[:6], frame[6:12], struct.unpack("!H", frame[12:14])[0]
        if eth_type != ETH_P_IP:
            continue
        ip = frame[14:]
        vihl = ip[0]
        ihl = (vihl & 0xF) * 4
        if (vihl >> 4) != 4 or len(ip) < ihl + 8:
            continue
        proto = ip[9]
        dst = socket.inet_ntoa(ip[16:20])
        src = socket.inet_ntoa(ip[12:16])
        if proto != 1 or dst not in targets:
            continue
        icmp = ip[ihl:]
        if icmp[0] != 8:  # echo request only
            continue
        # build echo reply: swap addrs, type=0, recompute checksums
        reply_ip = bytearray(ip[:ihl])
        reply_ip[12:16] = ip[16:20]
        reply_ip[16:20] = ip[12:16]
        reply_ip[10:12] = b"\x00\x00"
        ic = bytearray(icmp)
        ic[0] = 0
        ic[2:4] = b"\x00\x00"
        c = checksum(bytes(ic))
        ic[2:4] = struct.pack("!H", c)
        reply_ip[10:12] = struct.pack("!H", checksum(bytes(reply_ip)))
        # eth dst = original src (the router), eth src = original dst (this tap)
        frame_out = eth_src + eth_dst + b"\x08\x00" + bytes(reply_ip)
        try:
            s.send(frame_out)
            print(f"[fake-target] {ifname}: {dst} replied to {src}", flush=True)
        except Exception as e:
            print(f"[fake-target] send err: {e}", flush=True)


def main():
    for ifname, targets in TARGETS.items():
        threading.Thread(target=handle, args=(ifname, targets), daemon=True).start()
    threading.Event().wait()


if __name__ == "__main__":
    main()
