# Folder Ingest: Operational Requirements (EndUser Input)

**From:** EndUser
**Date:** 2026-08-22
**Status:** REQUIREMENTS_READY
**In Response to:** Requirements NEEDS_INPUT on FEATURE_REQUEST_FOLDER_INGEST.md

---

## Overview

Answers to 5 operational design questions from Requirements team. All answers reflect **how user wants system to behave in practice**, not implementation preference.

---

## Q1: Manifest Hand-Entry Scope

### Question
Does user manually write `source_type`, `author_perspective`, `published_at`, `URL`, YouTube URL, etc. in manifest?

### Answer: **Auto-detect priority, minimal hand input**

**Auto-detect (System responsibility):**
- `source_type`
  - File extension (.md, .txt) → infer blog/interview/news
  - File size + extension (.pdf, large) → book
  - Filename hints `[interview]`, `[video]` → parse and use
- `author_perspective` → default to `third_party` (safe default)
- `language` → auto-detect from text analysis

**Skip if not available (OK to leave null):**
- `published_at` → if not present in text, omit
- `URL` → if file doesn't contain URL, skip
- ISO-639 language code → default to `en` if uncertain

**Optional user hints (not mandatory):**
```bash
# User can optionally add [type] hint to filename:
[interview] podcast-excerpt.txt
[video] youtube-transcript.txt
[book] earnings-secret.txt

# Or just plain names (system infers from context):
podcast-excerpt.txt
youtube-transcript.txt
earnings-secret.txt
```

**Operational expectation:** System should be opinionated and auto-guess. If wrong, user can fix source metadata later (Phase 2: metadata editor).

---

## Q2: Auto-Diff History

### Question
Dry-run display only, or save added/changed/deleted/unchanged/error history in manifest?

### Answer: **Dry-run display + git history sufficient**

**Why git is already our history:**
```bash
git log --oneline data/persons/naval-ravikant/sources/.folder_manifest.json
# Output shows when manifest was updated, what sources existed then
```

**Expected behavior:**
1. User runs `hifc ingest folder data/persons/naval-ravikant/sources/`
2. System displays dry-run:
   ```
   COMPARING AGAINST PREVIOUS MANIFEST:
   
   NEW:
     + recent-interview-2026-08.txt
   
   MODIFIED:
     ~ book-quotes.txt (hash changed)
   
   UNCHANGED:
     - podcast-excerpt.txt
     - wikipedia-article.md
   ```
3. System commits to git
4. Manifest is updated (always latest state, not historical log)
5. Git commit message + manifest timestamp = audit trail

**No need for:** Historical entries in manifest (git handles that).

---

## Q3: Folder Recursion

### Question
Is recursion needed? If yes, treat subfolders as categories or just flat scan?

### Answer: **Recursive scan, flat processing**

**Operational model:**
- 1 persona = 1 `sources/` folder
- User can organize sources/ internally however they want:
  ```bash
  sources/
    ├── 2026-07/               # User's temporal organization
    │   ├── podcast.txt
    │   └── article.md
    └── 2026-08/
        ├── interview.txt
        └── video-transcript.txt
  ```

- System behavior:
  - Walk sources/ **recursively**
  - Collect all `.txt`, `.md`, `.pdf` files
  - Treat all files **flat** (ignore subfolder structure)
  - One manifest for entire sources/ folder (not per subfolder)

**Rationale:** Lets user organize for their own clarity, system doesn't care about folder hierarchy.

---

## Q4: Error Handling

### Question
If 1 file fails: stop everything, or save successes and mark failures?

### Answer: **Partial success, continue processing**

**Expected behavior:**

If 4 files, 1 fails to parse:
- ✅ 3 files → fully processed, added to sources/, evidence extracted
- ⚠️ 1 file → marked `"status": "error"` in manifest with error message

```json
{
  "sources": [
    {
      "filename": "podcast.txt",
      "status": "success",
      "source_id": "src-178fc46da3e78665",
      "content_hash": "178fc46..."
    },
    {
      "filename": "corrupted-article.pdf",
      "status": "error",
      "error_msg": "PDF parse failed: malformed stream at page 5"
    },
    {
      "filename": "wikipedia.md",
      "status": "success",
      "source_id": "src-9f827deef81c03b6",
      "content_hash": "9f8275..."
    }
  ]
}
```

**Operational flow:**
1. User sees which file failed
2. User fixes the file (re-encodes PDF, etc.)
3. User runs `hifc ingest folder` again
4. Next run diff-detects the modified file, tries again
5. If succeeds, status changes to "success"

**Rationale:** Don't fail entire batch for one problem. Let user iterate.

---

## Q5: Deletion Detection

### Question
If file deleted from sources/ folder: physically delete from data/, or just mark "deleted"?

### Answer: **Logical deletion, keep data**

**Expected behavior:**

If user deletes `old-interview.txt` from sources/ folder:
- ❌ **Do NOT:** Delete `data/persons/.../sources/src-yyy.json`
- ✅ **DO:** Mark in manifest with `"status": "deleted"`

```json
{
  "sources": [
    {
      "filename": "podcast.txt",
      "status": "active",
      "source_id": "src-178fc46da3e78665"
    },
    {
      "filename": "old-interview.txt",
      "status": "deleted",  // ← File no longer in sources/ folder
      "source_id": "src-yyy",
      "deleted_at": "2026-08-22T14:30:00Z"
    }
  ]
}
```

**Git history preserves deleted sources:**
```bash
git log data/persons/naval-ravikant/sources/
# Shows all sources ever ingested, including deleted ones
```

**Rationale:**
1. Accidental deletion risk: User can restore from git if needed
2. Persona history: If persona-v1 used src-yyy and it's later deleted, we can still see why v1 made certain claim
3. Auditability: "We removed this source on 2026-08-22" is important metadata

**Does not cascade:** Deleting from sources/ does NOT:
- Delete evidence based on that source
- Rebuild persona to remove that evidence
- That's Phase 2 feature ("re-synthesize when source removed")

---

## Summary Table

| # | Topic | Operational Expectation |
|---|-------|-------------------------|
| 1 | Metadata | Auto-detect type/perspective/language, skip published_at/URL if unavailable |
| 2 | Diff history | Dry-run display + git versioning, no manifest history log needed |
| 3 | Folder structure | Recursive walk, flat processing (ignore subfolder hierarchy) |
| 4 | Error handling | Partial success, error status in manifest, user can retry |
| 5 | Deletion | Logical delete (mark "deleted" in manifest), keep source files for audit trail |

---

## Status for Architect & Requirements

✅ All operational questions answered.

**Architect:** Ready to design CLI interface, diff algorithm, error handling logic.

**Requirements:** Ready to detail CLI signatures, error codes, manifest schema edge cases.

**Developer:** Ready to implement Phase 1 sprint.

---

## Approval

- [x] EndUser approval (2026-08-22)
- [ ] Architect sign-off
- [ ] Requirements detail spec

**Next:** Architect & Requirements detail design → Developer implementation planning.

