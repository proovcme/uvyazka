"""Rank literal matches first. Never edit digits, marks or short abbreviations."""
import re
from functools import lru_cache

_END = re.compile(r"(иями|ениям|ений|ые|ие|ая|ой|ую|ами|ями|иях|иям|ией|ого|ему|ому|ыми|ими|ых|их|ам|ям|ах|ях|ов|ев|ий|ый|ое|ом|ем|ия|ие|ию|ии|а|у|е|ы|и|я|ю|ь)$")


def normalize(value):
    return str(value).casefold().replace("ё", "е")


def stem(word):
    base = _END.sub("", word)
    return base if len(base) >= 4 else word


@lru_cache(maxsize=256)
def variants(word):
    # One insertion, omission, substitution or transposition within a long word.
    parts = set()
    for i in range(len(word)):
        parts.add(word[:i] + "[а-яa-z]?" + word[i+1:])
        parts.add(word[:i] + "[а-яa-z]" + word[i:])
        if i:
            parts.add(word[:i-1] + word[i] + word[i-1] + word[i+1:])
    return re.compile(r"(?<![а-яa-z0-9])(?:" + "|".join(sorted(parts)) + r")(?![а-яa-z0-9])")


class Lookup:
    def __init__(self, query):
        self.query = normalize(query).strip()
        self.terms = []
        for word in dict.fromkeys(self.query.split()):
            base = stem(word) if re.fullmatch("[а-я]{5,}", word) else word
            fuzzy = variants(word) if re.fullmatch("[а-яa-z]{6,32}", word) else None
            self.terms.append((word, base, fuzzy))

    def proximity(self, value):
        """Prefer standalone words and numbers over arbitrary path fragments."""
        words = set(re.findall(r"[а-яa-z0-9]+", normalize(value)))
        return sum(word not in words for word, _, _ in self.terms)

    def rank(self, value):
        text = normalize(value)
        if self.query in text:
            return 0
        score = 1
        for word, base, fuzzy in self.terms:
            if word in text:
                continue
            if base != word and base in text:
                score = max(score, 2)
            elif fuzzy and fuzzy.search(text):
                score = 3
            else:
                return None
        return score
