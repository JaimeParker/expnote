"""An annotation follows an amendment in Markdown source space: offsets map
through the diff of the two texts, never by searching the old quote again."""

from __future__ import annotations

import os

from expnote.research.reanchor import char_opcodes, map_span, reanchor

# Importing this module turns on the home guard, also outside pytest.
os.environ["EXPNOTE_TEST_MODE"] = "1"

OLD = "# Title\n\nThe quick brown fox jumps.\n\nA second paragraph.\n"
QUOTE = {"exact": "quick brown fox"}


def test_an_unchanged_text_keeps_the_anchor_where_it_was():
    moved = reanchor(OLD, OLD, QUOTE)
    assert OLD[moved["startOffset"] : moved["endOffset"]] == "quick brown fox"
    assert moved["lineStart"] == 3
    assert "quoteChange" not in moved and "passageRemoved" not in moved


def test_a_word_replaced_inside_the_quote_is_a_quote_change():
    new = OLD.replace("brown", "red")
    moved = reanchor(OLD, new, QUOTE)
    assert moved["quoteChange"] == {
        "before": "quick brown fox",
        "after": "quick red fox",
    }


def test_the_whole_quote_replaced_gives_its_replacement():
    new = OLD.replace("quick brown fox", "slow cat")
    assert reanchor(OLD, new, QUOTE)["quoteChange"]["after"] == "slow cat"


def test_a_deleted_paragraph_is_a_removed_passage():
    new = OLD.replace("The quick brown fox jumps.\n\n", "")
    moved = reanchor(OLD, new, QUOTE)
    assert moved["passageRemoved"] is True
    assert moved["startOffset"] == moved["endOffset"]


def test_text_inserted_before_shifts_the_anchor():
    new = OLD.replace("# Title\n\n", "# Title\n\nAn intro.\n\n")
    moved = reanchor(OLD, new, QUOTE)
    assert moved["lineStart"] == 5 and "quoteChange" not in moved
    assert new[moved["startOffset"] : moved["endOffset"]] == "quick brown fox"


def test_a_span_maps_deterministically():
    ops = char_opcodes(OLD, OLD.replace("fox", "dog"))
    assert map_span(ops, 0, 7) == (0, 7, False)
    assert map_span(ops, 0, 7) == map_span(ops, 0, 7)


def test_an_amendment_that_changes_every_line_diffs_quickly():
    import time

    old = "".join(f"Line {n}: the loss of run {n} fell.\n" for n in range(1200))
    new = old.replace("loss", "objective")
    started = time.perf_counter()
    for _ in range(10):
        moved = reanchor(old, new, {"exact": "run 600 fell"})
    assert time.perf_counter() - started < 3
    assert new[moved["startOffset"] : moved["endOffset"]] == "run 600 fell"
    assert moved["lineStart"] == 601 and "quoteChange" not in moved


def test_crlf_to_lf_keeps_each_anchor_on_its_line():
    old = "".join(f"Row {n} holds value {n * 7}.\r\n" for n in range(800))
    new = old.replace("\r\n", "\n")
    moved = reanchor(old, new, {"exact": "value 2100"})
    assert new[moved["startOffset"] : moved["endOffset"]] == "value 2100"
    assert moved["lineStart"] == 301


def test_a_deleted_line_next_to_an_edited_one_is_a_removed_passage():
    old = "We train on CIFAR.\nSeeds were fixed at 42.\nResults are below.\n"
    new = "We train on CIFAR.\nFindings are below.\n"
    moved = reanchor(old, new, {"exact": "Seeds were fixed at 42."})
    assert moved["passageRemoved"] is True
    kept = reanchor(old, new, {"exact": "are below"})
    assert new[kept["startOffset"] : kept["endOffset"]] == "are below"
    assert "quoteChange" not in kept


def test_a_small_edit_in_a_long_paragraph_keeps_the_rest_in_place():
    long = " ".join(f"w{n}" for n in range(700))
    old = f"# T\n\n{long}\n\nend\n"
    new = old.replace("w5 ", "w5x ")
    moved = reanchor(old, new, {"exact": "w300 w301"})
    assert new[moved["startOffset"] : moved["endOffset"]] == "w300 w301"
    assert "quoteChange" not in moved


def test_line_breaks_other_than_newline_do_not_move_the_search_region():
    from expnote.research.discussions import source_locate

    old = "# T\nSee page\x0cbreak\nthe loss fell\nthe loss rose\n"
    new = old.replace("# T", "# Title")
    anchor = {"exact": "loss", "prefix": "the ", "suffix": " fell"}
    for sep in ("\x0c", "\u2028", "\x85", "\r"):
        text = old.replace("\x0c", sep)
        changed = new.replace("\x0c", sep)
        located = source_locate(text, anchor)
        assert located["lineStart"] == 3, sep
        for given in (located, None):
            moved = reanchor(text, changed, anchor, given)
            assert moved["excerpt"] == "the loss fell", sep
            assert moved["lineStart"] == 3, sep
