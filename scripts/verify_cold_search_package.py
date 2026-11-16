import argparse
from pathlib import Path
import types

from PyInstaller.archive.readers import CArchiveReader
from PyInstaller.loader.pyimod01_archive import ArchiveReadError


def signature(code):
    return (code.co_code, code.co_names, code.co_varnames, code.co_freevars, code.co_cellvars,
            code.co_flags, code.co_argcount, code.co_kwonlyargcount, code.co_posonlyargcount,
            tuple(signature(value) if isinstance(value, types.CodeType) else value for value in code.co_consts))


def verify(portable):
    root = Path(__file__).resolve().parents[1]
    portable = portable.resolve()
    if not portable.is_relative_to(root / 'portable-candidates'):
        raise ValueError('Verify an isolated candidate package inside this project')
    executable = portable / 'resources/worker/sfx-worker.exe'
    try:
        container = CArchiveReader(str(executable))
    except ArchiveReadError:
        if not executable.read_bytes().endswith(b'MEI\015\013\012\013\016'):
            raise ValueError('Worker does not enable an external archive')
        container = CArchiveReader(str(executable.with_suffix('.pkg')))
    archive = container.open_embedded_archive('PYZ.pyz')
    for name in ('desktop_service', 'vector_search', 'native_rank_accelerated', 'native_rank',
                 'search_sessions', 'runtime', 'text_embedding_restart', 'search_identity',
                 'identity_restart', 'restart_cache', 'model_restart', 'search_progress',
                 'search_warmup', 'search_watchdog', 'search_timing', 'ann_preview',
                 'candidate_index', 'request_scheduler', 'search_history', 'semantic_text_index', 'scope_cache', 'retrieval_policy', 'retrieval_policy_accelerated', 'fast_retrieval', 'translation', 'native_translation_beam', 'exact_math', 'prepared_sessions', 'deferred_cache', 'cold_preparation', 'native_cpu_session'):
        packed = archive.extract('sfx_model_kit.' + name)
        source = root / 'src/sfx_model_kit' / (name + '.py')
        current = compile(source.read_text(encoding='utf8'), packed.co_filename, 'exec')
        if signature(packed) != signature(current):
            raise AssertionError('Stale packaged module: ' + name)
        print('Verified packaged current source:', name, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('portable', type=Path)
    verify(parser.parse_args().portable)
