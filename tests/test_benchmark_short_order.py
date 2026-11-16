import pytest

from scripts import benchmark_window_ingestion as module


def test_short_order_is_stable_and_does_not_change_rows():
    rows = [dict(id=4, path='d', duration_ms=20000, size_bytes=10),
            dict(id=3, path='c', duration_ms=10000, size_bytes=16 * 1024 * 1024),
            dict(id=2, path='b', duration_ms=1000, size_bytes=17 * 1024 * 1024),
            dict(id=1, path='a', duration_ms=5, size_bytes=10)]
    original = [dict(row) for row in rows]
    module.order_pending_rows(rows, 'short')
    assert [row['id'] for row in rows] == [1, 3, 2, 4]
    assert sorted(rows, key=lambda row: row['id']) == sorted(original, key=lambda row: row['id'])


@pytest.mark.parametrize('order,expected', [('id', [1, 2]), ('path', [2, 1])])
def test_existing_orders_remain_unchanged(order, expected):
    rows = [dict(id=1, path='z'), dict(id=2, path='a')]
    module.order_pending_rows(rows, order)
    assert [row['id'] for row in rows] == expected


def test_invalid_order_is_rejected():
    with pytest.raises(ValueError):
        module.order_pending_rows([], 'invalid')
