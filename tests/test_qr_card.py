"""Step 20 (QR Patient Card) tests.

Every patient gets a printable card — hospital name, patient name +
ID, age/gender, blood group, emergency contact, and a QR code whose
payload is just ``{origin}/patient/<id>`` (no medical data). The QR
encoder is real (byte mode, EC level M, versions 1-10, Reed-Solomon
error correction) — so the tests do not trust it blindly: they
include an independent decoder, written here from the QR standard
itself, that reads a matrix (or an SVG) back and proves the payload
comes out exactly. The decoder also checks the Reed-Solomon
syndromes of every block, so a wrong codeword cannot slip through.
"""

import builtins
import contextlib
import http.client
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402
from auth import AuthStore  # noqa: E402
from database import Database  # noqa: E402
from hospital import (Hospital, _public_patient, qr_card_menu,  # noqa: E402
                      validate_blood_group)
from qr_code import encode_qr  # noqa: E402

# ------------------------------------------------------------------
# Independent QR decoder (written from the QR standard — ISO/IEC
# 18004 — not from qr_code.py, so it checks the encoder instead of
# agreeing with it).
# ------------------------------------------------------------------

# GF(256) with primitive polynomial 0x11D, generator 2 — the field
# every QR code uses.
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
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _gf_poly_eval(poly, x):
    """Evaluate a polynomial (highest-degree coefficient first) at x."""
    result = 0
    for coef in poly:
        result = _gf_mul(result, x) ^ coef
    return result


# Alignment-pattern centres, versions 1-10 (the standard's table).
_ALIGNMENT_CENTERS = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
    6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46],
    10: [6, 28, 50],
}

# Level-M block layout, versions 1-10: (EC codewords per block,
# [(number of blocks, data codewords per block), ...]).
_BLOCKS_M = {
    1: (10, [(1, 16)]),
    2: (16, [(1, 28)]),
    3: (26, [(1, 44)]),
    4: (18, [(2, 32)]),
    5: (24, [(2, 43)]),
    6: (16, [(4, 27)]),
    7: (18, [(4, 31)]),
    8: (22, [(2, 38), (2, 39)]),
    9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}

_FORMAT_FIRST = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5),
                 (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8),
                 (2, 8), (1, 8), (0, 8)]


def _format_string(ec_level_bits, mask):
    """The 15-bit format string for an EC level (M = 0b00) and mask:
    5 data bits, BCH remainder (generator 10100110111), XOR mask
    101010000010010. This is the standard's formula, not the
    encoder's table."""
    data = (ec_level_bits << 3) | mask
    rem = data << 10
    for i in range(4, -1, -1):
        if rem & (1 << (i + 10)):
            rem ^= 0x537 << i
    return ((data << 10) | rem) ^ 0x5412


def _mask_bit(mask, row, col):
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


