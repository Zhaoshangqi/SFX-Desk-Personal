import sys

import pytest

from scripts import benchmark_window_ingestion


@pytest.mark.parametrize('counts', ['0,2', '17,2', '2'])
def test_rejects_invalid_thread_counts_before_creating_test_data(monkeypatch, counts):
    monkeypatch.setattr(sys, 'argv', ['benchmark', '--workers', '16,16', '--intra-threads', counts])
    with pytest.raises(AssertionError):
        benchmark_window_ingestion.main()
