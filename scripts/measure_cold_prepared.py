import time

STARTED = time.perf_counter()

import argparse
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
import subprocess
import sys
import uuid


def child(arguments):
    import onnxruntime as ort
    from sfx_model_kit import native_cpu_session
    from benchmark_scalable_service import isolated_sqlite
    from sfx_model_kit.desktop_service import DesktopService
    root = Path(__file__).resolve().parents[1]
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    models = root / 'portable-candidates/prepared-cold-20260923-v25/SFX Desk Personal/resources/models'
    identity = uuid.uuid4().hex
    loaded = []
    model_loads = []
    original = ort.InferenceSession
    original_native = native_cpu_session.NativeCpuSession
    if arguments.mode == 'spin-off':
        header = (root / '.cache/onnxruntime_c_api_1_23_2.h').read_text(encoding='utf8')
        header = re.sub(r'/\*.*?\*/|//[^\n]*', '', header, flags=re.S)
        body = header.split('struct OrtApi {', 1)[1].split('\n};', 1)[0]
        names = [match[1] or match[2] or 'Release' + match[3] for match in re.finditer(
            r'ORT_API2_STATUS\(\s*(\w+)|ORT_API_CALL\s*\*\s*(\w+)|ORT_CLASS_RELEASE\(\s*(\w+)', body)]
        native_cpu_session.SPECS['AddSessionConfigEntry'] = (names.index('AddSessionConfigEntry'), native_cpu_session.POINTER,
            (native_cpu_session.POINTER, native_cpu_session.TEXT, native_cpu_session.TEXT))
        class NoSpinSession(original_native):
            def _call(self, name, *values):
                if name == 'CreateSession':
                    super()._call('AddSessionConfigEntry', values[2], b'session.intra_op.allow_spinning', b'0')
                    super()._call('AddSessionConfigEntry', values[2], b'session.inter_op.allow_spinning', b'0')
                return super()._call(name, *values)
        native_factory = NoSpinSession
    else:
        native_factory = original_native
    if arguments.mode == 'owned-buffer':
        native_factory = lambda path, options, **unused: original_native(path, options, mapped=True)
    if arguments.mode == 'owned-baseline':
        native_factory = lambda path, options, **unused: original_native(path, options, mapped=False)
    def observed_native(path, options, **kwargs):
        started = time.perf_counter()
        session = native_factory(path, options, **kwargs)
        loaded.append(str(path))
        model_loads.append(dict(path=str(path), elapsedMs=(time.perf_counter() - started) * 1000))
        return session
    native_cpu_session.NativeCpuSession = observed_native
    def observed(path, *args, **kwargs):
        session = original(path, *args, **kwargs)
        loaded.append(str(path))
        return session
    ort.InferenceSession = observed
    with isolated_sqlite(data):
        service = DesktopService(data, models)
        original_connect = sqlite3.connect
        if arguments.mode == 'mapped-catalog':
            def mapped_connect(target, *args, **kwargs):
                connection = original_connect(target, *args, **kwargs)
                if str(target).endswith('app.sqlite3?mode=ro'):
                    connection.execute('PRAGMA mmap_size=2147483648')
                return connection
            sqlite3.connect = mapped_connect
        try:
            receipt_reads = []
            original_receipt = service.history.receipt
            def observed_receipt(receipt_id):
                receipt_reads.append(receipt_id)
                if arguments.receipt_delay_ms:
                    time.sleep(arguments.receipt_delay_ms / 1000)
                return original_receipt(receipt_id)
            service.history.receipt = observed_receipt
            if arguments.mode == 'receipt-baseline':
                original_page = service._search_page
                def refresh_page(*args, **kwargs):
                    kwargs['refresh_history'] = True
                    return original_page(*args, **kwargs)
                service._search_page = refresh_page
            service.translation_restart.path = data / 'cache' / (identity + '-translation.sqlite3')
            runtime = service.models()
            runtime._text_restart._cache.path = data / 'cache' / (identity + '-text.sqlite3')
            if arguments.mode == 'original':
                service.translation_restart.write_queue = None
                runtime._text_restart._cache.write_queue = None
            if arguments.mode == 'serial':
                service.text_preparation.start = lambda: None
            if arguments.mode == 'scope-baseline':
                service.scope_cache.restart = None
            if arguments.mode == 'vector-baseline':
                service.vector_preparation.start = lambda: None
            ready_ms = None
            if arguments.mode in ('records-baseline', 'records-cache'):
                os.environ['SFX_PREPARE_MATERIAL_RECORDS'] = '1'
                if arguments.mode == 'records-baseline':
                    service.material_records.prepare = lambda *args, **kwargs: False
                service.start_search_warmup()
                deadline = time.monotonic() + 120
                while service.search_warmup.status()['state'] != 'ready':
                    state = service.search_warmup.status()
                    if state['state'] in ('partial', 'cancelled', 'closed') or time.monotonic() > deadline:
                        raise RuntimeError(str(state))
                    time.sleep(.02)
                ready_ms = (time.perf_counter() - STARTED) * 1000
            query_started = time.perf_counter()
            result = service.search(arguments.query, retrieval_policy=dict(version=1, mode='focused'), limit=200)
            query_ms = (time.perf_counter() - query_started) * 1000
            elapsed = (time.perf_counter() - STARTED) * 1000
            assert result['totalIsExact'] and not result['approximate']
            report = dict(mode=arguments.mode, query=arguments.query, processToResultMs=elapsed,
                          performance=result['performance'], total=result['total'], loaded=loaded, modelLoads=model_loads,
                          receiptReads=len(receipt_reads), injectedReceiptDelayMs=arguments.receipt_delay_ms,
                          readyMs=ready_ms, queryMs=query_ms, materialRows=service.material_records.retained_rows,
                          materialBytes=service.material_records.retained_bytes,
                          digest=hashlib.sha256(service.search_sessions.get(result['sessionId']).rows.tobytes()).hexdigest())
        finally:
            service.close()
            sqlite3.connect = original_connect
            ort.InferenceSession = original
            native_cpu_session.NativeCpuSession = original_native
    if arguments.mode != 'original':
        assert len(loaded) == 3 and all(path.endswith('.prepared.ort') for path in loaded), loaded
    Path(arguments.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=('original', 'prepared', 'serial', 'parallel', 'native', 'scope-baseline', 'scope-restart', 'spin-baseline', 'spin-off', 'vector-baseline', 'vector-overlap', 'mapped-baseline', 'mapped-catalog', 'owned-baseline', 'owned-buffer', 'receipt-baseline', 'receipt-reuse', 'records-baseline', 'records-cache'))
    parser.add_argument('--compare-records', action='store_true')
    parser.add_argument('--compare-parallel', action='store_true')
    parser.add_argument('--compare-native', action='store_true')
    parser.add_argument('--compare-scope', action='store_true')
    parser.add_argument('--compare-spin', action='store_true')
    parser.add_argument('--compare-vector', action='store_true')
    parser.add_argument('--compare-mmap', action='store_true')
    parser.add_argument('--compare-owned-buffer', action='store_true')
    parser.add_argument('--compare-receipt', action='store_true')
    parser.add_argument('--receipt-delay-ms', type=float, default=0)
    parser.add_argument('--query')
    parser.add_argument('--output')
    arguments = parser.parse_args()
    if not 0 <= arguments.receipt_delay_ms <= 5000:
        parser.error('receipt-delay-ms must be between 0 and 5000')
    if arguments.mode:
        child(arguments)
        return
    root = Path(__file__).resolve().parents[1]
    directory = root / '.cache' / ('cold-prepared-' + uuid.uuid4().hex[:8])
    directory.mkdir()
    report = dict(boundary='Fresh process and empty query caches for every sample. No model warmup. Existing catalog, vector and OS file caches retained. Process-to-backend-result, not native GUI render.', samples=[])
    modes = ('serial', 'parallel') if arguments.compare_parallel else ('original', 'prepared')
    if arguments.compare_native:
        modes = ('serial', 'native')
    if arguments.compare_scope:
        modes = ('scope-baseline', 'scope-restart')
    if arguments.compare_spin:
        modes = ('spin-baseline', 'spin-off')
    if arguments.compare_vector:
        modes = ('vector-baseline', 'vector-overlap')
    if arguments.compare_mmap:
        modes = ('mapped-baseline', 'mapped-catalog')
    if arguments.compare_owned_buffer:
        modes = ('owned-baseline', 'owned-buffer')
    if arguments.compare_receipt:
        modes = ('receipt-baseline', 'receipt-reuse')
    if arguments.compare_records:
        modes = ('records-baseline', 'records-cache')
        report['boundary'] = 'Fresh source worker and empty query caches; wait for complete warmup, then first unseen query. Startup readiness and query timing separated. Real isolated catalog; OS caches retained; no native UI.'
    for position, query in enumerate(('枪械', '森林里的鸟叫', '金属碰撞', '雨滴打在金属屋顶上')):
        sample = dict(query=query)
        for mode in (modes if position % 2 == 0 else modes[::-1]):
            target = directory / f'{position}-{mode}.json'
            environment = dict(os.environ, SFX_DISABLE_PREPARED_MODELS='1' if mode == 'original' else '0', SFX_NATIVE_CPU_SESSION='1' if mode in ('native', 'scope-baseline', 'scope-restart', 'spin-baseline', 'spin-off', 'vector-baseline', 'vector-overlap', 'mapped-baseline', 'mapped-catalog', 'owned-baseline', 'owned-buffer', 'receipt-baseline', 'receipt-reuse') else '0')
            if arguments.compare_records:
                environment.update(SFX_NATIVE_CPU_SESSION='1', SFX_DISABLE_SEARCH_WARMUP='0', SFX_NATIVE_MAPPED_MODELS='0')
            subprocess.run([sys.executable, __file__, '--mode', mode, '--query', query, '--output', str(target), '--receipt-delay-ms', str(arguments.receipt_delay_ms)], env=environment, check=True)
            sample[mode] = json.loads(target.read_text(encoding='utf8'))
        assert sample[modes[0]]['digest'] == sample[modes[1]]['digest']
        report['samples'].append(sample)
        (directory / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        print(query, sample[modes[0]]['processToResultMs'], sample[modes[1]]['processToResultMs'], flush=True)
    print(directory / 'report.json', flush=True)


if __name__ == '__main__':
    main()
