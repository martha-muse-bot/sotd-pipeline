"""Add entries to a hand-edited YAML file without touching its other lines.

Dumping a whole file again would drop its comments, which hold hand-written notes and proof links.
"""

from __future__ import annotations

from typing import Any

import yaml

_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def insert_additions(text: str, new: dict[str, Any]) -> str:
    """Return ``text`` with the keys and list items that ``new`` adds to it.

    A new key goes before the key that follows it in ``new``.

    Raises:
        ValueError: if ``new`` does more than add, or adds to an inline ``[...]`` or ``{...}``.
    """
    if text and not text.endswith("\n"):
        text += "\n"
    while (updated := _insert_first(text, new)) is not None:
        text = updated
    if yaml.load(text, _LOADER) != new:
        raise ValueError("Cannot add this entry automatically; edit the catalog by hand")
    return text


def _insert_first(text: str, new: dict[str, Any]) -> str | None:
    """Insert the first missing entry, or return None if there is none."""
    root = yaml.compose(text, _LOADER)
    found = _find(root, yaml.load(text, _LOADER), new) if root else None
    if found is None:
        return None
    line, indent, entry = found
    lines = text.splitlines(keepends=True)
    if isinstance(entry, dict):
        while line and lines[line - 1].lstrip().startswith("#"):
            line -= 1  # comment lines right above a key belong to it
    snippet = yaml.dump(entry, allow_unicode=True, sort_keys=False, width=10_000)
    lines[line:line] = [" " * indent + row for row in snippet.splitlines(keepends=True)]
    return "".join(lines)


def _find(node: yaml.Node, old: Any, new: Any) -> tuple[int, int, Any] | None:
    """The line, indent and content of the first entry that ``new`` has and ``old`` lacks."""
    if old == new or getattr(node, "flow_style", None):
        return None
    if isinstance(node, yaml.MappingNode) and isinstance(old, dict) and isinstance(new, dict):
        entries = dict(zip(old, node.value))
        names = list(new)
        for i, name in enumerate(names):
            if name in old:
                found = _find(entries[name][1], old[name], new[name])
                if found:
                    return found
                continue
            following = next((n for n in names[i + 1 :] if n in old), None)
            line = _last_line(node) + 1
            if following is not None:
                line = entries[following][0].start_mark.line
            return line, node.start_mark.column, {name: new[name]}
    if isinstance(node, yaml.SequenceNode) and isinstance(old, list) and isinstance(new, list):
        if new[: len(old)] == old:
            return _last_line(node) + 1, node.start_mark.column, [new[len(old)]]
    return None


def _last_line(node: yaml.Node) -> int:
    """The line where the node's last value ends; a block's own end mark is past its comments."""
    while isinstance(node, yaml.CollectionNode) and not node.flow_style and node.value:
        last = node.value[-1]
        node = last[1] if isinstance(last, tuple) else last
    return node.end_mark.line
