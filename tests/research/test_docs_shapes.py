"""The reference and guide docs show shapes the code accepts.

A doc example is a contract: an agent copies it. These tests read the blocks
out of the docs and run them through the same checks the commands run, so a
doc that drifts from the code fails here instead of at the copy.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

# Importing this module turns on the home guard, also outside pytest.
os.environ["EXPNOTE_TEST_MODE"] = "1"

ROOT = Path(__file__).parents[2]
ENVELOPE = (
    ROOT / "docs/reference/json-envelope.md",
    ROOT / "docs/zh/reference/json-envelope.md",
)
ERRORS = (
    ROOT / "docs/reference/errors-and-exit-codes.md",
    ROOT / "docs/zh/reference/errors-and-exit-codes.md",
)
PROTOCOL = (
    ROOT / "docs/guides/agent-protocol.md",
    ROOT / "docs/zh/guides/agent-protocol.md",
)


def test_the_respond_deliver_examples_pass_the_shape_check():
    """The `deliver:` block in both `json-envelope` docs is the flat shape
    `respond` accepts (checked by `check_shapes` before anything is written).
    The nested `doc: {…}` / `records: {…}` form failed at `deliver[0]`."""
    from expnote.research.respond_methodology import check_shapes

    for path in ENVELOPE:
        text = path.read_text(encoding="utf-8")
        block = re.search(r"```yaml\ndeliver:\n(.*?)```", text, re.S)
        assert block, path
        payload = yaml.safe_load("deliver:\n" + block.group(1))
        check_shapes(payload)  # raises USAGE_BAD_OPTION on a wrong shape
        assert len(payload["deliver"]) == 3, path
        assert all("batch" in item for item in payload["deliver"]), path


def test_the_deliver_docs_say_any_delivery_closes_a_request():
    """A publish request takes any delivery kind; `ack` is not only for the
    request with both boxes clear."""
    english, chinese = (path.read_text(encoding="utf-8") for path in ENVELOPE)
    assert "with neither box ticked" not in english
    assert "any delivery kind closes a request" in " ".join(english.split())
    assert "两个框都没勾" not in chinese
    assert "任何交付类别都会" in " ".join(chinese.split())


def test_the_errors_docs_name_the_code_the_endpoint_returns_for_no_counts():
    """A publish with a request (or `byCategory`) and no `counts` is 422
    USAGE_BAD_VALUE; the docs list the same code, not BATCH_COUNTS_REQUIRED."""
    for path in ERRORS:
        text = path.read_text(encoding="utf-8")
        assert "`BATCH_COUNTS_REQUIRED`" not in text, path
        assert "`USAGE_BAD_VALUE`" in text, path
        assert "counts" in text, path


def test_the_agent_protocol_describes_the_slim_inbox():
    """`inbox` is the slim shape by default and `--full` is the complete one:
    both protocol docs say so, and name the asks and the close command."""
    for path in PROTOCOL:
        text = path.read_text(encoding="utf-8")
        assert "`asks`" in text, path
        assert "`close`" in text, path
        assert "`--full`" in text, path
        assert "inbox" in text, path
