use blst::*;
use sha2::{Digest, Sha512};
use std::ops::{Add, Mul, Neg, Sub};
use std::panic::catch_unwind;
use std::slice::from_raw_parts as raw;
use std::sync::OnceLock;

const MAXN: usize = 1024;
const DST: &[u8] = b"ecash2-compact-v1";
type Aff = blst_p1_affine;

#[derive(Clone, Copy)]
struct Fr(blst_fr);
macro_rules! op {
    ($t:ident, $m:ident, $f:ident) => {
        impl $t for Fr {
            type Output = Fr;
            #[inline]
            fn $m(self, o: Fr) -> Fr { let mut r = blst_fr::default(); unsafe { $f(&mut r, &self.0, &o.0) }; Fr(r) }
        }
    };
}
op!(Add, add, blst_fr_add);
op!(Sub, sub, blst_fr_sub);
op!(Mul, mul, blst_fr_mul);
impl Neg for Fr { type Output = Fr; fn neg(self) -> Fr { Fr::n(0) - self } }

impl Fr {
    fn n(x: u64) -> Fr { let mut r = blst_fr::default(); unsafe { blst_fr_from_uint64(&mut r, [x, 0, 0, 0].as_ptr()) }; Fr(r) }
    fn inv(self) -> Fr { let mut r = blst_fr::default(); unsafe { blst_fr_inverse(&mut r, &self.0) }; Fr(r) }
    fn exact(b: &[u8]) -> Option<Fr> {
        let (mut s, mut r) = (blst_scalar::default(), blst_fr::default());
        s.b.copy_from_slice(b);
        unsafe {
            if !blst_scalar_fr_check(&s) { return None }
            blst_fr_from_scalar(&mut r, &s);
        }
        Some(Fr(r))
    }
    fn le(self) -> [u8; 32] {
        let mut s = blst_scalar::default();
        unsafe { blst_scalar_from_fr(&mut s, &self.0) };
        s.b
    }
}

fn hs(parts: &[&[u8]]) -> blst_scalar {
    let mut h = Sha512::new();
    for p in parts { h.update((p.len() as u32).to_be_bytes()); h.update(p); }
    let (d, mut s) = (h.finalize(), blst_scalar::default());
    unsafe { blst_scalar_from_le_bytes(&mut s, d.as_ptr(), 64) };
    s
}

struct Transcript([u8; 32]);
impl Transcript {
    fn challenge(&mut self, tag: &[u8], msgs: &[&[u8]]) -> Option<Fr> {
        let t = [b"ecash2-compact-", tag].concat();
        let mut parts: Vec<&[u8]> = vec![&t, &self.0];
        parts.extend(msgs);
        let s = hs(&parts);
        if s.b == [0u8; 32] { return None }
        self.0 = s.b;
        Fr::exact(&s.b)
    }
}

fn is_inf(p: &Aff) -> bool { unsafe { blst_p1_affine_is_inf(p) } }

fn pt(b: &[u8]) -> Option<Aff> {
    let mut p = Aff::default();
    unsafe {
        if blst_p1_uncompress(&mut p, b.as_ptr()) != BLST_ERROR::BLST_SUCCESS { return None }
        if !is_inf(&p) && !blst_p1_affine_in_g1(&p) { return None }
    }
    Some(p)
}

fn xy(b: &[u8]) -> Option<Aff> {
    let mut p = Aff::default();
    if b.iter().all(|x| *x == 0) { return Some(p) }
    if b[0] & 0xe0 != 0 { return None }
    (unsafe { blst_p1_deserialize(&mut p, b.as_ptr()) } == BLST_ERROR::BLST_SUCCESS).then_some(p)
}

fn hash_pt(msg: &[u8], dst: &[u8]) -> Aff {
    let (mut j, mut a) = (blst_p1::default(), Aff::default());
    unsafe {
        blst_hash_to_g1(&mut j, msg.as_ptr(), msg.len(), dst.as_ptr(), dst.len(), std::ptr::null(), 0);
        blst_p1_to_affine(&mut a, &j);
    }
    a
}

