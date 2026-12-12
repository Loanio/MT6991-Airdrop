#!/usr/bin/env python3
"""Port isolated WonderTap WLAN changes from the A16 tree onto the A15 tree."""

from __future__ import annotations

import argparse
import difflib
import re
import shutil
from pathlib import Path


FEATURE = re.compile(r"WonderTap|WONDER(?:TAP)?|wondertap|wonder|_WON(?:_|\b)|won[A-Z][A-Za-z0-9_]*")
REQUIRED_FILES = (
    "Kbuild.main",
    "include/config.h",
    "include/precomp.h",
    "include/nic/adapter.h",
    "include/nic/wlan_def.h",
    "os/linux/gl_wondertap.c",
    "os/linux/include/gl_wondertap.h",
)


def feature_hunks(base: list[str], feature: list[str]) -> tuple[list[str], int]:
    """Apply changed source blocks that name WonderTap."""
    matcher = difflib.SequenceMatcher(a=base, b=feature, autojunk=False)
    edits = []
    selected_lines = 0
    for tag, start, end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            continue
        old_lines = base[start:end]
        new_lines = feature[new_start:new_end]
        if tag == "insert":
            selected = select_feature_blocks(new_lines)
            if selected:
                edits.append((start, end, selected))
                selected_lines += len(selected)
        elif tag == "delete":
            if FEATURE.search("".join(old_lines)):
                edits.append((start, end, []))
                selected_lines += len(old_lines)
        else:
            inner = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
            inner_edits = []
            for inner_tag, old_start, old_end, feature_start, feature_end in inner.get_opcodes():
                if inner_tag == "equal":
                    continue
                previous = old_lines[old_start:old_end]
                updated = new_lines[feature_start:feature_end]
                if inner_tag == "insert":
                    selected = select_feature_blocks(updated)
                    if selected:
                        inner_edits.append((old_start, old_end, selected))
                        selected_lines += len(selected)
                elif inner_tag == "delete":
                    if FEATURE.search("".join(previous)):
                        inner_edits.append((old_start, old_end, []))
                        selected_lines += len(previous)
                elif FEATURE.search("".join(previous + updated)):
                    inner_edits.append((old_start, old_end, updated))
                    selected_lines += len(previous) + len(updated)
            if inner_edits:
                merged = list(old_lines)
                for old_start, old_end, updated in reversed(inner_edits):
                    merged[old_start:old_end] = updated
                edits.append((start, end, merged))

    result = list(base)
    for start, end, new_lines in reversed(edits):
        result[start:end] = new_lines
    return result, selected_lines


def select_feature_blocks(lines: list[str]) -> list[str]:
    """Keep WonderTap preprocessor blocks and adjacent plain source statements."""
    selected: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue

        if re.match(r"\s*(#\s*(if|ifdef|ifndef)\b|if(?:n?def|eq|neq)\s*\()", line):
            block = [line]
            depth = 1
            index += 1
            while index < len(lines) and depth:
                current = lines[index]
                block.append(current)
                if re.match(r"\s*(#\s*(if|ifdef|ifndef)\b|if(?:n?def|eq|neq)\s*\()", current):
                    depth += 1
                elif re.match(r"\s*(#\s*endif\b|endif\b)", current):
                    depth -= 1
                index += 1
            if FEATURE.search("".join(block)):
                selected.extend(block)
            continue

        block = [line]
        index += 1
        while index < len(lines) and lines[index].strip() and not re.match(
            r"\s*(#\s*(if|ifdef|ifndef)\b|if(?:n?def|eq|neq)\s*\()", lines[index]
        ):
            block.append(lines[index])
            index += 1
        if FEATURE.search("".join(block)):
            selected.extend(block)
    return selected


