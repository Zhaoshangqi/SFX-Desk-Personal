import argparse
from contextlib import ExitStack, contextmanager
import gc
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit import audio
from sfx_model_kit import gpu_components
from sfx_model_kit import runtime as runtime_module
from sfx_model_kit.desktop_store import connect, verify_models
from sfx_model_kit.index_progress import IndexProgress


class BenchmarkAudioPaths:
    def __init__(self, original, audio_encoder):
        self.original = original
        self.audio_encoder = audio_encoder

    def __getattr__(self, name):
        return getattr(self.original, name)


def snapshot(database, library_id=None):
    with connect(database) as connection:
        detail_filter = ' WHERE file_id IN (SELECT id FROM audio_files WHERE library_id=?)' if library_id is not None else ''
        vector_filter = ' AND g.library_id=?' if library_id is not None else ''
        parameters = (library_id,) if library_id is not None else ()
        details = [tuple(row) for row in connection.execute('SELECT file_id,duration_ms,sample_rate,channels,ucs_catid,ucs_confidence,description,keywords,vendor,collection,metadata_json FROM audio_details' + detail_filter + ' ORDER BY file_id', parameters)]
        rows = connection.execute("SELECT r.file_id,g.matrix_path,r.row_index FROM vector_rows r JOIN vector_generations g ON g.id=r.generation_id WHERE g.state='active'" + vector_filter + ' ORDER BY r.file_id', parameters).fetchall()
    vectors = []
    for row in rows:
        with open(row[1], 'rb') as stream:
            stream.seek(row[2] * 512 * 4)
            vectors.append(np.frombuffer(stream.read(512 * 4), dtype='<f4'))
    return details, [row[0] for row in rows], np.asarray(vectors)


