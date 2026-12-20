"""A small, illustrative change to a detector for synthetic ticket IDs."""

import re


def old(text: str) -> bool:
    return bool(re.search(r"\b\d{6}\b", text))


def new(text: str) -> bool:
    return bool(re.search(r"\bTKT-\d{6}\b", text))


def broad(text: str) -> bool:
    """Demonstrate how accepting any whitespace also admits tabs and line breaks."""
    return bool(re.search(r"\bTKT[-\s]\d{6}\b", text))


def fixed(text: str) -> bool:
    """Also accept the space used by legacy tickets in tickets.jsonl."""
    return bool(re.search(r"\bTKT[- ]\d{6}\b", text))
