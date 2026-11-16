import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('worker', type=Path)
    arguments = parser.parse_args()
    commands = [('shell', [os.environ['COMSPEC'], '/d', '/c', 'exit', '0']),
                ('python', [sys.executable, '-c', 'pass']),
                ('worker', [str(arguments.worker.resolve()), '--help'])]
    for label, command in commands:
        started = time.perf_counter()
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        spawned = time.perf_counter()
        try:
            code = process.wait(timeout=60)
        except BaseException:
            process.kill()
            process.wait()
            raise
        print(json.dumps(dict(label=label, spawnMs=(spawned-started)*1000,
                              totalMs=(time.perf_counter()-started)*1000, exitCode=code)), flush=True)


if __name__ == '__main__':
    main()