struct Bases { g: Vec<Aff>, h: Vec<Aff>, ghu: [Aff; 3] }
fn bases() -> &'static Bases {
    static B: OnceLock<Bases> = OnceLock::new();
    B.get_or_init(|| {
        let v = |t: u8| (0..MAXN as u32).map(|i| hash_pt(&[&[t][..], &i.to_be_bytes()].concat(), DST)).collect();
        Bases { g: v(b'g'), h: v(b'h'),
                ghu: [unsafe { *blst_p1_affine_generator() }, hash_pt(b"H", b"ecash2-pedersen-H-v1"), hash_pt(b"U", DST)] }
    })
}

fn size(widths: &[u8]) -> Option<usize> {
    let sum: usize = widths.iter().map(|b| *b as usize).sum();
    if widths.is_empty() || widths.iter().any(|b| !(1..=63).contains(b)) || sum > MAXN { return None }
    Some(sum.next_power_of_two())
}

struct Acc { g: Vec<Fr>, h: Vec<Fr>, ghu: [Fr; 3], pts: Vec<Aff>, ks: Vec<Fr> }

fn equation(ctx: &[u8], widths: &[u8], vs: &[u8], proof: &[u8], rnd: &[u8], acc: &mut Acc) -> Option<()> {
    let n = size(widths)?;
    let rounds = n.trailing_zeros() as usize;
    if vs.len() != 96 * widths.len() || proof.len() != (4 + 2 * rounds) * 48 + 160 { return None }
    let p: Vec<&[u8]> = proof[..192].chunks(48).collect();
    let s5: Vec<&[u8]> = proof[192..352].chunks(32).collect();
    let lr: Vec<&[u8]> = proof[352..].chunks(48).collect();
    let f = s5.iter().map(|b| Fr::exact(b)).collect::<Option<Vec<_>>>()?;
    let (taux, mu, t, a, b) = (f[0], f[1], f[2], f[3], f[4]);
    let vpts = vs.chunks(96).map(xy).collect::<Option<Vec<_>>>()?;
    let own = p.iter().map(|b| pt(b)).collect::<Option<Vec<_>>>()?;
    let lrp = lr.iter().map(|b| pt(b)).collect::<Option<Vec<_>>>()?;
    let venc: Vec<[u8; 48]> = vpts.iter().map(|v| {
        let mut o = [0u8; 48];
        unsafe { blst_p1_affine_compress(o.as_mut_ptr(), v) };
        o
    }).collect();
    let mut parts: Vec<&[u8]> = vec![b"ecash2-compact", ctx, widths];
    parts.extend(venc.iter().map(|v| &v[..]));
    let mut tr = Transcript(hs(&parts).b);
    let y = tr.challenge(b"y", &[p[0], p[1]])?;
    let z = tr.challenge(b"z", &[])?;
    let x = tr.challenge(b"x", &[p[2], p[3]])?;
    let w = tr.challenge(b"w", &s5[..3])?;
    let us = lr.chunks(2).map(|c| tr.challenge(b"u", c)).collect::<Option<Vec<_>>>()?;
    let uis: Vec<Fr> = us.iter().map(|u| u.inv()).collect();
    let weight = |b: &[u8]| { let mut k = [0u8; 32]; k[..16].copy_from_slice(b); Fr::exact(&k) };
    let (c1, c2) = (weight(&rnd[..16])?, weight(&rnd[16..32])?);
    let (zero, one) = (Fr::n(0), Fr::n(1));
    let mut s = vec![one];
    for (u, ui) in us.iter().zip(&uis) { s = s.iter().flat_map(|q| [*q * *ui, *q * *u]).collect(); }
    let mut e = Vec::with_capacity(n);
    let (z2, mut zj) = (z * z, z * z);
    for wd in widths {
        let mut k = zj;
        for _ in 0..*wd { e.push(k); k = k + k; }
        zj = zj * z;
    }
    e.resize(n, zero);
    let (yinv, az, bz, c2z) = (y.inv(), c2 * a, c2 * b, c2 * z);
    let (mut yk, mut sumy, mut ypos) = (one, zero, one);
    for i in 0..n {
        acc.g[i] = acc.g[i] - c2z - az * s[i];
        acc.h[i] = acc.h[i] + c2z + yk * (c2 * e[i] - bz * s[n - 1 - i]);
        yk = yk * yinv;
        sumy = sumy + ypos;
        ypos = ypos * y;
    }
    let (mut delta, mut zj) = ((z - z2) * sumy, z2);
    for wd in widths {
        acc.ks.push(c1 * zj);
        zj = zj * z;
        delta = delta - zj * Fr::n((1u64 << wd) - 1);
    }
    acc.ghu[0] = acc.ghu[0] + c1 * (delta - t);
    acc.ghu[1] = acc.ghu[1] - c1 * taux - c2 * mu;
    acc.ghu[2] = acc.ghu[2] + c2 * w * (t - a * b);
    acc.pts.extend(&vpts);
    acc.pts.extend([own[2], own[3], own[0], own[1]]);
    acc.pts.extend(&lrp);
    acc.ks.extend([c1 * x, c1 * x * x, c2, c2 * x]);
    for (u, ui) in us.iter().zip(&uis) { acc.ks.extend([c2 * *u * *u, c2 * *ui * *ui]); }
    Some(())
}

