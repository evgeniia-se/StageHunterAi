"""Conservative near-duplicate candidates for human review, never automatic merges."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations

from app.processing.normalizer import normalized_words


@dataclass(frozen=True)
class DuplicateCandidate:
    left: dict
    right: dict
    title_similarity: float
    description_similarity: float | None
    reason: str


def _jaccard(left: set, right: set) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


def _shingles(text: str) -> set[tuple[str, ...]]:
    # Bound computational cost and ignore single-word overlap from generic boilerplate.
    words = normalized_words(text)[:24000].split()
    if len(words) < 12:
        return set()
    return {tuple(words[i:i+4]) for i in range(len(words) - 3)}


def duplicate_candidates(jobs: list[dict], *, include_closed: bool = False) -> list[DuplicateCandidate]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for job in jobs:
        if job["status"] == "closed" and not include_closed:
            continue
        employer = normalized_words(job["company"])
        if employer and employer != "unknown employer":
            groups[employer].append(job)

    candidates: list[DuplicateCandidate] = []
    for group in groups.values():
        cached = {}
        for job in group:
            title = normalized_words(job["title"])
            location = set(normalized_words(job["location"]).split()) - {"france", "remote", "hybrid", "on", "site", "europe"}
            description = _shingles(job.get("description", "")) if job.get("description_complete") else set()
            cached[job["id"]] = (title, set(title.split()), location, description)
        for left, right in combinations(group, 2):
            lt, lwords, lloc, ldesc = cached[left["id"]]
            rt, rwords, rloc, rdesc = cached[right["id"]]
            if not lloc or not rloc or not (lloc & rloc):
                continue
            similarity = _jaccard(lwords, rwords)
            if similarity < 0.75:
                continue
            desc = _jaccard(ldesc, rdesc) if ldesc and rdesc else None
            if lt and lt == rt:
                reason = "Same employer, title and overlapping location; verify separate teams"
            elif similarity >= 0.75 and desc is not None and desc >= 0.80:
                reason = "Very similar title and full descriptions; verify before any merge"
            else:
                continue
            candidates.append(DuplicateCandidate(left, right, similarity, desc, reason))
    return sorted(candidates, key=lambda pair: (-pair.title_similarity, -(pair.description_similarity or 0),
                                               min(pair.left["id"], pair.right["id"]), max(pair.left["id"], pair.right["id"])))
