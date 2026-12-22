#!/usr/bin/env python3
"""Check that every native library in an APK or AAB supports 16 KB pages."""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

MINIMUM_LOAD_ALIGNMENT = 16_384


def parse_load_alignments(readelf_output: str) -> list[int]:
    """Return PT_LOAD alignment values from ``llvm-readelf -lW`` output."""
    alignments: list[int] = []
    for line in readelf_output.splitlines():
        fields = line.split()
        if fields and fields[0] == "LOAD":
            try:
                alignments.append(int(fields[-1], 0))
            except ValueError as error:
                raise ValueError(f"could not parse LOAD alignment: {line}") from error
    if not alignments:
        raise ValueError("ELF output contains no LOAD segments")
    return alignments


def validate_load_alignments(readelf_output: str, library: str) -> list[int]:
    """Reject any PT_LOAD segment aligned to less than 16 KB."""
    alignments = parse_load_alignments(readelf_output)
    too_small = [
        alignment for alignment in alignments if alignment < MINIMUM_LOAD_ALIGNMENT
    ]
    if too_small:
        rendered = ", ".join(f"0x{value:x}" for value in too_small)
        raise ValueError(
            f"{library} has PT_LOAD alignment below 16384 bytes: {rendered}"
        )
    return alignments


def check_archive(archive_path: Path, llvm_readelf: Path) -> int:
    """Fail if an ELF LOAD segment in any bundled shared object is below 16 KB."""
    with zipfile.ZipFile(archive_path) as archive:
        libraries = [
            name
            for name in archive.namelist()
            if name.lower().endswith(".so") and not name.endswith("/")
        ]
        if not libraries:
            raise ValueError(f"{archive_path} contains no shared libraries to check")

        with tempfile.TemporaryDirectory(prefix="kollab-android-page-size-") as temp:
            temp_dir = Path(temp)
            for index, name in enumerate(libraries):
                library_path = temp_dir / f"lib-{index}.so"
                library_path.write_bytes(archive.read(name))
                result = subprocess.run(
                    [str(llvm_readelf), "-lW", str(library_path)],
                    check=False,
                    capture_output=True,
                    text=True,
                )
                if result.returncode:
                    raise RuntimeError(
                        f"llvm-readelf failed for {name}: {result.stderr.strip()}"
                    )
                validate_load_alignments(result.stdout, name)
                print(f"16 KB page-size OK: {name}")
    return len(libraries)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="APK or AAB file to inspect")
    parser.add_argument(
        "--llvm-readelf", required=True, type=Path, help="NDK llvm-readelf executable"
    )
    args = parser.parse_args()
    try:
        count = check_archive(args.archive, args.llvm_readelf)
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
        print(f"16 KB page-size check failed: {error}", file=sys.stderr)
        return 1
    print(
        f"16 KB page-size check passed for {count} shared libraries in {args.archive}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
