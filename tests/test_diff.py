from app.diff import diff


def test_diff_nested_and_list_whole():
    before = {"a": 1, "n": {"x": 1, "y": {"z": "a"}}, "l": [1, 2], "gone": 1}
    after = {"a": 1, "n": {"x": 2, "y": {"z": "a"}}, "l": [1, 3], "new": True}
    rows = {r["path"]: r for r in diff(before, after)}
    assert rows["n.x"] == {"path": "n.x", "before": 1, "after": 2}
    assert rows["l"] == {"path": "l", "before": [1, 2], "after": [1, 3]}
    assert rows["gone"]["after"] is None and rows["new"]["before"] is None
    assert "a" not in rows and "n.y.z" not in rows
    assert diff(before, before) == []
