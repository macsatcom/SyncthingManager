from types import SimpleNamespace

from app.wizard import suggest_path


def test_suggest_path_prefers_base_folder_then_defaults():
    i = SimpleNamespace(base_folder="/srv/st/")
    assert suggest_path(i, {"path": "~"}, "Docs") == "/srv/st/Docs"
    j = SimpleNamespace(base_folder=None)
    assert suggest_path(j, {"path": "~"}, "Docs") == "~/Docs"
    assert suggest_path(j, {"path": "/d/"}, "Docs") == "/d/Docs"
    assert suggest_path(j, {}, "Docs") == "Docs"
    assert suggest_path(j, {"path": "/d"}, "") == "/d"
