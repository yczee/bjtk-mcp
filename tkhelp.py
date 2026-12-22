"""On-demand, read-only search in the installed Qt Help pack. Do not copy the help pack."""

import html, re, sqlite3, zlib
from pathlib import Path
from functools import lru_cache
from contextlib import closing
from tkstore import digest, simple
from tkoffline import _require
from tkvendor import PROGRAM, QCH_HASH

QCH = PROGRAM.parent / "documentation" / "tkmanual.qch"


@lru_cache(maxsize=1)
def pages():
    _require(
        QCH_HASH and simple(QCH) and QCH.resolve() == QCH and digest(QCH) == QCH_HASH,
        "本机同控帮助包已变更，需重新核实版本",
    )
    found = []
    with closing(sqlite3.connect(QCH.as_uri() + "?mode=ro&immutable=1", uri=True)) as con:
        query = "SELECT f.Name,f.Title,d.Data FROM FileNameTable f JOIN FileDataTable d ON f.FileId=d.Id WHERE f.Name LIKE '%.htm%'"
        for name, title, blob in con.execute(query):
            raw = zlib.decompress(blob[4:])
            try:
                s = raw.decode("utf-8-sig")
            except UnicodeError:
                s = raw.decode("gb18030", errors="replace")
            s = re.sub(r"(?is)<(script|head|style)\b.*?</\1>", "", s)
            s = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())
            found.append((Path(name).name, title or "", s))
    return found


def search(query, limit=5):
    _require(
        query.strip() and len(query) <= 64 and type(limit) is int and 1 <= limit <= 12,
        "请输入 1 到 64 个字，最多返回 12 项",
    )
    q = query.strip().casefold()
    hits = []
    for name, title, s in pages():
        at = s.casefold().find(q)
        if at < 0 and q not in title.casefold():
            continue
        start = max(0, at - 32)
        hits.append(
            (
                int(q in title.casefold()),
                s.casefold().count(q),
                dict(page=name, title=title, fragment=s[start : start + 125]),
            )
        )
    return dict(
        source="installed_qt_help",
        file=str(QCH),
        indexed=len(pages()),
        matches=len(hits),
        results=[z[2] for z in sorted(hits, key=lambda v: v[:2], reverse=True)[:limit]],
        note="帮助主题不代表当前录波模式可用。检索不会操作界面或硬件。",
    )
