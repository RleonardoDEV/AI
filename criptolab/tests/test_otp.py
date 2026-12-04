from __future__ import annotations

import urllib.parse

import pytest

from criptolab import otp
from criptolab.errors import FormatError, ParameterError

RFC4226_SECRET = b"12345678901234567890"


def test_rfc4226_appendix_d_vectors():
    expected = ["755224", "287082", "359152", "969429", "338314",
                "254676", "287922", "162583", "399871", "520489"]  # fmt: skip
    assert [otp.hotp(RFC4226_SECRET, c) for c in range(10)] == expected


# RFC 6238, apéndice B: semillas de 20, 32 y 64 bytes para SHA1/SHA256/SHA512.
SEEDS = {
    "SHA1": b"12345678901234567890",
    "SHA256": b"12345678901234567890123456789012",
    "SHA512": b"1234567890123456789012345678901234567890123456789012345678901234",
}
RFC6238 = [
    (59, "94287082", "46119246", "90693936"),
    (1111111109, "07081804", "68084774", "25091201"),
    (1111111111, "14050471", "67062674", "99943326"),
    (1234567890, "89005924", "91819424", "93441116"),
    (2000000000, "69279037", "90698825", "38618901"),
    (20000000000, "65353130", "77737706", "47863826"),
]


@pytest.mark.parametrize(("at", "sha1", "sha256", "sha512"), RFC6238)
def test_rfc6238_appendix_b_vectors(at, sha1, sha256, sha512):
    for algorithm, code in (("SHA1", sha1), ("SHA256", sha256), ("SHA512", sha512)):
        assert otp.totp(SEEDS[algorithm], at, digits=8, algorithm=algorithm) == code


def test_verify_window_and_replay_information():
    secret = otp.decode_secret(otp.generate_secret())
    now = 1_700_000_000.0
    code = otp.totp(secret, now)
    step = otp.time_step(now)
    assert otp.verify_totp(secret, code, now) == step
    assert otp.verify_totp(secret, code, now + 30) == step  # reloj adelantado un periodo
    assert otp.verify_totp(secret, code, now + 90) is None  # fuera de la ventana
    assert otp.verify_totp(secret, code, now + 30, window=0) is None
    assert otp.verify_totp(secret, "000000" if code != "000000" else "111111", now) is None
    assert otp.verify_totp(secret, f"{code[:3]} {code[3:]}", now) == step  # con espacio


def test_secret_encoding():
    secret = otp.generate_secret()
    assert len(otp.decode_secret(secret)) == 20
    assert "=" not in secret
    spaced = " ".join(secret[i : i + 4] for i in range(0, len(secret), 4)).lower()
    assert otp.decode_secret(spaced) == otp.decode_secret(secret)
    with pytest.raises(FormatError):
        otp.decode_secret("!!!")
    with pytest.raises(ParameterError):
        otp.generate_secret(8)


def test_provisioning_uri():
    uri = otp.provisioning_uri("JBSWY3DPEHPK3PXP", "ana@ejemplo.es", "Mi Empresa")
    parsed = urllib.parse.urlparse(uri)
    assert parsed.scheme == "otpauth" and parsed.netloc == "totp"
    assert urllib.parse.unquote(parsed.path) == "/Mi Empresa:ana@ejemplo.es"
    query = urllib.parse.parse_qs(parsed.query)
    assert query["secret"] == ["JBSWY3DPEHPK3PXP"]
    assert query["issuer"] == ["Mi Empresa"]
    assert query["digits"] == ["6"] and query["period"] == ["30"]


@pytest.mark.parametrize("kwargs", [{"digits": 5}, {"digits": 9}, {"algorithm": "MD5"}])
def test_invalid_parameters(kwargs):
    with pytest.raises(ParameterError):
        otp.hotp(b"k" * 20, 0, **kwargs)
