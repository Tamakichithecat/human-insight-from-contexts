# Feature Request: Folder-Based Batch Ingest with Auto-Manifest

**From:** EndUser (Post-UAT Feedback)
**Date:** 2026-08-22
**Status:** READY FOR ARCHITECT/REQUIREMENTS REVIEW
**Priority:** PHASE 1 (MVP Completion Enhancement)

---

## Executive Summary

Post-UAT feedback identifies a critical operational design improvement: replace individual-file ingest workflow with **folder-based batch ingest**. This eliminates the need for separate "source tracking" CLI tools by making **the filesystem itself the documentation of what data was ingested**.

**Key benefit:** Persona's data foundation becomes visible through file system structure + git history, not through separate CLI queries.

---

## Current Design Issue

### Problem Statement

After MVP UAT, EndUser identified that while **source attribution is technically complete**, users lack a simple way to answer: **"What data was ingested to build this persona, and why is it at this confidence level?"**

Current UX:
```bash
# Individual ingest (tedious, loses context of "why these files together")
hifc ingest url https://...
hifc ingest file blog.md
hifc ingest youtube https://...
hifc ingest paste < excerpt.txt

# To see what was ingested, must query CLI
hifc sources list naval-ravikant
hifc sources quality-report naval-ravikant
# → Data is recorded, but not self-documenting
```

**Root cause:** Ingest is file-by-file, so the human intent ("I'm collecting data to build persona for X") is lost. System must recover it via post-hoc queries.

---

## Proposed Solution: Folder-Based Batch Ingest

### Design Concept

Make **SourceFolder the unit of persona construction**, not individual files.

```bash
# User creates and organizes source data
data/persons/naval-ravikant/sources/
  ├── podcast-excerpt.txt              # User decides naming
  ├── wikipedia-article.md
  ├── youtube-transcript.txt
  └── book-quotes.txt

# System ingests entire folder at once
hifc ingest folder data/persons/naval-ravikant/sources/

# Result:
# 1. All files normalized to SourceDocument
# 2. Differences from last ingest detected
# 3. New evidence extracted
# 4. Persona reconstructed if needed
# 5. .folder_manifest.json created (system-generated record of what was ingested)
```

**Key principle:** User manages sources via filesystem. System reads filesystem and generates metadata.

---

## Requirements

### R1: Folder Batch Ingest Command

```bash
hifc ingest folder <source_folder_path>
```

**Behavior:**
- Read all files in `<source_folder_path>` (recursive)
- Detect file type (.txt, .md, .pdf) and infer `source_type` if possible
- For each file:
  - Generate content_hash
  - Create SourceDocument
  - Store in `data/persons/<person_id>/sources/<source_id>.json`
- Generate (or update) `.folder_manifest.json` in the source folder

**Output:**
```
Ingesting from: data/persons/naval-ravikant/sources/
  ✓ podcast-excerpt.txt (interview, 342 bytes)
  ✓ wikipedia-article.md (news, 8.2 KB)
  ✓ youtube-transcript.txt (video_transcript, 6.1 KB)
  ✓ book-quotes.txt (book, 1.8 KB)

Manifest updated: .folder_manifest.json
Building persona from 4 sources...
→ persona-v2 generated (updated from v1)
```

### R2: Automatic Source Type Detection

For files without explicit type marker, infer from:
- File extension (.txt, .md, .pdf)
- File size (heuristic: very long = article or transcript)
- User hints (optional: filename prefix like `001-interview_...` or `[video]...`)

**Fallback:** If unclear, prompt user or default to `other`.

### R3: Diff Detection & Incremental Ingest

When `hifc ingest folder` runs on an existing source folder:
1. Compare content_hash of all files vs. previous `.folder_manifest.json`
2. Identify new/modified/deleted files
3. Report changes to user:
   ```
   Comparing against previous manifest...
   
   NEW:
     + recent-interview-2026.txt (1.2 KB)
   
   UPDATED:
     ~ book-quotes.txt (1.8 KB → 2.1 KB, content changed)
   
   UNCHANGED:
     - podcast-excerpt.txt
     - wikipedia-article.md
     - youtube-transcript.txt
   ```
4. Extract evidence **only from new/modified** files (efficiency)
5. Regenerate persona if evidence changed

### R4: Auto-Generated Manifest

Create `.folder_manifest.json` in source folder (git-tracked):

