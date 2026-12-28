mod range;

use blst::min_pk::{AggregatePublicKey, AggregateSignature, PublicKey, SecretKey, Signature};
use blst::BLST_ERROR::BLST_SUCCESS as OK;
use std::panic::catch_unwind;
use std::slice::from_raw_parts as raw;

fn sig_of(b: &[u8]) -> Option<Signature> { Signature::sig_validate(b, true).ok() }

fn judge(f: impl FnOnce() -> Option<bool> + std::panic::UnwindSafe) -> i32 {
    catch_unwind(f).map(|r| r.unwrap_or(false) as i32).unwrap_or(-1)
}

#[no_mangle]
pub unsafe extern "C" fn bf_key(key: *const u8, out: *mut u8) -> i32 {
    let (k, o) = (raw(key, 48), std::slice::from_raw_parts_mut(out, 96));
    match catch_unwind(|| PublicKey::key_validate(k).ok().map(|p| p.serialize())) {
        Ok(Some(b)) => { o.copy_from_slice(&b); 1 }
        Ok(None) => 0,
        Err(_) => -1,
    }
}

#[no_mangle]
pub unsafe extern "C" fn bf_verify(n: usize, keys: *const u8, dst: *const u8, dl: usize, msg: *const u8, ml: usize, sig: *const u8) -> i32 {
    if n == 0 { return 0 }
    let (ks, d, m, s) = (raw(keys, 96 * n), raw(dst, dl), raw(msg, ml), raw(sig, 96));
    judge(|| {
        let s = sig_of(s)?;
        let ps = ks.chunks(96).map(PublicKey::deserialize).collect::<Result<Vec<_>, _>>().ok()?;
        let p = if n == 1 { ps[0] } else {
            AggregatePublicKey::aggregate(&ps.iter().collect::<Vec<_>>(), false).ok()?.to_public_key()
        };
        Some(s.verify(false, m, d, &[], &p, false) == OK)
    })
}

#[no_mangle]
pub unsafe extern "C" fn bf_aggregate(n: usize, sigs: *const u8, out: *mut u8) -> i32 {
    if n == 0 { return 0 }
    let (ss, o) = (raw(sigs, 96 * n), std::slice::from_raw_parts_mut(out, 96));
    match catch_unwind(|| {
        let v = ss.chunks(96).map(sig_of).collect::<Option<Vec<_>>>()?;
        Some(AggregateSignature::aggregate(&v.iter().collect::<Vec<_>>(), false).ok()?.to_signature().compress())
    }) {
        Ok(Some(b)) => { o.copy_from_slice(&b); 1 }
        Ok(None) => 0,
        Err(_) => -1,
    }
}

#[no_mangle]
pub unsafe extern "C" fn bf_sign(sk: *const u8, dst: *const u8, dl: usize, msg: *const u8, ml: usize, out: *mut u8) -> i32 {
    let (k, d, m, o) = (raw(sk, 32), raw(dst, dl), raw(msg, ml), std::slice::from_raw_parts_mut(out, 96));
    match catch_unwind(|| SecretKey::from_bytes(k).ok().map(|k| k.sign(m, d, &[]).compress())) {
        Ok(Some(b)) => { o.copy_from_slice(&b); 1 }
        Ok(None) => 0,
        Err(_) => -1,
    }
}

#[no_mangle]
pub unsafe extern "C" fn bf_verify_many(n: usize, keys: *const u8, dst: *const u8, dl: usize, lens: *const u64,
                                        msgs: *const u8, ml: usize, sigs: *const u8, rnd: *const u8) -> i32 {
    if n == 0 { return 1 }
    let (ks, d, ls, ms, ss, rs) = (raw(keys, 96 * n), raw(dst, dl), raw(lens, n), raw(msgs, ml), raw(sigs, 96 * n),
                                   raw(rnd, 8 * n));
    judge(|| {
        let ps = ks.chunks(96).map(PublicKey::deserialize).collect::<Result<Vec<_>, _>>().ok()?;
        let sv = ss.chunks(96).map(sig_of).collect::<Option<Vec<_>>>()?;
        let (mut off, mut mv) = (0usize, Vec::with_capacity(n));
        for &l in ls { let m = ms.get(off..off + l as usize)?; off += l as usize; mv.push(m); }
        if off != ms.len() { return None }
        let rv: Vec<blst::blst_scalar> = rs.chunks(8).map(|c| {
            let mut b = [0u8; 32];
            b[..8].copy_from_slice(c);
            if b[..8].iter().all(|&x| x == 0) { b[0] = 1 }
            blst::blst_scalar { b }
        }).collect();
        Some(Signature::verify_multiple_aggregate_signatures(&mv, d, &ps.iter().collect::<Vec<_>>(), false,
                                                             &sv.iter().collect::<Vec<_>>(), false, &rv, 64) == OK)
    })
}
