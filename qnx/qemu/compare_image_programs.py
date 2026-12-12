#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Is a program taken out of the QNX image the program that was built?

The image tool rewrites program files, so their checksums differ from the build output.
This compares what is loaded into memory: for each loadable segment of the two ELF files,
the bytes in the file. It prints the SHA-256 of both files, the sizes, and where the
loadable bytes differ.

    python3 -I compare_image_programs.py FILE_FROM_IMAGE FILE_FROM_BUILD [...pairs]

Take a file out of the image with the SDP's dumpifs:  dumpifs -x -b IMAGE.ifs NAME
Status 0 when, for every pair, the loadable bytes differ only inside the ELF header and
the program header table; 1 otherwise.
"""
import hashlib
import struct
import sys


def read(path):
    data = open(path, "rb").read()
    if data[:5] != b"\x7fELF\x02":
        raise SystemExit("%s is not a 64-bit ELF file" % path)
    phoff, = struct.unpack_from("<Q", data, 0x20)
    phentsize, phnum = struct.unpack_from("<HH", data, 0x36)
    segments = []
    for index in range(phnum):
        kind, _flags, offset, vaddr, _paddr, filesz, memsz, _align = struct.unpack_from(
            "<IIQQQQQQ", data, phoff + index * phentsize)
        if kind == 1:
            segments.append((vaddr, memsz, data[offset:offset + filesz]))
    return data, segments, phoff + phnum * phentsize


def main(argv):
    if argv and argv[0] in ("-h", "--help"):     # asked for the usage: print it, status 0
        print(__doc__.strip())
        return 0
    if not argv or len(argv) % 2:
        print(__doc__, file=sys.stderr)
        return 2
    status = 0
    for image_path, build_path in zip(argv[::2], argv[1::2]):
        image, image_segments, headers_end = read(image_path)
        build, build_segments, _ = read(build_path)
        print("%s\n  from the image: %d bytes, sha256 %s\n  from the build: %d bytes, sha256 %s"
              % (image_path, len(image), hashlib.sha256(image).hexdigest(),
                 len(build), hashlib.sha256(build).hexdigest()))
        same_layout = [(a[0], a[1], len(a[2])) for a in image_segments] == \
                      [(b[0], b[1], len(b[2])) for b in build_segments]
        if not same_layout:
            print("  the loadable segments do not have the same addresses and sizes")
            status = 1
            continue
        outside = 0
        for number, (a, b) in enumerate(zip(image_segments, build_segments)):
            differ = [i for i in range(len(a[2])) if a[2][i] != b[2][i]]
            # Only the first segment holds the ELF header and the program header table.
            beyond = [i for i in differ if not (a[0] == 0 and i < headers_end)]
            outside += len(beyond)
            print("  loadable segment %d, %d bytes: %d differ%s"
                  % (number, len(a[2]), len(differ),
                     "" if not differ else ", the last at offset %#x; headers end at %#x; %d outside the headers"
                     % (differ[-1], headers_end, len(beyond))))
        if outside:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
