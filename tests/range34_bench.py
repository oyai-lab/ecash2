import sys,time,json; sys.path.insert(0,'.')
from ecash2 import zk
from concurrent.futures import ThreadPoolExecutor
res={}
for bits in (30,34):
    r=zk.rand_scalar(); v=2**bits-7
    C=zk.ak.G1Point.multiexp_unchecked([zk.G,zk.H],[zk.sc(v),r])
    p=zk.range_prove(b"x",v,r,bits)
    ts=[]
    for _ in range(5):
        t=time.perf_counter(); assert zk.range_verify(b"x",C,p,bits); ts.append(time.perf_counter()-t)
    res[bits]={"verify_ms_median":round(sorted(ts)[2]*1000,1),"bytes":len(p)}

    sub=b"x"+zk.pt_bytes(C); step=zk.PT+4*zk.SC
    items=[(i,zk.pt(p[1+i*step:1+i*step+zk.PT]),p[1+i*step+zk.PT:1+(i+1)*step]) for i in range(bits)]
    f=lambda it: zk.bit_verify(sub+it[0].to_bytes(1,"big"),it[1],it[2])
    with ThreadPoolExecutor(2) as ex:
        ts=[]
        for _ in range(5):
            t=time.perf_counter(); assert all(ex.map(f,items)); ts.append(time.perf_counter()-t)
    res[bits]["verify_2threads_ms_median"]=round(sorted(ts)[2]*1000,1)
print(json.dumps(res))
