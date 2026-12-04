"""Reference ids and labels, parent ids and chunk metadata."""

import pytest

from rag.ingestion.chunking import build_chunks
from rag.models import Parent, Reference


@pytest.mark.parametrize(
    ("ref", "ids", "label"),
    [
        (Reference("a.pdf", pages=(3,)), ["a.pdf#p3"], "a.pdf, s. 3"),
        (Reference("a.pdf", pages=(3, 4)), ["a.pdf#p3", "a.pdf#p4"], "a.pdf, s. 3–4"),
        (Reference("b.md", section="AAA > BBB"), ["b.md#AAA > BBB"], "b.md, AAA > BBB"),
        (Reference("b.md"), ["b.md"], "b.md"),
        (Reference("c.csv", rows=(12, 30)), ["c.csv#r12-30"], "c.csv, w. 12–30"),
        (Reference("c.csv", rows=(5, 5)), ["c.csv#r5-5"], "c.csv, w. 5"),
    ],
)
def test_ids_and_label(ref, ids, label):
    assert ref.ids == ids
    assert ref.label == label


@pytest.mark.parametrize(
    "ref",
    [
        Reference("a.pdf", pages=(1, 2)),
        Reference("b.md", section="X > Y"),
        Reference("b.md"),
        Reference("c.csv", rows=(1, 9)),
    ],
)
def test_reference_survives_payload_round_trip(ref):
    # Qdrant stores JSON, so tuples come back as lists.
    payload = {k: list(v) if isinstance(v, tuple) else v for k, v in ref.to_dict().items()}
    assert Reference.from_dict(payload) == ref


def test_parent_id_is_deterministic_and_unique():
    a1 = Parent(Reference("a.md"), 1, "text")
    a1_changed = Parent(Reference("a.md"), 1, "other text")
    a2 = Parent(Reference("a.md"), 2, "text")
    b1 = Parent(Reference("b.md"), 1, "text")

    assert a1.id == a1_changed.id  # a new version of the file overwrites the point
    assert len({a1.id, a2.id, b1.id}) == 3


def test_chunks_carry_parent_metadata():
    parent = Parent(Reference("a.pdf", pages=(2,)), 2, "markdown")
    chunks = build_chunks(parent, ["one", "two"])

    assert [c.page_content for c in chunks] == ["one", "two"]
    assert [c.metadata["chunk_index"] for c in chunks] == [0, 1]
    for chunk in chunks:
        assert chunk.metadata["parent_id"] == parent.id
        assert chunk.metadata["source"] == "a.pdf"
        assert Reference.from_dict(chunk.metadata["reference"]) == parent.ref
    assert len({c.id for c in chunks}) == 2
    assert [c.id for c in build_chunks(parent, ["one", "two"])] == [c.id for c in chunks]
