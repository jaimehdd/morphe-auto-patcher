#!/usr/bin/env python3
"""Strip forced launcher long-press shortcut registration from a Loki Patches .mpp bundle.

Edits extensions/extension.mpe (a raw DEX file) in-place inside the .mpp zip so that
Loki's shortcut-publishing methods become single-instruction `return-void` no-ops:
  - Lapp/loki/extension/MenuProvider;->publish()V
  - Lapp/loki/extension/MenuProvider;->keepFirst()V
  - Lapp/linkedin/extension/SettingsShortcut;->publish()V

Zero external dependencies (Python 3 stdlib only). Recomputes DEX SHA-1 & Adler-32.
"""

from __future__ import annotations

import hashlib
import os
import struct
import sys
import tempfile
import zipfile
import zlib

EXTENSION_ENTRY = "extensions/extension.mpe"

# (class_descriptor, method_name, shorty_descriptor) -> void no-op
TARGETS: set[tuple[str, str, str]] = {
    ("Lapp/loki/extension/MenuProvider;", "publish", "V"),
    ("Lapp/loki/extension/MenuProvider;", "keepFirst", "V"),
    ("Lapp/linkedin/extension/SettingsShortcut;", "publish", "V"),
}


def _read_uleb128(buf: bytes | bytearray, off: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        b = buf[off]
        off += 1
        result |= (b & 0x7F) << shift
        if (b & 0x80) == 0:
            break
        shift += 7
    return result, off


def _read_mutf8_string(buf: bytes | bytearray, string_data_off: int) -> str:
    _, off = _read_uleb128(buf, string_data_off)
    end = buf.index(0, off)
    return buf[off:end].decode("utf-8", errors="replace")


def patch_dex(dex_bytes: bytes) -> tuple[bytes, list[str]]:
    if len(dex_bytes) < 0x70 or not dex_bytes.startswith(b"dex\n"):
        raise ValueError("Not a valid raw DEX file")

    buf = bytearray(dex_bytes)

    (
        string_ids_size,
        string_ids_off,
        type_ids_size,
        type_ids_off,
        proto_ids_size,
        proto_ids_off,
        _field_ids_size,
        _field_ids_off,
        method_ids_size,
        method_ids_off,
        class_defs_size,
        class_defs_off,
    ) = struct.unpack_from("<IIIIIIIIIIII", buf, 56)

    def get_string(idx: int) -> str:
        str_data_off = struct.unpack_from("<I", buf, string_ids_off + idx * 4)[0]
        return _read_mutf8_string(buf, str_data_off)

    def get_type(idx: int) -> str:
        desc_idx = struct.unpack_from("<I", buf, type_ids_off + idx * 4)[0]
        return get_string(desc_idx)

    def get_proto_shorty(idx: int) -> str:
        shorty_idx = struct.unpack_from("<I", buf, proto_ids_off + idx * 12)[0]
        return get_string(shorty_idx)

    def get_method_info(method_idx: int) -> tuple[str, str, str]:
        class_idx, proto_idx, name_idx = struct.unpack_from(
            "<HHI", buf, method_ids_off + method_idx * 8
        )
        return get_type(class_idx), get_string(name_idx), get_proto_shorty(proto_idx)

    target_classes = {cls for cls, _, _ in TARGETS}
    patched: list[str] = []

    for i in range(class_defs_size):
        cd_off = class_defs_off + i * 32
        class_idx, _, _, _, _, _, class_data_off, _ = struct.unpack_from("<IIIIIIII", buf, cd_off)
        if class_data_off == 0:
            continue
        cls_desc = get_type(class_idx)
        if cls_desc not in target_classes:
            continue

        off = class_data_off
        static_fields_size, off = _read_uleb128(buf, off)
        instance_fields_size, off = _read_uleb128(buf, off)
        direct_methods_size, off = _read_uleb128(buf, off)
        virtual_methods_size, off = _read_uleb128(buf, off)

        # Skip encoded_fields (2 uleb128s each: field_idx_diff, access_flags)
        for _ in range(static_fields_size + instance_fields_size):
            _, off = _read_uleb128(buf, off)
            _, off = _read_uleb128(buf, off)

        # Scan direct_methods and virtual_methods
        for count in (direct_methods_size, virtual_methods_size):
            method_idx = 0
            for _ in range(count):
                idx_diff, off = _read_uleb128(buf, off)
                _access_flags, off = _read_uleb128(buf, off)
                code_off, off = _read_uleb128(buf, off)
                method_idx += idx_diff

                if code_off == 0:
                    continue
                m_cls, m_name, m_shorty = get_method_info(method_idx)
                if (m_cls, m_name, m_shorty) not in TARGETS:
                    continue

                # code_item layout:
                #   registers_size (H), ins_size (H), outs_size (H), tries_size (H),
                #   debug_info_off (I), insns_size (I), insns (H[insns_size])
                _, _, _, _, _, insns_size = struct.unpack_from("<HHHHII", buf, code_off)
                if insns_size < 1:
                    raise ValueError(f"Unexpected empty code_item for {m_cls}->{m_name}")

                # Keep the 16-byte code_item header (including insns_size and tries_size) intact
                # so the code_item byte length and section alignment in TYPE_CODE_ITEM never shift.
                # Fill every 16-bit code unit with return-void (0x000e) so PC=0 returns immediately
                # and any existing try/catch offsets remain valid 1-unit instruction boundaries.
                insns_off = code_off + 16
                buf[insns_off : insns_off + insns_size * 2] = b"\x0e\x00" * insns_size
                patched.append(f"{m_cls}->{m_name}()V")

    if patched:
        # Update DEX SHA-1 signature (bytes 12..32 over data[32:])
        buf[12:32] = hashlib.sha1(buf[32:]).digest()
        # Update DEX Adler-32 checksum (bytes 8..12 over data[12:])
        checksum = zlib.adler32(buf[12:]) & 0xFFFFFFFF
        struct.pack_into("<I", buf, 8, checksum)

    return bytes(buf), patched


def strip_mpp(mpp_path: str) -> int:
    if not os.path.isfile(mpp_path):
        print(f"[-] File not found: {mpp_path}", file=sys.stderr)
        return 1

    with zipfile.ZipFile(mpp_path, "r") as zin:
        if EXTENSION_ENTRY not in zin.namelist():
            print(f"[!] {mpp_path}: no {EXTENSION_ENTRY} entry, skipping")
            return 0
        raw_ext = zin.read(EXTENSION_ENTRY)
        if not raw_ext.startswith(b"dex\n"):
            print(f"[!] {mpp_path}: {EXTENSION_ENTRY} is not a raw DEX, skipping")
            return 0

        patched_ext, patched_methods = patch_dex(raw_ext)
        if not patched_methods:
            print(
                f"[!] Warning: {mpp_path}: no Loki shortcut methods matched "
                f"(upstream may have renamed them)",
                file=sys.stderr,
            )
            return 0

        fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(mpp_path)), suffix=".mpp")
        os.close(fd)
        try:
            with zipfile.ZipFile(tmp_path, "w") as zout:
                for item in zin.infolist():
                    if item.filename == EXTENSION_ENTRY:
                        new_info = zipfile.ZipInfo(item.filename, date_time=item.date_time)
                        new_info.compress_type = item.compress_type
                        new_info.external_attr = item.external_attr
                        zout.writestr(new_info, patched_ext)
                    else:
                        zout.writestr(item, zin.read(item.filename))
            os.replace(tmp_path, mpp_path)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise

    for m in patched_methods:
        print(f"[+] Neutered Loki shortcut method: {m}")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <patches.mpp> [more.mpp ...]", file=sys.stderr)
        return 1
    rc = 0
    for path in sys.argv[1:]:
        rc |= strip_mpp(path)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
