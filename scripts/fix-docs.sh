#!/usr/bin/env bash
# fix-docs.sh — mechanical fixes for issues flagged by verify-docs.sh.
#
# It fixes:
#   1. unclosed fenced code blocks (appends the matching closing fence)
#   2. MkDocs nav paths whose file exists only with different case
#   3. the known bad cross-doc link in docs/developer/faq.md
#
# It never guesses content.  U+FFFD replacement characters are reported with
# line numbers because only a human can restore the lost character.
#
# Usage: scripts/fix-docs.sh [--dry-run] [--all]
#   --dry-run   show changes, do not write files
#   --all       include archive/ and developer/reviews/ (default: skip them)
set -euo pipefail
REPO_DIR="${REPO_DIR:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
cd "$REPO_DIR"

PY="${PY:-}"
if [ -z "$PY" ]; then
  for cand in .venv/bin/python python3 python; do
    if command -v "$cand" >/dev/null 2>&1; then PY="$cand"; break; fi
  done
fi
[ -n "$PY" ] || { echo "fix-docs: no python found" >&2; exit 2; }

exec "$PY" - "$@" <<'PYTHON'
import argparse, re, sys
from pathlib import Path

try:
    import yaml
except Exception:
    yaml = None

FENCE = re.compile(r'^\s{0,3}(`{3,}|~{3,})(.*)$')

def fence_state(text):
    """Return (opening char, opening length, opening line) if a fence is open."""
    fence = None
    for i, line in enumerate(text.splitlines(), 1):
        m = FENCE.match(line)
        if fence is None:
            if m:
                fence = (m.group(1)[0], len(m.group(1)), i)
        else:
            ch, run, start = fence
            if m and m.group(1)[0] == ch and len(m.group(1)) >= run and not m.group(2).strip():
                fence = None
    return fence

def find_case(path: Path):
    parent = path.parent
    if not parent.is_dir():
        return None
    low = path.name.lower()
    for child in parent.iterdir():
        if child.name.lower() == low:
            return child
    return None

def walk_nav(node, out):
    if isinstance(node, dict):
        for v in node.values():
            walk_nav(v, out)
    elif isinstance(node, (list, tuple)):
        for v in node:
            walk_nav(v, out)
    elif isinstance(node, str) and not re.match(r'^[a-zA-Z][a-zA-Z0-9+.\-]*:', node):
        out.append(node.split('#')[0])

def main(argv):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--all', action='store_true')
    a = ap.parse_args(argv)

    dry = a.dry_run
    root = Path.cwd()
    docs = root / 'docs'
    changed = []

    # 1. unclosed code fences
    for p in sorted(docs.rglob('*.md')):
        rel = p.relative_to(root).as_posix()
        if not a.all and (rel.startswith('docs/archive/') or rel.startswith('docs/developer/reviews/')):
            continue
        text = p.read_text(encoding='utf-8', errors='replace')
        st = fence_state(text)
        if st:
            ch, run, line = st
            closing = '\n' + ch * run + '\n'
            print(f"FENCE  {rel}: append closing {ch*run} (open at line {line})")
            changed.append(rel)
            if not dry:
                if not text.endswith('\n'):
                    text += '\n'
                p.write_text(text + closing, encoding='utf-8')

    # 2. nav case fixes
    cfg = root / 'docs/mkdocs.yaml'
    if cfg.exists() and yaml:
        raw = cfg.read_text(encoding='utf-8')
        try:
            data = yaml.safe_load(raw) or {}
        except Exception as e:
            print(f"WARN   could not parse docs/mkdocs.yaml ({e}); nav fixes skipped")
            data = {}
        nav = []
        walk_nav(data.get('nav') or [], nav)
        nav_changed = False
        for n in nav:
            target = docs / n
            if target.exists():
                continue
            alt = find_case(target)
            if alt:
                rel_alt = alt.relative_to(docs).as_posix()
                print(f"NAV    {n} -> {rel_alt}")
                changed.append(str(cfg))
                nav_changed = True
                if not dry:
                    raw = raw.replace(n, rel_alt)
        if nav_changed and not dry:
            cfg.write_text(raw, encoding='utf-8')

    # 3. known bad cross-doc link
    mapping = {
        '../../README.md#-licensing': '../governance/index.md',
    }
    for p in sorted(docs.rglob('*.md')):
        text = p.read_text(encoding='utf-8', errors='replace')
        orig = text
        for old, new in mapping.items():
            if old in text:
                text = text.replace(old, new)
        if text != orig:
            print(f"LINK   {p.relative_to(root).as_posix()}")
            changed.append(str(p.relative_to(root)))
            if not dry:
                p.write_text(text, encoding='utf-8')

    # 4. report U+FFFD (not auto-fixable)
    for p in sorted(docs.rglob('*.md')):
        text = p.read_text(encoding='utf-8', errors='replace')
        if '\ufffd' in text:
            lines = [str(i) for i, l in enumerate(text.splitlines(), 1) if '\ufffd' in l]
            print(f"MANUAL {p.relative_to(root).as_posix()}: U+FFFD on lines {', '.join(lines[:10])}"
                  + (" ..." if len(lines) > 10 else ""))

    print("")
    if dry:
        print("dry-run: no files written")
    elif changed:
        print(f"{len(changed)} file(s) changed; review with git diff")
    else:
        print("nothing to fix")
    return 0

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
PYTHON