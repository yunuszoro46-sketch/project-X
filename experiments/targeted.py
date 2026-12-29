"""Targeted paired tests for the v6 fixes: targeted.py double|locked|storms SEED0 N BOT_A BOT_B"""
import statistics as q
from private_suite import *
def double(s):  # each hub: second outage is announced while the first is still running
    s["hub_blackouts"] = [dict(id=f"B{i}{j}", hub_id=h["id"], warn_tick=25 + 20 * i + 50 * j, start_tick=40 + 20 * i + 50 * j, end_tick=80 + 20 * i + 50 * j)
                          for i, h in enumerate(s["hubs"]) for j in (0, 1, 2)]
def locked(s):  # surging storms parked on some hubs while NFZs cover the others, twice
    r = random.Random(s["id"]); H = s["hubs"][:]; r.shuffle(H); k = max(1, len(H) // 2); t = r.randint(45, 70)
    s["storms"] = [dict(id=f"S{i}", x=h["x"], y=h["y"], vx=0.3, vy=0.0, radius=90, surges=[dict(warn_tick=t - 5, start_tick=t + 5, end_tick=t + 50, surge_radius=165)]) for i, h in enumerate(H[:k])]
    s["no_fly_zones"] = [dict(id=f"N{i}{j}", x=h["x"] + 20, y=h["y"], radius=100, warn_tick=t - 15 + 90 * j, start_tick=t + 90 * j, end_tick=t + 45 + 90 * j) for i, h in enumerate(H[k:]) for j in (0, 1)]
def storms(s):  # five storms aimed at hubs, big surges, gale wind
    r=random.Random(s['id']); s['storms']=[]
    for i in range(5):
        h=r.choice(s['hubs']); a=r.uniform(0,6.28); d=r.uniform(100,300); v=r.uniform(1,5); t=r.randint(20,180)
        s['storms'].append(dict(id=f'S{i}',x=min(1000,max(0,h['x']+d*math.cos(a))),y=min(1000,max(0,h['y']+d*math.sin(a))),vx=-v*math.cos(a),vy=-v*math.sin(a),radius=95,surges=[dict(warn_tick=t-10,start_tick=t,end_tick=t+45,surge_radius=165)]))
    for w in s['wind_schedule']: w['vx']=r.uniform(-28,28); w['vy']=r.uniform(-28,28)
if __name__ == "__main__":
    f, s0, n, P = globals()[sys.argv[1]], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]; T = [Path(p).stem.replace("commit_crew_", "") for p in P]
    K = ["1_tight", "3_pads", "5_spoke", "7_hazard"] if f is double else ["1_tight", "2_heavy", "5_spoke", "7_hazard", "F_hazard+pads"]
    R = play_all([j for t, p in zip(T, P) for j in suite(t, p, s0, n, K, None, f)])
    for t in T:
        r = [x for x in R if x["tag"] == t]; print(f"{t}: mean {q.mean(x['score'] for x in r):.1f} crash {sum(x['crash'] for x in r)} nfz {sum(x['nfz'] for x in r)} inv {sum(x['inv'] for x in r)} fallback {sum(x['fb'] for x in r)} max tick {max(x['mx'] for x in r)}s")
    D = {(x["tag"], x["kind"], x["seed"]): x for x in R}
    for k, x in D.items():
        y = D[(T[1],) + k[1:]]
        if k[0] == T[0] and x["score"] != y["score"]: print("  differs", k[1:], x["score"], "->", y["score"], "crash", x["crash"], "->", y["crash"], "nfz", x["nfz"], "->", y["nfz"])
    paired(R, *T)
