from halleval.cache import Cache


def test_cache_computes_once_and_replays(tmp_path):
    cache, calls = Cache(tmp_path), []

    def fn():
        calls.append(1)
        return {"v": 42}

    assert cache.get_or_compute("k1", fn) == {"v": 42}
    assert cache.get_or_compute("k1", fn) == {"v": 42}
    assert len(calls) == 1


def test_distinct_keys_do_not_collide(tmp_path):
    cache = Cache(tmp_path)
    assert cache.get_or_compute("a", lambda: 1) == 1
    assert cache.get_or_compute("b", lambda: 2) == 2
