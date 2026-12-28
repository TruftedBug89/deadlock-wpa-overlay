"""Statlocker-free recommendations from deadlock-api.com.

No database or companion app. Optional OCR reads only the match ID:

* ``/v1/assets/items`` + ``/v1/assets/heroes`` give the catalog (cached 7 days);
* ``/v1/analytics/item-stats`` ranks the hero's items by win rate *in the
  net-worth bracket the player is actually in* (``bucket`` + merge);
* ``/v1/analytics/hero-counter-stats`` names the enemy this hero struggles
  against most, and ``item-stats`` filtered by the enemy lineup ranks counters;
* the live broadcast (``live_match.py``) supplies souls, unspent gold, team
  soul lead, hero damage and the owned item vector.

The hero comes from the live match, ``--hero`` / ``hero_id`` (F6 cycles it).
Everything is cached under ``%LOCALAPPDATA%\\DeadlockWPAOverlay\\advisor``.
"""

import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence

from advisor_api import (  # re-exported for callers and the lifecycle sim
    API,
    ASSETS_CACHE_FILE,
    BUCKET_PARAM,
    CACHE_TTL_ASSETS,
    CACHE_TTL_STATS,
    CLIENT_VERSION_TTL,
    STATS_TIMEOUT,
    analytics_start,
    cache_dir,
    fetch_assets,
    fetch_client_version,
    fetch_item_stats,
    fetch_matchups,
    read_cache,
    write_cache,
)
from advisor_live import AdvisorLiveMixin
from advisor_build import AdvisorBuildMixin, BUILD_NOTE, threat_summary
from item_inventory import apply_inventory, component_graph, confirmed_capacity
from local_account import normalize_account_id
from advisor_evidence import prepare_candidates, select_threat
from item_economy import stage_for_souls, stage_target_cost
from item_stats import (  # re-exported for tests and callers
    MIN_MATCHES,
    bucket_floor,
    merge_buckets,
    rank_items,
    smoothed_win_rate,
)
from match_context import MatchContext, build_context
from models import CounterItem, GameState, WpaItem
from recommendation_queue import RecommendationQueue

SLOT_MAP = {"weapon": "weapon", "vitality": "vitality", "spirit": "spirit", "tech": "spirit"}


class _SnapshotBudgetError(TimeoutError):
    """Raised before making an API call when the live snapshot is about to expire."""


