import sys,os,json,statistics
sys.path.insert(0,os.getcwd()); sys.path.insert(0,os.path.join(os.getcwd(),'tests'))
from ecash2.core import Params, SEED_PRESETS, seed_preset
import seed_bench as sb
name='c64'; N=int(sys.argv[1])
arms={'on':sb.arm(Params(**seed_preset(name))),
      'on_nomiss':sb.arm(Params(**seed_preset(name,miss_reports=False))),
      'off':sb.arm(Params(**{k:v for k,v in SEED_PRESETS[name].items() if k in ('m','n','v','u')}))}
import random
RND=len(sys.argv)>3 and sys.argv[3]=='random'; rng=random.Random(3791); pos={k:[] for k in arms}
for _ in range(N):
  order=list(arms)
  if RND: rng.shuffle(order)
  for i,k in enumerate(order):
    sb.one(arms[k]); pos[k].append(i)
res={k:{m:sb.summary(st[m]) for m in ('pay_wall','pay_cpu','fold_wall','fold_cpu')} for k,st in arms.items()}
for k in ('on','on_nomiss'):
  res[k+'_vs_off_median']={m:round(res[k][m]['median']/res['off'][m]['median']-1,4) for m in ('pay_wall','pay_cpu','fold_wall','fold_cpu')}
res['order']='random' if RND else list(arms)
for k in arms:
  for i in range(len(arms)):
    xs=[w for w,j in zip(arms[k]['pay_wall'],pos[k]) if j==i]
    if xs: res.setdefault('pay_wall_median_by_position',{}).setdefault(k,{})[str(i)]=round(statistics.median(xs),4); res['payments_per_arm']=N
json.dump(res,open(sys.argv[2],'w'),indent=1)
print(json.dumps({k:v for k,v in res.items() if 'vs' in k}))
