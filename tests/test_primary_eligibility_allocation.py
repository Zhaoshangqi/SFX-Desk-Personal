import sys

import pytest

from sfx_model_kit import primary_eligibility_cache as module
from test_catalog_status import add_file
from test_primary_eligibility_persistence import catalog, eligible


@pytest.mark.parametrize("persisted", [False, True])
def test_each_admitted_flag_allocates_one_entry_without_sizing_probes(catalog, monkeypatch, persisted):
    database, _ = catalog
    if persisted:
        assert eligible(module.PrimaryEligibilityCache(database), database) == {2, 4, 6, 8}
    cache = module.PrimaryEligibilityCache(database)
    allocations = []
    original = module._Entry.__init__

    def observed(entry, revision, eligible, charge):
        allocations.append(charge)
        original(entry, revision, eligible, charge)

    monkeypatch.setattr(module._Entry, "__init__", observed)
    assert eligible(cache, database) == {2, 4, 6, 8}
    assert cache.retained_rows == 8
    assert len(allocations) == cache.retained_rows
    assert all(charge > 0 for charge in allocations)
    assert cache.statistics["metadataRows"] == (0 if persisted else 8)
    assert cache.statistics["revisionRows"] == 8


@pytest.mark.parametrize("persisted", [False, True])
def test_entry_charges_preserve_runtime_sizes_across_sqlite_id_widths(catalog, persisted):
    database, writer = catalog
    file_ids = [1, (1 << 30) - 1, 1 << 30, 1 << 60, (1 << 63) - 1]
    for file_id in file_ids[1:]:
        add_file(writer, file_id)
    writer.commit()
    if persisted:
        eligible(module.PrimaryEligibilityCache(database), database, file_ids)
    cache = module.PrimaryEligibilityCache(database)
    assert eligible(cache, database, file_ids) == set(file_ids[1:])
    for file_id, entry in cache._entries.items():
        expected = sum(sys.getsizeof(value) for value in (
            file_id, entry.revision, entry.eligible, 0, module._Entry(entry.revision, entry.eligible, 0),
        ))
        assert entry.charge == expected
    assert cache._payload_bytes == sum(entry.charge for entry in cache._entries.values())
    assert cache.retained_bytes <= cache.max_bytes
