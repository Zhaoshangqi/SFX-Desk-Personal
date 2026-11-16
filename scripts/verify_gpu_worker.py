import argparse
import json
import os
from pathlib import Path
import queue
import sqlite3
import subprocess
import threading
import time
import uuid

import numpy as np
import soundfile as sf


PROJECT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("package", type=Path)
    parser.add_argument("--corrupt-audio", action="store_true")
    parser.add_argument("--rescan", action="store_true")
    parser.add_argument("--long-audio", action="store_true")
    parser.add_argument('--sample-rate', type=int, choices=(24000, 44100, 48000, 96000, 192000), default=48000)
    parser.add_argument('--require-fast-audio', action='store_true')
    parser.add_argument('--files', type=int, default=2)
    parser.add_argument('--check-commit-batch', action='store_true')
    parser.add_argument('--pause-resume', action='store_true')
    parser.add_argument('--require-scan-profile', action='store_true')
    args = parser.parse_args()
    assert 2 <= args.files <= 256
    assert not args.check_commit_batch or args.files > 128
    assert not args.pause_resume or args.files >= 70
    package = args.package.resolve(strict=True)
    assert package.is_relative_to(PROJECT / "portable-candidates")
    output = PROJECT / ".cache" / ("gpu-worker-qa-" + uuid.uuid4().hex[:10])
    output.mkdir()
    data = output / "data"
    data.mkdir()
    schemas = package / "resources/worker/_internal/sfx_model_kit"
    with sqlite3.connect(data / "app.sqlite3") as connection:
        for name in ("desktop_initial_schema.sql", "desktop_schema.sql"):
            connection.executescript((schemas / name).read_text(encoding="utf-8"))
    library = output / "synthetic"
    library.mkdir()
    for position in range(args.files):
        frequency = 440 * (position % 16 + 1)
        timeline = np.arange(args.sample_rate * (45 if args.long_audio else 1), dtype=np.float32) / args.sample_rate
        sf.write(library / f"tone-{position}.wav", .15 * np.sin(2 * np.pi * frequency * timeline), args.sample_rate)
    if args.corrupt_audio:
        (library / "broken.wav").write_bytes(b"RIFF\xff\xff\xff\xffWAVEbad")
    environment = dict(os.environ, CUDA_CACHE_PATH=str(output / "cuda-cache"),
                       SFX_DISABLE_SEARCH_WARMUP="1", PYTHONHOME="", PYTHONPATH="",
                       TEMP=str(output), TMP=str(output))
    if args.check_commit_batch:
        environment['SFX_SCAN_PIPELINE'] = '0'
        environment.pop('SFX_SCAN_VECTOR_BATCH', None)
    elif args.require_scan_profile:
        for name in ('SFX_SCAN_PIPELINE', 'SFX_SCAN_METADATA_WORKERS', 'SFX_SCAN_AUDIO_PREFETCH_DEPTH'):
            environment.pop(name, None)
    messages = queue.Queue()
    report = {"package": str(package), "passed": False}
    report['sampleDurationSeconds'] = 45 if args.long_audio else 1
    report['sampleRate'] = args.sample_rate
    with (output / "worker.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([str(package / "resources/worker/sfx-worker.exe"), "--data", str(output / "data"),
                                    "--models", str(package / "resources/models")],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8",
                                   env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
        def read():
            for line in process.stdout:
                messages.put(json.loads(line))
        threading.Thread(target=read, daemon=True).start()
        def request(method, params=None):
            identifier = uuid.uuid4().hex
            process.stdin.write(json.dumps({"version": 1, "id": identifier, "method": method, "params": params or {}}) + "\n")
            process.stdin.flush()
            timeout = time.monotonic() + 90
            while True:
                try:
                    result = messages.get(timeout=.2)
                    break
                except queue.Empty:
                    if process.poll() is not None or time.monotonic() >= timeout:
                        raise RuntimeError(f"Worker stopped or RPC timed out: {process.poll()}")
            assert result.get("id") == identifier, result
            assert not result.get("error"), result
            return result["result"]
        try:
            health = request("health")
            assert health["files"] == 0
            assert health["exactTranslationMath"], 'Packaged exact translation math unavailable'
            report['exactTranslationMath'] = health['exactTranslationMath']
            job = request("start_scan", {"root": str(library)})
            if args.pause_resume:
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    current = next(item for item in request('jobs') if item['id'] == job['jobId'])
                    assert current['state'] not in ('completed', 'failed', 'paused'), current
                    if current.get('progress', {}).get('vectors', {}).get('written', 0) > 0:
                        break
                    time.sleep(.05)
                request('control_job', {'job_id': job['jobId'], 'action': 'pause'})
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    paused = next(item for item in request('jobs') if item['id'] == job['jobId'])
                    if paused['state'] == 'paused':
                        break
                    time.sleep(.1)
                assert paused['state'] == 'paused', paused
                with sqlite3.connect(data / 'app.sqlite3') as connection:
                    committed = connection.execute("SELECT count(*) FROM vector_rows r JOIN vector_generations g ON g.id=r.generation_id WHERE g.state='active'").fetchone()[0]
                assert 0 < committed < args.files, committed
                report['pauseResume'] = {'pausedCommitted': committed, 'jobId': job['jobId']}
                request('control_job', {'job_id': job['jobId'], 'action': 'resume'})
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                status = next(item for item in request("jobs") if item["id"] == job["jobId"])
                if status["state"] in ("completed", "failed", "paused"):
                    if status["state"] != "completed" or status.get("progress", {}).get("stage") == "completed":
                        break
                time.sleep(.3)
            assert status["state"] == "completed", status
            vectors = status['progress']['vectors']
            classifications = status['progress']['ucs']
            assert vectors['written'] + vectors['reused'] == args.files, status
            assert classifications['written'] + classifications['reused'] == args.files, status
            if args.pause_resume:
                assert vectors['reused'] >= committed, status
                report['pauseResume']['reused'] = vectors['reused']
            with sqlite3.connect(data / 'app.sqlite3') as connection:
                rates = connection.execute("SELECT d.sample_rate FROM audio_details d JOIN audio_files f ON f.id=d.file_id WHERE f.path LIKE '%tone-%'").fetchall()
                assert rates == [(args.sample_rate,)] * args.files, rates
                if args.check_commit_batch:
                    sizes = [row[0] for row in connection.execute("SELECT row_count FROM vector_generations WHERE state='active'")]
                    assert max(sizes) == 128 and sum(sizes) == args.files, sizes
                    report['commitBatchSizes'] = sizes
            if args.corrupt_audio:
                assert status["progress"]["vectors"]["failed"] == 1, status
                assert status["progress"]["vectors"]["processed"] == args.files + 1, status
                assert status["progress"]["ucs"]["failed"] == 1, status
                assert any(item["stage"] == "vectors" and item["path"].endswith("broken.wav")
                           for item in status["progress"]["recentErrors"]), status
            expected_count = args.files
            if args.rescan:
                sf.write(library / 'tone-new.wav', .15 * np.sin(2 * np.pi * 1320 * timeline), args.sample_rate)
                repeated_job = request('start_scan', {'root': str(library)})
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    repeated = next(item for item in request('jobs') if item['id'] == repeated_job['jobId'])
                    if repeated['state'] in ('completed', 'failed', 'paused'):
                        if repeated['state'] != 'completed' or repeated.get('progress', {}).get('stage') == 'completed':
                            break
                    time.sleep(.3)
                assert repeated['state'] == 'completed', repeated
                assert repeated['progress']['vectors']['written'] == 1, repeated
                assert repeated['progress']['vectors']['reused'] == args.files, repeated
                report['incrementalScan'] = repeated
                expected_count = args.files + 1
            search = request("search", {"query": "electronic tone", "mode": "semantic"})
            assert search["total"] == expected_count, search
            chinese = request("search", {"query": "玻璃破碎", "mode": "semantic"})
            assert chinese.get("translatedQuery") and chinese["total"] == expected_count, chinese
            report["chineseTranslation"] = chinese["translatedQuery"]
            report["job"] = status
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
                report["passed"] = False
            report["exitCode"] = process.returncode
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = (output / "worker.log").read_text(encoding="utf-8")
    if args.require_scan_profile:
        profile_line = next(line for line in lines.splitlines() if line.startswith('SFX packaged scan profile: '))
        profile = json.loads(profile_line.split(': ', 1)[1])
        assert profile == {'SFX_SCAN_PIPELINE': '1', 'SFX_SCAN_METADATA_WORKERS': '16', 'SFX_SCAN_AUDIO_PREFETCH_DEPTH': '4'}, profile
        report['scanProfile'] = profile
    assert "CLAP audio actual providers: ['CUDAExecutionProvider'" in lines, lines[-4000:]
    if args.require_fast_audio:
        assert 'CLAP fast audio accepted;' in lines, lines[-4000:]
        assert 'CLAP fast audio failed;' not in lines and 'CLAP fast audio self-check failed;' not in lines, lines[-4000:]
    if args.rescan:
        assert lines.count('CLAP audio actual providers:') == 1, lines[-4000:]
    assert report["exitCode"] == 0, report
    report['passed'] = True
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({"passed": True, "report": str(output / "report.json")}), flush=True)


if __name__ == "__main__":
    main()
