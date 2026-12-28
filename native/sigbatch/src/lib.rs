use curve25519_dalek::edwards::CompressedEdwardsY;
use curve25519_dalek::traits::IsIdentity;
use ed25519_zebra::{batch, Signature, VerificationKeyBytes};
use std::panic::catch_unwind;

struct Os;
impl rand_core::TryRng for Os {
    type Error = core::convert::Infallible;
    fn try_next_u32(&mut self) -> Result<u32, Self::Error> { let mut b = [0; 4]; self.try_fill_bytes(&mut b)?; Ok(u32::from_le_bytes(b)) }
    fn try_next_u64(&mut self) -> Result<u64, Self::Error> { let mut b = [0; 8]; self.try_fill_bytes(&mut b)?; Ok(u64::from_le_bytes(b)) }
    fn try_fill_bytes(&mut self, d: &mut [u8]) -> Result<(), Self::Error> { getrandom::fill(d).expect("no randomness"); Ok(()) }
}
impl rand_core::TryCryptoRng for Os {}

#[no_mangle]
pub unsafe extern "C" fn sb_key_ok(key: *const u8) -> i32 {
    let mut k = [0u8; 32];
    k.copy_from_slice(std::slice::from_raw_parts(key, 32));
    match CompressedEdwardsY(k).decompress() {
        Some(p) => (p.compress().0 == k && p.is_torsion_free() && !p.is_identity()) as i32,
        None => 0,
    }
}

unsafe fn items(n: usize, keys: *const u8, sigs: *const u8, msgs: *const u8, ends: *const u64) -> Vec<batch::Item> {
    let (ks, ss) = (std::slice::from_raw_parts(keys, 32 * n), std::slice::from_raw_parts(sigs, 64 * n));
    let es = std::slice::from_raw_parts(ends, n);
    let ms = std::slice::from_raw_parts(msgs, if n == 0 { 0 } else { es[n - 1] as usize });
    let mut at = 0usize;
    (0..n).map(|i| {
        let (mut k, mut s) = ([0u8; 32], [0u8; 64]);
        k.copy_from_slice(&ks[32 * i..32 * i + 32]);
        s.copy_from_slice(&ss[64 * i..64 * i + 64]);
        let m = &ms[at..es[i] as usize];
        at = es[i] as usize;
        batch::Item::from((VerificationKeyBytes::from(k), Signature::from_bytes(&s), m))
    }).collect()
}

#[no_mangle]
pub unsafe extern "C" fn sb_batch(n: usize, keys: *const u8, sigs: *const u8, msgs: *const u8, ends: *const u64) -> i32 {
    let its = items(n, keys, sigs, msgs, ends);
    catch_unwind(|| {
        let mut b = batch::Verifier::new();
        for it in its { b.queue(it) }
        b.verify(Os).is_ok() as i32
    }).unwrap_or(-1)
}

#[no_mangle]
pub unsafe extern "C" fn sb_each(n: usize, keys: *const u8, sigs: *const u8, msgs: *const u8, ends: *const u64, out: *mut u8) -> i32 {
    let its = items(n, keys, sigs, msgs, ends);
    let o = std::slice::from_raw_parts_mut(out, n);
    match catch_unwind(|| its.into_iter().map(|i| i.verify_single().is_ok() as u8).collect::<Vec<u8>>()) {
        Ok(v) => { o.copy_from_slice(&v); 0 }
        Err(_) => -1,
    }
}
