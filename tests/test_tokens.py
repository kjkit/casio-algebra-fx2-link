"""Contract tests for afx20.tokens (specs/03-basic-tokens.md)."""

from __future__ import annotations

import pytest

from afx20.exceptions import TokenError
from afx20.tokens import detokenize_basic, tokenize_basic
from afx20.transport import CAS100_BASIC_EOF


def test_control_flow_and_operators_roundtrip() -> None:
    src = (
        "ClrText\n"
        "1->A\n"
        "For 1->I To 5 Step 1\n"
        "If I=3\n"
        "Then Locate 1,1,\"HI\"\n"
        "Else A+I*2-1/2->A\n"
        "IfEnd\n"
        "Next\n"
        "While A<10\n"
        "A+1->A\n"
        "WhileEnd"
    )
    tokenized = tokenize_basic(src)
    assert tokenized.endswith(bytes([CAS100_BASIC_EOF]))
    assert b"\xF7\x00" in tokenized  # If
    assert b"\xF7\x03" in tokenized  # IfEnd
    assert b"\xF7\x04" in tokenized  # For
    assert b"\xF7\x07" in tokenized  # Next
    assert b"\xF7\x08" in tokenized  # While
    assert b"\xF7\x09" in tokenized  # WhileEnd
    assert b"\x0E" in tokenized      # ->
    assert detokenize_basic(tokenized) == src


def test_detokenize_real_serce1_snippet() -> None:
    raw = bytes.fromhex(
        "F704310E41F70531340DE2310DF70A3AF70B7F8F3D300D00"
    )
    assert detokenize_basic(raw) == "For 1->ATo 14\nLbl 1\nDo:LpWhile Getkey=0\n"


def test_strings_are_not_tokenized() -> None:
    src = 'Locate 1,1,"If A+B->C"'
    tokenized = tokenize_basic(src, append_eof=False)
    # Inside quotes '+', '->', 'If ' remain literal ASCII, '-' maps to 0x99
    assert b'"If A+B\x99>C"' in tokenized
    assert detokenize_basic(tokenized) == src


def test_backupkon_tokens_roundtrip() -> None:
    src = (
        'ClrMat\n'
        'AxesOn\n'
        'AxesOff\n'
        'Cls\n'
        'F-Line 1,2,3,4\n'
        'Isz C\n'
        'Dsz A\n'
        'Goto 9\n'
        'Prog "GRA---01"\n'
        'Return\n'
        'Break\n'
        'Stop'
    )
    tokenized = tokenize_basic(src)
    assert "\\x" not in detokenize_basic(tokenized)
    assert detokenize_basic(tokenized) == src


def test_mat_and_list_tokens() -> None:
    src = "Mat A[1,1]+List 1[2]->B"
    tokenized = tokenize_basic(src, append_eof=False)
    assert b"\x7F\x40" in tokenized
    assert b"\x7F\x51" in tokenized
    assert detokenize_basic(tokenized) == src


def test_unknown_token_escape_roundtrip() -> None:
    raw = b"\xF7\x9E\x0D\xE5\x12\x00"
    text = detokenize_basic(raw)
    assert text == "\\xF7\\x9E\n\\xE5\\x12"
    assert tokenize_basic(text) == raw


def test_invalid_hex_escape_raises() -> None:
    with pytest.raises(TokenError):
        tokenize_basic("\\xZZ")
