"""What looks private in a text (#956): private_text.py. The numbers are those that
authorities publish for films and for tests, and nobody's."""

from __future__ import annotations

import time

import pytest

import private_text

FOUND = {
    "secret": [
        "password: hunter2",
        "Das Passwort ist Sommer2026",
        "Mot de passe : soleil",
        "密码：abc",
        "PIN 4711",
        "use sk-abcdefghijklmnop1234",
        "AKIAIOSFODNN7EXAMPLE",
        "-----BEGIN RSA PRIVATE KEY-----",
        "postgresql://app:geheim@db.example.org/x",
        "Authorization: Bearer abcdef0123456789abcdef",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJl",
    ],
    "email": [
        "write to ada.l+x@example.org today",
        "ada (at) example.org",
        "ada [at] example [dot] org",
        "jürgen@müller.example",
        "a\u200bda@exam\u200bple.org",
    ],
    "account": [
        "GB29 NWBK 6016 1331 9268 19",
        "DE89370400440532013000 is ours",
        "iban fr14 2004 1010 0505 0001 3m02 606",
        "NL91ABNA0417164300",
        "NO93 8601 1117 947",
    ],
    "card": ["4111 1111 1111 1111", "5500-0000-0000-0004", "378282246310005"],
    "number": [
        "+44 20 7946 0958",
        "020 7946 0958",
        "(030) 23125-123",
        "030/23125 123",
        "01 99 00 12 34",
        "01.99.00.12.34",
        "+33.1.99.00.12.34",
        "+1 (212) 555-0123",
        "+46 8 465 004 00",
        "０３０ ２３１２５ １２３",
        "customer 4711081500",
        "078-05-1120",
    ],
    "insurance": ["QQ 12 34 56 C".replace("QQ", "AB"), "AB123456C"],
    "birth": [
        "born on 3 May 1984",
        "DOB: 03/05/1984",
        "Birthday May 3, 1984",
        "geb. 03.05.1984 in Ulm",
        "née le 3 mai 1984",
        "nacida el 3 de mayo de 1984",
        "nato il 3 maggio 1984",
        "urodzony 3 maja 1984",
    ],
    "computer": ["from 8.8.4.4 at night"],
}
NOT_FOUND = [
    "How do I change my password?",
    "The password is too short",
    "a secret recipe",
    "The pin of the plug is 4 mm wide",
    "On 2026-12-25 at 10:30:15, or 25.12.2026 08:15, or 12/25/2026",
    "From 1984 to 2026, 2019-2026",
    "It costs 1.234.567,89 or 1,234,567.89 or 12 500 000",
    "Values 0.25 0.50 0.75 1.00 and 3.14159265358979",
    "Version 3.13.2, 10.0.19041.1, release 24.04.5",
    "192.168.0.1, 127.0.0.1 and 10.0.0.0/8",
    "§ 7 Abs. 2, page 12-15, room 3.204",
    "Mozart was born on 27 January 1756",
    "The meeting is on 3 May 2027",
    "@home and a @ b",
    "DE is a country, GB29 a street",
    "",
]


@pytest.mark.parametrize(
    "kind, text", [(kind, text) for kind, texts in FOUND.items() for text in texts]
)
def test_what_is_found_and_named(kind, text):
    assert kind in private_text.kinds(text)
    assert kind in private_text.kinds(f"Please help: {text}, thank you.")


@pytest.mark.parametrize("text", NOT_FOUND)
def test_what_is_not_private(text):
    assert private_text.kinds(text) == []


def test_a_wrong_check_digit_is_no_account_and_no_card():
    assert private_text.kinds("DE88370400440532013000") == ["number"]
    assert private_text.kinds("4111 1111 1111 1112") == ["number"]


def test_in_words():
    assert private_text.named([]) == ""
    assert private_text.named(["email"]) == "an e-mail address"
    assert private_text.named(["secret", "email", "card"]) == (
        "a key or a password, an e-mail address, and a card number"
    )


@pytest.mark.parametrize(
    "piece",
    ["a", "1", "0 ", "a.", "1.", "AB12 ", "password ", "born ", "1-", "@", "0/", ":/"],
)
def test_no_text_holds_it_up(piece):
    """200,000 characters of the same are read in a moment. A pattern that goes
    back again and again would need minutes."""
    text = piece * (200_000 // len(piece))
    began = time.perf_counter()
    private_text.kinds(text)
    assert time.perf_counter() - began < 5
