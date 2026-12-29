"""Stable purchase order with fresh evidence and bounded suggestion changes."""

import time
from typing import Iterable, Mapping, Sequence

from models import Candidate, RecommendationQueueState, Scored
from recommendation_engine import select_legal


def priority(entry):
    """Same ordering as the evidence scorer; an affordable item wins ties."""
    return (entry.affordable_now is True, entry.score, entry.matches, entry.win_rate or 0)


def after_prefix(prefix: Sequence[Candidate], pool: Sequence[Scored], owned_ids: Iterable[int],
                 categories: Mapping[int, str]) -> tuple[list[Scored], set[int], dict[int, str]]:
    """Return compatible options and projected inventory after the visible purchases."""
    prefix_ids = {item.item_id for item in prefix}
    consumed = {part for item in prefix for part in item.replaces_ids}
    ingredients = {part for item in prefix for part in item.evidence.get("catalog_ancestors", ())}
    reserved = (set(owned_ids) - consumed) | prefix_ids
    category_map = dict(categories)
    category_map.update({item.item_id: item.category for item in prefix})
    excluded = prefix_ids | ingredients
    usable = [entry for entry in pool if entry.item_id not in excluded
              and not consumed.intersection(entry.candidate.replaces_ids)
              and not prefix_ids.intersection(entry.candidate.evidence.get("catalog_ancestors", ()))]
    return usable, reserved, category_map


class RecommendationQueue:
    """Retain IDs, never old item objects, rates, budgets or evidence."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.state = RecommendationQueueState()
        self.explanation = {}

    def clear(self):
        self.state = RecommendationQueueState()
        self.explanation = {"action": "cleared"}

    def update(self, pool, *, owner, limit, interval=150, owned_ids=(), categories=None,
               inventory_capacity=None):
        """Fill gaps immediately and limit scheduled replacements to one per review."""
        now = self.clock()
        interval = max(60.0, min(600.0, float(interval)))
        limit = max(1, int(limit))
        by_id = {entry.item_id: entry for entry in pool}
        choose = lambda entries: select_legal(entries, limit, owned_ids, categories,
                                              inventory_capacity=inventory_capacity)
        previous = list(self.state.item_ids)
        if self.state.owner != owner:
            selected, action = choose(pool), "new_match"
            self.state = RecommendationQueueState(owner=owner, reviewed_at=now)
        else:
            held = [by_id[item_id] for item_id in previous if item_id in by_id]
            # Purchase affordability is refreshed now, never held for the timer.
            held.sort(key=lambda entry: entry.affordable_now is True, reverse=True)
            selected = choose(held)
            invalidated = len(selected) < len(previous)
            due = now - self.state.reviewed_at >= interval
            needs_affordable = (
                not any(entry.affordable_now is True for entry in selected)
                and any(entry.affordable_now is True for entry in pool)
            )
            action = "held"
            if due or invalidated or len(selected) < limit or needs_affordable:
                selected, added = self._reconcile(selected, pool, choose, limit, due, needs_affordable)
                action = "invalidated" if invalidated else "reviewed" if due else "refilled"
                if added or due:
                    self.state.reviewed_at = now
        self.state.item_ids = [entry.item_id for entry in selected]
        self.explanation = {
            "action": action, "interval_seconds": interval,
            "seconds_until_review": max(0, round(interval - (now - self.state.reviewed_at), 1)),
            "previous_ids": previous, "selected_ids": self.state.item_ids,
            "evidence": "freshly revalidated on every live poll",
        }
        return selected

    @classmethod
    def _reconcile(cls, held, pool, choose, limit, due, needs_affordable):
        """Refill open slots first; otherwise make at most one scheduled or affordable swap."""
        selected, filled = cls._fill_open(held, pool, choose, limit)
        if needs_affordable and not any(entry.affordable_now is True for entry in selected):
            selected, swapped = cls._replace_one(selected, pool, choose, limit, affordable_only=True)
            if swapped:
                return selected, True
        if due and not filled:
            return cls._replace_one(selected, pool, choose, limit, affordable_only=False)
        return selected, filled

    @staticmethod
    def _fill_open(held, pool, choose, limit):
        selected = list(held)
        ids = {entry.item_id for entry in selected}
        added = False
        for outsider in pool:
            if len(selected) >= limit:
                break
            if outsider.item_id in ids:
                continue
            proposal = choose(selected + [outsider])
            if outsider.item_id in {entry.item_id for entry in proposal}:
                selected = proposal
                ids = {entry.item_id for entry in selected}
                added = True
        if added:
            selected.sort(key=lambda entry: entry.affordable_now is True, reverse=True)
        return selected, added

    @staticmethod
    def _replace_one(held, pool, choose, limit, *, affordable_only):
        ids = {entry.item_id for entry in held}
        for outsider in pool:
            if outsider.item_id in ids:
                continue
            if affordable_only and outsider.affordable_now is not True:
                continue
            candidates = (
                [entry for entry in held if entry.affordable_now is not True]
                if affordable_only
                else list(held)
            )
            if not candidates:
                break
            for weaker in sorted(candidates, key=priority):
                if not affordable_only and priority(outsider) <= priority(weaker):
                    break
                remaining = [entry for entry in held if entry.item_id != weaker.item_id]
                attempt = choose(remaining + [outsider])
                if outsider.item_id in {entry.item_id for entry in attempt}:
                    # A newly affordable alternative precedes savings-only targets.
                    attempt.sort(key=lambda entry: entry.affordable_now is True, reverse=True)
                    return attempt, True
        return held, False
