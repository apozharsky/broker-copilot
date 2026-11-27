"""Personal-data redaction. Runs on every customer-authored message BEFORE any model call (AC-PII-1..4).

Replaces values with placeholders such as [CARD_1]. Placeholders are never restored: logs, outbox records and prompts only
ever contain redacted text, and a reply that contains a placeholder is invalid (guards.validate_draft).

Regex and checksums catch structured identifiers. Names and free-form addresses are NOT reliably caught: residual risk
documented in docs/threat-model-and-data.md.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

PLACEHOLDER = re.compile(r"\[(CARD|IBAN|NUMBER|EMAIL|PHONE|ID|WALLET|SECRET)_\d+\]")


def normalize_digits(text: str) -> str:
    """Map digits of any script (Arabic-Indic, Devanagari, Thai...) to ASCII so the patterns see them."""
    return "".join(str(unicodedata.digit(ch)) if ch.isdigit() and not ch.isascii() and unicodedata.digit(ch, None) is not None else ch
                   for ch in text)


def luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def iban_ok(raw: str) -> bool:
    s = re.sub(r"\s+", "", raw).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return False
    rearranged = s[4:] + s[:4]
    num = "".join(str(int(c, 36)) for c in rearranged)
    return int(num) % 97 == 1


_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_IBAN = re.compile(r"\b[A-Za-z]{2}\d{2}(?:[ ]?[A-Za-z0-9]{1,5}){3,9}\b")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_WALLET = re.compile(r"\b(?:0x[a-fA-F0-9]{40}|bc1[a-z0-9]{25,60}|[13][a-km-zA-HJ-NP-Z1-9]{25,34}|T[1-9A-HJ-NP-Za-km-z]{33})\b")
_PHONE = re.compile(r"(?<![\w])\+?\d[\d\s().-]{7,}\d(?![\w])")
_LONG_NUMBER = re.compile(r"(?<![\w.])\d{10,}(?![\w])")
_DATE_LIKE = re.compile(r"^\d{4}[-./]\d{1,2}[-./]\d{1,2}$|^\d{1,2}[-./]\d{1,2}[-./]\d{2,4}$")
_ID_KEYWORD = re.compile(
    r"(passport|паспорт|pasaporte|passeport|passaporte|paspor|جواز|هوية|hộ chiếu|หนังสือเดินทาง|护照|національний id|national id|id number|"
    r"номер документа|documento de identidad|dni|cédula|cedula)", re.I)
_ID_VALUE = re.compile(r"\b[A-Za-z]{0,3}\d{6,10}[A-Za-z]{0,2}\b")
_SECRET = re.compile(
    r"(?<![A-Za-z0-9])(?P<kw>password|passwd|pwd|passcode|pin|cvv|cvc|seed phrase|private key|пароль|пин[- ]?код|контрольн\w+ слов\w+|"
    r"contraseña|clave|mật khẩu|kata sandi|kata laluan|nenosiri|รหัสผ่าน|密码|كلمة\s*(?:المرور|السر)|رمز)(?![A-Za-z])"
    r"(?P<sep>\s*(?:is|are|es|est|:|=|—|-|–)?\s*)(?P<val>\S{4,})", re.I)


@dataclass
class Redaction:
    text: str
    counts: dict[str, int] = field(default_factory=dict)
    secret_found: bool = False

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def _strong_secret_value(val: str) -> bool:
    """A value that looks like a credential: long enough and mixing character classes."""
    v = val.strip(".,;!?\"'()")
    if len(v) < 6:
        return False
    has_digit = any(c.isdigit() for c in v)
    has_alpha = any(c.isalpha() for c in v)
    has_symbol = any(not c.isalnum() for c in v)
    has_case = any(c.islower() for c in v) and any(c.isupper() for c in v)
    return (has_digit and has_alpha) or has_symbol or has_case


def redact(text: str, counter: dict[str, int] | None = None) -> Redaction:
    """Redact one message. ``counter`` carries placeholder numbering across the messages of one thread."""
    counts: dict[str, int] = {}
    numbering = counter if counter is not None else {}
    secret = False

    def ph(kind: str) -> str:
        numbering[kind] = numbering.get(kind, 0) + 1
        counts[kind] = counts.get(kind, 0) + 1
        return "[%s_%d]" % (kind, numbering[kind])

    out = normalize_digits(text)

    def secret_sub(m: re.Match) -> str:
        nonlocal secret
        val = m.group("val")
        explicit = bool(m.group("sep").strip())
        if explicit and len(val.strip(".,;!?\"'()")) >= 4 or _strong_secret_value(val):
            secret = True
            return m.group("kw") + m.group("sep") + ph("SECRET")
        return m.group(0)

    out = _SECRET.sub(secret_sub, out)
    out = _EMAIL.sub(lambda m: ph("EMAIL"), out)
    out = _WALLET.sub(lambda m: ph("WALLET"), out)

    def iban_sub(m: re.Match) -> str:
        groups = m.group(0).split(" ")
        for k in range(len(groups), 0, -1):          # the pattern is greedy: trim trailing words until the checksum passes
            if iban_ok(" ".join(groups[:k])):
                return " ".join([ph("IBAN")] + groups[k:])
        return m.group(0)
    out = _IBAN.sub(iban_sub, out)

    def card_sub(m: re.Match) -> str:
        raw = m.group(0)
        digits = re.sub(r"\D", "", raw)
        if not (13 <= len(digits) <= 19 and luhn_ok(digits)):
            return raw
        return ph("CARD") + raw[len(raw.rstrip(" -")):]      # keep the separator that followed the number
    out = _CARD.sub(card_sub, out)

    # ID numbers: a document keyword followed within 40 characters by a value that has at least 6 digits.
    def id_pass(s: str) -> str:
        pieces, pos = [], 0
        for kw in _ID_KEYWORD.finditer(s):
            if kw.start() < pos:
                continue
            window = s[kw.end(): kw.end() + 40]
            m = _ID_VALUE.search(window)
            if m and sum(c.isdigit() for c in m.group(0)) >= 6:
                start = kw.end() + m.start()
                end = kw.end() + m.end()
                pieces.append(s[pos:start])
                pieces.append(ph("ID"))
                pos = end
        pieces.append(s[pos:])
        return "".join(pieces)
    out = id_pass(out)

    def phone_sub(m: re.Match) -> str:
        raw = m.group(0)
        digits = re.sub(r"\D", "", raw)
        if _DATE_LIKE.match(raw.strip()) or len(digits) < 8 or len(digits) > 15:
            return raw
        if raw.isdigit():            # an unbroken digit string is an account-style number, handled below
            return raw
        if not raw.startswith("+") and len(digits) < 9:
            return raw
        return ph("PHONE")
    out = _PHONE.sub(phone_sub, out)
    out = _LONG_NUMBER.sub(lambda m: ph("NUMBER"), out)
    return Redaction(out, counts, secret)
