#!/usr/bin/env python3
"""Apply the internet-gateway-setup.md configurations to the CHR stand (R1, R2).
Every command mirrors the document; failures are reported per step."""
import sys, time
from ros_api import RouterOS

R1, R2 = "172.16.0.1", "10.10.0.1"   # management (LAN / tunnel — WAN API закрыт firewall)
R1_WAN, R2_WAN = "11.11.11.12", "22.22.22.23"   # static WAN addresses (document)
R1_TMP, R2_TMP = "11.11.11.13", "22.22.22.24"   # temporary addresses during dhcp-client removal
results = []

def step(name, fn):
    try:
        fn()
        results.append(("PASS", name))
        print(f"  [PASS] {name}", flush=True)
    except Exception as e:
        results.append(("FAIL", f"{name}: {e}"))
        print(f"  [FAIL] {name}: {e}", flush=True)

def ensure(r, path, match, **attrs):
    """Add unless an item with given attribute values already exists.
    Полный print + фильтр в Python: серверные '?'-запросы десинхронизируют API."""
    rows = r.cmd(path + "/print")
    if any(x.get("_type") == "!re" and all(x.get(k) == v for k, v in match.items())
           for x in rows):
        return
    r.add(path, **attrs)

# ---------------------------------------------------------------- helpers
def remove_dhcp_and_set_static(r, tmp_ip, static_ip, gw):
    """Document stage 1: replace DHCP client with static WAN address + default route.
    Uses a temporary address so the API stays reachable."""
    # temp address
    ensure(r, "/ip/address", {"address": tmp_ip + "/24"}, address=tmp_ip + "/24", interface="ether1")
    # remove dhcp client (drops leased address + its default route)
    for row in r.items("/ip/dhcp-client"):
        r.remove("/ip/dhcp-client", **{".id": row[".id"]})
    time.sleep(0.5)
    # static WAN address (document command)
    ensure(r, "/ip/address", {"address": static_ip + "/24"}, address=static_ip + "/24", interface="ether1")
    # default route (document command)
    ensure(r, "/ip/route", {"dst-address": "0.0.0.0/0", "gateway": gw},
           **{"dst-address": "0.0.0.0/0", "gateway": gw, "comment": "default via ISP"})
    # drop the temp address (полный print + фильтр: '?'-запросы недопустимы)
    for row in [x for x in r.items("/ip/address") if x.get("address") == tmp_ip + "/24"]:
        r.remove("/ip/address", **{".id": row[".id"]})

# ================================================================ R1
print("=== R1 ===", flush=True)
r1 = RouterOS(R1)   # will reconnect as needed below

step("R1: bridge1 + ether2 в мост", lambda: (
    ensure(r1, "/interface/bridge", {"name": "bridge1"}, name="bridge1"),
    ensure(r1, "/interface/bridge/port", {"interface": "ether2"}, bridge="bridge1", interface="ether2"),
))

# WAN address swap (API reconnects to the static address afterwards)
def r1_wan():
    global r1
    remove_dhcp_and_set_static(r1, R1_TMP, R1_WAN, "11.11.11.11")
    time.sleep(0.5)
    r1 = RouterOS(R1)   # management по LAN — переживает смену WAN
step("R1: static WAN 11.11.11.12 + default via 11.11.11.11 (вместо DHCP)", r1_wan)

step("R1: LAN 172.16.0.1/24 на bridge1", lambda: ensure(
    r1, "/ip/address", {"address": "172.16.0.1/24"},
    address="172.16.0.1/24", interface="bridge1"))

step("R1: NAT masquerade только out ether1", lambda: ensure(
    r1, "/ip/firewall/nat", {"chain": "srcnat", "out-interface": "ether1"},
    chain="srcnat", **{"out-interface": "ether1"}, action="masquerade", comment="NAT только в WAN"))

