"""What-if ceilings: hand the bot a benefit for free in a scenario COPY and see what it is worth."""
import math, sys
import bench
from bench import *
from fleet_sweep import Mix, table
raw = bench.scenario
def pads(s):
    for h in s["hubs"]: h["charge_pads"] = 14
def recon(s):  # zones sit on a hub, so they are scanned the moment they activate
    for z in s["recon_zones"]: z["x"], z["y"] = s["hubs"][0]["x"], s["hubs"][0]["y"]
def relay(s):  # every order already waits at the hub nearest its destination
    for o in s["orders"] + s["hidden_orders"]:
        o["hub_id"] = o["origin_hub_id"] = min(s["hubs"], key=lambda h: math.hypot(h["x"] - o["x"], h["y"] - o["y"]))["id"]
def heavycargo(s):
    for o in s["orders"]: o["weight"] = min(15.5, o["weight"] * 1.6)
def tight(s): s["fleet_budget"] = 750
T = dict(base=lambda s: None, pads=pads, recon=recon, relay=relay, heavycargo=heavycargo, tight=tight)
def go(job):
    def sc(n, k): s = raw(n, k); T[job[0].split(":")[0]](s); return s
    bench.scenario = sc
    return bench.run(job)
if __name__ == "__main__":
    bot, nv, s0 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); J = []
    for a in sys.argv[4:]:  # name[:H,S]
        _, _, f = a.partition(":"); J += jobs_for(a, bot, nv, s0, Mix(*map(int, f.split(","))) if f else None)
    with mp.get_context("fork").Pool(7) as p: table(p.map(go, J, chunksize=1))