```json
{
  "person_id": "naval-ravikant",
  "folder_path": "data/persons/naval-ravikant/sources",
  "last_ingested": "2026-08-22T14:30:00Z",
  "sources": [
    {
      "filename": "podcast-excerpt.txt",
      "source_id": "src-178fc46da3e78665",
      "content_hash": "178fc46da3e78665b40011b4967de5579b619797...",
      "detected_type": "interview",
      "inferred_from": "filename",
      "bytes": 342,
      "chunks": 2
    },
    {
      "filename": "wikipedia-article.md",
      "source_id": "src-9f827deef81c03b6",
      "content_hash": "9f8275aab28f901399448f8ff3c326fdb326d42...",
      "detected_type": "news",
      "inferred_from": "extension_and_size",
      "bytes": 8400,
      "chunks": 12
    },
    ...
  ],
  "stats": {
    "total_sources": 4,
    "total_bytes": 18050,
    "total_chunks": 27,
    "ingested_version": "0.1.0"
  }
}
```

**Benefits:**
- `.folder_manifest.json` in git = audit trail of what was ingested and when
- User can see "4 sources ingested on 2026-08-22" just by reading manifest
- `git log data/persons/naval-ravikant/sources/.folder_manifest.json` shows history of data collection

### R5: Source Type Hints (Optional, No Rigid Naming)

Users **may** (but need not) use optional hints in filename:

```bash
# With hints (optional):
[interview] podcast-excerpt.txt
[video] youtube-ravikant-earnings.txt
[url] wikipedia-naval-ravikant.md

# Without hints (also OK):
podcast-excerpt.txt
youtube-ravikant-earnings.txt
wikipedia-naval-ravikant.md
```

System detects brackets `[type]` prefix and uses as hint, otherwise infers from file content/size.

**Rationale:** Flexible, not prescriptive. Users organize however they want.

---

## Non-Requirements (Out of Scope)

- ❌ Strict file naming convention (EndUser explicitly rejected this)
- ❌ Automatic source type inference 100% accuracy (prompt user if ambiguous)
- ❌ WebUI for folder upload (Phase 2)
- ❌ Incremental evidence extraction without full diff check (Phase 2 optimization)

---

## Benefits

### For MVP Validation
✅ **Self-documenting system:** "This persona's foundation is whatever is in `sources/` folder"
✅ **Operational clarity:** New sources → add to folder → run ingest → manifest auto-updates
✅ **Auditability:** Git shows exactly when which sources were added/modified

### For EndUser Operations
✅ **No separate tracking UI needed** (filesystem is the UI)
✅ **Batch workflow:** "Collect 4 sources, then ingest all at once" (one command)
✅ **Natural iteration:** "I want to add one more video" → drop file in folder → `hifc ingest folder` → done

### For Handoff to Phase 2
✅ **Clear requirements for incremental persona updates** (Phase 3: smart diff, selective re-extraction)
✅ **Data provenance audit trail** (git + manifest)

---

## Implementation Notes

### Affected Modules
- `hifc/cli/ingest.py` — Add `folder` subcommand
- `hifc/ingest/build.py` — Refactor to support batch + diff detection
- `hifc/ingest/persist.py` — Add manifest generation logic
- `hifc/storage/` — May need update for manifest I/O

### Testing Scope
- Unit: Diff detection, type inference, manifest generation
- Integration: Full folder ingest → evidence extraction → persona build
- E2E: User scenario ("add new source file, re-ingest, verify persona-v3")

### Backward Compatibility
- **Existing individual-file commands** (`hifc ingest url`, `hifc ingest file`, etc.) remain unchanged
- **Folder ingest is additive**, not a replacement
- Users can mix approaches if desired

---

## Timeline & Priority

**Priority:** HIGH (Phase 1 Completion)
**Reason:** EndUser feedback identifies this as critical for MVP validation and operational handoff

**Estimated Effort:**
- Design review: 30 min
- Implementation: 4-6 hours (CLI command, diff detection, manifest generation)
- Testing: 2-3 hours
- **Total:** ~7-9 hours dev + 2 hours review

**Recommendation:** Include in Phase 1 final scope (before handoff to Phase 2)

---

## Approval & Next Steps

- [x] EndUser approval (2026-08-22)
- [ ] Architect review (feasibility, design soundness)
- [ ] Requirements spec detail (exact CLI signature, error handling)
- [ ] Developer assignment & estimation

**To Architect:** Is this design sound? Any architectural concerns?
**To Requirements:** Please detail CLI interface, error cases, edge cases.

