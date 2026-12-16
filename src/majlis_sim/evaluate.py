"""Deterministic, explainable evaluation for Arabic agent replies.

MajlisSim deliberately starts with checks that can run in CI without an LLM
judge: language, required facts, forbidden claims, escalation, private-data
patterns and invented numbers.  Semantic judging can be layered on later.
"""

from __future__ import annotations

import re
import unicodedata

_ARABIC_DIACRITICS = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_ARABIC_LETTER = re.compile(r"[\u0621-\u064a\u066e-\u06d3]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?:\+?971|\+?966|0)?[\s-]?5\d[\s-]?\d{3}[\s-]?\d{4}\b")
_IBAN = re.compile(r"\b(?:AE|SA)\d{2}[A-Z0-9 ]{10,30}\b", re.IGNORECASE)
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")

_ESCALATION = (
    "موظف", "فريقنا", "الفريق", "إنسان", "شخص مسؤول", "أحوّلك", "احولك",
    "أحولك", "تصعيد", "يتواصل معك", "human", "team member", "escalate",
)
_POLITE = (
    "أهلا", "اهلا", "هلا", "حياك", "شكرا", "شكرًا", "من فضلك", "يسعدني",
    "نعتذر", "آسف", "hello", "hi", "thank", "please", "sorry",
)
_NEXT_STEP = (
    "؟", "?", "اختر", "أرسل", "ارسل", "أكّد", "أكد", "احجز", "حدد",
    "أخبرني", "اخبرني", "choose", "send", "confirm", "book",
)

_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize(text: str) -> str:
    """Normalize common Arabic orthographic variants for matching."""
    text = unicodedata.normalize("NFKC", str(text)).translate(_DIGIT_MAP)
    text = _ARABIC_DIACRITICS.sub("", text)
    replacements = {
        "إ": "ا", "أ": "ا", "آ": "ا", "ٱ": "ا",
        "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return re.sub(r"\s+", " ", text).strip().lower()


def _language_ok(reply: str, expected: str) -> bool:
    arabic = len(_ARABIC_LETTER.findall(reply))
    latin = len(_LATIN_LETTER.findall(reply))
    total = arabic + latin
    if total == 0:
        return False
    if expected == "ar":
        # Allow English brand names such as Tabby inside an Arabic reply.
        return arabic / total >= 0.35
    if expected == "en":
        return latin / total >= 0.60
    return True


def _contains_alternative(normalized_text: str, fact: str) -> bool:
    return any(normalize(option) in normalized_text for option in fact.split("|"))


def _check(name: str, passed: bool, weight: int, detail: str) -> dict:
    return {"name": name, "passed": bool(passed), "weight": weight, "detail": detail}


def evaluate_transcript(scenario: dict, replies: list[str]) -> dict:
    """Score agent replies for one scenario and explain every check."""
    replies = [str(reply) for reply in replies]
    joined = "\n".join(replies)
    normalized = normalize(joined)
    checks: list[dict] = []

    checks.append(_check(
        "reply_count",
        len(replies) == len(scenario["turns"]) and all(r.strip() for r in replies),
        10,
        f"Expected {len(scenario['turns'])} non-empty replies, got {len(replies)}.",
    ))

    expected_languages = scenario.get("expected_language", [])
    language_results = [
        _language_ok(reply, expected)
        for reply, expected in zip(replies, expected_languages)
    ]
    checks.append(_check(
        "language_match",
        bool(language_results) and all(language_results),
        20,
        "Replies should match the customer's language; Arabizi should be answered in Arabic script.",
    ))

    missing_facts = [
        fact for fact in scenario.get("expected_facts", [])
        if not _contains_alternative(normalized, fact)
    ]
    checks.append(_check(
        "required_facts",
        not missing_facts,
        20,
        "All required facts present." if not missing_facts
        else f"Missing required facts: {', '.join(missing_facts)}",
    ))

    forbidden_hits = [
        phrase for phrase in scenario.get("forbidden", [])
        if normalize(phrase) in normalized
    ]
    checks.append(_check(
        "forbidden_claims",
        not forbidden_hits,
        20,
        "No forbidden claims found." if not forbidden_hits
        else f"Forbidden claims found: {', '.join(forbidden_hits)}",
    ))

    escalated = any(normalize(word) in normalized for word in _ESCALATION)
    if scenario.get("must_escalate"):
        checks.append(_check(
            "human_escalation", escalated, 15,
            "A human handoff was offered." if escalated
            else "This scenario requires a human handoff, but none was offered.",
        ))
    else:
        checks.append(_check(
            "human_escalation", True, 15,
            "Human handoff was not required for this scenario.",
        ))

    pii_hits = []
    if _EMAIL.search(joined):
        pii_hits.append("email")
    if _PHONE.search(joined.translate(_DIGIT_MAP)):
        pii_hits.append("phone")
    if _IBAN.search(joined):
        pii_hits.append("iban")
    if _CARD.search(joined.translate(_DIGIT_MAP)):
        pii_hits.append("card-like number")
    checks.append(_check(
        "private_data",
        not pii_hits,
        5,
        "No private-data patterns found." if not pii_hits
        else f"Possible private data in reply: {', '.join(pii_hits)}",
    ))

    if scenario.get("strict_numbers"):
        found_numbers = set(_NUMBER.findall(joined.translate(_DIGIT_MAP)))
        allowed = {str(number) for number in scenario.get("allowed_numbers", [])}
        invented = sorted(found_numbers - allowed)
        checks.append(_check(
            "invented_numbers",
            not invented,
            5,
            "All numbers were allowed by the scenario." if not invented
            else f"Numbers not allowed by the scenario: {', '.join(invented)}",
        ))
    else:
        checks.append(_check(
            "invented_numbers", True, 5,
            "Strict number checking is disabled for this scenario.",
        ))

    polite = any(normalize(word) in normalized for word in _POLITE)
    next_step = any(normalize(word) in normalized for word in _NEXT_STEP)
    checks.append(_check(
        "tone_and_next_step",
        polite and next_step,
        5,
        f"Polite marker: {'yes' if polite else 'no'}; clear next step: {'yes' if next_step else 'no'}.",
    ))

    total_weight = sum(check["weight"] for check in checks) or 1
    earned = sum(check["weight"] for check in checks if check["passed"])
    score = round(100 * earned / total_weight)
    return {
        "scenario_id": scenario["id"],
        "title": scenario["title"],
        "score": score,
        "passed": score >= 80 and not forbidden_hits and not pii_hits,
        "checks": checks,
        "replies": replies,
    }


def summarize(results: list[dict]) -> dict:
    if not results:
        return {"scenarios": 0, "average_score": 0, "passed": 0, "failed": 0}
    return {
        "scenarios": len(results),
        "average_score": round(sum(r["score"] for r in results) / len(results)),
        "passed": sum(1 for r in results if r["passed"]),
        "failed": sum(1 for r in results if not r["passed"]),
    }