# --- R1 filter rules (document 3.3) ---
R1_INPUT = [
    dict(chain="input", action="accept", **{"connection-state": "established,related"}, comment="in: established"),
    dict(chain="input", action="drop", **{"connection-state": "invalid"}, comment="in: invalid"),
    dict(chain="input", action="accept", **{"in-interface": "bridge1"}, comment="in: доверяем LAN"),
    dict(chain="input", action="accept", protocol="udp", **{"dst-port": "51820"}, comment="in: WireGuard"),
    dict(chain="input", action="accept", protocol="tcp", **{"dst-port": "179"}, **{"src-address": "172.16.0.0/24"}, comment="in: BGP от bird3"),
    dict(chain="input", action="accept", protocol="icmp", comment="in: ICMP v4"),
    dict(chain="input", action="accept", protocol="icmpv6", comment="in: ICMPv6 (нужен для IPv6, этап 8)"),
    dict(chain="input", action="drop", comment="in: drop остального"),
]
R1_FORWARD = [
    dict(chain="forward", action="accept", **{"connection-state": "established,related"}, comment="fwd: established"),
    dict(chain="forward", action="drop", **{"connection-state": "invalid"}, comment="fwd: invalid"),
    dict(chain="forward", action="accept", **{"in-interface": "bridge1", "out-interface": "ether1"}, comment="fwd: LAN → WAN"),
    dict(chain="forward", action="accept", **{"in-interface": "bridge1", "out-interface": "wg1"}, comment="fwd: LAN → туннель к R2"),
    dict(chain="forward", action="accept", **{"in-interface": "wg1", "out-interface": "bridge1"}, comment="fwd: туннель → LAN"),
    dict(chain="forward", action="accept", **{"in-interface": "wg1", "out-interface": "ether1"}, comment="fwd: туннель → WAN (возврат)"),
    dict(chain="forward", action="drop", comment="fwd: drop остального"),
]
for i, attrs in enumerate(R1_INPUT + R1_FORWARD):
    step(f"R1: filter rule #{i} ({attrs['comment']})", lambda a=attrs: ensure(
        r1, "/ip/firewall/filter", {"comment": a["comment"]}, **a))

# --- R1 mangle MSS (document 3.4) ---
for direction, extra in (("out", {"out-interface": "wg1"}), ("in", {"in-interface": "wg1"})):
    step(f"R1: mangle MSS {direction}-wg1", lambda e=extra, d=direction: ensure(
        r1, "/ip/firewall/mangle", {"comment": f"MSS {'→' if d=='out' else '←'} туннель"},
        chain="forward", protocol="tcp", **{"tcp-flags": "syn"}, action="change-mss",
        **{"new-mss": "1360"}, passthrough="yes", **e, comment=f"MSS {'→' if d=='out' else '←'} туннель"))

# --- R1 WireGuard (document stage 3) ---
step("R1: wireguard wg1 + адрес 10.10.0.2/24", lambda: (
    ensure(r1, "/interface/wireguard", {"name": "wg1"}, name="wg1", **{"listen-port": "51820"}, comment="туннель к R2"),
    ensure(r1, "/ip/address", {"address": "10.10.0.2/24"}, address="10.10.0.2/24", interface="wg1"),
))
PUB_R1 = [x for x in r1.items("/interface/wireguard") if x.get("name") == "wg1"][0]["public-key"]
print(f"  PUB_R1 = {PUB_R1}", flush=True)

# --- R1 BGP instance + connection (document stage 6; verified recipe ROS 7.21:
#     instance СНАЧАЛА с as, connection БЕЗ address-families/router-id) ---
def bgp_instance(r, asn, router_id):
    inst = [x for x in r.items("/routing/bgp/instance") if x.get("name") == "default"]
    if not inst:
        r.add("/routing/bgp/instance", name="default", **{"as": asn})
        inst = [x for x in r.items("/routing/bgp/instance") if x.get("name") == "default"]
    keep = inst[0]
    if keep.get("as") != asn:
        r.cmd("/routing/bgp/instance/set", **{".id": keep[".id"], "as": asn})
    if keep.get("router-id") != router_id:
        r.cmd("/routing/bgp/instance/set", **{".id": keep[".id"], "router-id": router_id})
    for extra in inst[1:]:
        r.remove("/routing/bgp/instance", **{".id": extra[".id"]})
    return keep

def r1_bgp():
    bgp_instance(r1, "65001", "172.16.0.1")
    ensure(r1, "/routing/bgp/connection", {"name": "to-bird"},
           name="to-bird", instance="default",
           **{"local.address": "172.16.0.1", "local.role": "ebgp"},
           **{"as": "65001", "remote.address": "172.16.0.10", "remote.as": "65100"},
           connect="yes", listen="yes")
    # (re)bind — чинит висящую привязку после удаления дубликата instance
    conn = [x for x in r1.items("/routing/bgp/connection") if x.get("name") == "to-bird"][0]
    r1.cmd("/routing/bgp/connection/set", **{".id": conn[".id"], "instance": "default"})
step("R1: BGP instance default (as65001) + connection to-bird", r1_bgp)

# ================================================================ R2
print("=== R2 ===", flush=True)
r2 = RouterOS(R2)

def r2_wan():
    global r2
    remove_dhcp_and_set_static(r2, R2_TMP, R2_WAN, "22.22.22.22")
    time.sleep(0.5)
    r2 = RouterOS(R2)   # management через туннель 10.10.0.1
