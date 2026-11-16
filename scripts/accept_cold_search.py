import argparse
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import uuid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--worker', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--prime', action='store_true')
    parser.add_argument('--query', action='append')
    parser.add_argument('--wait-ready', action='store_true')
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    data = arguments.data.resolve(strict=True)
    report = arguments.report.resolve()
    if not report.is_relative_to(project / '.cache') or data.drive.lower() != 'e:':
        raise ValueError('Acceptance artifacts must remain in the project cache on E:')
    report.parent.mkdir(parents=True, exist_ok=True)
    queries = arguments.query or ['armor', '蛛丝发射', 'FPS游戏中主角修甲时铁板与衣服接触摩擦声', '剑鸣']
    rounds = [queries] if arguments.prime else [[query] for query in queries]
    observed = []
    for iteration, batch in enumerate(rounds):
        command = [str(arguments.worker.resolve())] if arguments.worker else [sys.executable, str(project / 'scripts/worker_entry.py')]
        command += ['--data', str(data), '--models', str(arguments.models.resolve(strict=True))]
        environment = dict(os.environ, SFX_DISABLE_SEARCH_WARMUP='0' if arguments.wait_ready else '1', TEMP=str(report.parent), TMP=str(report.parent))
        responses = queue.Queue()
        pending = {}
        with report.with_suffix(f'.{iteration}.log').open('w', encoding='utf8') as log:
            started = time.perf_counter()
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                       text=True, encoding='utf8', env=environment, creationflags=subprocess.CREATE_NO_WINDOW)

            def receive():
                for line in process.stdout:
                    responses.put(json.loads(line))

            threading.Thread(target=receive, daemon=True).start()

            def send(method, parameters=None):
                identifier = uuid.uuid4().hex
                process.stdin.write(json.dumps({'version': 1, 'id': identifier, 'method': method, 'params': parameters or {}}) + '\n')
                process.stdin.flush()
                return identifier

            def result(identifier):
                deadline = time.monotonic() + 300
                while identifier not in pending:
                    if time.monotonic() > deadline or process.poll() is not None:
                        raise TimeoutError('Acceptance worker stopped or request exceeded 300 seconds')
                    try:
                        response = responses.get(timeout=.2)
                    except queue.Empty:
                        continue
                    pending[response['id']] = response
                response = pending.pop(identifier)
                if response.get('error'):
                    raise RuntimeError(response['error'])
                return response['result']

            try:
                health = result(send('health'))
                startup_seconds = time.perf_counter() - started
                preparation_seconds = 0
                if arguments.wait_ready:
                    preparation_started = time.perf_counter()
                    while health['searchWarmup']['state'] != 'ready':
                        if health['searchWarmup']['state'] in ('partial', 'cancelled') or time.perf_counter() - preparation_started > 180:
                            raise RuntimeError(health['searchWarmup'])
                        time.sleep(.5)
                        health = result(send('health'))
                    preparation_seconds = time.perf_counter() - preparation_started
                jobs = result(send('jobs'))
                if any(job['state'] in ('scanning', 'indexing', 'pausing', 'cancelling') for job in jobs):
                    raise RuntimeError('Acceptance refuses concurrent scans')
                if arguments.prime:
                    result(send('facets'))
                    result(send('search'))
                for query in batch:
                    started = time.perf_counter()
                    facet_id = send('facets')
                    response = result(send('search', {'query': query, 'mode': 'hybrid', 'limit': 200}))
                    seconds = time.perf_counter() - started
                    result(facet_id)
                    entry = {'query': query, 'pid': process.pid, 'startupSeconds': startup_seconds,
                             'preparationSeconds': preparation_seconds,
                             'seconds': seconds, 'total': response['total'], 'performance': response.get('performance'),
                             'top': [{key: row[key] for key in ('id', 'fileName', 'score', 'semanticScore', 'keywordScore')}
                                     for row in response['results'][:50]]}
                    observed.append(entry)
                    report.write_text(json.dumps(observed, ensure_ascii=False, indent=2), encoding='utf8')
                    print(json.dumps({key: value for key, value in entry.items() if key != 'top'}, ensure_ascii=False), flush=True)
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
                    raise RuntimeError('Acceptance worker failed to shut down normally')
                if process.returncode != 0:
                    raise RuntimeError(f'Acceptance worker exited with {process.returncode}')


if __name__ == '__main__':
    main()
