# =============================================================================
# FILE: src/core/private_text.py
# PURPOSE:
#   Recognises what looks private in a text, and says what it is (#956). One way
#   for everything that has to know it:
#     - examples that a model is trained with (training_examples.py), and the
#       answers of experts that it learns from (learning.py): a model can repeat
#       whatever it has learned;
#     - words that go to a search service (web_search.py).
#
#       private_text.kinds("Call 020 7946 0958")     ["number"]
#       private_text.named(["number", "email"])      "a telephone number or
#                                                    another long number, and an
#                                                    e-mail address"
#
#   FORMS, NOT MEANING. It finds what has a form of its own: addresses, keys,
#   numbers, dates of birth. It doesn't find names, streets or anything that is
#   confidential because of what it says. So whoever uses it must not promise
#   that a text without a find is harmless, and a person still looks at examples.
#
#   IN DOUBT, YES. An order number of ten digits counts as private, because it
#   can't be told from a telephone number. Prices, years, dates and times don't.
#
#   Only the standard library: scripts/train.py runs on a server without any
#   package of ours. Each pattern reads a text once, however it is made, so a
#   long or hostile text can't hold anything up (test_private_text.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import ipaddress
import re
import unicodedata
from typing import Iterable

KINDS = {
    "secret": "a key or a password",
    "email": "an e-mail address",
    "account": "an account number",
    "card": "a card number",
    "number": "a telephone number or another long number",
    "insurance": "an insurance number",
    "birth": "a date of birth",
    "computer": "the internet address of a computer",
}

# -----------------------------------------------------------------------------
# Keys and passwords
# -----------------------------------------------------------------------------
_PASSWORD = (
    r"(?:password|passwort|kennwort|passphrase|passcode|pwd|secret|api[ _-]?key"
    r"|mot de passe|contraseña|senha|wachtwoord|hasło|парол[ья]|密码|パスワード)"
)
_SECRET = re.compile(
    r"\b(?:ntk|sk|hf|gh[opsu]|github_pat|glpat|xox[abeoprs])[-_][\w-]{12,}"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|\bAIza[\w-]{30,}"
    r"|\beyJ[\w-]{8,}\.eyJ[\w-]{8,}\."  # a signed token
    r"|-----BEGIN [A-Z ]{0,30}PRIVATE KEY"
    rf"|{_PASSWORD}\s*[:=]\s*\S"
    # "the password is hunter2": with a digit, or it is a sentence about one
    rf"|{_PASSWORD} (?:is|ist|lautet|est|es|é|to) (?=[^\s\d]{{0,60}}\d)\S{{4}}"
    r"|\bpin\b(?: is| ist)?\s*[:=]?\s*\d{4,8}\b"
    r"|\bbearer [\w.~+/-]{16,}"
    r"|://[^\s/:@]{1,100}:[^\s/@]{1,200}@",  # https://name:password@host
    re.IGNORECASE,
)

# -----------------------------------------------------------------------------
# Addresses
# -----------------------------------------------------------------------------
_EMAIL = re.compile(
    r"(?<![\w.+-])[\w.+-]+(?:@|\s?[\[(]\s?(?:at|@)\s?[\])]\s?)[\w-]+"
    r"(?:\.|\s?[\[(]\s?(?:dot|punkt|point)\s?[\])]\s?)\w",
    re.IGNORECASE,
)
_COMPUTER = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w.]*\d)")

# -----------------------------------------------------------------------------
# Numbers
# -----------------------------------------------------------------------------
# How long an IBAN is, by country. With its check digits, hardly anything else
# is taken for one.
_IBAN_LENGTH = {
    country: int(length)
    for length, countries in (
        pair.split(":")
        for pair in (
            "15:NO 16:BE 18:DK FO FI GL NL 19:MK SI 20:AT BA EE KZ LT LU"
            " 21:HR LV LI CH 22:BH BG CR GE DE IE ME RS GB 23:GI IL AE"
            " 24:AD CZ MD PK RO SA SK ES SE TN VG 25:PT 26:IS TR"
            " 27:FR GR IT MR MC SM 28:AL AZ CY DO GT HU LB PL 29:BR PS QA UA"
            " 30:JO KW MU 31:MT"
        ).replace(" ", ",").replace(",1", " 1").replace(",2", " 2")
        .replace(",3", " 3").split(" ")
    )
    for country in countries.split(",")
}  # fmt: skip
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}\d{2}(?:[ -]?[A-Za-z0-9]){11,40}")
# Dates and times are taken out before numbers are looked for.
_DATE = re.compile(
    r"(?<![\d./-])(?:(?:19|20)\d\d([./-])[01]?\d\1[0-3]?\d"
    r"|[0-3]?\d([./-])[0-3]?\d\2(?:19|20)\d\d)(?![\d/-]|\.\d)"
    r"|(?<![\d:])[0-2]?\d:[0-5]\d(?::[0-5]\d)?(?![\d:])"
)
# Ten characters that are digits, and what people write between them. Not what
# comes after a decimal point.
_LONG = re.compile(r"(?<![\d-])(?<!\d[.,])\+?\d[\d ()-]{8,}\d")
# 12 500 000. From nine digits on it could be a telephone as well.
_AMOUNT = re.compile(r"[1-9]\d{0,2}(?: \d{3}){2}")
# Written with dots or slashes, a number is one of a telephone only when it
# begins like one. 1.234.567.890 is an amount.
_PHONE = re.compile(
    r"(?<![\d.,])(?:\+\d{1,3}|0(?!\.)\d{0,5})(?:[ ./()-]{1,3}\d{1,8}){2,8}"
)
_INSURANCE = re.compile(  # of the United Kingdom; those of others are long numbers
    r"\b[A-CEGHJ-PR-TW-Z]{2} ?\d\d ?\d\d ?\d\d ?[A-D]\b"
)