step("R2: static WAN 22.22.22.23 + default via 22.22.22.22 (вместо DHCP)", r2_wan)

step("R2: маршрут 172.16.0.0/24 via 10.10.0.2", lambda: ensure(
    r2, "/ip/route", {"dst-address": "172.16.0.0/24"},
    **{"dst-address": "172.16.0.0/24", "gateway": "10.10.0.2", "comment": "LAN R1 через туннель"}))

step("R2: NAT masquerade out ether1", lambda: ensure(
    r2, "/ip/firewall/nat", {"chain": "srcnat", "out-interface": "ether1"},
    chain="srcnat", **{"out-interface": "ether1"}, action="masquerade", comment="NAT всего в выход провайдера 2"))

R2_FILTER = [
    dict(chain="input", action="accept", **{"connection-state": "established,related"}, comment="in: established"),
    dict(chain="input", action="drop", **{"connection-state": "invalid"}, comment="in: invalid"),
    dict(chain="input", action="accept", protocol="udp", **{"dst-port": "51820"}, comment="in: WireGuard"),
    dict(chain="input", action="accept", protocol="icmp", comment="in: ICMP v4"),
    dict(chain="input", action="accept", protocol="icmpv6", comment="in: ICMPv6"),
    dict(chain="input", action="accept", **{"in-interface": "wg1"}, comment="in: из туннеля (LAN R1, bird3)"),
    dict(chain="input", action="drop", comment="in: drop остального"),
    dict(chain="forward", action="accept", **{"connection-state": "established,related"}, comment="fwd: established"),
    dict(chain="forward", action="drop", **{"connection-state": "invalid"}, comment="fwd: invalid"),
    dict(chain="forward", action="accept", **{"in-interface": "wg1", "out-interface": "ether1"}, comment="fwd: туннель → WAN"),
    dict(chain="forward", action="accept", **{"in-interface": "ether1", "out-interface": "wg1"}, comment="fwd: WAN → туннель (возврат)"),
    dict(chain="forward", action="drop", comment="fwd: drop остального"),
]
for i, attrs in enumerate(R2_FILTER):
    step(f"R2: filter rule #{i} ({attrs['comment']})", lambda a=attrs: ensure(
        r2, "/ip/firewall/filter", {"comment": a["comment"]}, **a))

step("R2: wireguard wg1 + адрес 10.10.0.1/24", lambda: (
    ensure(r2, "/interface/wireguard", {"name": "wg1"}, name="wg1", **{"listen-port": "51820"}, comment="туннель к R1"),
    ensure(r2, "/ip/address", {"address": "10.10.0.1/24"}, address="10.10.0.1/24", interface="wg1"),
))
PUB_R2 = [x for x in r2.items("/interface/wireguard") if x.get("name") == "wg1"][0]["public-key"]
print(f"  PUB_R2 = {PUB_R2}", flush=True)

# peers (document stage 3)
step("R1: peer R2 (endpoint-address 22.22.22.23:51820, allowed 0.0.0.0/0,::/0)", lambda: ensure(
    r1, "/interface/wireguard/peers", {"public-key": PUB_R2},
    interface="wg1", **{"public-key": PUB_R2},
    **{"endpoint-address": "22.22.22.23", "endpoint-port": "51820"},
    **{"allowed-address": "0.0.0.0/0,::/0"}, comment="R2"))
step("R2: peer R1 (allowed 0.0.0.0/0,::/0)", lambda: ensure(
    r2, "/interface/wireguard/peers", {"public-key": PUB_R1},
    interface="wg1", **{"public-key": PUB_R1},
    **{"allowed-address": "0.0.0.0/0,::/0"}, comment="R1"))

def r2_bgp():
    bgp_instance(r2, "65002", "10.10.0.1")
    ensure(r2, "/routing/bgp/connection", {"name": "to-bird"},
           name="to-bird", instance="default",
           **{"local.address": "10.10.0.1", "local.role": "ebgp"},
           **{"as": "65002", "remote.address": "172.16.0.10", "remote.as": "65100"},
           multihop="yes", connect="yes", listen="yes")
    conn = [x for x in r2.items("/routing/bgp/connection") if x.get("name") == "to-bird"][0]
    r2.cmd("/routing/bgp/connection/set", **{".id": conn[".id"], "instance": "default"})
step("R2: BGP instance default (as65002) + connection to-bird (multihop)", r2_bgp)

# ================================================================ summary
print("\n=== SUMMARY ===", flush=True)
fails = [m for s, m in results if s == "FAIL"]
print(f"total: {len(results)}, passed: {len(results)-len(fails)}, failed: {len(fails)}")
for m in fails:
    print("  FAIL:", m)
sys.exit(1 if fails else 0)
