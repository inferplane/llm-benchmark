"""Put the published FinQA detail reports in the site's shared frame.

`docs/finqa-results/*.html` is written by several generators (bench.finqa,
bench.finqa_audited, bench.finqa_compare, the frozen *_benchmark.py
extensions and bench.model_extension). Most of them are hashed into frozen
run contracts, so their inline templates cannot change. This step instead
adds the shared navigation and `docs/report.css` (palette and type from
`docs/site.css`) to each page after it is written. Only the page chrome
changes: the generator's own back-link becomes a breadcrumb and the report
body is left byte-for-byte as generated (`selfcheck` verifies it).

    uv run python3 -m bench.site_frame            # frame every report (idempotent)
    uv run python3 -m bench.site_frame selfcheck  # offline check
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "docs" / "finqa-results"
MARK = "<!-- site-frame -->"
CSS_VERSION = "20261204"

NAV = (
    '<nav class="site-nav" aria-label="벤치마크"><div class="site-nav-inner">'
    '<a class="site-nav-brand" href="../index.html">LLM 벤치마크</a><div class="site-nav-links">'
    '<a href="../index.html">번역 품질</a>'
    '<a href="../finqa.html" aria-current="true">FinQA · 감사 20문항</a>'
    '<a href="../tatqa.html">TAT-QA · 200문항</a>'
    '<a href="../models/">모델이 만든 미디어아트</a></div></div></nav>'
)
CRUMB = '<p class="report-crumb"><a href="../finqa.html">← FinQA 대시보드</a> · 상세 보고서</p>'

# The generators' own back-links, right after </style> (see the module docstring).
BACK_LINK = re.compile(
    r'\s*(?:<nav><a href="\.\./finqa\.html">[^<]*</a>(?: · <a href="\.\./index\.html">[^<]*</a>)?</nav>'
    r'|<a href="\.\./finqa\.html">[^<]*</a>)'
)


def frame(page: str) -> str:
    """Return `page` with the shared frame; a framed page is returned unchanged."""
    if MARK in page:
        return page
    end = page.index("</style>") + len("</style>")
    rest = page[end:]
    match = BACK_LINK.match(rest)
    if match:
        rest = rest[match.end():]
    head = (f'{MARK}<link rel="stylesheet" href="../report.css?v={CSS_VERSION}">'
            f'{NAV}<div class="report">{CRUMB}')
    closing = rest.rfind("</html>")
    assert closing != -1, "report page has no closing </html>"
    return page[:end] + head + rest[:closing] + "</div>" + rest[closing:]


def unframe_body(page: str) -> str:
    """The generator's report body: everything after the frame, without it."""
    start = page.index(CRUMB) + len(CRUMB)
    closing = page.rfind("</div></html>")
    return page[start:closing]


def apply(path: Path) -> bool:
    page = path.read_text(encoding="utf-8")
    framed = frame(page)
    if framed == page:
        return False
    path.write_text(framed, encoding="utf-8")
    return True


def apply_all() -> int:
    changed = sum(apply(p) for p in sorted(REPORTS.glob("*.html")))
    print(f"framed {changed} of {len(list(REPORTS.glob('*.html')))} FinQA reports")
    return changed


def selfcheck():
    styles = "<style>body{font:18px/1.6 system-ui}</style>"
    for back in ('<nav><a href="../finqa.html">금융 수치 추론 대시보드</a> · <a href="../index.html">번역 벤치마크</a></nav>',
                 '<nav><a href="../finqa.html">금융 수치 추론 대시보드</a></nav>',
                 '<a href="../finqa.html">금융 QA 대시보드</a>', ""):
        body = "<h1>제목</h1><table><tr><td>1</td></tr></table><details><pre>x</pre></details>"
        page = f'<!doctype html><html lang="ko"><title>t</title>{styles}\n{back}{body}</html>'
        framed = frame(page)
        assert frame(framed) == framed, "frame must be idempotent"
        assert framed.count(MARK) == 1 and framed.count('class="site-nav"') == 1
        # Whitespace before a removed back-link goes with it; otherwise it stays.
        assert unframe_body(framed) == (body if back else "\n" + body), (back, unframe_body(framed))
        assert framed.startswith(page[:page.index("</style>") + 8]) and framed.endswith("</div></html>")
    # Every published report: framed once, generator body preserved.
    for path in sorted(REPORTS.glob("*.html")):
        page = path.read_text(encoding="utf-8")
        assert page.count(MARK) == 1, f"{path.name}: not framed; run python3 -m bench.site_frame"
        assert page.count('class="site-nav"') == 1 and page.count(CRUMB) == 1, path.name
    print("site_frame selfcheck passed")


if __name__ == "__main__":
    if sys.argv[1:] == ["selfcheck"]:
        selfcheck()
    else:
        apply_all()