fn sum_is_zero(pts: &[Aff], ks: &[Fr]) -> bool {
    let (mut p, mut k) = (Vec::with_capacity(pts.len()), Vec::with_capacity(32 * pts.len()));
    for (a, s) in pts.iter().zip(ks) {
        let b = s.le();
        if !is_inf(a) && b != [0u8; 32] { p.push(*a); k.extend(b); }
    }
    if p.is_empty() { return true }
    unsafe {
        let mut scratch = vec![0 as limb_t; blst_p1s_mult_pippenger_scratch_sizeof(p.len()) / 8];
        let mut r = blst_p1::default();
        blst_p1s_mult_pippenger(&mut r, [p.as_ptr(), std::ptr::null()].as_ptr(), p.len(),
                                [k.as_ptr(), std::ptr::null()].as_ptr(), 255, scratch.as_mut_ptr());
        blst_p1_is_inf(&r)
    }
}

#[no_mangle]
pub unsafe extern "C" fn bf_range(k: usize, lens: *const u64, data: *const u8, dl: usize, rnd: *const u8) -> i32 {
    if k == 0 { return 1 }
    let (lens, data, rnd) = (raw(lens, 3 * k), raw(data, dl), raw(rnd, 32 * k));
    catch_unwind(|| {
        let (mut off, mut items) = (0, Vec::with_capacity(k));
        for l in lens.chunks(3) {
            let mut take = |n: usize| { let s = data.get(off..off + n); off += n; s };
            items.push((take(l[0] as usize)?, take(l[1] as usize)?, take(96 * l[1] as usize)?, take(l[2] as usize)?));
        }
        let n = items.iter().map(|i| size(i.1)).collect::<Option<Vec<_>>>()?.into_iter().max()?;
        let z = Fr::n(0);
        let mut acc = Acc { g: vec![z; n], h: vec![z; n], ghu: [z; 3], pts: vec![], ks: vec![] };
        for (i, r) in items.iter().zip(rnd.chunks(32)) { equation(i.0, i.1, i.2, i.3, r, &mut acc)?; }
        let b = bases();
        let pts = [&acc.pts[..], &b.g[..n], &b.h[..n], &b.ghu[..]].concat();
        let ks = [&acc.ks[..], &acc.g[..], &acc.h[..], &acc.ghu[..]].concat();
        Some(sum_is_zero(&pts, &ks))
    }).map(|r| r.unwrap_or(false) as i32).unwrap_or(-1)
}


fn compress(p: &Aff) -> [u8; 48] {
    let mut o = [0u8; 48];
    unsafe { blst_p1_affine_compress(o.as_mut_ptr(), p) };
    o
}

