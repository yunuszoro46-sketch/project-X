"""One-at-a-time constant sweep: param_sweep.py BOT NVAR SEED0 NAME=VALUE ..."""
import ast, sys
from bench import *
bot, nv, s0 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
jobs = jobs_for("default", bot, nv, s0)
for a in sys.argv[4:]:
    jobs += jobs_for(a, bot, nv, s0, None, {k: ast.literal_eval(v) for k, v in (kv.split("=") for kv in a.split(";"))})
summary(run_all(jobs))
