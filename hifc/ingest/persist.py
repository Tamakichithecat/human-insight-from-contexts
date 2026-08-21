from __future__ import annotations

from pathlib import Path

from hifc.ingest.errors import IngestError
from hifc.schemas.source import SourceDocument
from hifc.storage import DataRepository

# retrieved_at/chunks are excluded on purpose: retrieved_at legitimately differs
# between re-ingestions of the same content, and chunks are deterministically
# derived from raw_text, so they can never differ when content_hash matches.
_METADATA_FIELDS = (
    "source_type",
    "origin",
    "title",
    "author_perspective",
    "published_at",
    "language",
)


class SourceMetadataConflictError(IngestError):
    """Raised when the same content (same content-hash-derived source_id) was
    already ingested for this person under different metadata.

    DataRepository.write_source has no overwrite protection of its own — writing
    again at the same path silently replaces the existing SourceDocument. Re-
    ingesting byte-identical content is a legitimate, idempotent no-op (DESIGN.md
    §4.1 dedup), but content that merely happens to match while the operator
    describes it differently (different origin/title/source_type/...) indicates
    a mistake, not a duplicate, and must not silently clobber the original.
    """


def write_source_safely(repo: DataRepository, source: SourceDocument) -> Path:
    existing = repo.read_sources(source.person_id).get(source.source_id)
    if existing is None:
        return repo.write_source(source)

    differing = {
        field: (getattr(existing, field), getattr(source, field))
        for field in _METADATA_FIELDS
        if getattr(existing, field) != getattr(source, field)
    }
    if differing:
        raise SourceMetadataConflictError(
            f"Refusing to overwrite source {source.source_id!r} for "
            f"person_id={source.person_id!r}: identical content was already "
            f"ingested with different metadata: {differing}"
        )

    # Identical content + identical metadata: a true no-op, not a rewrite.
    # Rewriting would replace retrieved_at with "now" even though nothing
    # actually changed, and retrieved_at feeds confidence age-decay (DESIGN.md
    # §3) and benchmark cutoff-date checks (§7) - re-ingesting the same
    # content must never perturb either.
    return repo.person_dir(source.person_id) / "sources" / f"{source.source_id}.json"