def _function_map(size, version):
    """Which modules are function patterns (finder / separator /
    timing / alignment / format / version info / dark module) —
    rebuilt here from the standard's fixed layout."""
    is_function = [[False] * size for _ in range(size)]

    def mark(row, col):
        if 0 <= row < size and 0 <= col < size:
            is_function[row][col] = True

    # Finder patterns (7x7) + 1-module white separator, 3 corners.
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                mark(fr + dr, fc + dc)
    # Timing patterns (row 6 and column 6).
    for i in range(8, size - 8):
        mark(6, i)
        mark(i, 6)
    # Alignment patterns (5x5), skipping the ones under finders.
    for r in _ALIGNMENT_CENTERS[version]:
        for c in _ALIGNMENT_CENTERS[version]:
            if (r, c) in ((6, 6), (6, size - 7), (size - 7, 6)):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    mark(r + dr, c + dc)
    # Format information areas (both copies).
    for i in range(9):
        if i == 6:
            continue
        mark(8, i)
        mark(i, 8)
    for i in range(8):
        mark(size - 1 - i, 8)
        mark(8, size - 1 - i)
    # Version information (versions 7 and up): two 6x3 blocks.
    if version >= 7:
        for b in range(18):
            mark(size - 11 + b % 3, b // 3)
            mark(b // 3, size - 11 + b % 3)
    # The dark module.
    mark(size - 8, 8)
    return is_function


def decode_qr_matrix(matrix):
    """Decode a QR matrix (list of rows of booleans, no quiet zone)
    back to its payload bytes. Raises AssertionError when anything
    about the code is wrong — a bad format string, a bad mask, a
    non-zero Reed-Solomon syndrome, or a payload that does not
    parse as byte mode."""
    size = len(matrix)
    assert all(len(row) == size for row in matrix), "matrix is not square"
    version = (size - 17) // 4
    assert 1 <= version <= 10, f"bad size {size} (version {version})"
    assert size == 21 + 4 * (version - 1), "size does not match version"

    # ---- format information (both copies must agree, EC level M).
    def read_format(positions):
        value = 0
        for row, col in positions:
            value = (value << 1) | (1 if matrix[row][col] else 0)
        return value

    second = [(size - 1 - i, 8) for i in range(7)] \
        + [(8, size - 8 + i) for i in range(8)]
    first_value = read_format(_FORMAT_FIRST)
    second_value = read_format(second)
    assert first_value == second_value, \
        "format copies disagree"
    valid = {(ec, mask): _format_string(ec, mask)
             for ec in range(4) for mask in range(8)}
    found = [k for k, v in valid.items() if v == first_value]
    assert len(found) == 1, "format string is not a valid one"
    ec_level, mask = found[0]
    assert ec_level == 0, f"EC level is not M (got {ec_level})"

    # ---- unmask the data modules, read the codewords in zigzag.
    is_function = _function_map(size, version)
    bits = []
    right = size - 1
    upward = True
    while right > 0:
        r = right - 1 if right <= 6 else right
        for i in range(size):
            row = size - 1 - i if upward else i
            for j in (0, 1):
                col = r - j
                if not is_function[row][col]:
                    bit = bool(matrix[row][col])
                    if _mask_bit(mask, row, col):
                        bit = not bit
                    bits.append(1 if bit else 0)
        right -= 2
        upward = not upward
    # The data area ends with remainder bits (0s) — versions 2-6
    # have 7, versions 7 and up have 0 or a few. Only the first
    # 8 x total-codewords bits are codewords; drop the rest.
    ec_per_block0, groups0 = _BLOCKS_M[version]
    total_codewords = (sum(n * d for n, d in groups0)
                       + ec_per_block0 * sum(n for n, _ in groups0))
    bits = bits[:total_codewords * 8]
    assert len(bits) == total_codewords * 8
    codewords = []
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits[i:i + 8]:
            byte = (byte << 1) | bit
        codewords.append(byte)

    # ---- de-interleave into blocks, check every RS syndrome.
    ec_per_block, groups = _BLOCKS_M[version]
    block_data_lens = []
    for count, data_len in groups:
        block_data_lens += [data_len] * count
    n_blocks = len(block_data_lens)
    total_data = sum(block_data_lens)
    assert len(codewords) == total_data + ec_per_block * n_blocks, \
        f"expected {total_data + ec_per_block * n_blocks} codewords, " \
        f"got {len(codewords)}"
    data_stream, ec_stream = (codewords[:total_data],
                             codewords[total_data:])
    # The data stream is round-robin interleaved: rebuild each
    # block by walking the stream in index order.
    blocks = [[] for _ in block_data_lens]
    index = 0
    for i in range(max(block_data_lens)):
        for b, data_len in enumerate(block_data_lens):
            if i < data_len:
                blocks[b].append(data_stream[index])
                index += 1
    ec_blocks = [[] for _ in block_data_lens]
    index = 0
    for i in range(ec_per_block):
        for b in range(n_blocks):
            ec_blocks[b].append(ec_stream[index])
            index += 1
    for b in range(n_blocks):
        full = blocks[b] + ec_blocks[b]
        for j in range(ec_per_block):
            syndrome = _gf_poly_eval(full, _GF_EXP[j])
            assert syndrome == 0, \
                f"block {b} syndrome {j} is {syndrome}, not 0"
    data_bytes = b"".join(bytes(block) for block in blocks)

    # ---- parse the byte-mode bitstream.
    stream_bits = []
    for byte in data_bytes:
        for i in range(7, -1, -1):
            stream_bits.append((byte >> i) & 1)
    pos = 0

    def take(n):
        nonlocal pos
        value = 0
        for bit in stream_bits[pos:pos + n]:
            value = (value << 1) | bit
        pos += n
        return value

    mode = take(4)
    assert mode == 0b0001, f"mode is {mode:04b}, not byte mode (0001)"
    count_bits = 16 if version >= 10 else 8
    count = take(count_bits)
    payload = bytes(take(8) for _ in range(count))
    return payload


def matrix_from_svg(svg, size, quiet=4):
    """Rebuild the module matrix from an SVG string (the run-merged
    black rects), so the SVG itself — not just the matrix — is
    proven decodable."""
    matrix = [[False] * size for _ in range(size)]
    for x, y, width in re.findall(
            r'<rect x="(\d+)" y="(\d+)" width="(\d+)" height="1"'
            r' fill="black"/>', svg):
        x, y, width = int(x) - quiet, int(y) - quiet, int(width)
        for col in range(x, x + width):
            matrix[y][col] = True
    return matrix


# ------------------------------------------------------------------
# Core: encoder structure + round-trip
# ------------------------------------------------------------------

class TestQrEncoder(unittest.TestCase):
    def test_finder_timing_format_and_dark_module(self):
        code = encode_qr("HELLO")
        matrix, size = code.matrix, code.size
        self.assertEqual(code.version, 1)
        self.assertEqual(size, 21)
        # Finder patterns: 7x7 dark border + dark 3x3 centre, white
        # ring between, in all three corners.
        for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
            for dr in range(7):
                for dc in range(7):
                    expected = (dr in (0, 6) or dc in (0, 6)
                                or (2 <= dr <= 4 and 2 <= dc <= 4))
                    self.assertEqual(matrix[fr + dr][fc + dc], expected,
                                     f"finder ({fr},{fc}) module "
                                     f"({dr},{dc})")
        # Separators: the white ring around each finder.
        self.assertTrue(all(not matrix[7][c] for c in range(8)))
        self.assertTrue(all(not matrix[r][7] for r in range(8)))
        self.assertTrue(all(not matrix[7][c] for c in range(size - 8, size)))
        self.assertTrue(all(not matrix[r][size - 8] for r in range(8)))
        self.assertTrue(all(not matrix[size - 8][c] for c in range(8)))
        self.assertTrue(all(not matrix[r][7] for r in range(size - 8, size)))
        # Timing pattern: row 6 and column 6 alternate, dark first.
        for i in range(8, size - 8):
            self.assertEqual(matrix[6][i], i % 2 == 0)
            self.assertEqual(matrix[i][6], i % 2 == 0)
        # The dark module is always dark.
        self.assertTrue(matrix[size - 8][8])
        # Format information: both copies are a valid M-level string.
        first = 0
        for row, col in _FORMAT_FIRST:
            first = (first << 1) | (1 if matrix[row][col] else 0)
        self.assertIn(first, [_format_string(0, m) for m in range(8)])

    def test_version_grows_with_payload(self):
        self.assertEqual(encode_qr("HELLO").version, 1)
        # The patient-card payload (31 bytes) is version 3.
        self.assertEqual(
            encode_qr("http://127.0.0.1:8000/patient/101").version, 3)
        self.assertEqual(
            encode_qr("http://127.0.0.1:8000/patient/101").size, 29)
        self.assertEqual(encode_qr("x" * 200).version, 10)
        self.assertEqual(encode_qr("x" * 200).size, 57)
        self.assertEqual(encode_qr("x" * 213).version, 10)
        with self.assertRaises(ValueError):
            encode_qr("x" * 214)

    def test_svg_has_quiet_zone_and_black_modules(self):
        code = encode_qr("HELLO")
        svg = code.svg()
        self.assertIn("<svg", svg)
        self.assertIn("</svg>", svg)
        # Quiet zone: the viewBox is 4 modules wider than the code
        # on every side, on a white background.
        self.assertIn('viewBox="0 0 29 29"', svg)
        self.assertIn('<rect width="29" height="29" fill="white"/>', svg)
        self.assertIn('fill="black"', svg)
        # The SVG rects rebuild to the same matrix.
        self.assertEqual(matrix_from_svg(svg, code.size), code.matrix)

    def test_round_trip_short_and_long(self):
        for payload in ("HELLO",
                        "http://127.0.0.1:8000/patient/101",
                        "http://192.168.1.5:8000/patient/12345",
                        "x" * 200):
            code = encode_qr(payload)
            decoded = decode_qr_matrix(code.matrix)
            self.assertEqual(decoded, payload.encode("utf-8"),
                             f"round-trip failed for {payload!r}")
            # The SVG renders the same code — decode that too.
            self.assertEqual(
                decode_qr_matrix(matrix_from_svg(code.svg(), code.size)),
                payload.encode("utf-8"))

    def test_round_trip_unicode_payload(self):
        payload = "http://127.0.0.1:8000/patient/101?name=Ahmed Khan"
        self.assertEqual(decode_qr_matrix(encode_qr(payload).matrix),
                         payload.encode("utf-8"))

    def test_qr_svg_helper_matches_encoder(self):
        code = encode_qr("http://127.0.0.1:8000/patient/101")
        svg = code.svg()
        self.assertIn("<svg", svg)
        self.assertEqual(matrix_from_svg(svg, code.size), code.matrix)
        self.assertEqual(decode_qr_matrix(matrix_from_svg(svg, code.size)),
                         b"http://127.0.0.1:8000/patient/101")


# ------------------------------------------------------------------
# Core: patient fields + card
# ------------------------------------------------------------------

def _setup_hospital(h):
    h.add_doctor("D1", "Dr. Tariq", "General Medicine", 2000)
    h.add_doctor("D2", "Dr. Ayesha", "Cardiology", 2500)
    h.add_patient(101, "Ali Khan", 30, "Fever", blood_group="O+",
                  emergency_contact_name="Ahmed Khan",
                  emergency_contact_phone="0300-1111111")
    h.add_patient(102, "Sara Ahmed", 25, "Typhoid")


class TestPatientCardCore(unittest.TestCase):
    def setUp(self):
        self.h = Hospital()
        _setup_hospital(self.h)

    def test_blood_group_validation(self):
        for group in ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"):
            self.assertEqual(validate_blood_group(group), group)
        self.assertEqual(validate_blood_group(""), "")
        self.assertEqual(validate_blood_group(None), "")
        self.assertEqual(validate_blood_group("  O+  "), "O+")
        # Any case is accepted and normalised to upper case.
        self.assertEqual(validate_blood_group("a+"), "A+")
        self.assertEqual(validate_blood_group("ab-"), "AB-")
        for bad in ("X", "AB", "O", "A++", "B positive", "0+"):
            with self.assertRaises(ValueError, msg=bad):
                validate_blood_group(bad)

    def test_add_patient_with_card_fields(self):
        self.h.add_patient(103, "Bilal", 40, "Cough", blood_group="AB-",
                           emergency_contact_name="Father",
                           emergency_contact_phone="0300-2222222")
        pat = self.h.patients_map[103]
        self.assertEqual(pat["blood_group"], "AB-")
        self.assertEqual(pat["emergency_contact_name"], "Father")
        self.assertEqual(pat["emergency_contact_phone"], "0300-2222222")
        # The detail payload carries the fields.
        public = _public_patient(pat)
        self.assertEqual(public["blood_group"], "AB-")
        self.assertEqual(public["emergency_contact_name"], "Father")
        self.assertEqual(public["emergency_contact_phone"], "0300-2222222")
        # A patient added without them loads with blanks.
        self.assertEqual(self.h.patients_map[102]["blood_group"], "")
        self.assertEqual(
            self.h.patients_map[102]["emergency_contact_name"], "")
        self.assertEqual(
            self.h.patients_map[102]["emergency_contact_phone"], "")

    def test_bad_blood_group_refused_and_nothing_changes(self):
        with self.assertRaises(ValueError):
            self.h.add_patient(103, "Bilal", 40, "Cough",
                               blood_group="X")
        self.assertNotIn(103, self.h.patients_map)
        with self.assertRaises(ValueError):
            self.h.edit_patient(101, blood_group="not a group")
        self.assertEqual(self.h.patients_map[101]["blood_group"], "O+")

    def test_edit_patient_card_fields(self):
        updated = self.h.edit_patient(
            102, blood_group="B+", emergency_contact_name="Mother",
            emergency_contact_phone="0300-3333333")
        self.assertEqual(updated["blood_group"], "B+")
        self.assertEqual(updated["emergency_contact_name"], "Mother")
        self.assertEqual(updated["emergency_contact_phone"], "0300-3333333")
        # None leaves a field alone; "" clears it.
        self.h.edit_patient(102, blood_group=None)
        self.assertEqual(self.h.patients_map[102]["blood_group"], "B+")
        self.h.edit_patient(102, blood_group="",
                            emergency_contact_name="",
                            emergency_contact_phone="")
        self.assertEqual(self.h.patients_map[102]["blood_group"], "")
        self.assertEqual(
            self.h.patients_map[102]["emergency_contact_name"], "")
        self.assertEqual(
            self.h.patients_map[102]["emergency_contact_phone"], "")

    def test_patient_qr_card(self):
        result = self.h.patient_qr_card(101)
        card = result["card"]
        self.assertEqual(card["id"], 101)
        self.assertEqual(card["name"], "Ali Khan")
        self.assertEqual(card["age"], 30)
        self.assertEqual(card["blood_group"], "O+")
        self.assertEqual(card["emergency_contact_name"], "Ahmed Khan")
        self.assertEqual(card["emergency_contact_phone"], "0300-1111111")
        self.assertEqual(result["payload"],
                         "http://127.0.0.1:8000/patient/101")
        self.assertEqual(card["payload"], result["payload"])
        self.assertIn("<svg", result["qr_svg"])
        self.assertIn("</svg>", result["qr_svg"])
        # The SVG on the card decodes back to the exact payload.
        code = encode_qr(result["payload"])
        self.assertEqual(
            decode_qr_matrix(matrix_from_svg(result["qr_svg"],
                                             code.size)),
            result["payload"].encode("utf-8"))
        # A custom origin is honoured.
        result2 = self.h.patient_qr_card(
            101, origin="http://192.168.1.5:8000")
        self.assertEqual(result2["payload"],
                         "http://192.168.1.5:8000/patient/101")

    def test_patient_qr_card_unknown_and_doctor_rules(self):
        with self.assertRaises(ValueError):
            self.h.patient_qr_card(999)
        # A Doctor asking for a patient with no care under them.
        with self.assertRaises(PermissionError):
            self.h.patient_qr_card(102, role="Doctor", user_doctor_id="D1")
        # After an appointment with D1, patient 102 is D1's own.
        self.h.book_appointment("D1", 102, False)
        result = self.h.patient_qr_card(102, role="Doctor",
                                        user_doctor_id="D1")
        self.assertEqual(result["card"]["name"], "Sara Ahmed")
        # A Doctor with no linked doctor may view any card.
        result = self.h.patient_qr_card(102, role="Doctor",
                                        user_doctor_id=None)
        self.assertEqual(result["card"]["id"], 102)

    def test_patient_qr_card_html(self):
        filename, html_text = self.h.patient_qr_card_html(
            101, role="Admin")
        self.assertEqual(filename, "patient-card-101.html")
        self.assertIn("Ali Khan", html_text)
        self.assertIn("O+", html_text)
        self.assertIn("Ahmed Khan", html_text)
        self.assertIn("0300-1111111", html_text)
        self.assertIn("<svg", html_text)
        self.assertIn("http://127.0.0.1:8000/patient/101", html_text)
        # Blank fields show as "—" on the card.
        _, html_text2 = self.h.patient_qr_card_html(102, role="Admin")
        self.assertIn("—", html_text2)
        with self.assertRaises(ValueError):
            self.h.patient_qr_card_html(999, role="Admin")

    def test_cli_menu_writes_printable_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                answers = iter(["101", "y"])
                real_input = builtins.input
                builtins.input = lambda prompt="": next(answers)
                try:
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        qr_card_menu(self.h, "Admin",
                                     {"username": "admin",
                                      "role": "Admin"})
                finally:
                    builtins.input = real_input
                text = out.getvalue()
                self.assertIn("Ali Khan", text)
                self.assertIn("O+", text)
                self.assertIn("http://127.0.0.1:8000/patient/101", text)
                self.assertTrue(os.path.exists("patient-card-101.html"))
                with open("patient-card-101.html",
                          encoding="utf-8") as handle:
                    html_text = handle.read()
                self.assertIn("Ali Khan", html_text)
                self.assertIn("<svg", html_text)
                # The file's QR decodes back to the payload.
                svg = html_text[html_text.index("<svg"):
                                html_text.index("</svg>") + 6]
                code = encode_qr("http://127.0.0.1:8000/patient/101")
                self.assertEqual(
                    decode_qr_matrix(matrix_from_svg(svg, code.size)),
                    b"http://127.0.0.1:8000/patient/101")
            finally:
                os.chdir(old_cwd)

    def test_cli_menu_unknown_patient_plain_message(self):
        answers = iter(["999"])
        real_input = builtins.input
        builtins.input = lambda prompt="": next(answers)
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                qr_card_menu(self.h, "Admin",
                             {"username": "admin", "role": "Admin"})
        finally:
            builtins.input = real_input
        self.assertIn("Patient not found", out.getvalue())


class TestPatientCardPersistence(unittest.TestCase):
    def test_fields_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "hospital.db")
            h = Hospital(db_path=db_path)
            _setup_hospital(h)
            h.save()
            h2 = Hospital(db_path=db_path)
            pat = h2.patients_map[101]
            self.assertEqual(pat["blood_group"], "O+")
            self.assertEqual(pat["emergency_contact_name"], "Ahmed Khan")
            self.assertEqual(pat["emergency_contact_phone"],
                             "0300-1111111")
            self.assertEqual(h2.patients_map[102]["blood_group"], "")

    def test_old_database_loads_with_blank_fields(self):
        # A database made before Step 20 has no blood_group /
        # emergency contact columns at all — the migration adds
        # them and old patients load with blanks.
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "hospital.db")
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE patients("
                " id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
                " age INTEGER NOT NULL, problem TEXT NOT NULL,"
                " visits INTEGER NOT NULL DEFAULT 0,"
                " position INTEGER NOT NULL, registered TEXT,"
                " father_name TEXT, phone TEXT, gender TEXT)")
            conn.execute(
                "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
            conn.execute(
                "INSERT INTO meta(key, value) VALUES ('initialized', '1')")
            conn.execute(
                "INSERT INTO patients(id, name, age, problem, visits,"
                " position) VALUES (101, 'Old Patient', 50, 'Fever',"
                " 1, 0)")
            conn.commit()
            conn.close()
            h = Hospital(db_path=db_path)
            pat = h.patients_map[101]
            self.assertEqual(pat["name"], "Old Patient")
            self.assertEqual(pat["blood_group"], "")
            self.assertEqual(pat["emergency_contact_name"], "")
            self.assertEqual(pat["emergency_contact_phone"], "")
            # And the migrated patient can be given a blood group.
            h.edit_patient(101, blood_group="A-")
            self.assertEqual(h.patients_map[101]["blood_group"], "A-")


# ------------------------------------------------------------------
# API: card endpoint, patient redirect, create/edit with new fields
# ------------------------------------------------------------------

class TestQrCardAPI(unittest.TestCase):
    """Step 20 over HTTP: the QR card endpoint, the /patient/<id>
    redirect, and the new patient fields on create/edit."""

    @classmethod
    def setUpClass(cls) -> None:
        server.hospital = Hospital()
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), server.HospitalRequestHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()
        fd, cls.auth_db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(cls.auth_db)
        server.auth_store = AuthStore(cls.auth_db)
        server.auth_store.create_user("recep", "recep123", "Receptionist")
        server.auth_store.create_user("doc1", "doc123", "Doctor", "D1")
        server.auth_store.create_user("doc2", "doc123", "Doctor", "D2")
        cls.cookie = cls._login("admin", "admin123")
        cls.recep_cookie = cls._login("recep", "recep123")
        cls.doc1_cookie = cls._login("doc1", "doc123")
        cls.doc2_cookie = cls._login("doc2", "doc123")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        if os.path.exists(cls.auth_db):
            os.remove(cls.auth_db)

    @classmethod
    def _login(cls, username: str, password: str) -> str:
        url = f"http://127.0.0.1:{cls.port}/api/login"
        data = json.dumps({"username": username,
                           "password": password}).encode("utf-8")
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(req) as resp:
                cookie = resp.headers.get("Set-Cookie", "")
                return cookie.split(";")[0] if cookie else ""
        except urllib.error.HTTPError:
            return ""

    def setUp(self) -> None:
        server.hospital = Hospital()
        _setup_hospital(server.hospital)

    def _request(self, method: str, path: str, body: dict | None = None,
                 cookie: str | None = None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if cookie is None:
            cookie = self.cookie
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_qr_card_endpoint(self):
        status, payload = self._request("GET", "/api/patients/101/qr-card")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        card = payload["card"]
        self.assertEqual(card["id"], 101)
        self.assertEqual(card["name"], "Ali Khan")
        self.assertEqual(card["age"], 30)
        self.assertEqual(card["blood_group"], "O+")
        self.assertEqual(card["emergency_contact_name"], "Ahmed Khan")
        self.assertEqual(card["emergency_contact_phone"], "0300-1111111")
        # The payload uses the request's own host.
        self.assertEqual(payload["payload"],
                         f"http://127.0.0.1:{self.port}/patient/101")
        self.assertIn("<svg", payload["qr_svg"])
        self.assertIn("</svg>", payload["qr_svg"])
        # The SVG served over HTTP decodes back to the payload.
        code = encode_qr(payload["payload"])
        self.assertEqual(
            decode_qr_matrix(matrix_from_svg(payload["qr_svg"],
                                             code.size)),
            payload["payload"].encode("utf-8"))
        # Receptionist may read any card.
        status, _ = self._request("GET", "/api/patients/101/qr-card",
                                  cookie=self.recep_cookie)
        self.assertEqual(status, 200)

    def test_qr_card_endpoint_roles_and_errors(self):
        # 401 without login.
        status, _ = self._request("GET", "/api/patients/101/qr-card",
                                  cookie="")
        self.assertEqual(status, 401)
        # 404 unknown patient.
        status, payload = self._request("GET", "/api/patients/999/qr-card")
        self.assertEqual(status, 404)
        # A Doctor asking for a patient with no care under them: 403.
        status, payload = self._request(
            "GET", "/api/patients/102/qr-card", cookie=self.doc1_cookie)
        self.assertEqual(status, 403)
        # After an appointment with D1, the same Doctor may read it.
        server.hospital.book_appointment("D1", 102, False)
        status, payload = self._request(
            "GET", "/api/patients/102/qr-card", cookie=self.doc1_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["card"]["name"], "Sara Ahmed")
        # The OTHER doctor still may not.
        status, _ = self._request(
            "GET", "/api/patients/102/qr-card", cookie=self.doc2_cookie)
        self.assertEqual(status, 403)

    def test_patient_redirect(self):
        # urllib follows redirects, so use a raw connection.
        conn = http.client.HTTPConnection("127.0.0.1", self.port)
        try:
            conn.request("GET", "/patient/101")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 302)
            self.assertEqual(resp.getheader("Location"), "/#patient-101")
            resp.read()
        finally:
            conn.close()
        # The redirect needs no login (the record itself still does).
        # A non-numeric id is a 404.
        status, _ = self._request("GET", "/patient/abc")
        self.assertEqual(status, 404)

    def test_create_and_edit_patient_with_card_fields(self):
        # A bad blood group is a 400.
        status, payload = self._request(
            "POST", "/api/patients",
            {"id": 103, "name": "Bilal", "age": 40, "problem": "Cough",
             "blood_group": "X"})
        self.assertEqual(status, 400)
        # A good one is stored and comes back in the detail payload.
        status, payload = self._request(
            "POST", "/api/patients",
            {"id": 103, "name": "Bilal", "age": 40, "problem": "Cough",
             "blood_group": "AB-", "emergency_contact_name": "Father",
             "emergency_contact_phone": "0300-2222222"})
        self.assertEqual(status, 200)
        status, payload = self._request("GET", "/api/patients/103")
        self.assertEqual(status, 200)
        self.assertEqual(payload["patient"]["blood_group"], "AB-")
        self.assertEqual(payload["patient"]["emergency_contact_name"],
                         "Father")
        self.assertEqual(payload["patient"]["emergency_contact_phone"],
                         "0300-2222222")
        # Edit: change the blood group, clear the contact.
        status, payload = self._request(
            "POST", "/api/patients/103",
            {"blood_group": "B+", "emergency_contact_name": "",
             "emergency_contact_phone": ""})
        self.assertEqual(status, 200)
        status, payload = self._request("GET", "/api/patients/103")
        self.assertEqual(payload["patient"]["blood_group"], "B+")
        self.assertEqual(payload["patient"]["emergency_contact_name"], "")
        # Edit with a bad blood group is a 400 and changes nothing.
        status, _ = self._request(
            "POST", "/api/patients/103", {"blood_group": "Z"})
        self.assertEqual(status, 400)
        status, payload = self._request("GET", "/api/patients/103")
        self.assertEqual(payload["patient"]["blood_group"], "B+")

    def test_booking_inline_registration_with_card_fields(self):
        status, payload = self._request(
            "POST", "/api/appointments",
            {"doctor_id": "D1", "date": "2099-01-04", "time": "10:00",
             "new_patient": {"name": "New One", "age": 33,
                             "problem": "Fever", "blood_group": "A+",
                             "emergency_contact_name": "Wife",
                             "emergency_contact_phone": "0300-4444444"}})
        self.assertEqual(status, 200)
        pid = payload["appointment"]["patient_id"]
        status, payload = self._request("GET", f"/api/patients/{pid}")
        self.assertEqual(payload["patient"]["blood_group"], "A+")
        self.assertEqual(payload["patient"]["emergency_contact_name"],
                         "Wife")


if __name__ == "__main__":
    unittest.main()
