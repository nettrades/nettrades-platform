#!/usr/bin/env bash
# verify-docs.sh — documentation validator for the MkDocs site.
#
# Unlike a terminology grep, this checks that the documentation is CORRECT:
# it builds the site, then verifies every relative link, image, heading
# anchor, code fence and the file encoding of the pages that ship.
#
# Usage:  scripts/verify-docs.sh [options]
#
# Options:
#   --config PATH      mkdocs config (default: docs/mkdocs.yaml, then mkdocs.yml)
#   --all              also check pages excluded by default (archive, reviews)
#   --include GLOB     add an include glob (repeatable)
#   --exclude GLOB     add an exclude glob (repeatable)
#   --external         also check http(s) links (network, slow)
#   --build-mode MODE  strict | normal | none  (default: strict)
#   --no-build         alias for --build-mode none
#   --no-orphans       do not warn about pages missing from nav
#   --strict           warnings fail too
#   --allow-cyrillic   do not flag Cyrillic (possible UTF-8 mojibake)
#   -q, --quiet        print only failures
#   -h, --help         this text
#
# Exit codes: 0 ok, 1 documentation errors, 2 could not run.
#
# CI note:
#   `mkdocs build --strict` alone is not a link gate.  --strict promotes
#   WARNING to failure, but MkDocs emits missing-link and missing-anchor
#   messages at INFO unless docs/mkdocs.yaml has:
#     validation:
#       links:
#         not_found: warn
#         anchors: warn
#   This script still checks links and anchors itself, so it catches them
#   even when MkDocs is older than 1.6.
set -euo pipefail

REPO_DIR="${REPO_DIR:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
cd "$REPO_DIR"

PY="${PY:-}"
if [ -z "$PY" ]; then
  for cand in .venv/bin/python python3 python; do
    if command -v "$cand" >/dev/null 2>&1; then
      if "$cand" -c 'import mkdocs' >/dev/null 2>&1; then PY="$cand"; break; fi
      [ -z "$PY" ] && PY="$cand"
    fi
  done
fi
[ -n "$PY" ] || { echo "verify-docs: no python found" >&2; exit 2; }

echo "verify-docs: repo $REPO_DIR (HEAD $(git rev-parse --short HEAD 2>/dev/null || echo none))"
exec "$PY" - "$@" <<'PYTHON'
import argparse, fnmatch, os, re, shutil, subprocess, sys, tempfile, urllib.parse
from pathlib import Path

try:
    import yaml
except Exception:
    yaml = None

# ---------------------------------------------------------------- regexes ---
SCHEME      = re.compile(r'^[a-zA-Z][a-zA-Z0-9+.\-]*:')
FENCE       = re.compile(r'^\s{0,3}(`{3,}|~{3,})(.*)$')
LINK        = re.compile(r'(!?)\[([^\]]*)\]\(\s*(?:<([^>]+)>|([^)\s]+))(?:\s+"[^"]*")?\s*\)')
REFDEF      = re.compile(r'^\s{0,3}\[([^\]]+)\]:\s*<?(\S+?)>?(?:\s+.*)?$')
HTML_HREF   = re.compile(r'href\s*=\s*["\']([^"\']+)["\']')
HTML_ID     = re.compile(r'<[A-Za-z][^>]*\b(?:id|name)\s*=\s*["\']([^"\']+)["\']')
INLINE_CODE = re.compile(r'(`+)[^`]*?\1')
CYRILLIC    = re.compile(r'[\u0400-\u04FF]')
HEADING     = re.compile(r'^#{1,6}\s+(.*?)\s*#*\s*$', re.M)
# Tier names before ADR-031.  "Sub Hub" (any spelling) is now the Coordinator
# and "spoke" is now the NODE.  A word joined to a path, file or service name
# by - _ . or / (spoke-agent.py, nettrades-spoke, /opt/nettrades/spoke/,
# hub-and-spoke) is a name, not prose, and is not matched.
OLD_SUBHUB  = re.compile(r'(?<![\w-])sub[- ]?hubs?(?![\w-])', re.I)
OLD_SPOKE   = re.compile(r'(?<![\w./-])spokes?(?![\w./-])', re.I)
# A line that explains the rename ("formerly called spoke", "ADR-031") may
# name the old terms.
RENAME_NOTE = re.compile(r'formerly|ADR-031', re.I)

