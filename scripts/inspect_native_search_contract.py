import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess

import pefile


def main():
    root = Path(__file__).resolve().parents[1]
    output = root / '.cache/spider-native-text-20260909'
    output.mkdir(exist_ok=True)
    executable = Path('D:/soundseeker/SoundSeeker.exe')
    dumpbin = Path('C:/Program Files (x86)/Microsoft Visual Studio/2019/Enterprise/VC/Tools/MSVC/14.29.30133/bin/Hostx64/x64/dumpbin.exe')
    data = executable.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != '4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839':
        raise ValueError('Native reference changed; re-establish provenance before disassembly')
    binary = pefile.PE(data=data, fast_load=True)
    base = binary.OPTIONAL_HEADER.ImageBase
    pdata = next(section for section in binary.sections if section.Name.startswith(b'.pdata')).get_data()
    ranges = [struct.unpack_from('<III', pdata, offset)[:2] for offset in range(0, len(pdata) - 11, 12)]
    targets = {
        'encode-tokenizer': 0x142E2BCD0,
        'pre-embedding-query': 0x142E41500,
        'optional-query-transform': 0x142F835F0,
        'text-loader': 0x142F8F370,
        'query-terms': 0x142F8EAE0,
        'query-clean': 0x142E510D0,
        'query-cjk-clean': 0x142E50780,
        'optional-cjk-rewrite': 0x142E4FC30,
        'query-prefix-check': 0x142E4E990,
        'search-model-construction': 0x14278A6C0,
        'optional-engine-call': 0x142F830F0,
        'precise-query-input': 0x142F90010,
        'query-term-clean': 0x142F89870,
        'translation-output-clean': 0x142F83B50,
        'tokenizer-initializer': 0x142E4DB20,
    }
    evidence = {'source': str(executable), 'sha256': digest, 'nativeExecuted': False, 'functions': {}}
    for label, target in targets.items():
        start, end = next((start, end) for start, end in ranges if start <= target - base < end)
        if end - start > 40000:
            raise ValueError('Function exceeds bounded inspection budget')
        result = subprocess.run([str(dumpbin), '/DISASM:NOBYTES', f'/RANGE:0x{base + start:x},0x{base + end:x}', str(executable)], check=True, capture_output=True, text=True, encoding='utf-8', errors='replace')
        destination = output / f'{label}.asm'
        destination.write_text(result.stdout, encoding='utf-8')
        strings = []
        for line in result.stdout.splitlines():
            match = re.search(r'lea\s+\w+,\[([0-9A-F]+)h\]', line)
            if not match:
                continue
            address = int(match[1], 16)
            raw = binary.get_data(address - base, 180)
            prefix = []
            for character in raw.decode('utf-8', errors='replace'):
                if not character.isprintable() or character == '\ufffd':
                    break
                prefix.append(character)
            text = ''.join(prefix)
            if len(text) >= 6:
                strings.append({'instruction': line.strip(), 'prefix': text})
        evidence['functions'][label] = {'start': hex(base + start), 'end': hex(base + end), 'assembly': str(destination), 'strings': strings}
    (output / 'function-receipt.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(evidence, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
