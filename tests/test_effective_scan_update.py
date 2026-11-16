import pytest

from scripts.build_effective_scan_update import qualify_reports, allowed_changes


def test_only_repeatable_complete_packaged_improvement_qualifies():
    report = dict(passed=True, sourceSignaturesUnchanged=True, elapsedReductionPercent=12, order='ABBA',
                  runs=[dict(rawBitParity=True, metadataUcsParity=True, exitCode=0)] * 4)
    assert qualify_reports([report, {**report, 'order': 'BAAB'}])
    with pytest.raises(ValueError):
        qualify_reports([report, report])
    with pytest.raises(ValueError):
        qualify_reports([report, {**report, 'elapsedReductionPercent': -.1}])
    with pytest.raises(ValueError):
        qualify_reports([report, {**report, 'sourceSignaturesUnchanged': False}])


def test_unknown_dependency_changes_require_full_upgrade():
    baseline = {'sfx-worker.exe': 'before', 'sfx-worker.pkg': 'before', '_internal/gpu.dll': 'unchanged'}
    candidate = {**baseline, 'sfx-worker.pkg': 'after'}
    assert allowed_changes(baseline, candidate) == ['sfx-worker.pkg']
    with pytest.raises(ValueError):
        allowed_changes(baseline, {**candidate, '_internal/gpu.dll': 'changed'})
    with pytest.raises(ValueError):
        allowed_changes(baseline, {**candidate, 'new.dll': 'new'})


def test_qualified_baseline_accepts_only_explicit_known_workers():
    from scripts.build_effective_scan_update import qualify_baseline
    assert qualify_baseline('4830a92fcd395ab30d8b8d71f88da41a5a57abee9100bd001bcbaa03c78d0327')
    assert qualify_baseline('0858fd77ad6315c8c3dcba6cfdd4cc53b992c213cd2faa43b4e738c105ec606c')
    with pytest.raises(ValueError, match='baseline'):
        qualify_baseline('unknown')
