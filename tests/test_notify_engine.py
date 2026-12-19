from app.db import Instance
from app.issues import FailedGroup
from app.notify.engine import IssueState, current_issues, evaluate
from app.notify.types import default_settings
from app.state import InstanceState

H = 3600


def inst(i=1, name="Bongo"):
    return Instance(id=i, name=name, base_url="http://x", api_key="k")


def online(**kw):
    kw.setdefault("first_sync_done", True)
    kw.setdefault("config", {"folders": [{"id": "audio", "label": "Audio"}]})
    return InstanceState(online=True, **kw)


def issues_of(states, instances=None):
    instances = instances or [inst()]
    return current_issues(instances, states)


def run(now, states, st, settings=None, log=None, seeded=True, instances=None):
    issues, down = issues_of(states, instances)
    ids = {i.id for i in (instances or [inst()])}
    return evaluate(now, issues, down, st, settings or default_settings(), log or [],
                    ids if seeded else set(), set() if seeded else ids)


def failing(n=812):
    return online(failed_items={"audio": [FailedGroup("insufficient space in folder", n, ["a"])]})


def test_seed_first_run_silent():
    notes, st, _ = run(0, {1: failing()}, {}, seeded=False)
    assert notes == [] and len(st) == 1
    s = next(iter(st.values()))
    assert s.notified_at is not None and s.sent_channels == ["ui"]
    notes, st, _ = run(10, {1: online()}, st)
    assert notes == []
    notes, st, _ = run(310, {1: online()}, st)
    assert [n.resolved for n in notes] == [True]


def test_restart_no_change_silent():
    _, st, log = run(0, {1: failing()}, {})
    notes, st2, log = run(5, {1: failing()}, st, log=log)
    assert notes == []
    notes, st3, _ = run(100, {1: failing()}, st2, log=log)
    assert notes == []


def test_delay_then_send():
    s = default_settings()
    s.delay_s["folder_failed_items"] = 60
    notes, st, log = run(0, {1: failing()}, {}, s)
    assert notes == []
    notes, st, log = run(59, {1: failing()}, st, s, log)
    assert notes == []
    notes, st, log = run(60, {1: failing()}, st, s, log)
    assert len(notes) == 1 and notes[0].channels == ["ui"] and not notes[0].resolved
    assert notes[0].title == "Audio: 812 items failing"
    assert notes[0].text == "Bongo · insufficient space in folder"
    assert notes[0].severity == "error" and notes[0].folder_label == "Audio"


def test_clear_before_delay_sends_nothing_and_resets():
    s = default_settings()
    s.delay_s["folder_failed_items"] = 60
    _, st, log = run(0, {1: failing()}, {}, s)
    notes, st, log = run(30, {1: online()}, st, s, log)
    assert notes == [] and st == {}
    _, st, log = run(40, {1: failing()}, st, s, log)
    assert st[next(iter(st))].first_seen == 40
    notes, st, log = run(90, {1: failing()}, st, s, log)
    assert notes == []
    notes, st, log = run(100, {1: failing()}, st, s, log)
    assert len(notes) == 1


def test_resolved_only_if_sent_same_channels():
    notes, st, log = run(0, {1: failing()}, {})
    assert len(notes) == 1
    s = default_settings()
    s.enabled["folder_failed_items"] = set()
    notes, st, log = run(10, {1: online()}, st, s, log)
    assert notes == []
    notes, st, log = run(310, {1: online()}, st, s, log)
    assert len(notes) == 1 and notes[0].resolved and notes[0].channels == ["ui"]
    assert notes[0].title == "Resolved: Audio: 812 items failing"
    s.enabled["folder_failed_items"] = {"ui"}
    s.delay_s["folder_failed_items"] = 60
    _, st, log = run(20, {1: failing()}, {}, s)
    notes, st, log = run(30, {1: online()}, st, s, log)
    assert notes == []


def test_reminder_interval():
    s = default_settings()
    notes, st, log = run(0, {1: failing()}, {}, s)
    notes, st, log = run(86399, {1: failing()}, st, s, log)
    assert notes == []
    notes, st, log = run(86400, {1: failing()}, st, s, log)
    assert len(notes) == 1 and notes[0].reminder
    notes, st, log = run(86400 + 86399, {1: failing()}, st, s, log)
    assert notes == []
    notes, st, log = run(2 * 86400, {1: failing()}, st, s, log)
    assert len(notes) == 1 and notes[0].reminder


