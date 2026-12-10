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
