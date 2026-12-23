"""A legacy Web UI draft, as the composer made it before annotations were
published on save: the version's draft batch plus a draft annotation in it."""

from expnote.research.annotation_store import AnnotationStore


def legacy_draft(
    doc_id,
    sha,
    body,
    anchor=None,
    *,
    category=None,
    intent=None,
    version_seq=None,
    project="mockid",
):
    with AnnotationStore.open(project, actor="gui") as store, store.transaction():
        selected = store._doc(doc_id, sha, allow_historical=True)
        if version_seq is not None:
            selected = store._stored_version(
                selected, version_seq, selected["current_sha256"]
            )
        batch = next(
            (
                b
                for b in store.rows("review_batches")
                if b["doc_id"] == doc_id
                and b["version_seq"] == selected["current_version_seq"]
                and b["status"] == "draft"
            ),
            None,
        ) or store.create_batch(
            doc_id,
            expected_version=selected["current_sha256"],
            author_id="user",
            version_seq=version_seq,
        )
        row = store.add_annotation(
            doc_id,
            expected_version=selected["current_sha256"],
            body=body,
            anchor=anchor or {"exact": "placeholder"},
            batch_id=batch["batch_id"],
            version_seq=version_seq,
            category=category,
            intent=intent,
        )
        return {
            "annotation": row,
            "batch": store.get("review_batches", batch["batch_id"]),
        }
