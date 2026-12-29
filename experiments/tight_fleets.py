"""Fleet mix on tight-budget maps only (600-750): tight_fleets.py BOT SEED0 N H,S [H,S ...]; first mix is the reference."""
import statistics as q
from fleet_sweep import Mix
from private_suite import *
K = ["1_tight", "A_tight+heavy", "G_all"]; bot, s0, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); F = [tuple(map(int, a.split(","))) for a in sys.argv[4:]]
R = play_all([j for f in F for j in suite("H%dS%d" % f, bot, s0, n, K, Mix(*f))])
for f in F:
    r = [x for x in R if x["tag"] == "H%dS%d" % f]
    print("H%dS%d " % f + " ".join(f"{k}:{q.mean(x['score'] for x in r if x['kind']==k):.0f}(min {min(x['score'] for x in r if x['kind']==k):.0f})" for k in K), "crash", sum(x["crash"] for x in r), "nfz", sum(x["nfz"] for x in r), {x["budget"]: x["fleet"] for x in r})
for f in F[1:]: paired(R, "H%dS%d" % F[0], "H%dS%d" % f)