# -----------------------------------------------------------------------------
# Dates of birth: a date alone says nothing about a person
# -----------------------------------------------------------------------------
_BIRTH = re.compile(
    r"(?:\b(?:born|date of birth|birthday|dob|geboren|geb\.|geburtsdatum|geburtstag"
    r"|née? le|date de naissance|nacid[oa]|fecha de nacimiento|nat[oa] il"
    r"|data di nascita|geboortedatum|urodzon[ya]|data urodzenia|nascid[oa]"
    r"|data de nascimento))[^\d\n]{0,25}"
    r"(?:\d{1,4}[./-]\d{1,2}[./-]\d{2,4}"
    r"|\d{1,2}(?:st|nd|rd|th|\.)? ?(?:de )?[^\W\d]{3,12}\.?,? ?(?:de )?(?:19|20)\d\d"
    r"|\d{1,2}(?:st|nd|rd|th)?, ?(?:19|20)\d\d)",  # May 3, 1984
    re.IGNORECASE,
)
# What is there and can't be seen, such as a space without a width
_UNSEEN = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")


def _digits(text: str) -> list[int]:
    return [int(c) for c in text if c.isdigit()]


def _is_iban(text: str) -> bool:
    plain = re.sub("[ -]", "", text).upper()
    plain = plain[: _IBAN_LENGTH.get(plain[:2], 0)]
    if not plain or len(plain) != _IBAN_LENGTH[plain[:2]] or not plain.isascii():
        return False
    return int("".join(str(int(c, 36)) for c in plain[4:] + plain[:4])) % 97 == 1


def _is_card(digits: list[int]) -> bool:
    """The check digit of Luhn, as on every payment card."""
    if not 13 <= len(digits) <= 19 or digits[0] not in (2, 3, 4, 5, 6):
        return False
    double = [sum(divmod(2 * d, 10)) for d in digits[-2::-2]]
    return (sum(digits[-1::-2]) + sum(double)) % 10 == 0


def _is_computer(text: str) -> bool:
    """One of the internet. 192.168.0.1 is in every second answer about networks
    and says nothing."""
    try:
        return ipaddress.ip_address(text).is_global
    except ValueError:
        return False


def kinds(text: str) -> list[str]:
    """What looks private in it: keys of KINDS, in their order. []: nothing."""
    text = _UNSEEN.sub("", unicodedata.normalize("NFKC", text))
    found = set()
    for kind, pattern in (
        ("secret", _SECRET),
        ("email", _EMAIL),
        ("insurance", _INSURANCE),
        ("birth", _BIRTH),
    ):
        if pattern.search(text):
            found.add(kind)
    if any(_is_iban(m[0]) for m in _IBAN.finditer(text)):
        found.add("account")
    if any(_is_computer(m[0]) for m in _COMPUTER.finditer(text)):
        found.add("computer")
    rest = _DATE.sub(" _ ", text)
    for m in _LONG.finditer(rest):
        digits = _digits(m[0])
        if len(digits) < 9 and _AMOUNT.fullmatch(m[0]):
            continue
        found.add("card" if _is_card(digits) else "number")
    if "number" not in found and any(
        9 <= len(_digits(m[0])) <= 15 for m in _PHONE.finditer(rest)
    ):
        found.add("number")
    return [k for k in KINDS if k in found]


def named(found: Iterable[str]) -> str:
    """The kinds in words, for a person."""
    words = [KINDS[k] for k in found]
    return ", and ".join(filter(None, [", ".join(words[:-1]), *words[-1:]]))
