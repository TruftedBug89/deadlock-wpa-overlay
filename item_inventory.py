"""Broadcast inventory decoding, confirmed capacity and catalog relationships."""

from dataclasses import replace


BASE_INVENTORY_CAPACITY = 9
MAX_INVENTORY_CAPACITY = 12


def _upgrade_value(value: object) -> int | None:
    """Validate a packed broadcast value before extracting the low 32 bits."""
    if type(value) is int:
        return value if 0 <= value < 2**64 else None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) not in (8, 16):
        return None
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        return None
    if len(raw) * 2 != len(text):
        return None
    return int.from_bytes(raw, "little")


def parse_item_id(value: object) -> int | None:
    """Return one low 32-bit catalog ID or None for an empty or invalid entry."""
    number = _upgrade_value(value)
    return (number & 0xFFFFFFFF or None) if number is not None else None


def parse_item_ids(values: object) -> list[int] | None:
    """Return all owned IDs, or None for a missing, malformed or oversized vector."""
    if not isinstance(values, (list, tuple)):
        return None
    ids = []
    for value in values:
        number = _upgrade_value(value)
        if number == 0:
            continue
        if number is None or len(ids) >= MAX_INVENTORY_CAPACITY:
            return None
        item_id = number & 0xFFFFFFFF
        if not item_id:
            return None
        ids.append(item_id)
    return ids


def confirmed_capacity(capacity, held):
    """Use a verified unlock total, or infer fullness only at the absolute cap."""
    if type(capacity) is int and max(BASE_INVENTORY_CAPACITY, held) <= capacity <= MAX_INVENTORY_CAPACITY:
        return capacity
    return MAX_INVENTORY_CAPACITY if held == MAX_INVENTORY_CAPACITY else None


def component_graph(items):
    """Resolve public catalog component class names to current shop IDs."""
    by_class = {item.get("class_name"): item_id for item_id, item in items.items()
                if item.get("class_name")}
    return {item_id: tuple(sorted({by_class[name] for name in item.get("component_items", []) or []
                                  if name in by_class and by_class[name] != item_id}))
            for item_id, item in items.items()}


def ancestors(item_id, graph):
    found, pending = set(), list(graph.get(item_id, ()))
    while pending:
        node = pending.pop()
        if node == item_id or node in found:
            continue
        found.add(node)
        pending.extend(graph.get(node, ()))
    return found


def apply_inventory(candidates, owned_ids, graph):
    """Remove owned upgrades' ingredients and identify slot-reusing purchases."""
    owned = set(owned_ids)
    excluded = owned | {parent for item in owned for parent in ancestors(item, graph)}
    result = []
    for candidate in candidates:
        if candidate.item_id in excluded:
            continue
        components = tuple(graph.get(candidate.item_id, ()))
        item_ancestors = sorted(ancestors(candidate.item_id, graph))
        replaces = tuple(i for i in item_ancestors if i in owned)
        evidence = {**candidate.evidence, "owned_components": list(replaces),
                    "catalog_components": list(components),
                    "catalog_ancestors": item_ancestors,
                    "price_basis": "catalog cost, no estimated discount"}
        result.append(replace(candidate, replaces_ids=replaces, evidence=evidence))
    return result
