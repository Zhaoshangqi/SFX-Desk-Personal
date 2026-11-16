import json
from pathlib import Path
import subprocess
import sys
import uuid

from benchmark_scalable_service import source_hashes


def main():
    root = Path(__file__).resolve().parents[1]
    group = root / '.cache/scalable-service-current-repeat-20260922/current'
    output = group / ('progressive-v14-acceptance-' + uuid.uuid4().hex[:8])
    output.mkdir(exist_ok=False)
    hashes = source_hashes()
    results = []
    for iteration in range(2):
        for query in range(2):
            original = group / f'query-{query}-cold-0-optimized.config.json'
            config = json.loads(original.read_text(encoding='utf8'))
            config.update(sourceHashes=hashes, fusionReady=True, rounds=1, progressive=True)
            target = output / f'process-{iteration}-query-{query}'
            config['result'] = str(target.with_suffix('.result.json'))
            config_path = target.with_suffix('.config.json')
            config_path.write_text(json.dumps(config), encoding='utf8')
            with target.with_suffix('.log').open('wb') as log:
                subprocess.run([sys.executable, '-B', str(root / 'scripts/benchmark_scalable_service.py'),
                                '--worker', str(config_path)], stdout=log, stderr=subprocess.STDOUT,
                               check=True, timeout=300)
            result = json.loads(Path(config['result']).read_text(encoding='utf8'))
            results.append(result)
            print(config['query'], [round(sample['searchWallMs'], 2) for sample in result['samples']], flush=True)
    assert hashes == source_hashes()
    report = output / 'report.json'
    report.write_text(json.dumps(dict(
        boundary='Retained isolated restart caches; four fresh service processes; eight full saved-oracle '
                 'byte-parity searches and history drains with finalizing preview. No ANN startup, model, '
                 'translation, UI, cold OS, or production. Not a paired latency comparison.',
        sourceHashes=hashes, trials=results), indent=2), encoding='utf8')
    print(report, flush=True)


if __name__ == '__main__':
    main()
