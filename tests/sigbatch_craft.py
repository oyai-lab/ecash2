import hashlib

q, L = 2 ** 255 - 19, 2 ** 252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, -1, q) % q
I = pow(2, (q - 1) // 4, q)

def add(p, r):
    (x1, y1), (x2, y2) = p, r
    k = D * x1 * x2 * y1 * y2 % q
    return ((x1 * y2 + x2 * y1) * pow(1 + k, -1, q) % q, (y1 * y2 + x1 * x2) * pow(1 - k, -1, q) % q)

def mul(p, n):
    out = (0, 1)
    while n:
        if n & 1:
            out = add(out, p)
        p, n = add(p, p), n >> 1
    return out

def lift(y, odd):
    x2 = (y * y - 1) * pow(D * y * y + 1, -1, q) % q
    x = pow(x2, (q + 3) // 8, q)
    if x * x % q != x2:
        x = x * I % q
    if x * x % q != x2:
        return None
    return (q - x if x % 2 != odd else x, y)

def enc(p, y_extra=0):
    return (p[1] + y_extra | (p[0] & 1) << 255).to_bytes(32, "little")

B = lift(4 * pow(5, -1, q) % q, 0)
y = 2
while True:
    p = lift(y, 0)
    if p and mul(mul(p, L), 4) != (0, 1):
        T8 = mul(p, L)
        break
    y += 1
TORS = [mul(T8, i) for i in range(8)]

def chal(R, A, m):
    return int.from_bytes(hashlib.sha512(R + A + m).digest(), "little") % L

def craft(a, r, m, tR=(0, 1), tA=(0, 1)):
    A, R = enc(add(mul(B, a), tA)), enc(add(mul(B, r), tR))
    return A, m, R + ((r + chal(R, A, m) * a) % L).to_bytes(32, "little")
