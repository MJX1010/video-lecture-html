from pathlib import Path

from vlh.util.dedupe import find_duplicate_videos


def test_dedupe_same_size(tmp_path: Path):
    a = tmp_path / "a.mp4"
    b = tmp_path / "b.mp4"
    c = tmp_path / "c.mp4"
    a.write_bytes(b"12345")
    b.write_bytes(b"12345")
    c.write_bytes(b"different-size-payload")
    unique, skipped = find_duplicate_videos([a, b, c])
    assert len(unique) == 2
    assert len(skipped) == 1
    assert skipped[0][0].name == "b.mp4"


def test_equal_size_does_not_hide_a_different_lecture(tmp_path: Path):
    first = tmp_path / "【讲座】A.mp4"
    second = tmp_path / "b.mp4"
    copy = tmp_path / "c.mp4"
    other_copy = tmp_path / "a.mp4"
    first.write_bytes(b"12345")
    second.write_bytes(b"12346")
    copy.write_bytes(second.read_bytes())
    other_copy.write_bytes(first.read_bytes())
    unique, skipped = find_duplicate_videos([copy, second, other_copy, first])
    assert unique == [first, second]
    assert skipped == [(other_copy, first), (copy, second)]


def test_keep_empty_and_missing_files_for_normal_error_reporting(tmp_path: Path):
    a, b, gone = [tmp_path / name for name in ("a.mp4", "b.mp4", "c.mp4")]
    a.touch()
    b.touch()
    assert find_duplicate_videos([b, a, gone]) == ([a, b, gone], [])