def pend(n):
    return online(pending_devices={f"D{i}": {"name": f"dev{i}"} for i in range(n)})


def test_cap_rolling_hour_and_single_summary():
    s = default_settings()
    s.hourly_cap["pending_request"] = 3
    notes, st, log = run(0, {1: pend(5)}, {}, s)
    assert len([n for n in notes if n.type == "pending_request"]) == 3
    sup = [n for n in notes if n.type == "suppressed"]
    assert len(sup) == 1 and sup[0].severity == "info" and sup[0].channels == ["ui"]
    assert "2 more" in sup[0].title + sup[0].text and "pending_request" in sup[0].title + sup[0].text
    notes, st, log = run(60, {1: pend(6)}, st, s, log)
    assert notes == []


def test_suppressed_resent_when_window_frees():
    s = default_settings()
    s.hourly_cap["pending_request"] = 3
    _, st, log = run(0, {1: pend(5)}, {}, s)
    assert len([x for x in st.values() if x.notified_at is not None]) == 3
    notes, st, log = run(H - 1, {1: pend(5)}, st, s, log)
    assert notes == []
    notes, st, log = run(H + 1, {1: pend(5)}, st, s, log)
    assert len([n for n in notes if n.type == "pending_request"]) == 2
    assert not [n for n in notes if n.type == "suppressed"]
    assert len([x for x in st.values() if x.notified_at is not None]) == 5


def test_instance_down_freezes_others_then_resolves_on_return():
    s = default_settings()
    s.delay_s["instance_unreachable"] = 900
    _, st, log = run(0, {1: failing()}, {}, s)
    down = {1: InstanceState(online=False, first_sync_done=True, error="refused")}
    notes, st, log = run(10, down, st, s, log)
    assert notes == []
    assert any(k.startswith("folder_failed_items") for k in st)
    notes, st, log = run(909, down, st, s, log)
    assert notes == []
    notes, st, log = run(910, down, st, s, log)
    assert [n.type for n in notes] == ["instance_unreachable"]
    notes, st, log = run(1000, {1: online()}, st, s, log)
    assert notes == []
    notes, st, log = run(1300, {1: online()}, st, s, log)
    assert sorted(n.type for n in notes) == ["folder_failed_items", "instance_unreachable"]
    assert all(n.resolved for n in notes)


def test_unreachable_default_delay_900s():
    down = {1: InstanceState(online=False, first_sync_done=True)}
    notes, st, log = run(0, down, {})
    notes, st, log = run(899, down, st, None, log)
    assert notes == []
    notes, st, log = run(900, down, st, None, log)
    assert len(notes) == 1 and notes[0].key == "instance_unreachable:1"
    issues, downs = issues_of(down)
    assert downs == {1} and list(issues) == ["instance_unreachable:1"]


def test_failed_items_one_per_folder_reason_counts_ignored():
    notes, st, log = run(0, {1: failing(812)}, {})
    assert len(notes) == 1
    notes, st, log = run(30, {1: failing(900)}, st, None, log)
    assert notes == []
    st_ = {1: online(failed_items={"audio": [FailedGroup("r1", 1, []), FailedGroup("r2", 1, [])]})}
    assert len(issues_of(st_)[0]) == 2


def test_pending_per_request():
    s1 = online(
        pending_devices={"D1": {"name": "x"}},
        pending_folders={"f1": {"offeredBy": {"D1": {"label": "F"}, "D2": {"label": "F"}}}},
    )
    issues, _ = issues_of({1: s1})
    assert sorted(issues) == [
        "pending_request:1:device:D1",
        "pending_request:1:folder:f1:D1",
        "pending_request:1:folder:f1:D2",
    ]
    assert all(i.severity == "warning" for i in issues.values())


def test_discovery_off_by_default():
    s = online(discovery_errors={"srv1": "e"}, listener_errors={"tcp://:22000": "bind"}, discovery_total=2)
    issues, _ = issues_of({1: s})
    assert sorted(issues) == ["discovery_listener:1:discovery:srv1", "discovery_listener:1:listener:tcp://:22000"]
    notes, st, log = run(0, {1: s}, {})
    assert notes == [] and len(st) == 2


def test_disabled_type_tracked_enable_later_no_backfill():
    s = default_settings()
    s.enabled["folder_failed_items"] = set()
    notes, st, log = run(0, {1: failing()}, {}, s)
    assert notes == [] and len(st) == 1
    s.enabled["folder_failed_items"] = {"ui"}
    notes, st, log = run(10, {1: failing()}, st, s, log)
    assert notes == []
    notes, st, log = run(86400 * 3, {1: failing()}, st, s, log)
    assert notes == []
    notes, st, log = run(86400 * 3 + 1, {1: online()}, st, s, log)
    assert notes == []


