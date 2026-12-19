from app.stats.series import downsample, gauge, rate, split_gaps
from app.stats.store import Sample
from app.stats.svg import sparkline


def S(t, inb=None, rss=None):
    return Sample(float(t), rss, inb, None, None, None)


def test_gauge_skips_none():
    assert gauge([S(0, rss=1), S(300), S(600, rss=3)], "rss_mib") == [(0.0, 1), (600.0, 3)]


def test_rate_basic():
    assert rate([S(0, 0), S(300, 3000)], "in_bytes") == [(300.0, 10.0)]


def test_rate_counter_reset_skipped():
    assert rate([S(0, 5000), S(300, 100), S(600, 400)], "in_bytes") == [(600.0, 1.0)]


def test_downsample_hourly():
    pts = [(float(i * 300), float(i)) for i in range(12)]
    assert downsample(pts, 3600) == [(0.0, 5.5)]


def test_split_gaps():
    pts = [(t, 1.0) for t in (0.0, 300.0, 600.0, 2400.0, 2700.0)]
    assert [len(s) for s in split_gaps(pts, 600)] == [3, 2]


def test_split_gaps_empty():
    assert split_gaps([], 600) == []


def test_sparkline_flat_series():
    out = str(sparkline([[(0.0, 0.0), (300.0, 0.0)]], 0, 300, fmt=str, label="x"))
    assert "<polyline" in out and "nan" not in out and "inf" not in out


def test_sparkline_segments():
    out = str(sparkline([[(0.0, 1.0), (1.0, 2.0)], [(5.0, 1.0), (6.0, 3.0)]], 0, 6, fmt=str, label="x"))
    assert out.count("<polyline") == 2 and 'role="img"' in out


def test_sparkline_escapes_label():
    assert "<b>" not in str(sparkline([[(0.0, 1.0)]], 0, 1, fmt=str, label="<b>"))
