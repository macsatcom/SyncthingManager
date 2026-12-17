from app.db import Instance
from app.issues import FailedGroup, collect_issues, count_issues, group_failed_items, normalise_reason
from app.state import InstanceState

A = 'syncing: insufficient space in folder "Audio" (rfntn-rrsto) (/backup/Audio): current 1.00 % < required 1 %'
B = 'syncing: insufficient space in folder "VPS Docker Backup" (2ugcv-rsskg) (/backup/vps-docker-backup): current 0.99 % < required 1 %'


def inst():
    return Instance(id=1, name="a", base_url="http://x", api_key="k")


def test_normalise_reason_strips_paths_and_numbers():
    assert normalise_reason(A) == normalise_reason(B) == "syncing: insufficient space in folder"


def test_group_failed_items_counts_and_5_samples():
    errs = [{"path": f"p{i}", "error": A} for i in range(7)] + [{"path": "x", "error": "other"}]
    gs = group_failed_items(errs)
    assert gs[0].count == 7 and len(gs[0].samples) == 5 and gs[0].samples[0] == "p0"
    assert gs[1] == FailedGroup("other", 1, ["x"])


def test_null_errors_is_empty():
    assert group_failed_items(None) == []


def test_offline_instance_only_unreachable_issue():
    s = InstanceState(online=False, error="unreachable: down", system_errors=[{"when": "t", "message": "m"}],
                      restart_required=True, failed_items={"f": [FailedGroup("r", 2, [])]})
    issues = collect_issues([inst()], {1: s})
    assert len(issues) == 1 and issues[0].kind == "unreachable" and issues[0].severity == "error"
    assert "down" in issues[0].detail


def test_issue_kinds_and_severities():
    s = InstanceState(
        online=True,
        config={"folders": [{"id": "f", "label": "F"}], "gui": {"user": ""}},
        system_errors=[{"when": "t", "message": "boom"}],
        folder_status={"f": {"state": "error", "error": "no marker"}},
        failed_items={"f": [FailedGroup("r", 5000, ["a"])]},
        listener_errors={"tcp://:22000": "bind"},
        discovery_errors={"global": "nope"}, discovery_total=3,
        restart_required=True, pending_devices={"D": {}}, pending_folders={"x": {}},
        gui_no_password=True,
    )
    by = {i.kind: i for i in collect_issues([inst()], {1: s})}
    assert by["system_error"].severity == "error"
    assert by["folder_error"].severity == "error" and by["folder_error"].folder_id == "f"
    assert by["failed_items"].severity == "error" and by["failed_items"].count == 5000
    for k in ("listener", "discovery", "restart_required", "pending", "gui_no_password"):
        assert by[k].severity == "warning", k
    assert by["pending"].link == "/pending"
    assert "1/3" in by["discovery"].title
    assert count_issues(list(by.values())) == (3, 5)


def test_removed_folder_failed_items_dropped():
    s = InstanceState(online=True, config={"folders": [{"id": "keep"}]},
                      failed_items={"gone": [FailedGroup("r", 2, [])], "keep": [FailedGroup("r", 1, [])]})
    issues = collect_issues([inst()], {1: s})
    assert [i.folder_id for i in issues if i.kind == "failed_items"] == ["keep"]


def test_bare_paths_group_together():
    errs = [{"path": f"f{i}", "error": f"open /data/x/file{i}.txt: permission denied"} for i in range(50)]
    errs += [{"path": f"g{i}", "error": f"remove /p/q{i}: no such file or directory"} for i in range(5)]
    errs += [{"path": "w", "error": r"open C:\data\x.txt: permission denied"}]
    errs += [{"path": "r", "error": "rename /a/b /c/d: permission denied"}]
    gs = group_failed_items(errs)
    assert len(gs) == 3 or len(gs) == 4
    assert gs[0].count >= 50
    reasons = {g.reason for g in gs}
    assert any("no such file" in r for r in reasons)
    assert not any("/data" in r or "file1" in r for r in reasons)


def test_distinct_retry_reasons_stay_distinct():
    a = normalise_reason("file modified but not rescanned; will try again later")
    b = normalise_reason("peers who had this file went away, or the file has changed while syncing. will retry later")
    assert a != b and a and b
    assert normalise_reason("open /data/a.txt: permission denied") == normalise_reason("open /x/y/b.txt: permission denied")
    assert normalise_reason("open /a: permission denied") != normalise_reason("remove /a: no such file or directory")
