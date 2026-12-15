#!/usr/bin/env python3
"""Phase A+B: finish R1 and fully configure R2 — ONE login per router
(login throttling on CHR: never reconnect)."""
import sys, time
sys.path.insert(0, "/home/user/arena-ipv6/lab")
import ros_util as u

def login_or_wait(host):
    """One attempt; if RouterOS drops it (cooldown window), wait 150s and retry ONCE."""
    try:
        u.conn(host)
        return
    except Exception as e1:
        print(f"  login {host} failed ({e1}); waiting 150s for cooldown...", flush=True)
        time.sleep(150)
        u._conns.pop(host, None)
        u.conn(host)   # final attempt — raises -> abort

R1, R2 = "172.16.0.1", "10.10.0.1"   # R1 via LAN, R2 via tunnel (WAN API is firewalled by design)
results = []

def step(name, fn):
    try:
        fn(); results.append(("PASS", name)); print(f"  [PASS] {name}", flush=True)
    except Exception as e:
        results.append(("FAIL", f"{name}: {e}")); print(f"  [FAIL] {name}: {e}", flush=True)

# ============================== R1 ==============================
print("=== R1 (via LAN) ===", flush=True)
try:
    login_or_wait(R1)
except Exception as e:
    print(f"R1 LOGIN FAILED ({e}) — aborting without retries", flush=True)
    sys.exit(2)

def r1_wan_static():
    # remove DHCP client, then static address + default (document stage 1) — via LAN session
    u.remove_where(R1, "/ip/dhcp-client", lambda r: True)   # n=0 при повторном запуске — норма
    time.sleep(0.3)
    u.ensure(R1, "/ip/address",
             lambda r: r.get("address") == "11.11.11.12/24",
             address="11.11.11.12/24", interface="ether1")
    u.ensure(R1, "/ip/route",
             lambda r: r.get("dst-address") == "0.0.0.0/0" and r.get("gateway") == "11.11.11.11",
             **{"dst-address": "0.0.0.0/0", "gateway": "11.11.11.11", "comment": "default via ISP"})
    # drop temp address if left over
    u.remove_where(R1, "/ip/address", lambda r: r.get("address") == "11.11.11.13/24")
step("R1: dhcp-client → static 11.11.11.12 + default via 11.11.11.11", r1_wan_static)

step("R1: bridge1 + ether2 в мост", lambda: (
    u.ensure(R1, "/interface/bridge", lambda r: r.get("name") == "bridge1", name="bridge1"),
    u.ensure(R1, "/interface/bridge/port", lambda r: r.get("interface") == "ether2",
             bridge="bridge1", interface="ether2")))
step("R1: LAN 172.16.0.1/24 на bridge1", lambda: u.ensure(
    R1, "/ip/address", lambda r: r.get("address") == "172.16.0.1/24",
    address="172.16.0.1/24", interface="bridge1"))
step("R1: NAT masquerade out ether1", lambda: u.ensure(
    R1, "/ip/firewall/nat",
    lambda r: r.get("chain") == "srcnat" and r.get("out-interface") == "ether1",
    chain="srcnat", **{"out-interface": "ether1"}, action="masquerade", comment="NAT только в WAN"))

