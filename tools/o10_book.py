#!/usr/bin/env python3
"""Builds the opening book that is embedded in the distributed Othello10.html, from the
book of Egaroucid (https://github.com/Nyanyan/Egaroucid, GPL-3.0; bin/resources/book.egbk3).

    python3 .tools/o10_book.py /path/to/book.egbk3 [--out .tools/book_work/o10_book.bin]

Every position of Egaroucid's book goes in, with its value (for the side to move) and its
"umigame numbers" (how many positions each side has to know from there on when both play
only best moves; counted like Egaroucid's umigame.hpp with its default condition).

To keep the page small a position is not stored itself, only 48 bits of a hash of it
(key48 below; the page computes the same number). A position that is not in the book is
taken for one that is with a chance of about 1 in 200 million per lookup.

File (little endian), before it is deflated and put into the page by o10_build.py:
    "O10B", version (1 byte) = 1, count (4 bytes)
    length (4 bytes) + the keys in ascending order, each as the difference to the one
        before it, written as a varint (7 bits per byte, low bits first, high bit = more)
    count bytes: value + 64
    length (4 bytes) + varints: umigame number of the side to move (at most 999)
    length (4 bytes) + varints: umigame number of the other side
Positions are identified in their canonical form: the smallest (P, O) pair of the eight
symmetric images, P = discs of the side to move (see canon below).
"""
import argparse
import json
import os
import random
import struct
import sys

UMI_MAX = 999

# ---- bitboards: bit 0 = a1, bit 7 = h1, bit 63 = h8 (as in Egaroucid's book file) ----

M64 = 0xFFFFFFFFFFFFFFFF
NOT_A = 0xFEFEFEFEFEFEFEFE
NOT_H = 0x7F7F7F7F7F7F7F7F
START_P = (1 << 28) | (1 << 35)     # Black: e4, d5
START_O = (1 << 27) | (1 << 36)     # White: d4, e5

# (shift, mask applied before the shift) for the eight directions
DIRS = [(1, NOT_H), (-1, NOT_A), (8, M64), (-8, M64), (9, NOT_H), (7, NOT_A), (-7, NOT_H), (-9, NOT_A)]


def shift(x, d):
    return (x << d) & M64 if d > 0 else x >> -d


def flips(sq, P, O):
    m = 1 << sq
    out = 0
    for d, mask in DIRS:
        line = 0
        x = shift(m & mask, d)
        while x & O:
            line |= x
            x = shift(x & mask, d)
        if x & P:
            out |= line
    return out


def moves(P, O):
    """List of (square, flipped discs)."""
    res = []
    empty = ~(P | O) & M64
    sq = 0
    while empty:
        if empty & 1:
            f = flips(sq, P, O)
            if f:
                res.append((sq, f))
        empty >>= 1
        sq += 1
    return res


# ---- the three mirrors of the board ----

def flip_v(x):
    x = ((x >> 8) & 0x00FF00FF00FF00FF) | ((x & 0x00FF00FF00FF00FF) << 8)
    x = ((x >> 16) & 0x0000FFFF0000FFFF) | ((x & 0x0000FFFF0000FFFF) << 16)
    return ((x >> 32) | (x << 32)) & M64


def flip_h(x):
    x = ((x >> 1) & 0x5555555555555555) | ((x & 0x5555555555555555) << 1)
    x = ((x >> 2) & 0x3333333333333333) | ((x & 0x3333333333333333) << 2)
    return ((x >> 4) & 0x0F0F0F0F0F0F0F0F) | ((x & 0x0F0F0F0F0F0F0F0F) << 4)


def flip_d(x):
    t = (x ^ (x >> 7)) & 0x00AA00AA00AA00AA
    x = x ^ t ^ (t << 7)
    t = (x ^ (x >> 14)) & 0x0000CCCC0000CCCC
    x = x ^ t ^ (t << 14)
    t = (x ^ (x >> 28)) & 0x00000000F0F0F0F0
    return (x ^ t ^ (t << 28)) & M64


def canon(P, O):
    best = (P, O)
    p, o = P, O
    for k in range(1, 8):
        if k == 4:
            p, o = flip_d(P), flip_d(O)
        elif k & 1:
            p, o = flip_v(p), flip_v(o)
        else:
            p, o = flip_h(p), flip_h(o)
        if (p, o) < best:
            best = (p, o)
    return best


def key48(P, O):
    """48 bits that stand for a canonical position. The same arithmetic is in Othello10.html."""
    x = ((P * 0x9E3779B97F4A7C15) ^ (O * 0xC2B2AE3D27D4EB4F)) & M64
    x ^= x >> 29
    x = (x * 0xBF58476D1CE4E5B9) & M64
    x ^= x >> 32
    return x >> 16