# ---------------------------------------------------------------- report ----
class Report:
    def __init__(self):
        self.errors, self.warnings, self.notes = [], [], []
    def err(self, where, msg):  self.errors.append((where, msg))
    def warn(self, where, msg): self.warnings.append((where, msg))
    def note(self, msg):        self.notes.append(msg)

# ---------------------------------------------------------------- helpers ---
def strip_fences(text):
    """Return (lines outside fenced code, unclosed fence line numbers).

    Fences are 3+ backticks or 3+ tildes.  A closing fence must use the same
    character and be at least as long as the opening fence.  This state
    machine is what makes an unclosed fence an error rather than silently
    turning the rest of the page into code.
    """
    outside, unclosed, fence = [], [], None
    for i, line in enumerate(text.splitlines(), 1):
        m = FENCE.match(line)
        if fence is None:
            if m:
                fence = (m.group(1)[0], len(m.group(1)), i)
            else:
                outside.append((i, line))
        else:
            ch, run, start = fence
            if m and m.group(1)[0] == ch and len(m.group(1)) >= run and not m.group(2).strip():
                fence = None
    if fence is not None:
        unclosed.append(fence[2])
    return outside, unclosed

def slug_fallback(text):
    s = text.strip().lower()
    s = re.sub(r'[^\w\s\-]', '', s)
    return re.sub(r'\s+', '-', s)

class AnchorIndex:
    """Heading / HTML ids per markdown file.

    Uses the same Python-Markdown toc extension MkDocs uses, so duplicate
    headings get _1/_2 (not -1) and attr_list {#id} is honoured.  Falls back
    to a slug approximation if python-markdown is unavailable.
    """
    def __init__(self, md_factory):
        self.cache, self.factory = {}, md_factory
    def ids(self, path: Path):
        key = str(path)
        if key in self.cache:
            return self.cache[key]
        text = path.read_text(encoding='utf-8', errors='replace')
        ids, md = set(), None
        try:
            md = self.factory()
        except Exception:
            md = None
        if md is not None:
            try:
                md.reset()
                html = md.convert(text)
                def walk(tokens):
                    for t in tokens:
                        if t.get('id'):
                            ids.add(t['id'])
                        walk(t.get('children') or [])
                walk(getattr(md, 'toc_tokens', None) or [])
                for m in HTML_ID.finditer(html):
                    ids.add(m.group(1))
            except Exception:
                ids = set()
        if not ids:
            for m in HEADING.finditer(text):
                ids.add(slug_fallback(m.group(1)))
            for m in HTML_ID.finditer(text):
                ids.add(m.group(1))
        self.cache[key] = ids
        return ids

def make_md_factory(exts, confs):
    try:
        import markdown
    except Exception:
        return None
    exts = list(exts or [])
    if not exts:
        exts = ['toc', 'attr_list', 'tables', 'fenced_code']
    if 'toc' not in exts and 'markdown.extensions.toc' not in exts:
        exts.append('toc')
    def build():
        return markdown.Markdown(extensions=exts, extension_configs=dict(confs or {}))
    try:
        build()
        return build
    except Exception:
        return lambda: markdown.Markdown(extensions=['toc', 'attr_list'])

def load_config(path: Path, rep: Report):
    data = {'path': path, 'docs_dir': None, 'nav': [], 'markdown_extensions': [],
            'mdx_configs': {}, 'validation': {}, 'not_in_nav': ''}
    try:
        from mkdocs.config import load_config as mk_load
        c = mk_load(str(path))
        data['docs_dir'] = c.get('docs_dir')
        data['nav'] = c.get('nav') or []
        data['markdown_extensions'] = list(c.get('markdown_extensions') or [])
        data['mdx_configs'] = dict(c.get('mdx_configs') or {})
        data['validation'] = c.get('validation') or {}
        data['not_in_nav'] = c.get('not_in_nav') or ''
        return data
    except Exception as e:
        rep.note("could not load config with mkdocs (%s); trying plain YAML" % e)
    if yaml is None:
        return None
    raw = path.read_text(encoding='utf-8')
    raw = "\n".join(l for l in raw.splitlines() if '!!python' not in l)
    try:
        d = yaml.safe_load(raw) or {}
    except Exception as e:
        rep.note("YAML fallback failed: %s" % e)
        return None
    data.update(docs_dir=d.get('docs_dir') or 'docs', nav=d.get('nav') or [],
                markdown_extensions=d.get('markdown_extensions') or [],
                mdx_configs=d.get('mdx_configs') or {},
                validation=d.get('validation') or {},
                not_in_nav=d.get('not_in_nav') or '')
    return data

