import argparse
import hashlib
import json
import struct
from pathlib import Path

import pefile


def inspect(source):
    expected_hash = "4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839"
    if hashlib.sha256(source.read_bytes()).hexdigest() != expected_hash:
        raise ValueError("Unsupported source executable; refuse stale addresses")
    binary = pefile.PE(str(source), fast_load=True)
    try:
        image_base = binary.OPTIONAL_HEADER.ImageBase
        table_address = 0x143D0CDB8
        entries = []
        for offset in range(0, 6752, 32):
            source_address, source_size, target_address, target_size = struct.unpack(
                "<QQQQ", binary.get_data(table_address - image_base + offset, 32))
            if not 0 < source_size < 1024 or not 0 < target_size < 2048:
                raise ValueError("Invalid table string bounds")
            entries.append([binary.get_data(source_address - image_base, source_size).decode("utf8"),
                            binary.get_data(target_address - image_base, target_size).decode("utf8")])
        return {"version": 1, "sourceSha256": expected_hash, "tableAddress": hex(table_address),
                "entryCount": 211, "terms": entries}
    finally:
        binary.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("D:/soundseeker/SoundSeeker.exe"))
    parser.add_argument("--verify", type=Path)
    arguments = parser.parse_args()
    payload = inspect(arguments.source)
    if arguments.verify:
        assert payload == json.loads(arguments.verify.read_text(encoding="utf8"))
        print(json.dumps({"exactOrderedTable": True, "entryCount": payload["entryCount"],
                          "sourceSha256": payload["sourceSha256"]}))
    else:
        print(json.dumps(payload, ensure_ascii=True))


if __name__ == "__main__":
    main()
