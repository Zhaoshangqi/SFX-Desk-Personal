import argparse
from pathlib import Path
import types

from PyInstaller.archive.readers import CArchiveReader

import measure_progressive_first_page as driver


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', action='store_true')
    options = parser.parse_args()
    if options.baseline:
        root = Path(__file__).resolve().parents[1]
        worker = root / 'portable-candidates/progressive-search-20260922-v14/SFX Desk Personal/resources/worker/sfx-worker.exe'
        archive = CArchiveReader(str(worker)).open_embedded_archive('PYZ.pyz')
        modules = {}
        for name in ('search_identity', 'desktop_service'):
            module = types.ModuleType('sfx_model_kit.baseline_' + name)
            module.__package__ = 'sfx_model_kit'
            module.__file__ = str(root / 'src/sfx_model_kit' / (name + '.py'))
            exec(archive.extract('sfx_model_kit.' + name), module.__dict__)
            modules[name] = module
        modules['desktop_service'].IdentityCache = modules['search_identity'].IdentityCache
        driver.DesktopService = modules['desktop_service'].DesktopService
    print('v14 packaged scope/identity baseline' if options.baseline else 'v15 current scope/identity', flush=True)
    driver.main()


if __name__ == '__main__':
    main()
