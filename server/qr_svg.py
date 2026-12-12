"""Minimal ISO/IEC 18004 Byte-mode QR Code generator (Versions 1-6, ECC Level M) with SVG/PNG helpers."""

# (total_codewords, ec_codewords_per_block, num_blocks, alignment_centers) for ECC Level M
_VERSIONS = {
    1: (26, 10, 1, ()),
    2: (44, 16, 1, (6, 18)),
    3: (70, 26, 1, (6, 22)),
    4: (100, 18, 2, (6, 26)),
    5: (134, 24, 2, (6, 30)),
    6: (172, 16, 4, (6, 34)),
    7: (196, 18, 4, (6, 22, 38)),
}

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a, b):
    return 0 if (a == 0 or b == 0) else _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_gen(degree):
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        factor = _GF_EXP[i]
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, factor)
        poly = nxt
    return poly


def _rs_encode(data, ec_len):
    gen = _rs_gen(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        lead = rem[i]
        if lead:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], lead)
    return rem[len(data):]


def _choose_version(byte_len):
    for ver, (total, ec_per, blocks, _) in _VERSIONS.items():
        data_cw = total - ec_per * blocks
        # 4-bit mode + 8-bit length (for V1-V9) + 8*byte_len bits
        if (12 + byte_len * 8 + 7) // 8 <= data_cw:
            return ver
    raise ValueError("URL qua dai cho ma QR (toi da ~120 ky tu).")


def _encode_codewords(payload, ver):
    total, ec_per, blocks, _ = _VERSIONS[ver]
    data_cw = total - ec_per * blocks
    bits = []

    def push(val, width):
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(len(payload), 8)
    for b in payload:
        push(b, 8)
    # Terminator (up to 4 zeros)
    for _ in range(min(4, data_cw * 8 - len(bits))):
        bits.append(0)
    while len(bits) % 8:
        bits.append(0)
    codewords = []
    for i in range(0, len(bits), 8):
        v = 0
        for bit in bits[i:i + 8]:
            v = (v << 1) | bit
        codewords.append(v)
    pad = (0xEC, 0x11)
    idx = 0
    while len(codewords) < data_cw:
        codewords.append(pad[idx & 1])
        idx += 1

    # Split into blocks (for V1-V7 Level M, all blocks are equal size except V7)
    short_len = data_cw // blocks
    long_blocks = data_cw % blocks
    short_blocks = blocks - long_blocks
    data_blocks, ec_blocks = [], []
    pos = 0
    for b_idx in range(blocks):
        blen = short_len + (1 if b_idx >= short_blocks else 0)
        blk = codewords[pos:pos + blen]
        pos += blen
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_per))

    out = []
    max_d = max(len(b) for b in data_blocks)
    for i in range(max_d):
        for blk in data_blocks:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_per):
        for blk in ec_blocks:
            out.append(blk[i])
    return out


def _format_bits(mask):
    # ECC Level M = 00, mask = 3 bits
    data = (0b00 << 3) | mask
    rem = data << 10
    for bit in range(14, 9, -1):
        if rem & (1 << bit):
            rem ^= 0x537 << (bit - 10)
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(ver):
    rem = ver << 12
    for bit in range(17, 11, -1):
        if rem & (1 << bit):
            rem ^= 0x1F25 << (bit - 12)
    return (ver << 12) | rem


