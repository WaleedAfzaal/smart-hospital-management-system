"""QR Code encoder — pure Python, standard library only.

Step 20 (QR Patient Card) of the improvement plan: every patient
gets a printable card with a QR code. Scanning the code opens that
patient's record in the system (after login). The QR payload carries
NO medical data — only the patient ID and the server address, e.g.
``http://127.0.0.1:8000/patient/101``.

This module implements a real, standards-compliant QR encoder
(ISO/IEC 18004): byte mode, error-correction level M, automatic
version selection (versions 1-10 — enough for a short URL payload),
proper mask evaluation and selection, Reed-Solomon error correction
over GF(256), finder / timing / alignment patterns and format +
version information. It is NOT a fake pattern: a real phone scanner
must be able to read it. The tests prove it with a decoder that
reads the matrix back and checks the payload byte for byte, plus a
known Reed-Solomon test vector.

Only the standard library is used — no external QR library, no
fonts, no CDN. The encoder returns the module matrix (a list of
rows of booleans) and an SVG string rendering it (black modules on
white, with a quiet zone).
"""

import html as _html

# Error-correction level M only. Its two indicator bits are 00.
_EC_LEVEL_BITS = 0b00

# Version -> (data codewords, EC codewords per block,
#             (blocks, data codewords each) in group 1,
#             (blocks, data codewords each) in group 2).
# From the ISO/IEC 18004 error-correction table (level M).
_VERSIONS_M = {
    1: (16, 10, (1, 16), (0, 0)),
    2: (28, 16, (1, 28), (0, 0)),
    3: (44, 26, (1, 44), (0, 0)),
    4: (64, 18, (2, 32), (0, 0)),
    5: (86, 24, (2, 43), (0, 0)),
    6: (108, 16, (4, 27), (0, 0)),
    7: (124, 18, (4, 31), (0, 0)),
    8: (154, 22, (2, 38), (2, 39)),
    9: (182, 22, (3, 36), (2, 37)),
    10: (216, 26, (4, 43), (1, 44)),
}

# Alignment-pattern centre coordinates per version (the pattern at
# (6, 6), (6, size-7) and (size-7, 6) is skipped — the finders
# already sit there).
_ALIGNMENT_CENTERS = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}

# Remainder bits (zero bits padded after the last codeword).
_REMAINDER_BITS = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7,
                   6: 7, 7: 0, 8: 0, 9: 0, 10: 3}

# The byte-mode character-count indicator is 8 bits for versions
# 1-9 and 16 bits for version 10 and up.
_MAX_VERSION = 10

# The default server address a QR payload points at when no other
# origin is known (the CLI card file uses this; the web card uses
# the address the browser actually reached the server on).
DEFAULT_ORIGIN = "http://127.0.0.1:8000"


