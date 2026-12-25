"""Words that follow the language come from one set of helpers in ui.js
(`bindText`, `liveLabel`, `liveChip`); pages do not keep their own copies."""

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "expnote" / "research" / "static"

LOCAL_COPY = re.compile(
    r"(?:function|const)\s+(bindText|liveLabel|liveChip|lab|locSpan|locSpanG|locChip|chipLab)\b"
)


def test_no_page_keeps_its_own_bound_text_helper():
    found = []
    for path in sorted(STATIC.rglob("*.js")):
        vendored = "mermaid" in path.parts or path.name.endswith(".min.js")
        if path.name == "ui.js" or vendored:
            continue
        for match in LOCAL_COPY.finditer(path.read_text(encoding="utf-8")):
            found.append(f"{path.relative_to(STATIC)}: {match.group(1)}")
    assert found == []