#[no_mangle]
pub unsafe extern "C" fn bf_decode(n: usize, pts: *const u8, out: *mut u8) -> i32 {
    if n == 0 { return 1 }
    let (ps, o) = (raw(pts, 48 * n), std::slice::from_raw_parts_mut(out, 96 * n));
    catch_unwind(|| {
        let v = ps.chunks(48).map(pt).collect::<Option<Vec<_>>>()?;
        let mut r = vec![0u8; 96 * n];
        for (a, dst) in v.iter().zip(r.chunks_mut(96)) {
            if !is_inf(a) { unsafe { blst_p1_affine_serialize(dst.as_mut_ptr(), a) } }
        }
        Some(r)
    }).map(|r| match r { Some(b) => { o.copy_from_slice(&b); 1 } None => 0 }).unwrap_or(-1)
}


fn fixed(which: usize, k: &[u8; 32]) -> blst_p1 {
    const W: usize = 8;
    static T: OnceLock<[Vec<Aff>; 2]> = OnceLock::new();
    let t = T.get_or_init(|| {
        let b = bases();
        [0, 1].map(|i| unsafe {
            let n = blst_p1s_mult_wbits_precompute_sizeof(W, 1) / std::mem::size_of::<Aff>();
            let mut v = vec![Aff::default(); n];
            let pp = [&b.ghu[i] as *const Aff];
            blst_p1s_mult_wbits_precompute(v.as_mut_ptr(), W, pp.as_ptr(), 1);
            v
        })
    });
    let mut r = blst_p1::default();
    unsafe {
        let mut scratch = vec![0 as limb_t; blst_p1s_mult_wbits_scratch_sizeof(1) / 8 + 1];
        let ks = [k.as_ptr()];
        blst_p1s_mult_wbits(&mut r, t[which].as_ptr(), W, 1, ks.as_ptr(), 255, scratch.as_mut_ptr());
    }
    r
}

#[no_mangle]
pub unsafe extern "C" fn bf_balance(ctx: *const u8, cl: usize, nin: usize, nout: usize, pts: *const u8,
                                    coef: *const u8, proof: *const u8, pl: usize) -> i32 {
    let (c, ps, k, pr) = (raw(ctx, cl), raw(pts, 96 * (nin + nout)), raw(coef, 32), raw(proof, pl));
    catch_unwind(|| {
        if pr.len() != 80 { return Some(false) }
        let r = match pt(&pr[..48]) { Some(r) => r, None => return Some(false) };
        let s = match Fr::exact(&pr[48..]) { Some(s) => s, None => return Some(false) };
        let k = Fr::exact(k)?;
        let v = ps.chunks(96).map(xy).collect::<Option<Vec<_>>>()?;
        let mut e = fixed(0, &k.le());
        unsafe {
            for (i, p) in v.iter().enumerate() {
                let (mut q, prev) = (blst_p1::default(), e);
                blst_p1_from_affine(&mut q, p);
                if i >= nin { blst_p1_cneg(&mut q, true) }
                blst_p1_add_or_double(&mut e, &prev, &q);
            }
        }
        let mut ea = Aff::default();
        unsafe { blst_p1_to_affine(&mut ea, &e) };
        let ch = hs(&[b"ecash2-balance", c, &compress(&ea), &compress(&r)]);
        let (lhs, mut rhs, mut rj) = (fixed(1, &s.le()), blst_p1::default(), blst_p1::default());
        unsafe {
            let mut ce = blst_p1::default();
            blst_p1_mult(&mut ce, &e, ch.b.as_ptr(), 256);
            blst_p1_from_affine(&mut rj, &r);
            blst_p1_add_or_double(&mut rhs, &ce, &rj);
            Some(blst_p1_is_equal(&lhs, &rhs))
        }
    }).map(|r| r.unwrap_or(false) as i32).unwrap_or(-1)
}


fn affine(p: &blst_p1) -> Aff { let mut a = Aff::default(); unsafe { blst_p1_to_affine(&mut a, p) }; a }

fn msm(pts: &[Aff], ks: &[Fr]) -> blst_p1 {
    let t = threads();
    if t < 2 || pts.len() < 128 { return msm1(pts, ks) }
    let step = pts.len().div_ceil(t);
    let parts: Vec<blst_p1> = std::thread::scope(|s| {
        let hs: Vec<_> = pts.chunks(step).zip(ks.chunks(step)).map(|(p, k)| s.spawn(move || msm1(p, k))).collect();
        hs.into_iter().map(|h| h.join().unwrap()).collect()
    });
    let mut r = blst_p1::default();
    for p in &parts { let prev = r; unsafe { blst_p1_add_or_double(&mut r, &prev, p) } }
    r
}

