# TODO

## Next

- Add a real `re-download` workflow for broken files:
  - backend flag/status for items that need to be fetched again
  - modal button near the `favorite` / `liked` / `disliked` actions
  - retry job/action for all flagged media
- Finish the tag management system:
  - config/settings section to create, rename, and delete tags 
  - dynamic add/remove tag actions from the modal and gallery flows
  - keep tag filters/facets in sync after edits
- Finish configurable tag shortcuts in the modal:
  - settings UI to bind keys to tags ( UI should be in a dedicated configuration section )
  - support both add-tag and remove-tag actions ( Remove and add tag is a toggle action)
  - persist shortcut mappings ( it should be possible to create a keyboard mapping that when the modal is open we can tag via a keyboard shortcut as configured from the configuration section )
- Add explicit gallery sort options:
  - size
  - created date
  - name (default?)
- Add a small admin/debug view for probe and preview queue status.



## Already Added In Recent Changes

- Import and migration jobs now exist, with conflict preview and manual conflict decisions.
- Missing-media handling is much better: scan options, clean-missing job, missing badges, and missing filters are in place.
- Gallery filtering/shuffle improved: missing-state filter, shuffle reroll, bigger page-size options, and better prefetching are implemented.
- Video handling improved with probe/preview queues, preview generation, and better media file caching/range responses.
- Preference handling was expanded with `favorite` and better optimistic updates in the gallery/modal.
- Trash-disliked now reports removed missing items and detailed failure info.

## Good Follow-Ups

- Improve import/migration UX:
  - clearer job summaries after import/migrate
  - optional dry-run before execution
  - easier retry flow for failed conflicts or skipped files