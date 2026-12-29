"""compare.py NVAR SEED0|pSEED0 "v3||" "v4||" ... each item is bot|heavies,scouts|CONST=VALUE;... (p = private-like maps). Run from the repo root."""
import sys,ast,statistics as q; sys.path.insert(0,"experiments")
from fleet_sweep import *
# y.py nvar seed0 maps? "bot|h,s|K=V;K=V"
nv,s0=int(sys.argv[1]),int(sys.argv[2].strip('p')); PR=sys.argv[2][0]=='p'; J=[]; P={'v3':'experiments/commit_crew_v3_fleet.py','w':'experiments/wip.py','v5':'experiments/commit_crew_v5_pads.py','v4':'experiments/commit_crew_v4_planner.py'}
for a in sys.argv[3:]:
    b,f,c=a.split('|'); c={k:ast.literal_eval(v) for k,v in (x.split('=') for x in c.split(';') if x)}
    J+=jobs_for(a[:30],P[b],nv,s0,Mix(*map(int,f.split(','))) if f else None,c,PR)
R=run_all(J); table(R); T=list(dict.fromkeys(r['tag'] for r in R))
D={(r['tag'],r['map'],r['k']):r['score'] for r in R if r['k'] is not None}
for t in T[1:]:
    d={k:D[k]-D[(T[0],)+k[1:]] for k in D if k[0]==t}; v=list(d.values())
    print(f"{t:<30} vs {T[0]}: {q.mean(v):+.2f} +/- {q.stdev(v)/len(v)**.5:.2f} n={len(v)}  "+" ".join(f"{m[:6]}:{q.mean(x for k,x in d.items() if k[1]==m):+.0f}" for m in MAPS))
print('cpu s/map mean, max; worst tick s:',{t:(round(q.mean(r['cpu'] for r in R if r['tag']==t),1),round(max(r['cpu'] for r in R if r['tag']==t),1),round(max(r['tickmax'] for r in R if r['tag']==t),2)) for t in T})