def test_settings_change_applies_next_tick():
    s = default_settings()
    s.delay_s["folder_failed_items"] = 600
    notes, st, log = run(0, {1: failing()}, {}, s)
    assert notes == []
    s.delay_s["folder_failed_items"] = 0
    notes, st, log = run(30, {1: failing()}, st, s, log)
    assert len(notes) == 1
    assert isinstance(st[notes[0].key], IssueState)


def test_unsynced_instance_not_unreachable_even_with_delay_zero():
    s = default_settings()
    s.delay_s["instance_unreachable"] = 0
    _, st, log = run(0, {1: failing()}, {})
    for states in ({}, {1: InstanceState(online=False)}):
        notes, st2, _ = run(5, states, st, s, log)
        assert notes == [] and st2 == st
    notes, _, _ = run(6, {1: InstanceState(online=False, first_sync_done=True, error="x")}, st, s, log)
    assert [n.type for n in notes] == ["instance_unreachable"]


def test_unseeded_instance_silent_then_new_reason_notifies():
    a, b = inst(1, "A"), inst(2, "B")
    s = default_settings()
    states = {1: online(), 2: failing()}
    issues, down = current_issues([a, b], states)
    notes, st, log = evaluate(0, issues, down, {}, s, [], {1}, {2})
    assert notes == [] and {v.instance_id for v in st.values()} == {2}
    states[2].failed_items["audio"].append(FailedGroup("other", 1, ["x"]))
    issues, down = current_issues([a, b], states)
    notes, st, log = evaluate(5, issues, down, st, s, log, {1, 2})
    assert len(notes) == 1 and "other" in notes[0].text


def test_unseeded_instance_never_notifies():
    issues, down = current_issues([inst()], {1: failing()})
    notes, st, _ = evaluate(0, issues, down, {}, default_settings(), [], set())
    assert notes == [] and st == {}


def test_reminders_count_toward_cap_and_summary_reappears():
    s = default_settings()
    s.hourly_cap["folder_failed_items"] = 1
    s.reminder_s["folder_failed_items"] = 100
    insts = [inst(1, "A"), inst(2, "B")]
    states = {1: failing(), 2: failing()}
    _, st, log = run(0, states, {}, s, instances=insts, seeded=False)
    notes, st, log = run(100, states, st, s, log, instances=insts)
    assert [(n.reminder, n.type) for n in notes] == [(True, "folder_failed_items"), (False, "suppressed")]
    notes, st, log = run(150, states, st, s, log, instances=insts)
    assert notes == []
    notes, st, log = run(3700, states, st, s, log, instances=insts)
    assert [n.type for n in notes] == ["folder_failed_items", "suppressed"]


def test_resolve_holddown_sends_after_5min():
    _, st, log = run(0, {1: failing()}, {})
    notes, st, log = run(10, {1: online()}, st, log=log)
    assert notes == [] and len(st) == 1 and next(iter(st.values())).cleared_at == 10
    notes, st, log = run(309, {1: online()}, st, log=log)
    assert notes == []
    notes, st, log = run(310, {1: online()}, st, log=log)
    assert [n.resolved for n in notes] == [True] and st == {}


def test_flap_within_holddown_no_resolved_no_appear():
    _, st, log = run(0, {1: failing()}, {})
    _, st, log = run(10, {1: online()}, st, log=log)
    notes, st, log = run(100, {1: failing()}, st, log=log)
    assert notes == [] and next(iter(st.values())).cleared_at is None
    notes, st, log = run(1000, {1: failing()}, st, log=log)
    assert notes == []


def test_unsent_issue_clear_still_dropped():
    s = default_settings()
    s.delay_s["folder_failed_items"] = 60
    _, st, log = run(0, {1: failing()}, {}, s)
    notes, st, _ = run(30, {1: online()}, st, s, log)
    assert notes == [] and st == {}


def test_resolved_carries_issue_duration():
    notes, st, log = run(0, {1: failing()}, {})
    assert notes[0].duration_s is None
    notes, st, log = run(7200, {1: online()}, st, None, log)
    assert notes == []
    notes, st, log = run(7500, {1: online()}, st, None, log)
    assert notes[0].resolved and notes[0].duration_s == 7200
