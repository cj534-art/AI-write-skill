"""Read-only citation-key and BibTeX merge preflight for explicit UTF-8 inputs."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import sys
import unicodedata


HEADER = re.compile(r"(?m)^[ \t]*@([a-zA-Z]+)\s*([({])")
CITE = re.compile(
    r"\\(?:[cC]ite(?:p|t|alp|alt|author|yearpar|year)?|[pP]arencite|"
    r"[tT]extcite|[aA]utocite|[fF]ootcite|[sS]upercite|nocite)\*?"
    r"\s*(?:\[[^\]]*\]\s*){0,2}\{([^{}]*)\}"
)
LITERAL = re.compile(r"\\begin\{(verbatim\*?|lstlisting|minted|comment)\}.*?\\end\{\1\}", re.S)


def bib_fields(data, start, end, location):
    """Split on top-level commas, retaining nested braces in titles."""
    parts = []
    depth, quoted, escaped = 0, False, False
    for pos in range(start, len(data)):
        ch = data[pos]
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == "{":
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
        elif not depth and ch == '"':
            quoted = not quoted
        elif not quoted and not depth and ch in (",", end):
            parts.append(data[start:pos].strip())
            if ch == end:
                return parts, pos + 1
            start = pos + 1
    raise ValueError("{} 的条目缺少结束符".format(location))


def read_bib(path, data):
    offset = 0
    while True:
        match = HEADER.search(data, offset)
        if not match:
            break
        loc = "{}:{}".format(path, data.count("\n", 0, match.start()) + 1)
        end = "}" if match[2] == "{" else ")"
        parts, offset = bib_fields(data, match.end(), end, loc)
        if match[1].lower() in ("comment", "preamble", "string"):
            continue
        key = parts[0]
        if not key or re.search(r"[\s=]", key):
            raise ValueError("{} 无法识别引用键".format(loc))
        fields = {}
        for part in parts[1:]:
            name, sep, value = part.partition("=")
            if not sep:
                continue
            value = value.strip()
            if value[:1] in ('"', '{') and value[-1:] in ('"', '}'):
                value = value[1:-1]
            fields[name.strip().lower()] = value.strip()
        doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "",
                     fields.get("doi", "").casefold())
        title = unicodedata.normalize("NFKC", fields.get("title", "")).casefold()
        title = re.sub(r"[\W_]+", "", title)
        yield key, loc, doi, title


def read_cites(path, data):
    # Strip comments without treating an escaped percent as a comment.
    data = re.sub(r"(?m)(?<!\\)((?:\\\\)*)%[^\n]*", r"\1", data)
    data = LITERAL.sub(lambda m: "\n" * m[0].count("\n"), data)
    for match in CITE.finditer(data):
        loc = "{}:{}".format(path, data.count("\n", 0, match.start()) + 1)
        for key in match[1].split(","):
            key = key.strip()
            if key == "*" and match[0].startswith(r"\nocite"):
                continue
            yield key, loc


def audit(files):
    entries = []
    cites = defaultdict(list)
    for path in files:
        data = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() == ".bib":
            rows = list(read_bib(path, data))
            if not rows:
                raise ValueError("{} 未识别到常规 BibTeX 条目".format(path))
            entries.extend(rows)
        else:
            for key, loc in read_cites(path, data):
                cites[key].append(loc)

    by_key, by_doi, by_title = defaultdict(list), defaultdict(list), defaultdict(list)
    keys = set()
    for row in entries:
        key, _, doi, title = row
        keys.add(key)
        by_key[key.casefold()].append(row)
        if doi:
            by_doi[doi].append(row)
        if title:
            by_title[title].append(row)
    print("扫描 {} 条文献，{} 个不同键，正文出现 {} 种引用键。".format(
        len(entries), len(keys), len(cites)))
    count = 0
    for key, locations in sorted(cites.items()):
        if key not in keys:
            count += 1
            issue = "缺少引用键" if key else "空引用"
            if key.casefold() in by_key:
                issue = "引用键大小写不一致"
            print("[{}] {}  {}".format(issue, key, "、".join(locations)))

    def report(label, group):
        print("[{}] {}".format(label, " | ".join(
            "{} @ {}".format(row[0], row[1]) for row in group)))

    for group in by_key.values():
        if len(group) < 2:
            continue
        conflict = any(len({r[i] for r in group if r[i]}) > 1 for i in (2, 3))
        report("同键信息冲突" if conflict else "重复键或仅大小写不同", group)
        count += 1

    for label, index in (("同 DOI 异键", by_doi), ("同题名异键候选", by_title)):
        for group in index.values():
            if len({row[0].casefold() for row in group}) < 2:
                continue
            if index is by_title and group[0][2] and len({r[2] for r in group}) == 1:
                continue  # Already reported by DOI.
            report(label, group)
            count += 1
    print("待核 {} 组。仅检查显式文件中的常见语法，未联网核实文献。".format(count))
    return int(count > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path, help="一个或多个 .bib，可附加 .tex 文件")
    args = parser.parse_args()
    if not any(p.suffix.lower() == ".bib" for p in args.files):
        parser.error("至少提供一份 .bib 文件")
    if any(p.suffix.lower() not in (".bib", ".tex") for p in args.files):
        parser.error("只接受 .bib 和 .tex 文件")
    try:
        return audit(list(dict.fromkeys(args.files)))
    except (OSError, ValueError) as exc:
        print("检查失败：{}".format(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
