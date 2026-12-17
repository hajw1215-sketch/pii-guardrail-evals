"""Optional Presidio ticket recognizer. No model download or AnalyzerEngine needed."""

from presidio_analyzer import Pattern, PatternRecognizer

_ticket = PatternRecognizer(
    supported_entity="TICKET",
    patterns=[Pattern(name="ticket", regex=r"\bTKT-\d{6}\b", score=0.9)],
    global_regex_flags=0,
)


def candidate(text: str) -> bool:
    """Adapt Presidio's span results to RedactDiff's row-level decision."""
    return bool(_ticket.analyze(text=text, entities=["TICKET"]))