fn threads() -> usize {
    static T: OnceLock<usize> = OnceLock::new();
    *T.get_or_init(|| std::env::var("ECASH2_PROVE_THREADS").ok().and_then(|v| v.parse().ok())
        .unwrap_or_else(|| std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1)).clamp(1, 4))
}

fn msm1(pts: &[Aff], ks: &[Fr]) -> blst_p1 {
    let (mut p, mut k) = (Vec::with_capacity(pts.len()), Vec::with_capacity(32 * pts.len()));
    for (a, s) in pts.iter().zip(ks) {
        let b = s.le();
        if !is_inf(a) && b != [0u8; 32] { p.push(*a); k.extend(b); }
    }
    let mut r = blst_p1::default();
    if p.is_empty() { return r }
    unsafe {
        if p.len() == 1 {
            let mut j = blst_p1::default();
            blst_p1_from_affine(&mut j, &p[0]);
            blst_p1_mult(&mut r, &j, k.as_ptr(), 255);
            return r;
        }
        let mut scratch = vec![0 as limb_t; blst_p1s_mult_pippenger_scratch_sizeof(p.len()) / 8 + 1];
        blst_p1s_mult_pippenger(&mut r, [p.as_ptr(), std::ptr::null()].as_ptr(), p.len(),
                                [k.as_ptr(), std::ptr::null()].as_ptr(), 255, scratch.as_mut_ptr());
    }
    r
}

struct Tables { n: usize, g: Vec<[Aff; 32]>, h: Vec<[Aff; 32]> }
fn tables(n: usize) -> std::sync::RwLockReadGuard<'static, Tables> {
    static T: OnceLock<std::sync::RwLock<Tables>> = OnceLock::new();
    let lock = T.get_or_init(|| std::sync::RwLock::new(Tables { n: 0, g: vec![], h: vec![] }));
    if lock.read().unwrap().n < n {
        let mut t = lock.write().unwrap();
        if t.n < n {
            let b = bases();
            let make = |p: &Aff| -> [Aff; 32] {
                let mut j = [blst_p1::default(); 32];
                unsafe {
                    blst_p1_from_affine(&mut j[0], p);
                    for k in 1..32 {
                        let mut q = j[k - 1];
                        for _ in 0..8 { let prev = q; blst_p1_double(&mut q, &prev) }
                        j[k] = q;
                    }
                }
                let mut a = [Aff::default(); 32];
                let ptrs: Vec<*const blst_p1> = j.iter().map(|x| x as *const blst_p1).collect();
                unsafe { blst_p1s_to_affine(a.as_mut_ptr(), ptrs.as_ptr(), 32) };
                a
            };
            for i in t.n..n { let (gt, ht) = (make(&b.g[i]), make(&b.h[i])); t.g.push(gt); t.h.push(ht); }
            t.n = n;
        }
    }
    lock.read().unwrap()
}

fn buckets(items: &[(&[Aff; 32], [u8; 32])]) -> blst_p1 {
    let mut bk = vec![blst_p1::default(); 256];
    unsafe {
        for (t, k) in items {
            for (j, d) in k.iter().enumerate() {
                if *d != 0 { let prev = bk[*d as usize]; blst_p1_add_or_double_affine(&mut bk[*d as usize], &prev, &t[j]) }
            }
        }
        let (mut run, mut sum) = (blst_p1::default(), blst_p1::default());
        for d in (1..256).rev() {
            let prev = run; blst_p1_add_or_double(&mut run, &prev, &bk[d]);
            let prev = sum; blst_p1_add_or_double(&mut sum, &prev, &run);
        }
        sum
    }
}