# ------------------------------------------------------------ GF(256)
# Arithmetic in GF(2^8) with primitive polynomial 0x11D
# (x^8 + x^4 + x^3 + x^2 + 1) and generator 2.
def _build_gf_tables():
    exp = [0] * 512
    log = [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


_EXP, _LOG = _build_gf_tables()


def _gf_mul(a, b):
    """Multiply two GF(256) elements (0 when either is 0)."""
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _gf_poly_mul(p, q):
    """Multiply two polynomials over GF(256) (coefficients highest
    degree first)."""
    out = [0] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            out[i + j] ^= _gf_mul(a, b)
    return out


def rs_generator_poly(n):
    """The Reed-Solomon generator polynomial for ``n`` error
    correction codewords: (x - a^0)(x - a^1)...(x - a^(n-1)),
    returned as coefficients highest degree first. In GF(2^8)
    subtraction is addition, so each factor is (x + a^i)."""
    gen = [1]
    for i in range(n):
        gen = _gf_poly_mul(gen, [1, _EXP[i]])
    return gen


def rs_remainder(data, n):
    """The ``n`` Reed-Solomon error correction codewords for
    ``data`` (a list of codeword bytes): the remainder of
    data(x) * x^n divided by the generator polynomial."""
    gen = rs_generator_poly(n)
    res = list(data) + [0] * n
    for i in range(len(data)):
        coef = res[i]
        if coef:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


def _bch_remainder(value, bits, generator, check_bits):
    """Remainder of value(x) * x^check_bits divided by the binary
    generator polynomial — the BCH step behind the format and
    version information strings. ``value`` carries ``bits`` bits."""
    data = value << check_bits
    gen = generator
    gen_bits = gen.bit_length()
    while data.bit_length() >= gen_bits:
        data ^= gen << (data.bit_length() - gen_bits)
    return data


def format_bits(mask):
    """The 15-bit format information string for EC level M and
    ``mask`` (0-7): 5 data bits (EC level + mask), 10 BCH error
    correction bits, XORed with 101010000010010."""
    data = (_EC_LEVEL_BITS << 3) | mask
    rem = _bch_remainder(data, 5, 0b10100110111, 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def version_bits(version):
    """The 18-bit version information string for ``version`` (>= 7):
    6 version bits + 12 BCH error correction bits (generator
    1111100100101)."""
    return (version << 12) | _bch_remainder(
        version, 6, 0b1111100100101, 12)


# ------------------------------------------------------------ masks
def _mask_condition(mask, row, col):
    """True when mask pattern ``mask`` flips the module at
    (row, col)."""
    if mask == 0:
        return (row + col) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return col % 3 == 0
    if mask == 3:
        return (row + col) % 3 == 0
    if mask == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    return ((row + col) % 2 + (row * col) % 3) % 2 == 0


def _penalty(matrix):
    """The mask-evaluation penalty (ISO/IEC 18004 rules N1-N4) —
    the lower the score, the better the mask. N1 = runs of 5+ same
    colour in a row/column (3 + 1 per extra module); N2 = each 2x2
    block of one colour (3); N3 = each finder-like 1:1:3:1:1 pattern
    (40); N4 = dark-module proportion away from 50% (10 per 5%)."""
    size = len(matrix)
    score = 0
    # N1: runs in rows and columns.
    for line in ([matrix[r] for r in range(size)]
                 + [[matrix[r][c] for r in range(size)]
                    for c in range(size)]):
        run_colour = line[0]
        run_len = 1
        for value in line[1:]:
            if value == run_colour:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_colour, run_len = value, 1
        if run_len >= 5:
            score += 3 + (run_len - 5)
    # N2: 2x2 blocks of one colour.
    for r in range(size - 1):
        for c in range(size - 1):
            colour = matrix[r][c]
            if matrix[r][c + 1] == colour \
                    and matrix[r + 1][c] == colour \
                    and matrix[r + 1][c + 1] == colour:
                score += 3
    # N3: finder-like patterns 10111010000 and 00001011101.
    patterns = ([1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0],
                [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1])
    lines = ([[1 if v else 0 for v in matrix[r]] for r in range(size)]
             + [[1 if matrix[r][c] else 0 for r in range(size)]
                for c in range(size)])
    for line in lines:
        for start in range(len(line) - 10):
            window = line[start:start + 11]
            if window == patterns[0] or window == patterns[1]:
                score += 40
    # N4: dark-module proportion.
    dark = sum(1 for r in range(size) for c in range(size)
               if matrix[r][c])
    total = size * size
    percent = dark * 100 // total
    lower = (percent // 5) * 5
    upper = lower + 5
    k = min(abs(lower - 50), abs(upper - 50)) // 5
    score += k * 10
    return score


# ------------------------------------------------------------ encoder
def _choose_version(payload_len):
    """The smallest version (1-10) whose level-M data codewords fit
    ``payload_len`` payload bytes in byte mode, or None when even
    version 10 is too small."""
    for version in range(1, _MAX_VERSION + 1):
        data_codewords = _VERSIONS_M[version][0]
        count_bits = 8 if version <= 9 else 16
        if 4 + count_bits + 8 * payload_len <= data_codewords * 8:
            return version
    return None


def _data_codewords(payload, version):
    """The payload as data codewords: mode indicator (byte mode),
    character count, payload bytes, terminator, zero padding to a
    byte boundary, then 0xEC / 0x11 pad bytes up to the version's
    data-codeword count."""
    data_codewords, _, _, _ = _VERSIONS_M[version]
    count_bits = 8 if version <= 9 else 16
    bits = []

    def _put(value, length):
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    _put(0b0001, 4)  # byte mode (0001 — 0100 would be Kanji mode)
    _put(len(payload), count_bits)
    for byte in payload:
        _put(byte, 8)
    capacity = data_codewords * 8
    _put(0, min(4, capacity - len(bits)))  # terminator
    while len(bits) % 8:
        bits.append(0)
    pad = (0xEC, 0x11)
    i = 0
    while len(bits) < capacity:
        _put(pad[i % 2], 8)
        i += 1
    return [int("".join(str(b) for b in bits[i:i + 8]), 2)
            for i in range(0, len(bits), 8)]


def _interleave(data, version):
    """Split the data codewords into blocks, compute each block's
    error correction codewords, and interleave: first the data
    codewords (first byte of each block, then second, ...), then
    the error correction codewords the same way."""
    _, ec_per_block, (g1_n, g1_len), (g2_n, g2_len) = _VERSIONS_M[version]
    blocks = []
    pos = 0
    for _ in range(g1_n):
        blocks.append(data[pos:pos + g1_len])
        pos += g1_len
    for _ in range(g2_n):
        blocks.append(data[pos:pos + g2_len])
        pos += g2_len
    ec_blocks = [rs_remainder(block, ec_per_block) for block in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        for block in blocks:
            if i < len(block):
                out.append(block[i])
    for i in range(ec_per_block):
        for block in ec_blocks:
            out.append(block[i])
    return out


class QRCode:
    """One encoded QR code: the module matrix, its version and the
    mask that scored best. ``matrix`` is a list of rows of booleans
    (True = dark module). ``payload`` is the exact bytes encoded."""

    def __init__(self, payload, version, mask, matrix):
        self.payload = payload
        self.version = version
        self.size = len(matrix)
        self.mask = mask
        self.matrix = matrix

    def svg(self, module=10, quiet=4):
        """The code as an SVG string: black modules on white, with
        a ``quiet``-module quiet zone around it. Dark runs in a row
        are merged into one rectangle each, so the file stays small.
        ``module`` is the pixel size of one module."""
        total = self.size + 2 * quiet
        out = ['<svg xmlns="http://www.w3.org/2000/svg"'
               f' viewBox="0 0 {total} {total}"'
               f' width="{total * module}" height="{total * module}"'
               ' role="img" aria-label="QR code">',
               f'<rect width="{total}" height="{total}" fill="white"/>']
        for r in range(self.size):
            c = 0
            while c < self.size:
                if self.matrix[r][c]:
                    start = c
                    while c < self.size and self.matrix[r][c]:
                        c += 1
                    out.append(
                        f'<rect x="{start + quiet}" y="{r + quiet}"'
                        f' width="{c - start}" height="1" fill="black"/>')
                else:
                    c += 1
        out.append("</svg>")
        return "".join(out)


def _function_patterns(size, version):
    """The function-pattern map: a size x size grid of booleans
    (True where a function pattern sits — finder, separator,
    timing, alignment, format, version info or the dark module)
    plus a matching grid of the pattern values (None where the
    value is not fixed yet — the format information, which depends
    on the mask chosen later)."""
    is_function = [[False] * size for _ in range(size)]
    values = [[None] * size for _ in range(size)]

    def _set(row, col, value):
        if 0 <= row < size and 0 <= col < size:
            is_function[row][col] = True
            values[row][col] = bool(value)

    # Finder patterns (7x7 + 1-module white separator) in three
    # corners: top-left, top-right, bottom-left.
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                row, col = fr + dr, fc + dc
                if not (0 <= row < size and 0 <= col < size):
                    continue
                if dr in (0, 6) and 0 <= dc <= 6:
                    value = True
                elif dc in (0, 6) and 0 <= dr <= 6:
                    value = True
                elif 2 <= dr <= 4 and 2 <= dc <= 4:
                    value = True
                else:
                    value = False
                _set(row, col, value)
    # Timing patterns (row 6 and column 6, alternating, dark first).
    for i in range(8, size - 8):
        _set(6, i, i % 2 == 0)
        _set(i, 6, i % 2 == 0)
    # Alignment patterns (5x5: dark border + dark centre).
    for r in _ALIGNMENT_CENTERS[version]:
        for c in _ALIGNMENT_CENTERS[version]:
            if (r, c) in ((6, 6), (6, size - 7), (size - 7, 6)):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    _set(r + dr, c + dc,
                         max(abs(dr), abs(dc)) != 1)
    # Format information areas (values set later — they depend on
    # the mask). Around the top-left finder, and the split copies.
    # Row 6 and column 6 are the timing patterns, not format info,
    # so they are skipped here (they were set above).
    for i in range(9):
        if i == 6:
            continue
        _set(8, i, None)
        _set(i, 8, None)
    for i in range(8):
        _set(size - 1 - i, 8, None)
        _set(8, size - 1 - i, None)
    # Version information (versions 7 and up): two 6x3 blocks.
    if version >= 7:
        bits = version_bits(version)
        for b in range(18):
            _set(size - 11 + b % 3, b // 3, (bits >> b) & 1)
            _set(b // 3, size - 11 + b % 3, (bits >> b) & 1)
    # The dark module: always dark, at (size - 8, 8).
    _set(size - 8, 8, True)
    return is_function, values


def _place_format(matrix, is_function, version, mask):
    """Write the 15 format bits (level M + ``mask``) into both
    copies around the finders. Bit 14 (most significant) goes
    first: (8, 0)..(8, 5), (8, 7), (8, 8), (7, 8),
    (5, 8)..(0, 8); and (size-1, 8)..(size-7, 8),
    (8, size-8)..(8, size-1)."""
    size = len(matrix)
    bits = format_bits(mask)
    first = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5),
             (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8),
             (2, 8), (1, 8), (0, 8)]
    second = [(size - 1 - i, 8) for i in range(7)] \
        + [(8, size - 8 + i) for i in range(8)]
    for pos, (row, col) in enumerate(first + second):
        # First copy carries bits 14..0 in order; the second copy
        # carries the same 15 bits in the same order.
        bit = (bits >> (14 - (pos % 15))) & 1
        matrix[row][col] = bool(bit)
        is_function[row][col] = True


def encode_qr(payload):
    """Encode ``payload`` (a str, encoded as UTF-8, or bytes) as a
    QR code (byte mode, error-correction level M). Raises
    ValueError when the payload is too long for version 10."""
    data = payload.encode("utf-8") if isinstance(payload, str) \
        else bytes(payload)
    version = _choose_version(len(data))
    if version is None:
        raise ValueError(
            "Text is too long for a QR code (version 10 holds at"
            " most 213 bytes).")
    size = 21 + 4 * (version - 1)
    codewords = _interleave(_data_codewords(data, version), version)
    bits = []
    for word in codewords:
        for i in range(7, -1, -1):
            bits.append((word >> i) & 1)
    bits += [0] * _REMAINDER_BITS[version]
    is_function, values = _function_patterns(size, version)
    # Place the data bits (unmasked for now) in the standard
    # zigzag, two columns at a time from the bottom right,
    # skipping column 6 (the timing pattern).
    matrix = [[bool(values[r][c]) if is_function[r][c] else False
               for c in range(size)] for r in range(size)]
    index = 0
    for right in range(size - 1, 0, -2):
        if right <= 6:
            right -= 1
        for vert in range(size):
            for j in range(2):
                col = right - j
                upward = ((right + 1) & 2) == 0
                row = size - 1 - vert if upward else vert
                if not is_function[row][col] and index < len(bits):
                    matrix[row][col] = bool(bits[index])
                    index += 1
    # Try every mask on the data modules only, keep the lowest
    # penalty (ties go to the lowest mask number).
    best_mask, best_score, best_matrix = 0, None, None
    for mask in range(8):
        trial = [row[:] for row in matrix]
        for r in range(size):
            for c in range(size):
                if not is_function[r][c] and _mask_condition(mask, r, c):
                    trial[r][c] = not trial[r][c]
        score = _penalty(trial)
        if best_score is None or score < best_score:
            best_mask, best_score, best_matrix = mask, score, trial
    _place_format(best_matrix, is_function, version, best_mask)
    return QRCode(data, version, best_mask, best_matrix)


# ------------------------------------------------------------ card
def patient_card_url(origin, patient_id):
    """The QR payload for a patient: the server address + the
    patient link. Carries NO medical data — just the patient ID."""
    return f"{str(origin).rstrip('/')}/patient/{int(patient_id)}"


def patient_card_html(card, qr_svg):
    """A standalone printable patient-card page (inline CSS + the
    QR as inline SVG — no external files, so it prints the same
    from anywhere). ``card`` carries id, name, age, gender,
    blood_group, emergency_contact_name, emergency_contact_phone
    and payload. Missing values show as "—"."""
    def _text(value):
        value = (value or "").strip() if isinstance(value, str) else value
        return _html.escape(str(value)) if value not in (None, "") else "—"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Patient Card — {_html.escape(str(card.get("name", "")))} (#{card.get("id", "")})</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: Arial, Helvetica, sans-serif; background: #f1f5f9; color: #0f172a; padding: 24px; }}
  .card {{ max-width: 460px; margin: 0 auto; background: #fff; border: 2px solid #1e3a5f; border-radius: 16px; padding: 26px 28px 22px; text-align: center; }}
  .card h1 {{ font-size: 26px; color: #1e3a5f; }}
  .card .sub {{ font-size: 15px; color: #64748b; margin-top: 2px; }}
  .card .name {{ font-size: 30px; font-weight: bold; margin-top: 16px; }}
  .card .pid {{ font-size: 18px; color: #334155; margin-top: 2px; }}
  .card .qr {{ margin: 18px auto 6px; max-width: 280px; }}
  .card .qr svg {{ width: 100%; height: auto; display: block; }}
  .card .under {{ font-size: 15px; color: #334155; letter-spacing: 1px; }}
  .card table {{ width: 100%; margin-top: 16px; border-collapse: collapse; text-align: left; font-size: 17px; }}
  .card td {{ padding: 7px 4px; border-top: 1px solid #e2e8f0; }}
  .card td:first-child {{ color: #64748b; width: 46%; }}
  .card td:last-child {{ font-weight: bold; }}
  .card .foot {{ font-size: 13px; color: #94a3b8; margin-top: 16px; }}
  .actions {{ max-width: 460px; margin: 16px auto 0; text-align: center; }}
  .actions button {{ font-size: 18px; padding: 10px 22px; border-radius: 10px; border: 2px solid #2563eb; background: #1e3a8a; color: #fff; cursor: pointer; }}
  @media print {{
    body {{ background: #fff; padding: 0; }}
    .actions {{ display: none !important; }}
    .card {{ border: 2px solid #000; box-shadow: none; }}
  }}
</style>
</head>
<body>
<div class="card">
  <h1>City Care Hospital</h1>
  <p class="sub">Patient Card</p>
  <p class="name">{_html.escape(str(card.get("name", "")))}</p>
  <p class="pid">Patient ID: #{card.get("id", "")}</p>
  <div class="qr">{qr_svg}</div>
  <p class="under">{_html.escape(str(card.get("payload", "")))}</p>
  <table>
    <tr><td>Age</td><td>{_text(card.get("age"))}</td></tr>
    <tr><td>Gender</td><td>{_text(card.get("gender"))}</td></tr>
    <tr><td>Blood Group</td><td>{_text(card.get("blood_group"))}</td></tr>
    <tr><td>Emergency Contact</td><td>{_text(card.get("emergency_contact_name"))}</td></tr>
    <tr><td>Emergency Phone</td><td>{_text(card.get("emergency_contact_phone"))}</td></tr>
  </table>
  <p class="foot">Scan the code to open this patient's record. The code carries only the patient ID — no medical details.</p>
</div>
<div class="actions"><button type="button" onclick="window.print()">Print Card</button></div>
</body>
</html>
"""
