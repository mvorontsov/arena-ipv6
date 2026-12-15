#!/usr/bin/env python3
"""Minimal ICMP traceroute (no traceroute binary on the box)."""
import socket, struct, sys, time, select

def checksum(data):
    if len(data) % 2:
        data += b"\x00"
    s = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return ~s & 0xFFFF

def trace(dst_ip, max_ttl=8, timeout=1.0, src="172.16.0.10"):
    dst = socket.inet_aton(dst_ip)
    srcb = socket.inet_aton(src)
    s = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP)
    s.settimeout(timeout)
    ident = 0x4242
    hops = []
    for ttl in range(1, max_ttl + 1):
        # echo request
        body = struct.pack("!BBHHH", 8, 0, 0, ident, ttl) + b"traceroute"
        csum = checksum(body)
        body = struct.pack("!BBHHH", 8, 0, csum, ident, ttl) + b"traceroute"
        iph = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 8 + len(body), 0, 0, 64, 1, 0, srcb, dst)
        iph = iph[:10] + struct.pack("!H", checksum(iph)) + iph[12:]
        s.sendto(iph + body, (dst_ip, 0))
        hop = None
        deadline = time.time() + timeout
        while time.time() < deadline:
            r, _, _ = select.select([s], [], [], max(0, deadline - time.time()))
            if not r:
                break
            pkt, addr = s.recvfrom(512)
            ihl = (pkt[0] & 0xF) * 4
            icmp = pkt[ihl:]
            itype = icmp[0]
            orig = pkt[ihl + 8:]  # embedded original IP header
            # verify it's ours: embedded dst == dst and id == ident (for echo reply)
            if itype == 11:  # time exceeded
                emb_dst = orig[16:20]
                if emb_dst == dst:
                    hop = (addr[0], "time-exceeded")
                    break
            elif itype == 0:  # echo reply
                rid = struct.unpack("!H", icmp[4:6])[0]
                if rid == ident:
                    hop = (addr[0], "reply")
                    break
        hops.append(hop)
        if hop and hop[1] == "reply":
            break
    print(f"trace to {dst_ip}:")
    for i, h in enumerate(hops, 1):
        if h is None:
            print(f"  {i}: *")
        else:
            print(f"  {i}: {h[0]}  ({h[1]})")

if __name__ == "__main__":
    for t in sys.argv[1:]:
        trace(t)
        print()