def walk_nav(node, out):
    if isinstance(node, dict):
        for v in node.values():
            walk_nav(v, out)
    elif isinstance(node, (list, tuple)):
        for v in node:
            walk_nav(v, out)
    elif isinstance(node, str):
        if not SCHEME.match(node):
            out.append(node.split('#')[0])

def case_hint(p: Path) -> str:
    parent = p.parent
    if not parent.is_dir():
        return ""
    low = p.name.lower()
    for child in parent.iterdir():
        if child.name.lower() == low:
            return " (case mismatch: actual file is %s)" % child.name
    return ""

# ---------------------------------------------------------------- checks ----
def check_encoding(rel, path, rep, allow_cyrillic):
    try:
        text = path.read_bytes().decode('utf-8')
    except UnicodeDecodeError as e:
        rep.err(rel, "not valid UTF-8: %s" % e)
        return
    if '\ufffd' in text:
        rep.err(rel, "contains U+FFFD replacement character (encoding damage)")
    if allow_cyrillic:
        return
    hits = [(i, l) for i, l in enumerate(text.splitlines(), 1) if CYRILLIC.search(l)]
    for i, l in hits[:5]:
        rep.warn("%s:%d" % (rel, i),
                 "Cyrillic characters (possible UTF-8 mojibake): %s" % l.strip()[:90])
    if len(hits) > 5:
        rep.warn(rel, "... and %d more lines with Cyrillic characters" % (len(hits) - 5))

def check_fences(rel, path, rep):
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except Exception:
        return
    _, unclosed = strip_fences(text)
    for line in unclosed:
        rep.err("%s:%d" % (rel, line), "unclosed code fence (swallows the rest of the page)")

def check_tier_names(rel, path, rep):
    """Report old tier names in prose (ADR-031: HUB / Coordinator / NODE).

    Fenced code, inline code and lines that explain the rename are skipped,
    so commands, diagrams, file names and the glossary's history notes are
    left alone.  Each hit is an error: the menu-visible docs must use the
    current names.
    """
    text = path.read_text(encoding='utf-8', errors='replace')
    outside, _ = strip_fences(text)
    # A table whose header row has a "Formerly" column maps new names to old
    # ones, so every row of it may name an old tier.  The table ends at the
    # first line that is not a table row.
    rename_table, prev = False, None
    for lineno, line in outside:
        prose = INLINE_CODE.sub('', line)
        is_row = prose.lstrip().startswith('|')
        if not is_row:
            rename_table = False
        elif prev is None or prev != lineno - 1:
            rename_table = bool(RENAME_NOTE.search(prose))
        prev = lineno if is_row else None
        if rename_table or RENAME_NOTE.search(prose):
            continue
        for rx, new in ((OLD_SUBHUB, 'Coordinator'), (OLD_SPOKE, 'NODE')):
            m = rx.search(prose)
            if m:
                rep.err("%s:%d" % (rel, lineno),
                        "old tier name %r: use %s (ADR-031)" % (m.group(0), new))

def check_links(rel, path, docs_dir, anchor_idx, rep, external, repo_root):
    text = path.read_text(encoding='utf-8', errors='replace')
    outside, _ = strip_fences(text)
    counts = {'links': 0, 'anchors': 0}

    def handle(lineno, raw, is_img):
        raw = (raw or '').strip()
        if not raw or raw == '#':
            return
        if SCHEME.match(raw) or raw.startswith('//'):
            if raw.lower().startswith(('http://', 'https://')):
                external.append(raw)
            return
        target = urllib.parse.unquote(raw)
        path_part, _, frag = target.partition('#')
        path_part = path_part.split('?')[0]
        if path_part == '':
            target_md = path
        else:
            if path_part.endswith('/'):
                path_part += 'index.md'
            if path_part.startswith('/'):
                tp = (docs_dir / path_part.lstrip('/')).resolve()
            else:
                tp = (path.parent / path_part).resolve()
            if not tp.exists():
                if path_part.endswith('.html') and tp.with_suffix('.md').exists():
                    rep.warn("%s:%d" % (rel, lineno),
                             "link uses .html (%s); use %s - MkDocs maps .md to the page URL"
                             % (path_part, tp.with_suffix('.md').name))
                    return
                rep.err("%s:%d" % (rel, lineno),
                        "%s target not found: %s%s" % ('image' if is_img else 'link',
                                                       path_part, case_hint(tp)))
                return
            if not tp.is_file():
                rep.err("%s:%d" % (rel, lineno), "link target is not a file: %s" % path_part)
                return
            counts['links'] += 1
            target_md = tp if tp.suffix.lower() == '.md' else None
        if frag and target_md is not None:
            # README.md is rendered by GitHub, not by MkDocs.  Its anchors use
            # GitHub's slugifier (emoji becomes a leading "-").  Python-Markdown
            # strips that leading "-", so anchor checks against README.md are
            # false positives here.
            if target_md.name == 'README.md' or path.name == 'README.md':
                return
            counts['anchors'] += 1
            ids = anchor_idx.ids(target_md)
            if frag not in ids:
                hint = ""
                low = frag.lower()
                for i in ids:
                    if i.lower() == low:
                        hint = " (case mismatch: use #%s)" % i
                        break
                rep.err("%s:%d" % (rel, lineno),
                        "anchor not found: %s#%s%s"
                        % (path_part or target_md.name, frag, hint))

    for lineno, line in outside:
        line = INLINE_CODE.sub('', line)
        for m in LINK.finditer(line):
            handle(lineno, m.group(3) or m.group(4), m.group(1) == '!')
        for m in REFDEF.finditer(line):
            handle(lineno, m.group(2), False)
        for m in HTML_HREF.finditer(line):
            handle(lineno, m.group(1), False)
    return counts

