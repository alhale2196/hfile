import os

import pytest

from hfile.cli import main
from hfile.errors import RenameConflict, UsageError
from hfile.core import RenameOptions, execute_renames, find_duplicates, plan_renames


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_finds_duplicates_and_ignores_unique(tmp_path):
    a = write(tmp_path / "a.txt", b"hello")
    b = write(tmp_path / "sub" / "b.txt", b"hello")
    write(tmp_path / "c.txt", b"world")  # same size, different content
    write(tmp_path / "d.txt", b"unique!")
    groups = find_duplicates([tmp_path])
    assert len(groups) == 1
    assert set(groups[0].paths) == {a, b}
    assert groups[0].wasted == 5


def test_large_files_differing_after_partial_window(tmp_path):
    prefix = b"x" * (64 * 1024)
    write(tmp_path / "a.bin", prefix + b"A")
    write(tmp_path / "b.bin", prefix + b"B")
    write(tmp_path / "c.bin", prefix + b"A")
    groups = find_duplicates([tmp_path])
    assert len(groups) == 1 and len(groups[0].paths) == 2


@pytest.mark.skipif(not hasattr(os, "link"), reason="needs hardlinks")
def test_hardlinks_are_not_duplicates(tmp_path):
    a = write(tmp_path / "a.txt", b"data")
    os.link(a, tmp_path / "b.txt")
    assert find_duplicates([tmp_path]) == []


def test_min_size_filter(tmp_path):
    write(tmp_path / "a", b"hi")
    write(tmp_path / "b", b"hi")
    assert find_duplicates([tmp_path], min_size=10) == []


def test_rename_find_replace_and_case(tmp_path):
    f = write(tmp_path / "My Photo.JPG", b"1")
    ops = plan_renames([f], RenameOptions(find=" ", replace="_", case="lower"))
    execute_renames(ops)
    assert (tmp_path / "my_photo.JPG").exists()


def test_rename_template_numbering(tmp_path):
    files = [write(tmp_path / n, b"x") for n in ("b.png", "a.png", "c.png")]
    execute_renames(plan_renames(files, RenameOptions(template="img_{n:03d}{ext}")))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["img_001.png", "img_002.png", "img_003.png"]
    assert (tmp_path / "img_001.png").read_bytes() == b"x"


def test_swap_is_handled(tmp_path):
    a = write(tmp_path / "a.txt", b"A")
    b = write(tmp_path / "b.txt", b"B")
    ops = plan_renames([a, b], RenameOptions(find="a", replace="TMP"))  # sanity: no swap here
    assert ops and ops[0].dst.name == "TMP.txt"

    from hfile.core import RenameOp
    execute_renames([RenameOp(a, b), RenameOp(b, a)])
    assert a.read_bytes() == b"B" and b.read_bytes() == b"A"


def test_conflicts_detected(tmp_path):
    a = write(tmp_path / "a1.txt", b"1")
    b = write(tmp_path / "a2.txt", b"2")
    with pytest.raises(RenameConflict):  # a1 -> a2, but a2 is not moving away
        plan_renames([a, b], RenameOptions(find="1", replace="2"))
    with pytest.raises(RenameConflict):  # both map to the same name
        plan_renames([a, b], RenameOptions(template="same{ext}"))


def test_existing_target_not_overwritten(tmp_path):
    a = write(tmp_path / "a.txt", b"1")
    write(tmp_path / "b.txt", b"2")
    with pytest.raises(RenameConflict):
        plan_renames([a], RenameOptions(find="a", replace="b"))


def test_noop_is_usage_error(tmp_path):
    with pytest.raises(UsageError):
        plan_renames([tmp_path / "x"], RenameOptions())


def test_cli_dupes_delete_and_rename(tmp_path, capsys):
    write(tmp_path / "a.txt", b"same")
    write(tmp_path / "b.txt", b"same")
    assert main(["dupes", str(tmp_path), "--delete", "--yes"]) == 0
    assert len(list(tmp_path.glob("*.txt"))) == 1
    assert main(["rename", str(tmp_path), "--prefix", "x_", "--dry-run"]) == 0
    assert main(["rename", str(tmp_path), "--prefix", "x_", "-y"]) == 0
    assert any(p.name.startswith("x_") for p in tmp_path.iterdir())
    assert main(["rename", str(tmp_path)]) == 2
