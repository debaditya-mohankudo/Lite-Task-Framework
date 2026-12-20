"""List the sentences of a skill's old version that its trimmed version no longer covers.

    python3 .claude/skills/task-skills-audit/trim_check.py <base-commit> <skill> [<skill> ...]

Compares SKILL.md at <base-commit> with the working copy. Each line printed is
`skill score / doc score  sentence`: the share of the old sentence's content
words found in the best three-sentence window of the new skill, and of the
methodology doc its `doc:` field names. Only sentences under half covered by
the new skill are listed.

It matches words, not meaning: a clause dropped from a kept sentence can still
score well, so read the old version against the new one too.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
THRESHOLD = 0.5
STOP = set(
    "the a an and or of to in is it that this be for on not with as by are was if so "
    "what which from at its than then there no do does did has have had one you your "
    "they them but can into only any every when where how why would could should "
    "rather also per".split()
)


def words(text: str) -> set[str]:
    return {re.sub(r"(ing|ed|es|s|ly)$", "", w) for w in re.findall(r"[a-z_]{3,}", text.lower()) if w not in STOP}


def sentences(text: str) -> list[str]:
    text = re.sub(r"^---.*?\n---", "", text, count=1, flags=re.S)
    text = re.sub(r"```.*?```", "\n\n", text, flags=re.S)
    parts = re.split(r"(?<=[.!?:;])\s+|\n\s*\n|\n[-|>\d]", text)
    return [" ".join(p.split()) for p in parts if len(words(p)) >= 3]


def coverage(sentence: str, text: str) -> float:
    found, kept = words(sentence), sentences(text)
    windows = (words(" ".join(kept[i:i + 3])) for i in range(len(kept)))
    return max((len(found & w) / len(found) for w in windows), default=0.0)


def uncovered(old: str, new: str) -> list[tuple[float, str]]:
    scored = ((coverage(s, new), s) for s in sentences(old))
    return [(score, s) for score, s in scored if score < THRESHOLD]


def log_slugs(text: str) -> set[str]:
    return set(re.findall(r'skill="([^"]*)"', text))


def main(base: str, skills: list[str]) -> None:
    for skill in skills:
        path = f".claude/skills/{skill}/SKILL.md"
        old = subprocess.check_output(["git", "-C", str(ROOT), "show", f"{base}:{path}"], text=True)
        new = (ROOT / path).read_text()
        doc = re.search(r"^doc: *(\S+)", new, re.M).group(1)
        doc_text = (ROOT / doc).read_text()
        print(f"\n##### {skill} vs {doc}: {len(old.split())} -> {len(new.split())} words")
        for score, sentence in uncovered(old, new):
            print(f"{score:.2f}/{coverage(sentence, doc_text):.2f} {sentence}")
        print("log slugs lost:", sorted(log_slugs(old) - log_slugs(new)) or "none")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:])
