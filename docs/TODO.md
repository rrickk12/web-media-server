# TODO

## Next

- Add a true downloader/source integration for the re-download queue:
  - store external source metadata or download recipe per media item
  - make retry actually fetch the asset again instead of only re-queueing validation work
- Expand the tag system:
  - optional tag colors / grouping
  - bulk tag actions from the gallery grid
  - server-side persistence for operator shortcut profiles
- Expand gallery ordering and filtering:
  - modified date
  - duration
  - resolution
  - retry-flagged filter
- Improve import/migration recovery:
  - persisted retry lists for skipped or failed files
  - richer job detail drill-down
  - optional export of dry-run conflict reports

## Already Added In Recent Changes

- Re-download workflow:
  - backend retry flag/status fields
  - modal button to flag and clear retry state
  - batch retry job for flagged media
- Tag management:
  - dedicated configuration section for create / rename / delete
  - dynamic tag toggling from the modal
  - gallery tag/facet sync after edits
- Configurable tag shortcuts:
  - dedicated configuration section
  - modal keyboard tag toggles
  - persistent browser-side shortcut mappings
- Explicit gallery sort options:
  - created date
  - name
  - size
- Admin/debug queue status view:
  - probe queue state
  - preview queue state
  - flagged re-download state
- Import/migration UX improvements:
  - dry-run wording in the UI
  - clearer retry-related job summaries

## Notes

- Detailed implementation notes and critical alerts are tracked in `docs/FEATURE_IMPLEMENTATION_LOG.md`.