def qr_matrix(text):
    payload = text.encode("utf-8")
    ver = _choose_version(len(payload))
    size = 17 + 4 * ver
    grid = [[None] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def put(r, c, val):
        grid[r][c] = val
        func[r][c] = True

    # Finder patterns + separators
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = fr + dr, fc + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_core = 2 <= dr <= 4 and 2 <= dc <= 4
                    put(r, c, in_outer and (on_border or in_core))

    # Timing patterns
    for i in range(8, size - 8):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)

    # Alignment patterns
    centers = _VERSIONS[ver][3]
    for ar in centers:
        for ac in centers:
            if func[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    put(ar + dr, ac + dc, max(abs(dr), abs(dc)) != 1)

    # Reserve format info + dark module
    for i in range(9):
        if i != 6:
            func[8][i] = True
            func[i][8] = True
    for i in range(8):
        func[8][size - 1 - i] = True
        func[size - 1 - i][8] = True
    put(size - 8, 8, True)

    # Version info for V >= 7
    if ver >= 7:
        vbits = _version_bits(ver)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            r, c = i // 3, size - 11 + (i % 3)
            put(r, c, bit)
            put(c, r, bit)

    # Place data bits
    cw = _encode_codewords(payload, ver)
    bit_stream = []
    for byte in cw:
        for s in range(7, -1, -1):
            bit_stream.append(bool((byte >> s) & 1))
    bi = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not func[r][c]:
                    grid[r][c] = bit_stream[bi] if bi < len(bit_stream) else False
                    bi += 1
        up = not up
        col -= 2

    # Choose best mask (0..7) by simple balance + run penalty
    masks = (
        lambda r, c: (r + c) % 2 == 0,
        lambda r, c: r % 2 == 0,
        lambda r, c: c % 3 == 0,
        lambda r, c: (r + c) % 3 == 0,
        lambda r, c: (r // 2 + c // 3) % 2 == 0,
        lambda r, c: ((r * c) % 2 + (r * c) % 3) == 0,
        lambda r, c: (((r * c) % 2 + (r * c) % 3) % 2) == 0,
        lambda r, c: (((r + c) % 2 + (r * c) % 3) % 2) == 0,
    )

    best_score, best_grid = None, None
    for mask_id, fn in enumerate(masks):
        cand = [row[:] for row in grid]
        for r in range(size):
            for c in range(size):
                if not func[r][c] and fn(r, c):
                    cand[r][c] = not cand[r][c]
        fbits = _format_bits(mask_id)
        for i in range(15):
            bit = bool((fbits >> i) & 1)
            # First copy (top-left)
            if i < 6:
                cand[i][8] = bit
            elif i < 8:
                cand[i + 1][8] = bit
            else:
                cand[8][14 - i] = bit
            # Second copy (bottom-left & top-right)
            if i < 8:
                cand[8][size - 1 - i] = bit
            else:
                cand[size - 15 + i][8] = bit
        # Score runs + dark ratio
        score = 0
        dark = 0
        for r in range(size):
            run_c = 1
            for c in range(size):
                if cand[r][c]:
                    dark += 1
                if c > 0:
                    if cand[r][c] == cand[r][c - 1]:
                        run_c += 1
                    else:
                        if run_c >= 5:
                            score += 3 + (run_c - 5)
                        run_c = 1
            if run_c >= 5:
                score += 3 + (run_c - 5)
        for c in range(size):
            run_r = 1
            for r in range(1, size):
                if cand[r][c] == cand[r - 1][c]:
                    run_r += 1
                else:
                    if run_r >= 5:
                        score += 3 + (run_r - 5)
                    run_r = 1
            if run_r >= 5:
                score += 3 + (run_r - 5)
        score += abs((dark * 100 // (size * size)) - 50) * 2
        if best_score is None or score < best_score:
            best_score, best_grid = score, cand
    return best_grid


def qr_svg(text, *, border=4):
    m = qr_matrix(text)
    size = len(m)
    dim = size + border * 2
    rects = []
    for r, row in enumerate(m):
        for c, val in enumerate(row):
            if val:
                rects.append(f"M{c + border},{r + border}h1v1h-1z")
    path = "".join(rects)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" shape-rendering="crispEdges">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
        f'<path d="{path}" fill="#0b1316"/>'
        f"</svg>"
    )


def qr_png_bytes(text, *, scale=10, border=4):
    import cv2
    import numpy as np

    m = qr_matrix(text)
    size = len(m)
    dim = (size + border * 2) * scale
    img = np.full((dim, dim), 255, dtype=np.uint8)
    for r, row in enumerate(m):
        for c, val in enumerate(row):
            if val:
                y0, x0 = (r + border) * scale, (c + border) * scale
                img[y0:y0 + scale, x0:x0 + scale] = 16
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("PNG encode failed")
    return buf.tobytes()