def check_external(urls, rep, timeout=8):
    import urllib.request
    seen, bad = set(), 0
    for u in urls:
        if u in seen:
            continue
        seen.add(u)
        try:
            req = urllib.request.Request(u, method='HEAD',
                                         headers={'User-Agent': 'verify-docs/1'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if r.status >= 400:
                    rep.warn(u, "external link HTTP %d" % r.status); bad += 1
        except Exception as e:
            rep.warn(u, "external link failed: %s" % str(e)[:100]); bad += 1
    return len(seen), bad

def run_build(cfg_path, rep, mode):
    """Run the MkDocs build in a temporary directory.

    mode:
      strict  -> `mkdocs build --strict` (CI gate; needs validation: block)
      normal  -> `mkdocs build` (render test only)
      none    -> skip
    """
    if mode == 'none':
        return True
    tmp = tempfile.mkdtemp(prefix='verify-docs-site-')
    try:
        # `--strict` is a `build` subcommand option; inserting it before
        # `build` gives "No such option: --strict".
        cmd = [sys.executable, '-m', 'mkdocs', 'build']
        if mode == 'strict':
            cmd.append('--strict')
        cmd += ['-f', str(cfg_path), '-d', tmp]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-25:]
            rep.err('build', "mkdocs build (%s) failed (exit %d)" % (mode, proc.returncode))
            for line in tail:
                rep.note("  " + line)
            return False
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

# ---------------------------------------------------------------- main -----
def main(argv):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument('--config')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--include', action='append', default=[])
    ap.add_argument('--exclude', action='append', default=[])
    ap.add_argument('--external', action='store_true')
    ap.add_argument('--build-mode', choices=['strict', 'normal', 'none'], default=None)
    ap.add_argument('--no-build', action='store_true')
    ap.add_argument('--no-orphans', action='store_true')
    ap.add_argument('--strict', action='store_true')
    ap.add_argument('--allow-cyrillic', action='store_true')
    ap.add_argument('-q', '--quiet', action='store_true')
    a = ap.parse_args(argv)

    build_mode = a.build_mode or ('none' if a.no_build else 'strict')

    rep = Report()
    repo_root = Path.cwd().resolve()

    cfg_path = None
    for cand in ([a.config] if a.config else []) + ['docs/mkdocs.yaml', 'docs/mkdocs.yml', 'mkdocs.yml']:
        if cand and Path(cand).exists():
            cfg_path = Path(cand); break
    if cfg_path is None:
        print("verify-docs: no mkdocs config found (looked for docs/mkdocs.yaml, mkdocs.yml)", file=sys.stderr)
        return 2

    cfg = load_config(cfg_path, rep)
    if cfg is None:
        print("verify-docs: could not read %s" % cfg_path, file=sys.stderr)
        return 2

    docs_dir = Path(cfg['docs_dir'] or 'docs')
    if not docs_dir.is_absolute():
        docs_dir = (cfg_path.parent / docs_dir) if (cfg_path.parent / docs_dir).exists() else (repo_root / docs_dir)
    docs_dir = docs_dir.resolve()

    # 1. build
    if build_mode != 'none':
        if subprocess.run([sys.executable, '-c', 'import mkdocs'],
                          capture_output=True).returncode != 0:
            print("verify-docs: mkdocs is not installed in %s" % sys.executable, file=sys.stderr)
            return 2
        run_build(cfg_path, rep, build_mode)

    # 2. nav
    nav = []
    walk_nav(cfg['nav'], nav)
    nav_set = set(n.replace('\\', '/').lstrip('./') for n in nav)
    for n in sorted(nav_set):
        if not (docs_dir / n).exists():
            rep.err("nav", "nav entry points to a missing page: %s" % n)

    # 3. pages
    md_files = sorted(docs_dir.rglob('*.md'))
    excludes = list(a.exclude)
    if not a.all:
        excludes += ['docs/archive/**', 'docs/developer/reviews/**']
    extra = []
    readme = repo_root / 'README.md'
    if readme.exists():
        extra.append(readme)

    def rel_root(p):
        try:
            return p.resolve().relative_to(repo_root).as_posix()
        except ValueError:
            return str(p)

    included = []
    for p in md_files:
        rel = rel_root(p)
        if any(fnmatch.fnmatch(rel, pat) for pat in excludes):
            continue
        included.append(p)

    # orphan pages
    ni = [x.strip() for x in str(cfg['not_in_nav']).splitlines() if x.strip()] if cfg['not_in_nav'] else []
    if not a.no_orphans:
        for p in included:
            rel_docs = p.resolve().relative_to(docs_dir).as_posix()
            if rel_docs not in nav_set:
                rel = rel_root(p)
                if any(fnmatch.fnmatch(rel_docs, pat) for pat in ni):
                    continue
                rep.warn(rel, "page not in nav (no reader can reach it from the menu)")

    # 4. per-file checks
    md_factory = make_md_factory(cfg['markdown_extensions'], cfg['mdx_configs'])
    anchor_idx = AnchorIndex(md_factory)
    external = []
    total = {'links': 0, 'anchors': 0}
    for p in included:
        rel = rel_root(p)
        check_encoding(rel, p, rep, a.allow_cyrillic)
        check_fences(rel, p, rep)
        check_tier_names(rel, p, rep)
        rel_docs = None
        try:
            rel_docs = p.resolve().relative_to(docs_dir).as_posix()
        except ValueError:
            pass
        if a.all or rel_docs is None or rel_docs in nav_set:
            c = check_links(rel, p, docs_dir, anchor_idx, rep, external, repo_root)
            total['links'] += c['links']; total['anchors'] += c['anchors']
    for p in extra:
        rel = rel_root(p)
        check_encoding(rel, p, rep, a.allow_cyrillic)
        check_fences(rel, p, rep)
        check_tier_names(rel, p, rep)
        c = check_links(rel, p, docs_dir, anchor_idx, rep, external, repo_root)
        total['links'] += c['links']; total['anchors'] += c['anchors']

    # 5. external (opt-in)
    ext_n = 0
    if a.external:
        ext_n, _ = check_external(sorted(set(external)), rep)

    # 6. report
    if not a.quiet:
        for w in rep.warnings:
            print("WARN   %-44s %s" % (w[0], w[1]))
        for n in rep.notes:
            print("note   %s" % n)
    for e in rep.errors:
        print("ERROR  %-44s %s" % (e[0], e[1]))

    # config validation note
    # config validation note
    # mkdocs >= 1.6 returns `cfg['validation']` as a `Validation` dataclass
    # (with `.links`), not a dict.  Handle both shapes so the note only
    # fires when the block is actually missing.
    v = cfg.get('validation')
    links_cfg = None
    if isinstance(v, dict):
        links_cfg = v.get('links')
    elif v is not None and hasattr(v, 'links'):
        links_cfg = v.links  # mkdocs 1.6 Validation dataclass

    if links_cfg is None and not a.quiet:
        print("note   no mkdocs validation.links block found - add "
              "validation.links.{not_found,anchors}: warn so --strict gates links/anchors")

    print("")
    print("pages checked: %d (+%d root)   links: %d   anchors: %d   external: %d"
          % (len(included), len(extra), total['links'], total['anchors'], ext_n))
    print("errors: %d   warnings: %d" % (len(rep.errors), len(rep.warnings)))
    if rep.errors or (a.strict and rep.warnings):
        print("docs: FAILED")
        return 1
    print("docs: OK")
    return 0

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
PYTHON