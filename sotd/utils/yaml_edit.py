"""Edit a hand-written YAML file without touching its other lines.

Dumping a whole file again would drop its comments, which hold hand-written notes and proof links.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import yaml

_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_BY_HAND = "Cannot make this change automatically; edit the file by hand"

_Edit = Callable[[list[str]], None]


def edit_yaml(text: str, new: dict[str, Any]) -> str:
    """Return ``text`` with the keys, list items and changed values that make it equal ``new``.

    A new key goes before the key that follows it in ``new``.

    Raises:
        ValueError: if ``new`` removes or reorders something, or changes an inline ``[...]``.
    """
    if text and not text.endswith("\n"):
        text += "\n"
    old = yaml.load(text, _LOADER)
    if old == new:
        return text
    root = yaml.compose(text, _LOADER)
    lines = text.splitlines(keepends=True)
    if root is not None:
        # From the bottom up, so that the line numbers of earlier edits stay right
        for _, edit in sorted(_edits(root, old, new), key=lambda e: e[0], reverse=True):
            edit(lines)
    text = "".join(lines)
    if yaml.load(text, _LOADER) != new:
        raise ValueError(_BY_HAND)
    return text


def save_yaml(path: Path, new: dict[str, Any]) -> None:
    """Make a file equal ``new``, atomically and keeping its comments. See ``edit_yaml``."""
    write_atomically(path, edit_yaml(path.read_text(encoding="utf-8"), new))


def write_atomically(path: Path, text: str) -> None:
    temp = path.with_suffix(".tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def add_comment(text: str, path: Sequence[str], comment: str) -> str:
    """Add a comment to the line of a key, unless the line has more than the key already."""
    node = yaml.compose(text, _LOADER)
    line = None
    for name in path:
        if not isinstance(node, yaml.MappingNode):
            return text
        entry = next(((k, v) for k, v in node.value if k.value == name), None)
        if entry is None:
            return text
        line, node = entry[0].start_mark.line, entry[1]
    if line is None or not comment or not comment.isprintable():
        return text
    lines = text.splitlines(keepends=True)
    if not lines[line].rstrip().endswith(":"):
        return text
    lines[line] = f"{lines[line].rstrip()} # {comment}\n"
    return "".join(lines)


def _edits(node: yaml.Node, old: Any, new: Any) -> Iterator[tuple[tuple[int, int, int], _Edit]]:
    """The edits that turn ``old`` into ``new``, each with its place in the file.

    At the same line, a deeper entry comes first: it ends the block above.
    """
    if old == new:
        return
    if isinstance(node, yaml.ScalarNode):
        start, end = node.start_mark, node.end_mark
        if start.line == end.line and isinstance(new, str) and node.style not in ("|", ">"):
            yield (start.line, 0, 0), _replace(start.line, start.column, end.column, new)
        return
    if not isinstance(node, yaml.CollectionNode) or node.flow_style:
        return
    end_line, indent = _last_line(node) + 1, node.start_mark.column
    if isinstance(node, yaml.MappingNode) and isinstance(new, dict):
        entries = dict(zip(old, node.value))
        names = list(new)
        for i, name in enumerate(names):
            if name in old:
                yield from _edits(entries[name][1], old[name], new[name])
                continue
            following = next((n for n in names[i + 1 :] if n in old), None)
            line = end_line if following is None else entries[following][0].start_mark.line
            yield (line, -indent, i), _insert(line, indent, {name: new[name]})
    elif isinstance(node, yaml.SequenceNode) and isinstance(new, list):
        if new[: len(old)] == old:
            yield (end_line, -indent, 0), _insert(end_line, indent, new[len(old) :])


def _replace(line: int, start: int, end: int, value: str) -> _Edit:
    def edit(lines: list[str]) -> None:
        lines[line] = lines[line][:start] + _dump([value])[2:].rstrip("\n") + lines[line][end:]

    return edit


def _insert(line: int, indent: int, entry: dict[str, Any] | list[Any]) -> _Edit:
    def edit(lines: list[str]) -> None:
        at = line
        while at and lines[at - 1].lstrip().startswith("#"):
            at -= 1  # comment lines right above a key belong to it
        lines[at:at] = [" " * indent + row for row in _dump(entry).splitlines(keepends=True)]

    return edit


def _dump(value: Any) -> str:
    return yaml.dump(value, allow_unicode=True, sort_keys=False, width=10_000)


def _last_line(node: yaml.Node) -> int:
    """The line where the node's last value ends; a block's own end mark is past its comments."""
    while isinstance(node, yaml.CollectionNode) and not node.flow_style and node.value:
        last = node.value[-1]
        node = last[1] if isinstance(last, tuple) else last
    return node.end_mark.line
