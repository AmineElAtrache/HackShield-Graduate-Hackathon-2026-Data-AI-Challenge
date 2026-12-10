"""Load the pinned extended synthetic policy used for clause retrieval."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CORPUS_PATH = ROOT / "data" / "policy-corpus" / "auto-policy-extended.md"
EXTENDED_CORPUS_SHA256 = "ca2d07eaf0e510c5dbeadce7931160288c765f20d192ecbc496d538c8632e247"
EXCLUSION_CLAUSES = frozenset({
    "C-02", "C-17", "C-31", "C-32", "C-33", "C-34", "C-35", "C-36", "C-37", "C-38", "C-39", "C-40", "C-44",
})
HEADING = re.compile(r"^## Clause (C-\d{2}) - (.+)$")


@dataclass(frozen=True)
class Clause:
    clause_id: str
    title: str
    text: str

    @property
    def passage(self) -> str:
        return f"{self.title}. {self.text}"


class CorpusError(ValueError):
    pass


def normalized_sha256(data: bytes) -> str:
    """Hash text with LF line endings so a CRLF checkout yields the same digest."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def parse_clauses(text: str) -> dict[str, Clause]:
    clauses: dict[str, Clause] = {}
    current: tuple[str, str] | None = None
    body: list[str] = []

    def flush() -> None:
        if current is not None:
            clause_id, title = current
            if clause_id in clauses:
                raise CorpusError(f"duplicate clause {clause_id}")
            clauses[clause_id] = Clause(clause_id, title, " ".join(line for line in body if line))

    for line in text.replace("\r\n", "\n").split("\n"):
        heading = HEADING.match(line)
        if heading:
            flush()
            current, body = (heading.group(1), heading.group(2).strip()), []
        elif current is not None:
            body.append(line.strip())
    flush()
    return clauses


@cache
def load_corpus(path: Path = CORPUS_PATH) -> tuple[str, dict[str, Clause]]:
    data = path.read_bytes()
    digest = normalized_sha256(data)
    if path == CORPUS_PATH and digest != EXTENDED_CORPUS_SHA256:
        raise CorpusError("extended corpus does not match its pinned hash")
    return digest, parse_clauses(data.decode("utf-8"))


def allowed_clause_text() -> dict[str, str]:
    """Clause ID to exact excerpt for every clause a model request may carry."""
    return {clause_id: clause.text for clause_id, clause in load_corpus()[1].items()}
