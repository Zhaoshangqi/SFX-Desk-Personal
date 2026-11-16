import json
import os
import sys


def configure_scan_profile(environment, *, frozen):
    if not frozen:
        return {}
    defaults = {'SFX_SCAN_PIPELINE': '1', 'SFX_SCAN_METADATA_WORKERS': '16', 'SFX_SCAN_AUDIO_PREFETCH_DEPTH': '4'}
    for name, value in defaults.items():
        environment.setdefault(name, value)
    return {name: environment[name] for name in defaults}


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == '--sfx-isolated-call':
        from sfx_model_kit.isolated_process import dispatch_main

        dispatch_main()
        raise SystemExit(0)
    from sfx_model_kit.desktop_worker import main

    profile = configure_scan_profile(os.environ, frozen=getattr(sys, 'frozen', False))
    if profile:
        print('SFX packaged scan profile: ' + json.dumps(profile, sort_keys=True), file=sys.stderr, flush=True)
    main()
