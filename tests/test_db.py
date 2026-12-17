from app.db import Instance


def test_add_and_list(store):
    a = store.add(Instance(None, "a", "http://localhost:8384", "k1"))
    assert a.id is not None
    assert a.host_header == "localhost" and a.verify_tls is False
    assert store.get(a.id) == a
    assert store.list() == [a]
    assert store.get(999) is None


def test_update_roundtrip_all_fields(store):
    a = store.add(Instance(None, "a", "http://x", "k"))
    a.name, a.base_url, a.api_key = "b", "https://y:8384", "k2"
    a.host_header, a.verify_tls = "example", True
    a.peer_address, a.base_folder = "tcp://1.2.3.4:22000", "/data/sync"
    store.update(a)
    assert store.get(a.id) == a


def test_delete(store):
    a = store.add(Instance(None, "a", "http://x", "k"))
    store.delete(a.id)
    assert store.list() == []
