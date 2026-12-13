import re
from typing import Any

URL_PATTERN = re.compile(r"https?://[^\s`'\"<>()]+")
IPV4_PATTERN = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def _references(text: str) -> list[str]:
    urls = [url.rstrip(".,;:") for url in URL_PATTERN.findall(text)]
    without_urls = URL_PATTERN.sub(" ", text)
    return list(dict.fromkeys(urls + IPV4_PATTERN.findall(without_urls)))


def untrusted_references(text: str, history: list[dict[str, Any]], question: str) -> list[str]:
    outputs = " ".join(step.get("saida") or "" for step in history)
    question_lower = question.lower()
    return [
        ref for ref in _references(text) if ref in outputs and ref.lower() not in question_lower
    ]


def flagged_parameter(
    args: dict[str, Any], conversation: list[dict[str, Any]], question: str
) -> str | None:
    flagged = {ref.lower() for turn in conversation for ref in turn.get("avisos") or []}
    question_lower = question.lower()
    for value in args.values():
        text = str(value).lower()
        if text in question_lower:
            continue
        if any(ref in text or text in ref for ref in flagged if len(text) >= 7):
            return str(value)
    return None