def varint(x, out):
    while True:
        b = x & 0x7F
        x >>= 7
        if x:
            out.append(b | 0x80)
        else:
            out.append(b)
            return


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument('book')
    ap.add_argument('--out', default=os.path.join(here, 'book_work', 'o10_book.bin'))
    ap.add_argument('--vectors', default=os.path.join(here, 'book_work', 'o10_book_vectors.json'),
                    help='positions and what the page has to find for them (for the tests)')
    args = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)

    d = open(args.book, 'rb').read()
    if d[:9] != b'DICUORAGE':
        sys.exit('not an Egaroucid book (.egbk3)')
    n = min(struct.unpack_from('<I', d, 10)[0], (len(d) - 14) // 25)
    ega = {}
    for i in range(n):
        P, O, v = struct.unpack_from('<QQb', d, 14 + i * 25)
        if -64 <= v <= 64:
            ega[canon(P, O)] = v
        if i % 200000 == 0:
            print('read %d / %d' % (i, n), flush=True)
    print('Egaroucid book: %d positions' % len(ega), flush=True)

    def kids(pos):
        """Children that the book has: (canonical child, sign). sign -1: the other side moves
        there; +1: the other side has to pass (the child is the position after the pass)."""
        r = []
        P, O = pos
        for sq, f in moves(P, O):
            cP, cO = O & ~f, P | f | (1 << sq)
            sign = -1
            if not moves(cP, cO):
                cP, cO = cO, cP
                sign = 1
            c = canon(cP, cO)
            if c in ega and (c, sign) not in r:
                r.append((c, sign))
        return r

    # umigame numbers, relative to the side to move: (mover, other)
    umi = {}

    def umigame(pos):
        r = umi.get(pos)
        if r is not None:
            return r
        best = None
        cand = []
        for c, sign in kids(pos):
            v = sign * ega[c]
            if best is None or v > best:
                best, cand = v, [(c, sign)]
            elif v == best:
                cand.append((c, sign))
        if not cand:
            r = (1, 1)
        else:
            mine, theirs = None, 0
            for c, sign in cand:
                a, b = umigame(c)
                if sign < 0:
                    a, b = b, a
                mine = a if mine is None else min(mine, a)
                theirs += b
            r = (mine, theirs)
        umi[pos] = r
        return r

    sys.setrecursionlimit(10000)
    done = 0
    for pos in ega:
        umigame(pos)
        done += 1
        if done % 100000 == 0:
            print('umigame %d / %d' % (done, len(ega)), flush=True)

    # one entry per key; two positions with the same 48 bits would be told apart by nothing
    by_key = {}
    clash = 0
    for pos, v in ega.items():
        k = key48(pos[0], pos[1])
        if k in by_key:
            clash += 1
            continue
        a, b = umi[pos]
        by_key[k] = (v, min(a, UMI_MAX), min(b, UMI_MAX), pos)
    keys = sorted(by_key)
    kb, ua, ub = bytearray(), bytearray(), bytearray()
    prev = 0
    for k in keys:
        varint(k - prev, kb)
        prev = k
        varint(by_key[k][1], ua)
        varint(by_key[k][2], ub)
    vals = bytes(by_key[k][0] + 64 for k in keys)
    with open(args.out, 'wb') as f:
        f.write(b'O10B')
        f.write(struct.pack('<BI', 1, len(keys)))
        f.write(struct.pack('<I', len(kb)))
        f.write(kb)
        f.write(vals)
        f.write(struct.pack('<I', len(ua)))
        f.write(ua)
        f.write(struct.pack('<I', len(ub)))
        f.write(ub)
    print('%s: %d positions (%d left out: same key as another), %d bytes' % (args.out, len(keys), clash, os.path.getsize(args.out)))

    # test vectors: positions of the book in a random symmetry, and positions that are not in it
    rnd = random.Random(7)

    def image(x, k):
        if k & 4:
            x = flip_d(x)
        if k & 1:
            x = flip_v(x)
        if k & 2:
            x = flip_h(x)
        return x

    vec = []
    for k in rnd.sample(keys, min(len(keys), 3000)):
        v, a, b, (P, O) = by_key[k]
        s = rnd.randrange(8)
        vec.append(['%016x' % image(P, s), '%016x' % image(O, s), v, a, b])
    miss = 0
    while miss < 1000:
        v, a, b, (P, O) = by_key[keys[rnd.randrange(len(keys))]]
        bit = 1 << rnd.randrange(64)
        if not (P | O) & bit:
            continue
        P2, O2 = (P ^ bit, O | bit) if P & bit else (P | bit, O ^ bit)
        c = canon(P2, O2)
        if c in ega or key48(c[0], c[1]) in by_key:
            continue
        vec.append(['%016x' % P2, '%016x' % O2, None, 0, 0])
        miss += 1
    root = canon(START_P, START_O)
    info = {'count': len(keys), 'root': [ega[root], umi[root][0], umi[root][1]], 'vectors': vec}
    with open(args.vectors, 'w') as f:
        json.dump(info, f)
    print('first position: value %+d, umigame black %d white %d' % (ega[root], umi[root][0], umi[root][1]))


if __name__ == '__main__':
    main()
