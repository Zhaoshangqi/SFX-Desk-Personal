from pathlib import Path
import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata


root = Path(SPECPATH).resolve().parent
runtime = root / '.venv-gpu/Lib/site-packages/nvidia'
binaries = [(str(root / '.cache/native-math/sfx_exact_math.dll'), 'exact-math')]
names = set()
for path in runtime.rglob('*.dll'):
    if path.name in names:
        raise ValueError('Duplicate GPU DLL: ' + path.name)
    names.add(path.name)
    binaries.append((str(path), 'gpu-libs'))
if not {'cudnn64_9.dll', 'cublas64_12.dll'} <= names:
    raise ValueError('Incomplete GPU runtime')
datas = collect_data_files('sfx_model_kit') + collect_data_files('onnxruntime')
datas += copy_metadata('onnxruntime-gpu') + copy_metadata('usearch')
fast_audio = root / '.cache/fast-audio-release'
if fast_audio.is_dir():
    for name in ('audio.onnx', 'manifest.json'):
        if not (fast_audio / name).is_file():
            raise ValueError('Incomplete fast audio artifact')
        datas.append((str(fast_audio / name), 'sfx_model_kit/fast-audio'))
for path in (root / 'src/sfx_model_kit').iterdir():
    if path.suffix in ('.sql', '.json'):
        datas.append((str(path), 'sfx_model_kit'))
for path in runtime.rglob('*'):
    if path.is_file() and path.name.startswith(('LICENSE', 'EULA')):
        datas.append((str(path), 'gpu-licenses/' + str(path.parent.relative_to(runtime))))
binaries += collect_dynamic_libs('onnxruntime')
analysis = Analysis(
    [str(root / 'scripts/worker_entry.py')],
    pathex=[str(root / 'src')], binaries=binaries, datas=datas,
    hiddenimports=['usearch.index', 'usearch.compiled', 'tqdm'],
    excludes=['torch', 'matplotlib', 'transformers', 'tensorflow', 'numba', 'pandas', 'pytest'],
    noarchive=False, optimize=0,
)
archive = PYZ(analysis.pure)
executable = EXE(archive, analysis.scripts, [], exclude_binaries=True,
                 append_pkg=False, name='sfx-worker', console=True, upx=False)
if os.environ.get('SFX_BUILD_WORKER_ARCHIVE_ONLY') != '1':
    distribution = COLLECT(executable, analysis.binaries, analysis.datas,
                           name='sfx-worker', upx=False)