fn fixed_msm(g: &[(usize, Fr)], h: &[(usize, Fr)], n: usize) -> blst_p1 {
    let t = tables(n);
    let items: Vec<(&[Aff; 32], [u8; 32])> = g.iter().map(|(i, k)| (&t.g[*i], k.le()))
        .chain(h.iter().map(|(i, k)| (&t.h[*i], k.le()))).collect();
    let th = threads();
    if th < 2 || items.len() < 128 { return buckets(&items) }
    let step = items.len().div_ceil(th);
    let parts: Vec<blst_p1> = std::thread::scope(|s| {
        let hs: Vec<_> = items.chunks(step).map(|c| s.spawn(move || buckets(c))).collect();
        hs.into_iter().map(|h| h.join().unwrap()).collect()
    });
    let mut r = blst_p1::default();
    for p in &parts { let prev = r; unsafe { blst_p1_add_or_double(&mut r, &prev, p) } }
    r
}

fn add(a: &blst_p1, b: &blst_p1) -> blst_p1 { let mut r = blst_p1::default(); unsafe { blst_p1_add_or_double(&mut r, a, b) }; r }

fn ip(a: &[Fr], b: &[Fr]) -> Fr { a.iter().zip(b).fold(Fr::n(0), |t, (x, y)| t + *x * *y) }

