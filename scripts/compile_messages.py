"""Compile locale/*/LC_MESSAGES/django.po into django.mo without GNU gettext.

Django's `compilemessages` needs GNU `msgfmt`, which is not installed here, so
this small, dependency-free compiler writes the same binary format. The .mo
files are committed: Vercel does not compile translations.

    .venv\\Scripts\\python scripts\\compile_messages.py

Supports what our catalogs use: msgid / msgid_plural / msgstr / msgstr[n],
multi-line strings and comments. `config.tests.AdminTranslationTests` checks
that the committed .mo matches its .po.
"""
import ast
import struct
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def parse_po(text):
    """Return {msgid: msgstr} where plural entries use "id\\0plural" -> "s0\\0s1"."""
    entries = []
    current = {}
    key = None

    def flush():
        nonlocal current
        if "msgid" in current:
            entries.append(current)
        current = {}

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            if not line:
                flush()
            continue
        if line.startswith('"'):
            current[key] += ast.literal_eval(line)
            continue
        word, _, rest = line.partition(" ")
        if word == "msgid" and "msgid" in current and key != "msgctxt":
            flush()
        key = word
        current[key] = ast.literal_eval(rest)
    flush()

    catalog = {}
    for e in entries:
        if "msgid_plural" in e:
            forms = [e[k] for k in sorted(k for k in e if k.startswith("msgstr["))]
            if all(forms):
                catalog[e["msgid"] + "\0" + e["msgid_plural"]] = "\0".join(forms)
        elif e.get("msgstr") or e["msgid"] == "":
            catalog[e["msgid"]] = e["msgstr"]
    return catalog


def build_mo(catalog):
    """GNU .mo bytes (little endian, no hash table) for a {msgid: msgstr} dict."""
    keys = sorted(catalog)
    ids = [k.encode("utf-8") for k in keys]
    strs = [catalog[k].encode("utf-8") for k in keys]
    n = len(keys)
    header_size = 7 * 4
    ids_table = header_size
    strs_table = ids_table + n * 8
    data_start = strs_table + n * 8

    offsets, data = [], b""
    for b in ids:
        offsets.append((len(b), data_start + len(data)))
        data += b + b"\0"
    id_offsets = offsets
    offsets = []
    for b in strs:
        offsets.append((len(b), data_start + len(data)))
        data += b + b"\0"
    str_offsets = offsets

    out = struct.pack("<7I", 0x950412DE, 0, n, ids_table, strs_table, 0, data_start)
    for length, off in id_offsets:
        out += struct.pack("<2I", length, off)
    for length, off in str_offsets:
        out += struct.pack("<2I", length, off)
    return out + data


def compile_file(po_path):
    return build_mo(parse_po(Path(po_path).read_text(encoding="utf-8")))


def main():
    for po in sorted((BASE_DIR / "locale").glob("*/LC_MESSAGES/django.po")):
        mo = po.with_suffix(".mo")
        mo.write_bytes(compile_file(po))
        print(f"{po.relative_to(BASE_DIR)} -> {mo.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
