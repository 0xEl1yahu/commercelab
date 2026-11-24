from datetime import UTC, datetime

from commercelab.analytics.windows import Window, windows_for

NOW = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)  # 15:00 GMT


def test_today_compares_with_yesterday_at_the_same_time():
    cur, prev = windows_for("today", NOW)
    assert cur == Window(datetime(2026, 11, 24, 0, 0, tzinfo=UTC), NOW)
    assert prev == Window(
        datetime(2026, 11, 23, 0, 0, tzinfo=UTC), datetime(2026, 11, 23, 15, 0, tzinfo=UTC)
    )


def test_30d_starts_29_london_days_ago():
    cur, prev = windows_for("30d", NOW)
    assert cur.start == datetime(2026, 10, 26, 0, 0, tzinfo=UTC)
    assert cur.end == NOW
    assert prev.start == datetime(2026, 9, 25, 23, 0, tzinfo=UTC)  # 26 Sep 00:00 BST
    assert prev.end == datetime(2026, 10, 25, 15, 0, tzinfo=UTC)  # 25 Oct 15:00 London, after the change


def test_window_across_the_clock_change_uses_london_midnight():
    now = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)  # clocks went back on 25 Oct
    cur, prev = windows_for("7d", now)
    assert cur.start == datetime(2026, 10, 20, 23, 0, tzinfo=UTC)  # BST midnight
    assert prev.start == datetime(2026, 10, 13, 23, 0, tzinfo=UTC)
    # 12:00 GMT on the 27th is 12:00 London; 7 days earlier it was 12:00 BST = 11:00Z
    assert prev.end == datetime(2026, 10, 20, 11, 0, tzinfo=UTC)


def test_ytd_starts_on_1_january_london():
    now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    cur, prev = windows_for("ytd", now)
    assert cur.start == datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    assert cur.end == now
    assert prev.end == cur.start
    assert prev.start == cur.start - (now - cur.start)


def test_7d_and_90d_shift_by_their_length():
    cur, prev = windows_for("7d", NOW)
    assert cur.start == datetime(2026, 11, 18, 0, 0, tzinfo=UTC)
    assert prev.start == datetime(2026, 11, 11, 0, 0, tzinfo=UTC)
    cur, prev = windows_for("90d", NOW)
    assert cur.start == datetime(2026, 8, 26, 23, 0, tzinfo=UTC)  # 27 Aug 00:00 BST
    assert prev.start == datetime(2026, 5, 28, 23, 0, tzinfo=UTC)  # 29 May 00:00 BST
