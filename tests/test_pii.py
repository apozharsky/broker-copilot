import pytest

from copilot.pii import PLACEHOLDER, iban_ok, luhn_ok, redact


def test_checksums():
    assert luhn_ok("4111111111111111") and not luhn_ok("4111111111111112")
    assert iban_ok("GB82 WEST 1234 5698 7654 32") and not iban_ok("GB82 WEST 1234 5698 7654 33")


@pytest.mark.parametrize("text,kind,leaked", [
    ("my card is 4111 1111 1111 1111 please check", "CARD", "4111"),
    ("card 4111-1111-1111-1111", "CARD", "4111"),
    ("send to GB82 WEST 1234 5698 7654 32 thanks", "IBAN", "WEST"),
    ("write me at john.doe+fx@example.com", "EMAIL", "john.doe"),
    ("call me +1 555 010 2040 tonight", "PHONE", "555 010"),
    ("мой телефон +7 (916) 123-45-67", "PHONE", "916"),
    ("wallet 0x52908400098527886E0F7030069857D2E4169EE7", "WALLET", "0x5290"),
    ("account 12345678901234 was debited", "NUMBER", "12345678901234"),
    ("passport number P12345678 attached", "ID", "12345678"),
    ("Nomor paspor contoh saya P12345678", "ID", "12345678"),
    ("пароль Qwerty-NotReal-77 не подходит", "SECRET", "Qwerty"),
    ("my password is Hunter2Hunter2", "SECRET", "Hunter2"),
    ("seed phrase: apple river stone", "SECRET", "apple"),
    ("رقم بطاقتي ٤١١١ ١١١١ ١١١١ ١١١١", "CARD", "٤١١١"),
])
def test_values_are_redacted(text, kind, leaked):
    r = redact(text)
    assert "[%s_1]" % kind in r.text, r.text
    assert leaked not in r.text, r.text


def test_secret_flag_set_only_for_credentials():
    assert redact("my password is Hunter2Hunter2").secret_found
    assert not redact("my card is 4111 1111 1111 1111").secret_found


@pytest.mark.parametrize("text", [
    "How do I reset my password? I cannot log in.",
    "I forgot my password and cannot enter",
    "Please send the receipt dated 2026-11-26 for 180 USD",
    "Deposit of 1000 USD on 26.11.2026 not credited",
    "order number 12345 and 4 days ago",
    "My 4111 deposit was 50 USD",
])
def test_ordinary_text_is_not_touched(text):
    r = redact(text)
    assert r.text == text and r.total == 0 and not r.secret_found


def test_numbering_continues_across_messages():
    counter: dict = {}
    a = redact("mail a@example.com", counter)
    b = redact("mail b@example.com", counter)
    assert "[EMAIL_1]" in a.text and "[EMAIL_2]" in b.text


def test_placeholder_pattern_matches_what_redact_emits():
    r = redact("a@example.com and 4111 1111 1111 1111")
    assert len(PLACEHOLDER.findall(r.text)) == 2