R1_RULES = [
    # input (accept rules; drop added LAST below)
    dict(chain="input", action="accept", **{"connection-state": "established,related"}, comment="in: established"),
    dict(chain="input", action="drop", **{"connection-state": "invalid"}, comment="in: invalid"),
    dict(chain="input", action="accept", **{"in-interface": "bridge1"}, comment="in: доверяем LAN"),
    dict(chain="input", action="accept", protocol="udp", **{"dst-port": "51820"}, comment="in: WireGuard"),
    dict(chain="input", action="accept", protocol="tcp", **{"dst-port": "179"}, **{"src-address": "172.16.0.0/24"}, comment="in: BGP от bird3"),
    dict(chain="input", action="accept", protocol="icmp", comment="in: ICMP v4"),
    dict(chain="input", action="accept", protocol="icmpv6", comment="in: ICMPv6 (нужен для IPv6, этап 8)"),
    # forward
    dict(chain="forward", action="accept", **{"connection-state": "established,related"}, comment="fwd: established"),
    dict(chain="forward", action="drop", **{"connection-state": "invalid"}, comment="fwd: invalid"),
    dict(chain="forward", action="accept", **{"in-interface": "bridge1", "out-interface": "ether1"}, comment="fwd: LAN → WAN"),
    dict(chain="forward", action="accept", **{"in-interface": "bridge1", "out-interface": "wg1"}, comment="fwd: LAN → туннель к R2"),
    dict(chain="forward", action="accept", **{"in-interface": "wg1", "out-interface": "bridge1"}, comment="fwd: туннель → LAN"),
    dict(chain="forward", action="accept", **{"in-interface": "wg1", "out-interface": "ether1"}, comment="fwd: туннель → WAN (возврат)"),
    # input drop LAST
    dict(chain="input", action="drop", comment="in: drop остального"),
    dict(chain="forward", action="drop", comment="fwd: drop остального"),
]
def r1_rules():
    for a in R1_RULES:
        u.ensure(R1, "/ip/firewall/filter",
                 lambda r, c=a["comment"]: r.get("comment") == c, **a)
step("R1: firewall (15 правил, input-drop последним)", r1_rules)

def r1_mangle():
    for comment, extra in (("MSS → туннель", {"out-interface": "wg1"}),
                           ("MSS ← туннель", {"in-interface": "wg1"})):
        u.ensure(R1, "/ip/firewall/mangle", lambda r, c=comment: r.get("comment") == c,
                 chain="forward", protocol="tcp", **{"tcp-flags": "syn"}, action="change-mss",
                 **{"new-mss": "1360"}, passthrough="yes", **extra, comment=comment)
step("R1: mangle MSS ×2", r1_mangle)

step("R1: wireguard wg1", lambda: u.ensure(
    R1, "/interface/wireguard", lambda r: r.get("name") == "wg1",
    name="wg1", **{"listen-port": "51820"}, comment="туннель к R2"))
step("R1: адрес 10.10.0.2/24 на wg1", lambda: u.ensure(
    R1, "/ip/address", lambda r: r.get("address") == "10.10.0.2/24",
    address="10.10.0.2/24", interface="wg1"))
PUB_R1 = [r for r in u.rows(R1, "/interface/wireguard") if r.get("name") == "wg1"][0]["public-key"]
print(f"  PUB_R1 = {PUB_R1}", flush=True)

# ============================== R2 ==============================
print("=== R2 ===", flush=True)
try:
    login_or_wait(R2)
except Exception as e:
    print(f"R2 LOGIN FAILED ({e}) — aborting without retries", flush=True)
    sys.exit(2)
step("R2: WAN dhcp-client (оставляем — адрес и default уже верные: 22.22.22.23, gw .22)", lambda: (
    [r for r in u.rows(R2, "/ip/dhcp-client") if r.get("status") == "bound"]
    and (_ for _ in ()).throw(RuntimeError("not bound")) if not
    any(r.get("status") == "bound" for r in u.rows(R2, "/ip/dhcp-client")) else None))
step("R2: маршрут 172.16.0.0/24 via 10.10.0.2", lambda: u.ensure(
    R2, "/ip/route", lambda r: r.get("dst-address") == "172.16.0.0/24",
    **{"dst-address": "172.16.0.0/24", "gateway": "10.10.0.2", "comment": "LAN R1 через туннель"}))
step("R2: NAT masquerade out ether1", lambda: u.ensure(
    R2, "/ip/firewall/nat",
    lambda r: r.get("chain") == "srcnat" and r.get("out-interface") == "ether1",
    chain="srcnat", **{"out-interface": "ether1"}, action="masquerade", comment="NAT всего в выход провайдера 2"))
step("R2: wireguard wg1 + 10.10.0.1/24", lambda: (
    u.ensure(R2, "/interface/wireguard", lambda r: r.get("name") == "wg1",
             name="wg1", **{"listen-port": "51820"}, comment="туннель к R1"),
    u.ensure(R2, "/ip/address", lambda r: r.get("address") == "10.10.0.1/24",
             address="10.10.0.1/24", interface="wg1")))
