# Material Library Health

The report is read-only and scoped to one registered library and one page of its
desktop index. It includes indexed records even if an earlier scan marked them
unavailable. Health does not refresh, remove, or rewrite these records, edit the
alias table, enumerate a material directory, or write to source files.

## Reading the evidence

- **Reachable root:** the registered path was observed as a directory. **Offline**
  means the registered path was not found in this check, not that it was removed
  permanently. Permission, invalid paths, other I/O errors, and exhausted probe
  budgets are **inconclusive**.
- **Original** and **remapped** show where a regular file was observed. Original
  wins, then registered aliases use the longest matching component prefix first,
  including playback's Windows case and tie-breaking rules. A verified remap can
  still be available when the original root is offline.
- **Missing** requires a reachable registered root, absence at the original and
  all applicable routes, and reachable applicable mapping targets on recheck.
  Unchecked, out-of-root, denied, and ambiguous sources stay inconclusive.
  Presence does not prove that an audio file is readable or decodable.
- **Suspect groups** match positive indexed byte size and a 100 ms duration bucket.
  **Exact groups** require observed equal whole-file SHA-256 and byte size, not
  metadata, filename, or perceived sound. A suspect group may contain an exact
  subset; duplicate paths or bytes do not imply reclaimable disk space.
  Groups use only rows on the current page, not the entire library.

## Mapping Dry Run

1. Select a registered library in `LibraryHealth`.
2. Enter a distinct absolute replacement root and choose **预演映射**.
3. Compare the indexed and proposed paths on each page. The preview substitutes
   only the registered root prefix, retains the relative suffix, and probes only
   the proposed path for each matching indexed row. It does not test alternative
   saved aliases or infer locations from filenames. A path can be proposed without
   being verified. An absent proposal with either root offline is inconclusive.

There is no apply action. Existing playback resolution and mappings are
unchanged. The report contains local path strings for onsite review; it is not a
redacted support export.

## Integration and Limits

Default export `LibraryHealth` from `desktop/src/LibraryHealth.tsx` takes
`api: Pick<DesktopApi, "request">` and `libraries: readonly Pick<LibraryRecord, "id" | "name">[]`.
Both worker methods use the maintenance lane, separate from search and preview:

- `library_health`: `{ library_id, after_id?: 0, limit?: 50, verify_exact?: false }`.
- `preview_library_mapping`: `{ library_id, replacement_root, after_id?: 0, limit?: 50 }`.

Pass the previous response's `next_after_id` unchanged for the next page.
Counts are per page. The server accepts 1–100 rows per request, considers up to
24 saved aliases, and stops starting path probes at 160 calls or a 3-second
soft budget. A slow OS call already in progress can exceed that budget. Exact
verification is opt-in, restricted to verified original paths inside the
resolved library root, on a fixed local drive on Windows. It attempts at most
12 files, 16 MiB per file and 48 MiB in total. It skips mapped files and does
not cache hashes. Each page is read independently, so reports are observations
at check time, not a frozen snapshot across a changing catalog.