def port_kbuild(base_text: str, feature_text: str) -> str:
    """Place the three WonderTap Kbuild blocks at their A15 top-level anchors."""
    patterns = (
        re.compile(
            r"ifneq \(\$\(filter \$\(MODULE_NAME\),[^\n]*\),\)\n"
            r"\s*CONFIG_SUPPORT_WONDERTAP=y\nendif"
        ),
        re.compile(
            r"ifeq \(\$\(CONFIG_SUPPORT_WONDERTAP\), y\)\n"
            r"\s*ccflags-y \+= -DCFG_SUPPORT_WONDERTAP=1\n"
            r"else\n\s*ccflags-y \+= -DCFG_SUPPORT_WONDERTAP=0\nendif"
        ),
        re.compile(
            r"ifeq \(\$\(CONFIG_SUPPORT_WONDERTAP\), y\)\n"
            r"\s*OS_OBJS \+= \$\(OS_DIR\)gl_wondertap\.o\nendif"
        ),
    )
    anchors = (
        "# ===== Before is project setting =====",
        "# Directory List",
        "# Platform Objects List",
    )
    blocks = []
    for pattern in patterns:
        match = pattern.search(feature_text)
        if not match:
            raise SystemExit(f"Could not locate WonderTap Kbuild block: {pattern.pattern}")
        blocks.append(match.group().rstrip() + "\n\n")
    for anchor, block in zip(anchors, blocks):
        if block.strip() in base_text:
            continue
        position = base_text.find(anchor)
        if position < 0:
            raise SystemExit(f"Could not locate A15 Kbuild insertion point: {anchor}")
        base_text = base_text[:position] + block + base_text[position:]
    return base_text


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--feature", type=Path, required=True)
    args = parser.parse_args()
    base_root = args.base.resolve()
    feature_root = args.feature.resolve()

    changed_files = 0
    changed_lines = 0
    for feature_path in feature_root.rglob("*"):
        if not feature_path.is_file():
            continue
        if feature_path.suffix not in {".c", ".h"} and not (
            feature_path.name.startswith("Kbuild") or feature_path.name == "Makefile"
        ):
            continue
        relative = feature_path.relative_to(feature_root)
        base_path = base_root / relative
        if relative.as_posix() == "Kbuild.main" and base_path.is_file():
            base_text = base_path.read_text(encoding="utf-8", errors="surrogateescape")
            feature_text = feature_path.read_text(encoding="utf-8", errors="surrogateescape")
            merged_text = port_kbuild(base_text, feature_text)
            if merged_text != base_text:
                base_path.write_bytes(merged_text.encode("utf-8", errors="surrogateescape"))
                changed_files += 1
                changed_lines += 11
                print("ported Kbuild.main: WonderTap target, flag, and object blocks")
            continue
        if not base_path.is_file():
            feature_text = feature_path.read_text(encoding="utf-8", errors="surrogateescape")
            if FEATURE.search(feature_text):
                base_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(feature_path, base_path)
                changed_files += 1
                changed_lines += len(feature_text.splitlines())
                print(f"added {relative.as_posix()}")
            continue

        base_lines = base_path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
        feature_lines = feature_path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
        if base_lines == feature_lines:
            continue
        merged, selected = feature_hunks(base_lines, feature_lines)
        if selected == 0:
            continue
        base_path.write_bytes("".join(merged).encode("utf-8", errors="surrogateescape"))
        changed_files += 1
        changed_lines += selected
        print(f"ported {relative.as_posix()}: {selected} changed lines")

    missing = [name for name in REQUIRED_FILES if not (base_root / name).is_file()]
    if missing:
        raise SystemExit("Required WonderTap source files are missing: " + ", ".join(missing))
    config = (base_root / "include/config.h").read_text(encoding="utf-8", errors="surrogateescape")
    kbuild = (base_root / "Kbuild.main").read_text(encoding="utf-8", errors="surrogateescape")
    if "#define CFG_SUPPORT_WONDERTAP 0" not in config:
        raise SystemExit("A15 WonderTap config defaults were not ported")
    if "OS_OBJS += $(OS_DIR)gl_wondertap.o" not in kbuild:
        raise SystemExit("A15 WonderTap Kbuild object was not ported")
    if changed_files < 29 or changed_lines < 200:
        raise SystemExit(
            f"Incomplete WonderTap port: {changed_files} files, {changed_lines} lines"
        )
    print(f"WonderTap port complete: {changed_files} files, {changed_lines} changed lines")


if __name__ == "__main__":
    main()