PUB_R2 = [r for r in u.rows(R2, "/interface/wireguard") if r.get("name") == "wg1"][0]["public-key"]
print(f"  PUB_R2 = {PUB_R2}", flush=True)
open("/home/user/arena-ipv6/lab/pub_r2.txt", "w").write(PUB_R2 + "\n")

step("R2: peer R1", lambda: u.ensure(
    R2, "/interface/wireguard/peers", lambda r: r.get("public-key") == PUB_R1,
    interface="wg1", **{"public-key": PUB_R1}, **{"allowed-address": "0.0.0.0/0,::/0"}, comment="R1"))
step("R1: peer R2 (endpoint-address 22.22.22.23:51820)", lambda: u.ensure(
    R1, "/interface/wireguard/peers", lambda r: r.get("public-key") == PUB_R2,
    interface="wg1", **{"public-key": PUB_R2},
    **{"endpoint-address": "22.22.22.23", "endpoint-port": "51820"},
    **{"allowed-address": "0.0.0.0/0,::/0"}, comment="R2"))

# R2 BGP + R1 BGP — verified recipe (ROS 7.21): instance FIRST (with as), then
# connection WITHOUT address-families/router-id (rejected as unknown params).
def bgp_setup(host, asn, router_id, local_addr, multihop=False):
    # 1) exactly one 'default' instance carrying the right as
    inst = [r for r in u.rows(host, "/routing/bgp/instance") if r.get("name") == "default"]
    if not inst:
        u.add(host, "/routing/bgp/instance", name="default", **{"as": asn})
        inst = [r for r in u.rows(host, "/routing/bgp/instance") if r.get("name") == "default"]
    keep = inst[0]
    if keep.get("as") != asn:
        u.set_row(host, "/routing/bgp/instance", keep[".id"], **{"as": asn})
    if keep.get("router-id") != router_id:
        u.set_row(host, "/routing/bgp/instance", keep[".id"], **{"router-id": router_id})
    # 2) connection (add only if missing — without rejected params)
    extra = {"multihop": "yes"} if multihop else {}
    u.ensure(host, "/routing/bgp/connection", lambda r: r.get("name") == "to-bird",
             name="to-bird", instance="default",
             **{"local.address": local_addr, "local.role": "ebgp"},
             **{"as": asn, "remote.address": "172.16.0.10", "remote.as": "65100"},
             connect="yes", listen="yes", **extra)
    # 3) drop duplicate instances, then (re)bind the connection — repairs a
    #    dangling reference if the bound duplicate was the one removed
    for extra_row in inst[1:]:
        u.remove(host, "/routing/bgp/instance", extra_row[".id"])
    cid = [r[".id"] for r in u.rows(host, "/routing/bgp/connection")
           if r.get("name") == "to-bird"][0]
    u.set_row(host, "/routing/bgp/connection", cid, instance="default")

step("R1: BGP instance default (as65001) + connection to-bird",
     lambda: bgp_setup(R1, "65001", "172.16.0.1", "172.16.0.1"))
step("R2: BGP instance default (as65002) + connection to-bird (multihop)",
     lambda: bgp_setup(R2, "65002", "10.10.0.1", "10.10.0.1", multihop=True))

# R2 firewall — forward FIRST, input-drop LAST (one session; established survives)
R2_RULES = [
    dict(chain="forward", action="accept", **{"connection-state": "established,related"}, comment="fwd: established"),
    dict(chain="forward", action="drop", **{"connection-state": "invalid"}, comment="fwd: invalid"),
    dict(chain="forward", action="accept", **{"in-interface": "wg1", "out-interface": "ether1"}, comment="fwd: туннель → WAN"),
    dict(chain="forward", action="accept", **{"in-interface": "ether1", "out-interface": "wg1"}, comment="fwd: WAN → туннель (возврат)"),
    dict(chain="input", action="accept", **{"connection-state": "established,related"}, comment="in: established"),
    dict(chain="input", action="drop", **{"connection-state": "invalid"}, comment="in: invalid"),
    dict(chain="input", action="accept", protocol="udp", **{"dst-port": "51820"}, comment="in: WireGuard"),
    dict(chain="input", action="accept", protocol="icmp", comment="in: ICMP v4"),
    dict(chain="input", action="accept", protocol="icmpv6", comment="in: ICMPv6"),
    dict(chain="input", action="accept", **{"in-interface": "wg1"}, comment="in: из туннеля (LAN R1, bird3)"),
    dict(chain="forward", action="drop", comment="fwd: drop остального"),
    dict(chain="input", action="drop", comment="in: drop остального"),   # LAST
]
def r2_rules():
    for a in R2_RULES:
        u.ensure(R2, "/ip/firewall/filter",
                 lambda r, c=a["comment"]: r.get("comment") == c, **a)
