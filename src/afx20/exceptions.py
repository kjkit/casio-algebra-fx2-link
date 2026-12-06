"""Domain exception hierarchy for afx20."""


class CasioError(Exception):
    """Base exception for all afx20 errors."""


class TransportError(CasioError):
    """Serial port or physical communication layer error."""


class HandshakeError(TransportError):
    """SYN/DC3 handshake failed or received unexpected byte."""


class ChecksumError(TransportError):
    """Frame checksum mismatch after exhausting retries."""


class TransferTimeoutError(TransportError):
    """Timed out waiting for calculator response (or cancelled)."""


class ProtocolError(TransportError):
    """Unexpected control byte or malformed frame/header."""


class FormatError(CasioError):
    """Invalid or corrupted file format (.cat, .fxi, .csv, .json, Flash .bin)."""


class TokenError(CasioError):
    """Unknown Casio BASIC token or syntax error."""
