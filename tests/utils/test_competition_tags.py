"""The competition tags a process sees must not depend on its working directory."""

import pytest

from sotd.utils.competition_tags import clear_competition_tags_cache, load_competition_tags


@pytest.fixture(autouse=True)
def fresh_cache():
    clear_competition_tags_cache()
    yield
    clear_competition_tags_cache()


def test_default_tags_load_from_a_foreign_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    assert "CNC" in load_competition_tags()["strip_tags"]


def test_loading_another_file_does_not_replace_the_default(tmp_path):
    other = tmp_path / "competition_tags.yaml"
    other.write_text("strip_tags: [ONLYHERE]\npreserve_tags: []\n")

    assert load_competition_tags(other)["strip_tags"] == ["ONLYHERE"]
    assert "CNC" in load_competition_tags()["strip_tags"]


def test_explicit_path_is_honored_after_the_default_was_loaded(tmp_path):
    other = tmp_path / "competition_tags.yaml"
    other.write_text("strip_tags: [ONLYHERE]\npreserve_tags: []\n")
    load_competition_tags()

    assert load_competition_tags(other)["strip_tags"] == ["ONLYHERE"]
