"""Offline TF-IDF + LinearSVC document classifier for the extraction gate.

Loads pre-trained weights from data/document_classifier.json.gz (binary char_wb
3-5gram LinearSVC trained on labelled agency board reports and human ground truth).
"""

from __future__ import annotations

import functools
import gzip
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

MODEL_PATH = Path(__file__).resolve().parent / "data" / "document_classifier.json.gz"

_WHITE_SPACES = re.compile(r"\s\s+")


def char_wb_ngrams(text: str, min_n: int, max_n: int) -> list[str]:
    """Match scikit-learn's char_wb analyzer (lowercase, word-boundary padded)."""
    text = _WHITE_SPACES.sub(" ", text.lower())
    grams: list[str] = []
    for w in text.split():
        w = " " + w + " "
        w_len = len(w)
        for n in range(min_n, max_n + 1):
            offset = 0
            grams.append(w[offset : offset + n])
            while offset + n < w_len:
                offset += 1
                grams.append(w[offset : offset + n])
            if offset == 0:
                break
    return grams


@dataclass(frozen=True)
class DocumentClassifier:
    classes: tuple[str, ...]
    keep: frozenset[str]
    intercepts: tuple[float, ...]
    features: dict[str, list[float]]  # ngram -> [idf, weight per class]
    ngram_range: tuple[int, int]
    head_chars: int
    threshold: float

    @classmethod
    def load(cls, path: Path = MODEL_PATH) -> "DocumentClassifier":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        return cls(
            classes=tuple(data["classes"]),
            keep=frozenset(data["keep"]),
            intercepts=tuple(data["intercepts"]),
            features=data["features"],
            ngram_range=tuple(data["ngram_range"]),
            head_chars=data["head_chars"],
            threshold=data["threshold"],
        )

    def scores(self, text: str) -> dict[str, float]:
        """Compute per-class LinearSVC decision scores."""
        counts: dict[str, int] = {}
        for g in char_wb_ngrams(text[: self.head_chars], *self.ngram_range):
            if g in self.features:
                counts[g] = counts.get(g, 0) + 1
        n = len(self.classes)
        totals = [0.0] * n
        norm_sq = 0.0
        for g, tf in counts.items():
            row = self.features[g]
            value = (1.0 + math.log(tf)) * row[0]
            norm_sq += value * value
            for i in range(n):
                totals[i] += value * row[i + 1]
        norm = math.sqrt(norm_sq) or 1.0
        return {
            c: totals[i] / norm + self.intercepts[i] for i, c in enumerate(self.classes)
        }

    def margin(self, text: str) -> float:
        """Return best non-procurement score minus best procurement score (>0 favors skip)."""
        s = self.scores(text)
        skip = max(v for c, v in s.items() if c not in self.keep)
        keep = max(v for c, v in s.items() if c in self.keep)
        return skip - keep

    def is_confidently_non_procurement(self, text: str) -> bool:
        return self.margin(text) > self.threshold


@functools.cache
def default_classifier() -> DocumentClassifier:
    return DocumentClassifier.load()