def order_pending_rows(rows, order):
    if order == 'id':
        rows.sort(key=lambda row: row['id'])
    elif order == 'path':
        rows.sort(key=lambda row: (row['path'], row['id']))
    elif order == 'short':
        from sfx_model_kit.scan_embedding_groups import ScanEmbeddingGroups
        rows.sort(key=lambda row: (not ScanEmbeddingGroups.eligible(row), row['id']))
    else:
        raise ValueError('Unsupported scan order')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workers', default='1,4,4,1')
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--seed-database', type=Path, help='Read-only populated catalog cloned into each isolated run; remove Epic Stock only from clones')
    parser.add_argument('--pending-plans', help='Comma-separated auto/path lookup comparison; no changes to inference')
    parser.add_argument('--source', type=Path, help='Explicit read-only leaf directory for storage comparison')
    parser.add_argument('--recursive', action='store_true', help='Include subdirectories of an explicit read-only source')
    parser.add_argument('--metadata-workers', help='Comma-separated bounded metadata worker counts (1-16)')
    parser.add_argument('--pipelines', help='Comma-separated legacy, prefetch2 or group4; one worker count applies to all modes')
    parser.add_argument('--short-files', action='store_true', help='Select a real leaf directory containing 40-350 files, all at most 10 seconds')
    parser.add_argument('--orders', help='Comma-separated id/path processing-order experiment')
    parser.add_argument('--mixers', help='Comma-separated legacy/fast mono mixing experiment')
    parser.add_argument('--depths', help='Comma-separated bounded prefetch depths (1-16)')
    parser.add_argument('--groups', help='Comma-separated short-file group limits (1-16)')
    parser.add_argument('--schedules', help='Comma-separated serial/stream scheduling modes, one per run')
    parser.add_argument('--resampling', help='Comma-separated inline/ahead resampling modes, one per run')
    parser.add_argument('--window-pools', help='Comma-separated isolated/reuse executor modes, one per run')
    parser.add_argument('--intra-threads', help='Comma-separated ONNX CPU thread counts (1-16), one per run')
    parser.add_argument('--io-modes', help='Comma-separated normal/bound inference calls, one per run')
    parser.add_argument('--window-schedules', help='Comma-separated batch/rolling window scheduling modes, one per run')
    parser.add_argument('--audio-graphs', help='Comma-separated native/derived isolated audio graphs, one per run')
    parser.add_argument('--derived-audio-graph', type=Path)
    parser.add_argument('--fast-audio-modes', help='Comma-separated original/verified runtime modes, one per run')
    parser.add_argument('--graph-schedules', help='Comma-separated native/serialized/sharded2/sharded4 captured GPU scheduling experiments')
    parser.add_argument('--cuda-streams', help='Comma-separated native/unified audio CUDA stream experiments')
    parser.add_argument('--commit-batches', help='Comma-separated durable vector commit limits, 16/32/64/128')
    parser.add_argument('--group-stat-workers', help='Comma-separated serial1/bounded4 group source validation controls')
    parser.add_argument('--state-readers', help='Comma-separated original0/owned-readonly1 status connection controls')
    parser.add_argument('--embedding-schedules', help='Comma-separated serial/ahead bounded group pipeline experiments')
    options = parser.parse_args()
    modes = [int(value) for value in options.workers.split(',')]
    pending_plans = options.pending_plans.split(',') if options.pending_plans else ['path'] * len(modes)
    assert len(pending_plans) == len(modes) and all(value in ('auto', 'path') for value in pending_plans)
    assert modes and all(1 <= value <= 16 for value in modes)
    pipelines = options.pipelines.split(',') if options.pipelines else ['group4'] * len(modes)
    assert all(mode in ('legacy', 'prefetch2', 'group4') for mode in pipelines)
    if len(modes) == 1:
        modes *= len(pipelines)
    assert len(pipelines) == len(modes)
    embedding_schedules = options.embedding_schedules.split(',') if options.embedding_schedules else ['serial'] * len(modes)
    assert len(embedding_schedules) == len(modes) and all(value in ('serial', 'ahead') for value in embedding_schedules)
    group_stat_workers = [int(value) for value in options.group_stat_workers.split(',')] if options.group_stat_workers else [1] * len(modes)
    assert len(group_stat_workers) == len(modes) and all(value in (1, 4) for value in group_stat_workers)
    state_readers = [int(value) for value in options.state_readers.split(',')] if options.state_readers else [0] * len(modes)
    assert len(state_readers) == len(modes) and all(value in (0, 1) for value in state_readers)
    orders = options.orders.split(',') if options.orders else ['id'] * len(modes)
    assert len(orders) == len(modes) and all(order in ('id', 'path', 'short') for order in orders)
    mixers = options.mixers.split(',') if options.mixers else ['fast'] * len(modes)
    assert len(mixers) == len(modes) and all(mixer in ('legacy', 'fast') for mixer in mixers)
    fast_mixer = audio.mix_audio_mono
    original_resample = audio.resample_audio
    depths = [int(value) for value in options.depths.split(',')] if options.depths else [1 if pipeline == 'legacy' else 2 for pipeline in pipelines]
    assert len(depths) == len(modes) and all(1 <= depth <= 16 for depth in depths)
    groups = [int(value) for value in options.groups.split(',')] if options.groups else modes
    assert len(groups) == len(modes) and all(1 <= group <= 16 for group in groups)
    schedules = options.schedules.split(',') if options.schedules else ['stream' if os.environ.get('SFX_SCAN_PIPELINE', '0') == '1' else 'serial'] * len(modes)
    assert len(schedules) == len(modes) and all(schedule in ('serial', 'stream') for schedule in schedules)
    resampling = options.resampling.split(',') if options.resampling else [{'1': 'ahead', '0': 'inline'}.get(os.environ.get('SFX_SCAN_PREFETCH_RESAMPLE'), 'auto')] * len(modes)
    assert len(resampling) == len(modes) and all(mode in ('inline', 'ahead', 'auto') for mode in resampling)
    pools = options.window_pools.split(',') if options.window_pools else ['isolated'] * len(modes)
    assert len(pools) == len(modes) and all(mode in ('isolated', 'reuse') for mode in pools)
    intra_threads = [int(value) for value in options.intra_threads.split(',')] if options.intra_threads else [2] * len(modes)
    assert len(intra_threads) == len(modes) and all(1 <= count <= 16 for count in intra_threads)
    io_modes = options.io_modes.split(',') if options.io_modes else ['normal'] * len(modes)
    assert len(io_modes) == len(modes) and all(mode in ('normal', 'bound') for mode in io_modes)
    window_schedules = options.window_schedules.split(',') if options.window_schedules else ['batch'] * len(modes)
    assert len(window_schedules) == len(modes) and all(mode in ('batch', 'rolling') for mode in window_schedules)
    audio_graphs = options.audio_graphs.split(',') if options.audio_graphs else ['native'] * len(modes)
    assert len(audio_graphs) == len(modes) and all(mode in ('native', 'derived') for mode in audio_graphs)
    if 'derived' in audio_graphs:
        assert options.derived_audio_graph is not None and options.derived_audio_graph.is_file()
    fast_modes = options.fast_audio_modes.split(',') if options.fast_audio_modes else ['original'] * len(modes)
    assert len(fast_modes) == len(modes) and all(mode in ('original', 'verified') for mode in fast_modes)
    graph_schedules = options.graph_schedules.split(',') if options.graph_schedules else ['native'] * len(modes)
    assert len(graph_schedules) == len(modes) and all(mode in ('native', 'serialized', 'sharded2', 'sharded4') for mode in graph_schedules)
    assert all(mode == 'native' or fast_modes[position] == 'verified' for position, mode in enumerate(graph_schedules))
    cuda_streams = options.cuda_streams.split(',') if options.cuda_streams else ['native'] * len(modes)
    assert len(cuda_streams) == len(modes) and all(mode in ('native', 'unified') for mode in cuda_streams)
    assert all(mode == 'native' or (io_modes[position] == 'normal' and graph_schedules[position] == 'native') for position, mode in enumerate(cuda_streams))
    commit_batches = [int(value) for value in options.commit_batches.split(',')] if options.commit_batches else [16] * len(modes)
    assert len(commit_batches) == len(modes) and all(value in (16, 32, 64, 128) for value in commit_batches)
    metadata_concurrency = [int(value) for value in options.metadata_workers.split(',')] if options.metadata_workers else None
    if metadata_concurrency is not None:
        assert len(metadata_concurrency) == len(modes) and all(1 <= value <= 16 for value in metadata_concurrency)
    assert not options.recursive or options.source is not None
    root = Path('F:/SFX-Scan-Isolated-QA') / ('window-ingestion-' + str(time.time_ns()))
    root.mkdir(parents=True)
    production = Path('F:/SFX-Desk-Personal')
    with sqlite3.connect((production / 'data/app.sqlite3').as_uri() + '?mode=ro', uri=True) as connection:
        assert not connection.execute("SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling') LIMIT 1").fetchone(), 'Pause production scan before GPU benchmark'
        if options.source is not None:
            entries = options.source.rglob('*') if options.recursive else options.source.iterdir()
            candidates = [(str(options.source.resolve()), sum(1 for path in entries if path.is_file() and path.suffix.lower() in indexer.EXTENSIONS))]
        elif options.short_files:
            candidates = connection.execute('SELECT f.parent_path,count(*) FROM audio_files f LEFT JOIN audio_details d ON d.file_id=f.id WHERE f.available=1 GROUP BY f.parent_path HAVING count(*) BETWEEN 40 AND 350 AND max(coalesce(d.duration_ms,1000000000))<=10000 ORDER BY f.parent_path LIMIT 80').fetchall()
        else:
            candidates = connection.execute('SELECT parent_path,count(*) FROM audio_files WHERE available=1 GROUP BY parent_path HAVING count(*) BETWEEN 180 AND 350 ORDER BY parent_path LIMIT 80').fetchall()
    source = None
    for name, count in candidates:
        directory = Path(name)
        if not directory.is_dir():
            continue
        contents = list(directory.rglob('*') if options.recursive else directory.iterdir())
        files = [path for path in contents if path.suffix.lower() in indexer.EXTENSIONS and path.is_file()]
        if (options.recursive or not any(path.is_dir() for path in contents)) and len(files) == count:
            source = directory
            break
    assert source is not None, 'No suitable real leaf directory'
    signatures = [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    report = {'scope': 'Fresh isolated database; actual source directory discovery, metadata, decode, unchanged CLAP, UCS, vector/keyword persistence; excludes process/UI startup and frontend refresh, model hash verification reported separately; OS cache not flushed; overlapping stage durations must not be summed', 'source': str(source), 'files': len(files), 'source_bytes': sum(signature[1] for signature in signatures), 'runs': []}
    if options.seed_database is not None:
        report['scope'] = 'Isolated populated catalog clones from read-only seed; Epic Stock removed only in clones before timing; actual source discovery, metadata, full CLAP, UCS and persistence; excludes clone preparation, process/UI startup and model hash verification; no cache flush; overlapping stage times must not be summed'
        report['seedDatabase'] = str(options.seed_database)
    model_root = production / 'app-library-controls-v31/resources/models'
    started = time.perf_counter()
    hashes = verify_models(model_root)
    report['model_verification_seconds'] = time.perf_counter() - started
    original_runtime = indexer.ClapRuntime
    original_ucs = indexer.UCSModels
    original_executor = runtime_module.ThreadPoolExecutor
    original_run = runtime_module.ort.InferenceSession.run
    expected = snapshot(options.reference) if options.reference else None
    print('SOURCE=' + str(source) + ' FILES=' + str(len(files)), flush=True)
    for position, workers in enumerate(modes):
        pipeline = pipelines[position]
        with sqlite3.connect((production / 'data/app.sqlite3').as_uri() + '?mode=ro', uri=True) as connection:
            assert not connection.execute("SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling') LIMIT 1").fetchone(), 'Production scan resumed; benchmark refused'
        data = root / str(position)
        data.mkdir()
        database = data / 'app.sqlite3'
        with sqlite3.connect(database) as connection:
            if options.seed_database is not None:
                assert options.seed_database.resolve() != database.resolve()
                with sqlite3.connect(options.seed_database.resolve().as_uri() + '?mode=ro', uri=True) as seed:
                    seed.backup(connection)
                connection.execute('PRAGMA foreign_keys=ON')
                target, target_root = connection.execute("SELECT id,root_path FROM libraries WHERE name='Epic Stock'").fetchone()
                assert source.resolve().is_relative_to(Path(target_root).resolve())
                connection.execute('DELETE FROM vector_rows WHERE generation_id IN (SELECT id FROM vector_generations WHERE library_id=?)', (target,))
                connection.execute('DELETE FROM ai_jobs WHERE library_id=?', (target,))
                connection.execute('DELETE FROM path_aliases WHERE library_id=?', (target,))
                connection.execute('DELETE FROM libraries WHERE id=?', (target,))
            else:
                for name in ('desktop_initial_schema.sql', 'desktop_schema.sql'):
                    connection.executescript((Path(indexer.__file__).parent / name).read_text(encoding='utf-8'))
        service = SimpleNamespace(database=database, data_root=data, model_root=model_root, model_hashes=hashes, _model_lock=threading.RLock())
        manager = indexer.IndexManager(service)
        original_pending = manager._pending
        def ordered_pending(*args, **kwargs):
            groups = original_pending(*args, **kwargs)
            for group in groups:
                order_pending_rows(group, orders[position])
            return groups
        manager._pending = ordered_pending
        with connect(database) as connection:
            connection.execute("INSERT INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES('test','test',?,'scanning','now','now')", (str(source),))
            connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('job','test','scanning','now')")
        manager.progress = IndexProgress(data, 'job')
        timings = {}
        timing_lock = threading.Lock()
        def resample(*args, **kwargs):
            stamp = time.perf_counter()
            try:
                return original_resample(*args, **kwargs)
            finally:
                with timing_lock:
                    timings['resample_cpu'] = timings.get('resample_cpu', 0) + time.perf_counter() - stamp
        def measure(target, method, name):
            original = getattr(target, method)
            def measured(*args, **kwargs):
                stamp = time.perf_counter()
                try:
                    return original(*args, **kwargs)
                finally:
                    timings[name] = timings.get(name, 0) + time.perf_counter() - stamp
            setattr(target, method, measured)
        for method in ('_discover', '_stream', '_prepare_scan_batch', '_scan_batch', '_pending', '_index', '_prepare_list_index', '_flush_vectors', '_check', '_active'):
            original = getattr(manager, method)
            def measured(*args, _method=method, _original=original, **kwargs):
                stamp = time.perf_counter()
                try:
                    return _original(*args, **kwargs)
                finally:
                    timings[_method] = timings.get(_method, 0) + time.perf_counter() - stamp
            setattr(manager, method, measured)
        def factory(*args, **kwargs):
            kwargs['audio_window_workers'] = workers
            kwargs['intra_op_threads'] = intra_threads[position]
            runtime = original_runtime(*args, **kwargs)
            if graph_schedules[position] != 'native':
                from benchmark_cuda_graph import attach_serialized_graph
                shards = 1 if graph_schedules[position] == 'serialized' else int(graph_schedules[position][-1])
                graph_runner = attach_serialized_graph(runtime, Path(os.environ['SFX_FAST_AUDIO_ARTIFACT_ROOT']) / 'audio.onnx', shards)
                stack.callback(graph_runner.close)
            if audio_graphs[position] == 'derived':
                runtime.paths = BenchmarkAudioPaths(runtime.paths, options.derived_audio_graph.resolve())
            if window_schedules[position] == 'rolling':
                from benchmark_rolling_windows import embed_rolling_windows
                runtime._embed_parallel_windows = lambda windows, count: embed_rolling_windows(runtime, windows, count)
            runtime.scan_short_groups = pipeline == 'group4'
            runtime.scan_group_workers = groups[position]
            measure(runtime, '_embed_parallel_windows', 'parallel_windows_inference')
            measure(runtime, 'embed_audio', 'decode_and_embedding')
            measure(runtime, 'embed_waveform_windows', 'windows_resample_and_inference')
            original_start = runtime.start_audio_prefetch
            def start(paths):
                prefetch = original_start(paths, depth=depths[position])
                measure(prefetch, 'take', 'prefetch_wait_and_take')
                return prefetch
            runtime.start_audio_prefetch = start
            return runtime
        bound_sessions = {}
        binding_lock = threading.Lock()
        def bound_run(session, output_names, input_feed, *args, **kwargs):
            if output_names != ['audio_embedding'] or set(input_feed) != {'waveform'} or args or kwargs:
                return original_run(session, output_names, input_feed, *args, **kwargs)
            from benchmark_audio_binding import BoundAudioInference
            with binding_lock:
                infer = bound_sessions.get(session)
                if infer is None:
                    infer = bound_sessions[session] = BoundAudioInference(session)
            return [infer(input_feed['waveform'])]
        def ucs_factory(*args, **kwargs):
            classifier = original_ucs(*args, **kwargs)
            measure(classifier, 'classify', 'ucs_classification')
            return classifier
        def executor_factory(*args, **kwargs):
            stamp = time.perf_counter()
            executor = original_executor(*args, **kwargs)
            timings['window_executor_create'] = timings.get('window_executor_create', 0) + time.perf_counter() - stamp
            measure(executor, 'shutdown', 'window_executor_shutdown')
            measure(executor, 'submit', 'window_executor_submit')
            return executor
        started = time.perf_counter()
        @contextmanager
        def query_connection(database):
            with connect(database) as connection:
                class PlannedConnection:
                    def __getattr__(self, name):
                        return getattr(connection, name)

                    def execute(self, statement, parameters=()):
                        if pending_plans[position] == 'auto':
                            statement = statement.replace('audio_files a INDEXED BY sqlite_autoindex_audio_files_1', 'audio_files a')
                        return connection.execute(statement, parameters)
                yield PlannedConnection()
        previous_fast_mode = os.environ.get('SFX_FAST_AUDIO')
        os.environ['SFX_FAST_AUDIO'] = '1' if fast_modes[position] == 'verified' else '0'
        mixer = fast_mixer if mixers[position] == 'fast' else lambda waveform: waveform.mean(axis=1, dtype=np.float32)
        with patch.object(indexer, 'ClapRuntime', factory), patch.object(indexer, 'UCSModels', ucs_factory), patch.object(audio, 'mix_audio_mono', mixer), patch.object(audio, 'resample_audio', resample), patch.object(gpu_components, 'scan_audio_workers', lambda: groups[position]), patch.object(gpu_components, 'scan_window_workers', lambda paths, profile: workers), patch.dict(os.environ, {'SFX_SCAN_PIPELINE': '0' if schedules[position] == 'serial' else '1', 'SFX_SCAN_PREFETCH_RESAMPLE': {'ahead': '1', 'inline': '0', 'auto': 'auto'}[resampling[position]]}):
            with ExitStack() as stack:
                stack.enter_context(patch.object(indexer, 'connect', query_connection))
                if embedding_schedules[position] == 'ahead':
                    from sfx_model_kit import scan_embedding_groups
                    from scripts.ahead_embedding_groups import AheadEmbeddingGroups
                    original_groups = scan_embedding_groups.ScanEmbeddingGroups
                    def ahead_factory(runtime, rows, checkpoint, fatal_errors=(MemoryError,)):
                        return AheadEmbeddingGroups(original_groups(runtime, rows, checkpoint, fatal_errors), rows, checkpoint, fatal_errors)
                    stack.enter_context(patch.object(scan_embedding_groups, 'ScanEmbeddingGroups', ahead_factory))
                stack.enter_context(patch.dict(os.environ, {'SFX_SCAN_GROUP_STAT_WORKERS': str(group_stat_workers[position])}))
                stack.enter_context(patch.dict(os.environ, {'SFX_SCAN_REUSE_STATE_READER': str(state_readers[position])}))
                stack.enter_context(patch.dict(os.environ, {'SFX_SCAN_VECTOR_BATCH': str(commit_batches[position])}))
                if metadata_concurrency is not None:
                    stack.enter_context(patch.object(indexer, 'metadata_workers', lambda paths: metadata_concurrency[position]))
                if cuda_streams[position] == 'unified':
                    from benchmark_cuda_stream import UnifiedAudioFactory
                    stack.enter_context(patch.object(runtime_module.ort, 'InferenceSession', UnifiedAudioFactory(runtime_module.ort.InferenceSession)))
                if io_modes[position] == 'bound':
                    stack.enter_context(patch.object(runtime_module.ort.InferenceSession, 'run', bound_run))
                if pools[position] == 'reuse':
                    from benchmark_executor_pool import ReusableWindowExecutors
                    pool = stack.enter_context(ReusableWindowExecutors(executor_factory, max(workers, groups[position])))
                    stack.enter_context(patch.object(runtime_module, 'ThreadPoolExecutor', pool.acquire))
                else:
                    stack.enter_context(patch.object(runtime_module, 'ThreadPoolExecutor', executor_factory))
                manager._run('job', 'test', source)
        elapsed = time.perf_counter() - started
        if previous_fast_mode is None:
            os.environ.pop('SFX_FAST_AUDIO', None)
        else:
            os.environ['SFX_FAST_AUDIO'] = previous_fast_mode
        status = manager.status()[0]
        assert status['state'] == 'completed', status
        assert status['progress']['vectors']['written'] == len(files), status
        assert status['progress']['ucs']['written'] == len(files), status
        assert status['progress']['vectors']['failed'] == 0, status
        assert status['progress']['ucs']['failed'] == 0, status
        if fast_modes[position] == 'verified':
            assert getattr(manager._scan_runtime._audio_session, 'optimized', False), 'Verified fast audio was not active'
        current = snapshot(database, 'test' if options.seed_database is not None else None)
        if expected is None:
            expected = current
        assert current[:2] == expected[:2]
        np.testing.assert_array_equal(current[2].view('u4'), expected[2].view('u4'))
        result = {'workers': workers, 'intra_threads': intra_threads[position], 'group_workers': groups[position], 'pipeline': pipeline, 'schedule': schedules[position], 'resampling': resampling[position], 'window_pool': pools[position], 'metadata_batch_size': int(os.environ.get('SFX_SCAN_PIPELINE_BATCH', '32')), 'order': orders[position], 'mixer': mixers[position], 'depth': depths[position], 'seconds': elapsed, 'files_per_second': len(files) / elapsed, 'timings': timings, 'progress': status['progress'], 'exact_parity': True}
        result['metadata_workers'] = metadata_concurrency[position] if metadata_concurrency is not None else 'storage-default'
        result['pending_plan'] = pending_plans[position]
        result['seed_database'] = str(options.seed_database) if options.seed_database is not None else None
        result['group_stat_workers'] = group_stat_workers[position]
        result['state_reader'] = state_readers[position]
        result['embedding_schedule'] = embedding_schedules[position]
        report['runs'].append(result)
        result['io_mode'] = io_modes[position]
        result['window_schedule'] = window_schedules[position]
        result['audio_graph'] = audio_graphs[position]
        result['fast_audio_mode'] = fast_modes[position]
        result['graph_schedule'] = graph_schedules[position]
        result['cuda_stream'] = cuda_streams[position]
        result['commit_batch_size'] = commit_batches[position]
        result['derived_audio_graph'] = str(options.derived_audio_graph) if options.derived_audio_graph else None
        (root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({key: value for key, value in result.items() if key != 'progress'}), flush=True)
        manager._scan_runtime = manager._scan_ucs = None
        del manager
        bound_sessions.clear()
        gc.collect()
    assert signatures == [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    report['source_signatures_unchanged'] = True
    (root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('REPORT=' + str(root / 'report.json'), flush=True)


if __name__ == '__main__':
    main()
