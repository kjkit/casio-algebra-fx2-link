"""Contract tests for afx20.bcd (specs/02-bcd-codec.md)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from afx20.bcd import (
    BCD_SIZE,
    decode_bcd,
    decode_list,
    decode_matrix,
    encode_bcd,
    encode_list,
    encode_matrix,
)
from afx20.exceptions import FormatError


def test_zero_encoding_and_decoding() -> None:
    for val in (0, 0.0, "-0.0", Decimal("0")):
        raw = encode_bcd(val)
        assert raw == b"\x00" * BCD_SIZE
        assert decode_bcd(raw) == Decimal(0)


@pytest.mark.parametrize(
    "value",
    [
        "1",
        "-1",
        "42",
        "-123.456789",
        "3.1415926535898",
        "0.00001",
        "-0.0042",
        "1.2345678901234e50",
        "-9.8765432109876e-99",
        "9.9999999999999e99",
    ],
)
def test_roundtrip_numbers(value: str) -> None:
    dec = Decimal(value)
    encoded = encode_bcd(dec)
    assert len(encoded) == BCD_SIZE
    decoded = decode_bcd(encoded)
    assert decoded == dec


def test_rounding_carry() -> None:
    encoded = encode_bcd(Decimal("9.99999999999999"))
    assert decode_bcd(encoded) == Decimal("10")


def test_exponent_out_of_range_raises() -> None:
    with pytest.raises(FormatError):
        encode_bcd("1e100")
    with pytest.raises(FormatError):
        encode_bcd("1e-100")
    with pytest.raises(FormatError):
        encode_bcd(float("nan"))


def test_invalid_bcd_bytes_raise() -> None:
    with pytest.raises(FormatError):
        decode_bcd(b"\x00" * 9)
    # Invalid sign nibble
    with pytest.raises(FormatError):
        decode_bcd(b"\x10\x10\x00\x00\x00\x00\x00\x00\x00\x00")
    # Invalid BCD digit (0xA)
    with pytest.raises(FormatError):
        decode_bcd(b"\x00\xA0\x00\x00\x00\x00\x00\x00\x00\x00")


def test_list_and_matrix_roundtrip() -> None:
    lst = [1, -2.5, Decimal("3.14"), 0]
    raw_lst = encode_list(lst)
    assert len(raw_lst) == 4 * BCD_SIZE
    assert decode_list(raw_lst) == [Decimal("1"), Decimal("-2.5"), Decimal("3.14"), Decimal("0")]

    mat = [[1, 2, 3], [-4.5, 0, Decimal("1e-3")]]
    raw_mat = encode_matrix(mat)
    assert len(raw_mat) == 6 * BCD_SIZE
    assert decode_matrix(raw_mat, 2, 3) == [
        [Decimal("1"), Decimal("2"), Decimal("3")],
        [Decimal("-4.5"), Decimal("0"), Decimal("0.001")],
    ]


def test_bcd9_exact_hardware_vectors() -> None:
    from afx20.bcd import decode_bcd9, encode_bcd9

    vectors = [
        ("1", "100100000000000000"),
        ("-2.5", "600250000000000000"),
        ("0.05", "098500000000000000"),
        ("123.4", "102123400000000000"),
        ("0", "100000000000000000"),
    ]
    for val_str, expected_hex in vectors:
        encoded = encode_bcd9(Decimal(val_str))
        assert encoded.hex() == expected_hex
        assert decode_bcd9(encoded) == Decimal(val_str)


def test_cas100_list_and_matrix_payload_roundtrip() -> None:
    from afx20.bcd import (
        decode_cas100_list,
        decode_cas100_matrix,
        encode_cas100_list,
        encode_cas100_matrix,
    )

    # Real 50-byte 1LIST1 payload captured from AFX 2.0 ROM 1.02
    real_list_payload = bytes.fromhex(
        "00754575467561B50400F4025A7A"
        "100100000000000000"
        "600250000000000000"
        "098500000000000000"
        "102123400000000000"
    )
    assert decode_cas100_list(real_list_payload) == [
        Decimal("1"),
        Decimal("-2.5"),
        Decimal("0.05"),
        Decimal("123.4"),
    ]

    encoded_list = encode_cas100_list([1, -2.5, "0.05", "123.4"])
    assert decode_cas100_list(encoded_list) == [
        Decimal("1"),
        Decimal("-2.5"),
        Decimal("0.05"),
        Decimal("123.4"),
    ]

    mat = [[Decimal("1"), Decimal("-2.5")], [Decimal("0.05"), Decimal("0")]]
    encoded_mat = encode_cas100_matrix(mat)
    assert decode_cas100_matrix(encoded_mat) == mat
