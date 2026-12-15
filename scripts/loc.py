"""Reproducible LOC counter: non-blank, non-comment lines for app and test code.
Usage: python scripts/loc.py [--json]
Rules: .py skips blank lines, '#' comment lines and docstring-only lines; .js skips blank, '//' and /* */ lines;
.sql skips blank and '--' lines; .html/.css/.ini count non-blank, non-comment lines.  Vendored libraries (www/lib) are excluded."""
import os, re, sys, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {"data", "__pycache__", "lib", ".git", "screens"}
EXT = {".py": "Python", ".js": "JavaScript", ".sql": "SQL", ".html": "HTML", ".css": "CSS", ".ini": "INI", ".sh": "Shell", ".bat": "Batch"}


def count(path, ext):
    total = blank = comment = 0
    in_block = False
    in_doc = False
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            total += 1
            if not s:
                blank += 1
                continue
            if ext == ".py":
                if in_doc:
                    comment += 1
                    if s.count('"""') % 2 == 1:
                        in_doc = False
                    continue
                if s.startswith('"""') or s.startswith('r"""'):
                    comment += 1
                    if s.count('"""') % 2 == 1:
                        in_doc = True
                    continue
                if s.startswith("#"):
                    comment += 1
            elif ext in (".js", ".css"):
                if in_block:
                    comment += 1
                    if "*/" in s:
                        in_block = False
                    continue
                if s.startswith("/*"):
                    comment += 1
                    if "*/" not in s:
                        in_block = True
                    continue
                if s.startswith("//"):
                    comment += 1
            elif ext == ".sql":
                if s.startswith("--"):
                    comment += 1
            elif ext == ".ini":
                if s.startswith(";") or s.startswith("#"):
                    comment += 1
            elif ext in (".sh", ".bat"):
                if s.startswith("#") or s.lower().startswith("rem ") or s.startswith("::"):
                    comment += 1
    return total, blank, comment


def main():
    out = {}
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = [d for d in dn if d not in SKIP]
        for f in fn:
            ext = os.path.splitext(f)[1].lower()
            if ext not in EXT:
                continue
            rel = os.path.relpath(os.path.join(dp, f), ROOT).replace("\\", "/")
            t, b, c = count(os.path.join(dp, f), ext)
            out[rel] = {"lang": EXT[ext], "total": t, "blank": b, "comment": c, "code": t - b - c, "test": rel.startswith("tests/")}
    if "--json" in sys.argv:
        print(json.dumps(out, indent=1))
        return
    langs = {}
    for r in out.values():
        l = langs.setdefault(r["lang"], [0, 0, 0, 0, 0])
        l[0] += 1; l[1] += r["total"]; l[2] += r["blank"]; l[3] += r["comment"]; l[4] += r["code"]
    print("%-12s %6s %8s %7s %8s %8s" % ("Language", "Files", "Lines", "Blank", "Comment", "Code"))
    for k, v in sorted(langs.items(), key=lambda kv: -kv[1][4]):
        print("%-12s %6d %8d %7d %8d %8d" % (k, v[0], v[1], v[2], v[3], v[4]))
    app = sum(r["code"] for r in out.values() if not r["test"])
    tst = sum(r["code"] for r in out.values() if r["test"])
    print("-" * 54)
    print("Application code: %d   Test code: %d   Total: %d" % (app, tst, app + tst))


if __name__ == "__main__":
    main()