fn prove(ctx: &[u8], widths: &[u8], values: &[u64], blinds: &[u8], draws: &[u8]) -> Option<Vec<u8>> {
    let n = size(widths)?;
    let m = widths.len();
    if values.len() != m || blinds.len() != 32 * m || draws.len() != 32 * (2 * n + 4) { return None }
    if values.iter().zip(widths).any(|(v, b)| *v >> *b != 0) { return None }
    let bl = blinds.chunks(32).map(Fr::exact).collect::<Option<Vec<_>>>()?;
    let dr = draws.chunks(32).map(Fr::exact).collect::<Option<Vec<_>>>()?;
    let (s_l, s_r) = (&dr[..n], &dr[n..2 * n]);
    let (alpha, rho, t1r, t2r) = (dr[2 * n], dr[2 * n + 1], dr[2 * n + 2], dr[2 * n + 3]);
    let b = bases();
    let (g, h) = (&b.g[..n], &b.h[..n]);
    let gh = [b.ghu[0], b.ghu[1]];
    let (zero, one) = (Fr::n(0), Fr::n(1));
    let vs: Vec<[u8; 48]> = values.iter().zip(&bl).map(|(v, r)| compress(&affine(&msm(&gh, &[Fr::n(*v), *r])))).collect();
    let mut parts: Vec<&[u8]> = vec![b"ecash2-compact", ctx, widths];
    parts.extend(vs.iter().map(|v| &v[..]));
    let mut tr = Transcript(hs(&parts).b);
    let mut a_l = Vec::with_capacity(n);
    for (v, wd) in values.iter().zip(widths) { for k in 0..*wd { a_l.push(if (v >> k) & 1 == 1 { one } else { zero }); } }
    a_l.resize(n, zero);
    let a_r: Vec<Fr> = a_l.iter().map(|x| *x - one).collect();
    let ix = |v: &[Fr]| -> Vec<(usize, Fr)> { v.iter().copied().enumerate().collect() };
    let mut a_sum = msm(&[gh[1]], &[alpha]);
    unsafe {
        for (i, x) in a_l.iter().enumerate() {
            let prev = a_sum;
            if x.le() == one.le() { blst_p1_add_or_double_affine(&mut a_sum, &prev, &g[i]) } else {
                let mut q = blst_p1::default();
                blst_p1_from_affine(&mut q, &h[i]);
                blst_p1_cneg(&mut q, true);
                blst_p1_add_or_double(&mut a_sum, &prev, &q);
            }
        }
    }
    let a_pt = compress(&affine(&a_sum));
    let s_pt = compress(&affine(&add(&fixed_msm(&ix(s_l), &ix(s_r), n), &msm(&[gh[1]], &[rho]))));
    let y = tr.challenge(b"y", &[&a_pt, &s_pt])?;
    let z = tr.challenge(b"z", &[])?;
    let mut yn = Vec::with_capacity(n);
    let mut q = one;
    for _ in 0..n { yn.push(q); q = q * y; }
    let mut e = Vec::with_capacity(n);
    let mut zj = z * z;
    for wd in widths {
        let mut k = zj;
        for _ in 0..*wd { e.push(k); k = k + k; }
        zj = zj * z;
    }
    e.resize(n, zero);
    let l0: Vec<Fr> = a_l.iter().map(|x| *x - z).collect();
    let r0: Vec<Fr> = (0..n).map(|i| yn[i] * (a_r[i] + z) + e[i]).collect();
    let r1: Vec<Fr> = (0..n).map(|i| yn[i] * s_r[i]).collect();
    let (t1, t2) = (ip(&l0, &r1) + ip(s_l, &r0), ip(s_l, &r1));
    let t1p = compress(&affine(&msm(&gh, &[t1, t1r])));
    let t2p = compress(&affine(&msm(&gh, &[t2, t2r])));
    let x = tr.challenge(b"x", &[&t1p, &t2p])?;
    let mut lv: Vec<Fr> = (0..n).map(|i| l0[i] + s_l[i] * x).collect();
    let mut rv: Vec<Fr> = (0..n).map(|i| r0[i] + r1[i] * x).collect();
    let (mut taux, mut zj) = (t1r * x + t2r * x * x, z * z);
    for r in &bl { taux = taux + zj * *r; zj = zj * z; }
    let three = [taux.le(), (alpha + rho * x).le(), ip(&lv, &rv).le()];
    let wch = tr.challenge(b"w", &[&three[0], &three[1], &three[2]])?;
    let qp = affine(&msm(&[b.ghu[2]], &[wch]));
    let yinv = y.inv();
    let mut wg = vec![one; n];
    let mut wh = Vec::with_capacity(n);
    q = one;
    for _ in 0..n { wh.push(q); q = q * yinv; }
    let mut out = Vec::with_capacity(4 * 48 + 160 + 96 * n.trailing_zeros() as usize);
    for p in [&a_pt, &s_pt, &t1p, &t2p] { out.extend(p); }
    for s in &three { out.extend(s); }
    let mut lr = Vec::new();
    let mut len = n;
    let (_, _) = (g, h);
    while len > 1 {
        let k = len / 2;
        let side = |left: bool, cross: Fr| {
            let (mut gk, mut hk) = (Vec::with_capacity(n / 2), Vec::with_capacity(n / 2));
            for i in 0..n {
                let pos = i % len;
                if (pos >= k) == left { gk.push((i, wg[i] * lv[if left { pos - k } else { pos + k }])); }
                if (pos < k) == left { hk.push((i, wh[i] * rv[if left { pos + k } else { pos - k }])); }
            }
            compress(&affine(&add(&fixed_msm(&gk, &hk, n), &msm(&[qp], &[cross]))))
        };
        let l = side(true, ip(&lv[..k], &rv[k..len]));
        let r = side(false, ip(&lv[k..len], &rv[..k]));
        let c = tr.challenge(b"u", &[&l, &r])?;
        let ci = c.inv();
        for j in 0..k {
            lv[j] = lv[j] * c + lv[j + k] * ci;
            rv[j] = rv[j] * ci + rv[j + k] * c;
        }
        lv.truncate(k);
        rv.truncate(k);
        for i in 0..n {
            let lo = i % len < k;
            wg[i] = wg[i] * if lo { ci } else { c };
            wh[i] = wh[i] * if lo { c } else { ci };
        }
        lr.extend(l);
        lr.extend(r);
        len = k;
    }
    out.extend(lv[0].le());
    out.extend(rv[0].le());
    out.extend(lr);
    Some(out)
}

#[no_mangle]
pub unsafe extern "C" fn bf_range_prove(ctx: *const u8, cl: usize, m: usize, widths: *const u8, values: *const u64,
                                        blinds: *const u8, dl: usize, draws: *const u8, out: *mut u8, ol: usize) -> i32 {
    let (c, w, v, bl, dr) = (raw(ctx, cl), raw(widths, m), raw(values, m), raw(blinds, 32 * m), raw(draws, dl));
    let o = std::slice::from_raw_parts_mut(out, ol);
    match catch_unwind(|| prove(c, w, v, bl, dr)) {
        Ok(Some(p)) if p.len() == ol => { o.copy_from_slice(&p); 1 }
        Ok(_) => 0,
        Err(_) => -1,
    }
}
