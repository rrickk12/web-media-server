# Project Ideas / Next Steps

## Recent Upgrades (Planned + Implemented)
- Add library import and migration jobs for moving media into a library root or re-rooting an existing library.
- Make scans update-only by default: preserve existing preferences and mark missing items instead of deleting.
- Reduce scan load: prefetch existing items, skip metadata/hash work on unchanged files, and batch commits.

## Next Steps
- UI controls for import/migrate (source/destination pickers, conflict strategy, merge options).
- Job summaries: surface moved/copied/missing counts alongside scan created/updated/tagged.
- Add “missing” filters + badges in the gallery to manage files that vanished on disk.
- Consider a dry-run mode for import/migrate to preview conflicts before executing.
- Extend conflict resolution with optional SHA1 match to de-duplicate during merges.