step("R2: firewall (12 правил, input-drop последним)", r2_rules)

# ============================== verify ==============================
print("=== VERIFY ===", flush=True)
def verify():
    checks = []
    addrs1 = [r.get("address") for r in u.rows(R1, "/ip/address")]
    checks.append(("R1 addrs", "11.11.11.12/24" in addrs1 and "172.16.0.1/24" in addrs1 and "10.10.0.2/24" in addrs1))
    rts1 = [(r.get("dst-address"), r.get("gateway")) for r in u.rows(R1, "/ip/route")
            if r.get("dynamic") in (None, "false")]   # 'false' — непустая строка!
    checks.append(("R1 default", ("0.0.0.0/0", "11.11.11.11") in rts1))
    checks.append(("R1 dhcp removed", len(u.rows(R1, "/ip/dhcp-client")) == 0))
    f1 = [r.get("comment") for r in u.rows(R1, "/ip/firewall/filter")]
    checks.append(("R1 filter 15", len(f1) == 15))
    m1 = [r.get("comment") for r in u.rows(R1, "/ip/firewall/mangle")]
    checks.append(("R1 mangle 2", len(m1) == 2))
    checks.append(("R1 nat", any(r.get("out-interface") == "ether1" for r in u.rows(R1, "/ip/firewall/nat"))))
    checks.append(("R1 wg peer", any(r.get("endpoint-address") == "22.22.22.23" and
                                     r.get("endpoint-port") == "51820"
                                     for r in u.rows(R1, "/interface/wireguard/peers"))))
    b1 = u.rows(R1, "/routing/bgp/connection")
    checks.append(("R1 bgp conn", any(r.get("name") == "to-bird" for r in b1)))
    i1 = [r for r in u.rows(R1, "/routing/bgp/instance") if r.get("name") == "default"]
    checks.append(("R1 instance x1 as65001", len(i1) == 1 and i1[0].get("as") == "65001"))
    addrs2 = [r.get("address") for r in u.rows(R2, "/ip/address")]
    checks.append(("R2 addrs", "22.22.22.23/24" in addrs2 and "10.10.0.1/24" in addrs2))
    rts2 = [(r.get("dst-address"), r.get("gateway")) for r in u.rows(R2, "/ip/route")]
    checks.append(("R2 routes", ("172.16.0.0/24", "10.10.0.2") in rts2 and any(d == "0.0.0.0/0" for d, g in rts2)))
    f2 = [r.get("comment") for r in u.rows(R2, "/ip/firewall/filter")]
    checks.append(("R2 filter 12", len(f2) == 12))
    checks.append(("R2 nat", any(r.get("out-interface") == "ether1" for r in u.rows(R2, "/ip/firewall/nat"))))
    checks.append(("R2 wg peer", any(r.get("public-key") == PUB_R1 for r in u.rows(R2, "/interface/wireguard/peers"))))
    b2 = u.rows(R2, "/routing/bgp/connection")
    checks.append(("R2 bgp conn", any(r.get("name") == "to-bird" for r in b2)))
    i2 = [r for r in u.rows(R2, "/routing/bgp/instance") if r.get("name") == "default"]
    checks.append(("R2 instance x1 as65002", len(i2) == 1 and i2[0].get("as") == "65002"))
    for name, ok in checks:
        print(f"  [{'OK' if ok else 'XX'}] {name}", flush=True)
        results.append(("PASS" if ok else "FAIL", name))
step("verify", verify)

print("\n=== SUMMARY ===", flush=True)
fails = [m for s, m in results if s == "FAIL"]
print(f"total {len(results)}, failed {len(fails)}")
for m in fails: print("  FAIL:", m)
sys.exit(1 if fails else 0)
