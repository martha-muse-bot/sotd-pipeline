"""Tests for adding entries to a hand-edited YAML file without rewriting it."""

import copy

import pytest
import yaml

from webui.api.yaml_additions import insert_additions

TEXT = """\
Apple:
  patterns:
  - apple # https://a.example/proof
  scents:
    Beta: # https://b.example/label.jpg
      patterns:
        - "beta"
    # about Delta
    Delta:
      patterns:
      - delta

Cherry:
  patterns: [cherry]
"""


def added_lines(change):
    """Apply a change; check that every original line stays, and return the new ones."""
    new = copy.deepcopy(yaml.safe_load(TEXT))
    change(new)
    result = insert_additions(TEXT, new)
    assert yaml.safe_load(result) == new
    rest = result.splitlines()
    added = []
    for line in TEXT.splitlines():
        while rest[0] != line:
            added.append(rest.pop(0))
        rest.pop(0)
    return result, added + rest


def test_key_goes_before_the_next_one_and_above_its_comment():
    def change(new):
        scents = new["Apple"]["scents"]
        scents["Coco: x"] = {"patterns": ["co\\.co"]}
        new["Apple"]["scents"] = dict(sorted(scents.items()))

    result, added = added_lines(change)
    assert added == ["    'Coco: x':", "      patterns:", "      - co\\.co"]
    lines = result.splitlines()
    assert lines[lines.index("      - co\\.co") + 1] == "    # about Delta"


def test_last_key_goes_right_after_the_previous_entry():
    result, added = added_lines(
        lambda new: new["Apple"]["scents"].update(Echo={"patterns": ["echo"]})
    )
    assert added == ["    Echo:", "      patterns:", "      - echo"]
    assert "      - delta\n    Echo:" in result


def test_list_item_keeps_the_list_indent():
    _, added = added_lines(lambda new: new["Apple"]["scents"]["Beta"]["patterns"].append("b2"))
    assert added == ["        - b2"]


def test_new_block_under_an_existing_entry_and_at_the_end():
    def change(new):
        new["Cherry"]["scents"] = {"Zed": {"patterns": ["z"]}}
        new["Date"] = {"patterns": ["date"]}

    _, added = added_lines(change)
    assert added == [
        "  scents:",
        "    Zed:",
        "      patterns:",
        "      - z",
        "Date:",
        "  patterns:",
        "  - date",
    ]


def test_file_without_a_final_newline():
    new = yaml.safe_load(TEXT) | {"Date": {"patterns": ["date"]}}
    assert yaml.safe_load(insert_additions(TEXT.rstrip("\n"), new)) == new


@pytest.mark.parametrize(
    "change",
    [
        lambda new: new.pop("Cherry"),
        lambda new: new["Apple"]["patterns"].__setitem__(0, "changed"),
        lambda new: new["Cherry"]["patterns"].append("inline list"),
    ],
)
def test_refuses_what_it_cannot_add_cleanly(change):
    new = yaml.safe_load(TEXT)
    change(new)
    with pytest.raises(ValueError, match="by hand"):
        insert_additions(TEXT, new)
