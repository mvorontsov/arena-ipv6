#!/usr/bin/env python3
"""R2 full configuration — ONE API login (throttle-aware)."""
import sys, time
sys.path.insert(0, "/home/user/arena-ipv6/lab")
import ros_util as u

R2 = "10.10.0.1"          # management via tunnel (R2 WAN API is firewalled by design)
PUB_R1 = "+aC56uzoxFFH9M2tlxxnFuTWxVxM0dCJ4/zun2BmNRg="
results = []

def step(name, fn):
    try:
        fn(); results.append(("PASS", name)); print(f"  [PASS] {name}", flush=True)
    except Exception as e:
        results.append(("FAIL", f"{name}: {e}")); print(f"  [FAIL] {name}: {e}", flush=True)
        raise

print("=== R2 ===", flush=True)
step("R2: login", lambda: u.conn(R2))

step("R2: dhcp-client bound (22.22.22.23, gw .22)", lambda: (
    None if any(r.get("status") == "bound" for r in u.rows(R2, "/ip/dhcp-client"))
    else (_ for _ in ()).throw(RuntimeError("not bound"))))

step("R2: маршрут 172.16.0.0/24 via 10.10.0.2", lambda: u.ensure(
    R2, "/ip/route", lambda r: r.get("dst-address") == "172.16.0.0/24",
    **{"dst-address": "172.16.0.0/24", "gateway": "10.10.0.2", "comment": "LAN R1 через туннель"}))

step("R2: NAT masquerade out ether1", lambda: u.ensure(
    R2, "/ip/firewall/nat",
    lambda r: r.get("chain") == "srcnat" and r.get("out-interface") == "ether1",
    chain="srcnat", **{"out-interface": "ether1"}, action="masquerade",
    comment="NAT всего в выход провайдера 2"))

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
    interface="wg1", **{"public-key": PUB_R1},
    **{"allowed-address": "0.0.0.0/0,::/0"}, comment="R1"))

# Verified recipe (ROS 7.21): instance FIRST with as, connection WITHOUT
# address-families/router-id (rejected as unknown parameters).
def bgp_r2():
    inst = [r for r in u.rows(R2, "/routing/bgp/instance") if r.get("name") == "default"]
    if not inst:
        u.add(R2, "/routing/bgp/instance", name="default", **{"as": "65002"})
        inst = [r for r in u.rows(R2, "/routing/bgp/instance") if r.get("name") == "default"]
    keep = inst[0]
    if keep.get("as") != "65002":
        u.set_row(R2, "/routing/bgp/instance", keep[".id"], **{"as": "65002"})
    if keep.get("router-id") != "10.10.0.1":
        u.set_row(R2, "/routing/bgp/instance", keep[".id"], **{"router-id": "10.10.0.1"})
    u.ensure(R2, "/routing/bgp/connection", lambda r: r.get("name") == "to-bird",
             name="to-bird", instance="default",
             **{"local.address": "10.10.0.1", "local.role": "ebgp"},
             **{"as": "65002", "remote.address": "172.16.0.10", "remote.as": "65100"},
             multihop="yes", connect="yes", listen="yes")
    for extra in inst[1:]:
        u.remove(R2, "/routing/bgp/instance", extra[".id"])
    cid = [r[".id"] for r in u.rows(R2, "/routing/bgp/connection")
           if r.get("name") == "to-bird"][0]
    u.set_row(R2, "/routing/bgp/connection", cid, instance="default")
step("R2: BGP instance default (as65002) + connection to-bird (multihop)", bgp_r2)

# firewall: forward first, input-drop LAST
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
    dict(chain="input", action="drop", comment="in: drop остального"),
]
def r2_rules():
    for a in R2_RULES:
        u.ensure(R2, "/ip/firewall/filter",
                 lambda r, c=a["comment"]: r.get("comment") == c, **a)
step("R2: firewall (12 правил, input-drop последним)", r2_rules)

# verify while session alive
print("=== R2 VERIFY ===", flush=True)
checks = []
addrs2 = [r.get("address") for r in u.rows(R2, "/ip/address")]
checks.append(("R2 addrs 22.22.22.23+10.10.0.1", "22.22.22.23/24" in addrs2 and "10.10.0.1/24" in addrs2))
rts2 = [(r.get("dst-address"), r.get("gateway")) for r in u.rows(R2, "/ip/route")]
checks.append(("R2 route LAN", ("172.16.0.0/24", "10.10.0.2") in rts2))
checks.append(("R2 default exists", any(d == "0.0.0.0/0" for d, g in rts2)))
f2 = [r.get("comment") for r in u.rows(R2, "/ip/firewall/filter")]
checks.append((f"R2 filter {len(f2)}/12", len(f2) == 12))
checks.append(("R2 nat", any(r.get("out-interface") == "ether1" for r in u.rows(R2, "/ip/firewall/nat"))))
checks.append(("R2 wg peer R1", any(r.get("public-key") == PUB_R1 for r in u.rows(R2, "/interface/wireguard/peers"))))
checks.append(("R2 bgp conn", any(r.get("name") == "to-bird" for r in u.rows(R2, "/routing/bgp/connection"))))
i2 = [r for r in u.rows(R2, "/routing/bgp/instance") if r.get("name") == "default"]
checks.append(("R2 instance x1 as65002", len(i2) == 1 and i2[0].get("as") == "65002"))
wg2 = [r for r in u.rows(R2, "/interface/wireguard") if r.get("name") == "wg1"]
checks.append(("R2 wg1 running", wg2 and wg2[0].get("running") == "true"))
for name, ok in checks:
    print(f"  [{'OK' if ok else 'XX'}] {name}", flush=True)
    results.append(("PASS" if ok else "FAIL", name))

fails = [m for s, m in results if s == "FAIL"]
print(f"\nR2: total {len(results)}, failed {len(fails)}")
sys.exit(1 if fails else 0)
