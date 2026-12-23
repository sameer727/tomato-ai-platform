"""Repair UTF-8 text that was double-encoded through a Windows ANSI code page.

PowerShell 5.1 `Get-Content` decodes BOM-less UTF-8 as the ANSI code page, so editing a
UTF-8 file there rewrites every non-ASCII character as the UTF-8 bytes of its mojibake
form. This reverses that exactly: map each character back to the byte Windows-1252
assigned it (including the five undefined control slots), then decode as UTF-8.

Files are only rewritten when the whole file round-trips cleanly, so partially damaged
text is reported instead of being guessed at.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Windows-1252 leaves 0x81, 0x8D, 0x8F, 0x90, 0x9D undefined; Windows returns the byte
# value itself for those, so the reverse table has to include them explicitly.
_UNDEFINED = {0x81, 0x8D, 0x8F, 0x90, 0x9D}
REVERSE: dict[str, int] = {}
for byte in range(0x80, 0x100):
    if byte in _UNDEFINED:
        REVERSE[chr(byte)] = byte
        continue
    try:
        REVERSE[bytes([byte]).decode("cp1252")] = byte
    except UnicodeDecodeError:
        REVERSE[chr(byte)] = byte

MARKERS = ("Ã", "Â", "â€", "ï»¿")
SKIP_PARTS = {"node_modules", "dist", ".git", "artifacts"}
SUFFIXES = {".tsx", ".ts", ".css", ".html", ".svg"}


def is_suspect(text: str) -> bool:
    return any(m in text for m in MARKERS)


def repair(text: str) -> tuple[str | None, str | None]:
    # PowerShell wrote a literal BOM; it carries no meaning inside these source files.
    text = text.lstrip("\ufeff")
    raw = bytearray()
    for ch in text:
        code = ord(ch)
        if code < 0x80:
            raw.append(code)
        elif ch in REVERSE:
            raw.append(REVERSE[ch])
        else:
            return None, f"character {ch!r} (U+{code:04X}) has no Windows-1252 byte"
    try:
        return bytes(raw).decode("utf-8"), None
    except UnicodeDecodeError as exc:
        return None, f"bytes are not valid UTF-8 ({exc.reason} at {exc.start})"


def targets() -> list[Path]:
    roots = [ROOT / "apps" / "admin" / "src", ROOT / "apps" / "admin" / "index.html"]
    files: list[Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
        elif root.exists():
            files.extend(p for p in root.rglob("*") if p.suffix in SUFFIXES)
    return sorted(p for p in files if not (SKIP_PARTS & set(p.parts)))


def main() -> int:
    changed, blocked = 0, []
    for path in targets():
        original = path.read_text(encoding="utf-8", errors="replace")
        if not is_suspect(original):
            continue
        fixed, why = repair(original)
        if fixed is None or fixed == original:
            blocked.append((path, why))
            continue
        path.write_text(fixed, encoding="utf-8")
        changed += 1
        print(f"repaired {path.relative_to(ROOT)}")

    for path, why in blocked:
        print(f"BLOCKED {path.relative_to(ROOT)}: {why}", file=sys.stderr)

    residual = [p.relative_to(ROOT) for p in targets() if is_suspect(p.read_text(encoding="utf-8", errors="replace"))]
    print("files repaired: {} / residual: {}".format(changed, len(residual)))
    if residual:
        print("STILL SUSPECT:", *residual, sep="\n  ")
    return 0 if not residual else 1


if __name__ == "__main__":
    sys.exit(main())