class AdvisorDataSource(AdvisorLiveMixin, AdvisorBuildMixin):
    """Same ``get_game_state`` contract as StatlockerDataSource."""

    is_advisor = True
    supports_preview_clear = False

    def __init__(
        self,
        hero_id: Optional[int] = None,
        enemy_ids: Optional[Sequence[int]] = None,
        *,
        assets_fetcher: Optional[Callable] = None,
        stats_fetcher: Optional[Callable] = None,
        matchup_fetcher: Optional[Callable] = None,
        cache_path: Optional[Path] = None,
        match_id: Optional[int] = None,
        account_id: Optional[int] = None,
        require_match: bool = False,
        read_match_id: bool = False,
        live_fetcher: Optional[Callable] = None,
        preview_souls: Optional[int] = None,
        version_fetcher: Optional[Callable] = None,
    ):
        self.manual_hero_id = int(hero_id) if hero_id else None
        self.manual_enemy_heroes: List[int] = [int(e) for e in (enemy_ids or [])]
        self.preview_souls = int(preview_souls) if preview_souls else 0
        self.match_id = int(match_id) if match_id else None
        self.account_id = normalize_account_id(account_id)
        self.require_match = bool(require_match)
        self.read_match_id = bool(read_match_id)
        self._live_fetcher = live_fetcher
        # Last known ownership for the current match only. A tick without the
        # vector keeps this set; a new match id or an idle state wipes it.
        self._owned_match_id: Optional[int] = None
        self._owned_player: Optional[tuple] = None
        self._owned_ids: set = set()
        self._assets_fetcher = assets_fetcher or fetch_assets
        self._stats_fetcher = stats_fetcher or fetch_item_stats
        self._matchup_fetcher = matchup_fetcher or fetch_matchups
        self._version_fetcher = version_fetcher or (fetch_client_version if assets_fetcher is None else None)
        self._client_version = None
        self._version_checked_at = None
        self._assets_version = None
        self._analytics_since = None
        self._live_analytics_until = None
        self._cache = Path(cache_path) if cache_path else cache_dir()
        self._items: Dict[int, dict] = {}
        self._heroes: Dict[int, str] = {}
        self._assets_error: Optional[str] = None
        self._loaded = False
        self._assets_loaded_at = 0.0
        self._components = {}
        self._requests = []
        self._stats_errors = {}
        # Populated by every successful scan; ``--explain`` prints it verbatim.
        self.last_explanation: dict = {}
        self._item_queue = RecommendationQueue()
        self._counter_queue = RecommendationQueue()
        self._plan_queue = RecommendationQueue()

    # ---------------------------------------------------------------- assets
    def _check_client_version(self, now):
        if self._version_fetcher is None:
            return
        if self._version_checked_at is not None and now - self._version_checked_at < CLIENT_VERSION_TTL:
            return
        self._version_checked_at = now
        try:
            version = self._version_fetcher()
        except Exception:
            return
        if type(version) is int and version > 0:
            self._client_version = version

    @staticmethod
    def _parse_assets(payload):
        items, heroes = {}, {}
        if not isinstance(payload, dict):
            return items, heroes
        for item in payload.get("items") or ():
            if not isinstance(item, dict):
                continue
            try:
                item_id = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            if item.get("type") != "upgrade" or item.get("disabled") or item.get("shopable") is False:
                continue
            items[item_id] = item
        for hero in payload.get("heroes") or ():
            if not isinstance(hero, dict):
                continue
            try:
                heroes[int(hero["id"])] = str(hero["name"])
            except (KeyError, TypeError, ValueError):
                continue
        return items, heroes

    def _ensure_assets(self) -> bool:
        now = time.time()
        self._check_client_version(now)
        version = self._client_version
        if (self._loaded and now - self._assets_loaded_at < CACHE_TTL_ASSETS
                and (version is None or self._assets_version == version)):
            return bool(self._items)
        self._items.clear()
        self._heroes.clear()
        self._loaded = False
        path = self._cache / ASSETS_CACHE_FILE
        payload = read_cache(path, CACHE_TTL_ASSETS)
        if not isinstance(payload, dict) or (version is not None and payload.get("client_version") != version):
            payload = None
        parsed_items, parsed_heroes = self._parse_assets(payload)
        if not parsed_items:
            payload = None
        if payload is None:
            try:
                fetched = self._assets_fetcher()
                if not isinstance(fetched, dict):
                    raise ValueError("invalid catalog payload")
                payload = {**fetched, "client_version": version}
            except Exception as err:
                self._assets_error = f"assets unavailable: {type(err).__name__}"
                return False
            parsed_items, parsed_heroes = self._parse_assets(payload)
            if not parsed_items:
                self._assets_error = "assets unavailable: empty catalog"
                return False
            write_cache(path, payload)
        self._items.update(parsed_items)
        self._heroes.update(parsed_heroes)
        self._loaded = True
        self._assets_version = payload.get("client_version")
        self._components = component_graph(self._items)
        self._assets_loaded_at = path.stat().st_mtime if path.exists() else time.time()
        return True

    def hero_name(self, hero_id: Optional[int]) -> str:
        return self._heroes.get(int(hero_id), "Unknown") if hero_id else "Unknown"

    def catalog_image_urls(self) -> List[str]:
        """Deduplicated official shop icon URLs from the loaded catalog."""
        urls: List[str] = []
        seen = set()
        for item in self._items.values():
            url = item.get("image")
            if isinstance(url, str) and url and url not in seen:
                seen.add(url)
                urls.append(url)
        return urls

    def _meta(self, item_id: int) -> Optional[dict]:
        """Catalog metadata in the shape the picker expects."""
        item = self._items.get(int(item_id))
        if (not item or not item.get("name") or
                str(item.get("item_slot_type") or "").lower() not in SLOT_MAP):
            return None
        return {
            "id": int(item_id),
            "name": item["name"],
            "category": SLOT_MAP.get(str(item.get("item_slot_type") or "").lower(), ""),
            "cost": item.get("cost"),
            "item_tier": item.get("item_tier"),
            "image": item.get("image"),
            "class_name": item.get("class_name"),
            "is_active_item": item.get("is_active_item"),
        }

    def _owned_categories(self) -> Dict[int, str]:
        return {
            item_id: meta["category"]
            for item_id in self._items
            for meta in [self._meta(item_id)]
            if meta is not None
        }

    # ----------------------------------------------------------------- data
    def _stats(self, hero_id: int, enemy_ids: Sequence[int], bucket: bool = False) -> List[dict]:
        enemy_ids = sorted(set(enemy_ids))
        suffix = "b" if bucket else "vs" if enemy_ids else "all"
        key = "stats_%s_hero%d_vs%s.json" % (
            suffix,
            hero_id,
            "-".join(str(e) for e in enemy_ids) or "all",
        )
        key = "v4_" + key
        scope = self._analytics_scope()
        cached = self._cached_rows(key, scope)
        request = {"endpoint": "/v1/analytics/item-stats", "hero_id": hero_id,
                   "enemy_hero_ids": list(enemy_ids), "bucket": BUCKET_PARAM if bucket else None,
                   "min_matches": 1 if bucket else MIN_MATCHES, "cached": cached is not None, **scope}
        self._requests.append(request)
        if cached is not None:
            request["fetched_at"] = (self._cache / key).stat().st_mtime
            return cached
        retry_key = key, self._analytics_since, self._assets_version
        if time.time() < self._stats_errors.get(retry_key, 0):
            raise RuntimeError("Analytics unavailable during retry delay")
        try:
            rows = self._fetch_rank_rows(hero_id, enemy_ids, bucket)
        except _SnapshotBudgetError:
            raise
        except Exception:
            self._stats_errors[retry_key] = time.time() + 60
            raise
        request["fetched_at"] = time.time()
        if isinstance(rows, list):
            write_cache(self._cache / key, {**scope, "rows": rows})
        return rows if isinstance(rows, list) else []

    def _analytics_scope(self):
        return {"min_unix_timestamp": self._analytics_since, "client_version": self._assets_version}

    def _analytics_timeout(self, cap):
        if self._live_analytics_until is None:
            return STATS_TIMEOUT
        remaining = self._live_analytics_until - time.time() - 2.0
        if remaining <= 1:
            raise _SnapshotBudgetError("Live snapshot has insufficient time for analytics")
        return min(cap, remaining)

    def _cached_rows(self, key, scope):
        payload = read_cache(self._cache / key, CACHE_TTL_STATS)
        if isinstance(payload, dict) and all(payload.get(field) == value for field, value in scope.items()):
            rows = payload.get("rows")
            if isinstance(rows, list):
                return rows
        return None

    def _fetch_rank_rows(self, hero_id, enemy_ids, bucket):
        if self._stats_fetcher is fetch_item_stats:
            timeout = self._analytics_timeout(8.0 if enemy_ids else 18.0)
            return self._stats_fetcher(hero_id, enemy_ids, bucket, since=self._analytics_since, timeout=timeout)
        try:
            return self._stats_fetcher(hero_id, list(enemy_ids), bucket)
        except TypeError:
            return self._stats_fetcher(hero_id, list(enemy_ids))

    def _matchups(self, hero_id: int) -> List[dict]:
        filename = f"v2_matchups_hero{hero_id}.json"
        scope = self._analytics_scope()
        cached = self._cached_rows(filename, scope)
        if cached is not None:
            return cached
        key = filename, self._analytics_since, self._assets_version
        if time.time() < self._stats_errors.get(key, 0):
            return []
        try:
            if self._matchup_fetcher is fetch_matchups:
                rows = self._matchup_fetcher(hero_id, since=self._analytics_since, timeout=self._analytics_timeout(4.0))
            else:
                rows = self._matchup_fetcher(hero_id)
        except _SnapshotBudgetError:
            return []
        except Exception:
            self._stats_errors[key] = time.time() + 60
            return []
        if isinstance(rows, list):
            write_cache(self._cache / filename, {**scope, "rows": rows})
        return rows if isinstance(rows, list) else []

    # ---------------------------------------------------------------- state
    def cycle_next_hero(self) -> None:
        if not self._ensure_assets() or not self._heroes:
            return
        ids = sorted(self._heroes)
        current = self.manual_hero_id
        self.manual_hero_id = ids[(ids.index(current) + 1) % len(ids)] if current in ids else ids[0]

    def latest_log_path(self):
        return None

    def get_game_state(self, max_items: int = 5, queue_seconds: float = 150,
                       on_broadcast_start=None, on_capacity_ready=None, **_kwargs) -> GameState:
        self._on_broadcast_start = on_broadcast_start
        self._on_capacity_ready = on_capacity_ready
        try:
            state = self._get_game_state(max_items, queue_seconds)
        finally:
            self._on_broadcast_start = None
            self._on_capacity_ready = None
        if state.scan_status != "ok":
            self._item_queue.clear()
            self._counter_queue.clear()
            self._plan_queue.clear()
        return state

    def _get_game_state(self, max_items: int, queue_seconds: float) -> GameState:
        started = time.time()
        self._analytics_since = analytics_start(started)
        self._stats_errors = {key: retry for key, retry in self._stats_errors.items() if retry > started}
        self._requests = []
        self.last_explanation = {"status": "unknown"}
        live = self._live_state()
        self._live_analytics_until = live["valid_until"] if live else None
        if live is None and self.require_match:
            status = getattr(self, "_live_status", "idle")
            reason = getattr(self, "_live_reason", "no confirmed live match")
            self.last_explanation = {"status": status, "reason": reason}
            return GameState(scan_status=status, source="advisor", is_in_match=False,
                             last_error=reason, generated_at=started)
        if not self._ensure_assets():
            reason = self._assets_error or "catalog unavailable"
            self.last_explanation = {"status": "error", "reason": reason}
            return GameState(scan_status="error", source="advisor", last_error=reason,
                             generated_at=started)
        context = live["context"] if live else MatchContext()
        hero_id = (live or {}).get("hero_id") or self.manual_hero_id
        if hero_id is None:
            return GameState(scan_status="needs_hero", source="advisor", generated_at=started)
        hero_name = self.hero_name(hero_id)
        enemies = list(context.enemy_ids if live else self.manual_enemy_heroes)
        souls = int(context.souls if live else self.preview_souls or 0)
        target_cost = context.target_cost or stage_target_cost(souls)
        owned_ids = sorted(
            self._known_owned(context, (live or {}).get("match_id"), (live or {}).get("owner"))
        )

        if live and (context.bank is None or not context.ownership_known or souls <= 0
                     or any(self._meta(i) is None for i in owned_ids)):
            self.last_explanation = {"status": "unknown", "reason": "live budget, inventory, catalog ownership or souls unknown",
                                     "context": context.to_dict()}
            return GameState(hero_id=hero_id, hero_name=hero_name, is_in_match=True,
                             source="advisor", scan_status="unknown", generated_at=started,
                             last_error="Waiting for current souls, wallet and inventory data.")
        targets, strongest, strongest_rate = select_threat(self, hero_id, enemies, context) if enemies else ([], "", None)
        try:
            measured, audit, basis = prepare_candidates(self, hero_id, targets, souls)
            candidates = apply_inventory(measured, owned_ids, self._components)
        except Exception as err:
            self.last_explanation = {"status": "error", "reason": type(err).__name__}
            return GameState(hero_id=hero_id, hero_name=hero_name, scan_status="error",
                             source="advisor", last_error=type(err).__name__, generated_at=started)
        baseline = candidates[0].evidence["general_pool_baseline"] if candidates and basis != "mixed" else None
        advice = self._make_advice(candidates, measured, context, live, hero_id, souls, target_cost,
                                   baseline, owned_ids, max_items, queue_seconds)
        items, counters = advice.items, advice.counters
        if live and time.time() >= live["valid_until"]:
            self.last_explanation = {"status": "unknown", "reason": "snapshot expired during analytics refresh"}
            return GameState(hero_id=hero_id, hero_name=hero_name, is_in_match=True,
                             source="advisor", scan_status="unknown",
                             last_error="Snapshot expired during analytics refresh.", generated_at=started)
        self.last_explanation = {
            "status": "ok",
            "source": "deadlock-api.com",
            "assets_fetched_at": self._assets_loaded_at,
            "analytics_scope": self._analytics_scope(),
            "live_tick": live["tick"] if live else None,
            "valid_until": live["valid_until"] if live else None,
            "hero": {"id": hero_id, "name": hero_name},
            "basis": basis,
            "baseline_win_rate": baseline,
            "context": context.to_dict(),
            "items": [scored.to_dict() for scored in advice.ranked],
            "build_plan": [scored.to_dict() for scored in advice.plan],
            "inventory_replacement": asdict(advice.replacement) if advice.replacement is not None else None,
            "plan_queue": self._plan_queue.explanation if live else {"action": "preview"},
            "build_note": BUILD_NOTE,
            "threat_summary": threat_summary(context, self.hero_name),
            "connection_source": (live or {}).get("connection_source", "unknown"),
            "candidate_evidence": audit,
            "queue": self._item_queue.explanation if live else {"action": "preview"},
            "counter_queue": self._counter_queue.explanation if live else {"action": "preview"},
            "requests": self._requests,
            "preview": not bool(live),
            "target_enemy_ids": targets,
            "counters": [entry.__dict__ for entry in counters],
            "generated_at": started,
        }
        return GameState(
            match_id=str(live["match_id"]) if live else None,
            hero_id=hero_id,
            hero_name=hero_name,
            recommended_items=items,
            build_plan=[self._to_wpa(entry) for entry in advice.plan],
            replacement=advice.replacement,
            inventory_capacity=confirmed_capacity(context.inventory_capacity, len(owned_ids)) if live else None,
            threat_summary=threat_summary(context, self.hero_name),
            build_note=BUILD_NOTE,
            detected_slots=len(items),
            matched_slots=len(items),
            counter_items=counters,
            counter_source="remote" if counters else "none",
            enemy_heroes=[self.hero_name(e) for e in enemies],
            strongest_enemy=strongest,
            strongest_enemy_winrate=strongest_rate,
            net_worth=souls,
            stage=stage_for_souls(souls),
            stance=context.stance,
            soul_lead=context.soul_lead,
            team_souls=context.team_souls,
            enemy_souls=context.enemy_souls,
            buy_budget=context.buy_budget,
            valid_until=live["valid_until"] if live else None,
            known_owned_items=len([i for i in owned_ids if i in self._items]),
            owned_items={
                str(self._items[item_id].get("name"))
                for item_id in owned_ids
                if item_id in self._items and self._items[item_id].get("name")
            },
            next_buy=advice.next_buy,
            build_candidates=advice.choices,
            is_in_match=bool(live) if self.require_match else True,
            source="advisor",
            scan_status="ok",
            generated_at=started,
        )
