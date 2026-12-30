"""Tests for editing a hand-written YAML file without rewriting it."""

import copy

import pytest
import yaml

from sotd.utils.yaml_edit import add_comment, edit_yaml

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
    result = edit_yaml(TEXT, new)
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
    assert yaml.safe_load(edit_yaml(TEXT.rstrip("\n"), new)) == new


@pytest.mark.parametrize(
    "change",
    [
        lambda new: new.pop("Cherry"),
        lambda new: new["Apple"]["patterns"].insert(0, "first"),
        lambda new: new["Cherry"]["patterns"].append("inline list"),
    ],
)
def test_refuses_what_it_cannot_add_cleanly(change):
    new = yaml.safe_load(TEXT)
    change(new)
    with pytest.raises(ValueError, match="by hand"):
        edit_yaml(TEXT, new)


def test_several_additions_at_the_same_place_keep_their_order():
    _, added = added_lines(lambda new: new["Apple"]["scents"]["Delta"].update(slug="a", other="b"))
    assert added == ["      slug: a", "      other: b"]


def test_changed_value_is_replaced_in_place():
    text = "A:\n  slug: old # why\n  other: 'x'\n"
    assert edit_yaml(text, {"A": {"slug": "new: 1", "other": "x"}}) == (
        "A:\n  slug: 'new: 1' # why\n  other: 'x'\n"
    )


def test_unchanged_file_stays_as_it_is():
    assert edit_yaml(TEXT, yaml.safe_load(TEXT)) == TEXT


def test_comment_is_added_to_a_key():
    result = add_comment(TEXT, ["Apple", "scents", "Delta"], "https://d.example/x")
    assert "    Delta: # https://d.example/x\n" in result
    assert result.replace(" # https://d.example/x", "") == TEXT


@pytest.mark.parametrize("comment", ["", "two\nlines"])
def test_unusable_comment_is_left_out(comment):
    assert add_comment(TEXT, ["Apple", "scents", "Delta"], comment) == TEXT


def test_existing_comment_is_kept():
    assert add_comment(TEXT, ["Apple", "scents", "Beta"], "https://new.example") == TEXT


def test_entry_ending_a_block_goes_before_a_new_block_at_the_same_place():
    def change(new):
        new["Apple"]["scents"]["Echo"] = {"patterns": ["e"]}
        cherry = new.pop("Cherry")
        new.update(Banana={"patterns": ["b"]}, Cherry=cherry)

    text = TEXT.replace("\n\n", "\n")
    new = yaml.safe_load(text)
    change(new)
    result = edit_yaml(text, new)
    assert result.index("Echo:") < result.index("Banana:") < result.index("Cherry:")
