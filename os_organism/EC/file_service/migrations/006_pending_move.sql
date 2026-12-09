-- ============================================================
-- S1 Access Service: Pending Writes — governed Move endpoints
-- ============================================================
-- BL-084 AP-3 (concept D5).
--
-- A pending Move is ONE approval over TWO endpoints, so the row that
-- carries it has to carry both. Existing `path` keeps its meaning and
-- holds the SOURCE; everything the destination side needs is added
-- here. `target_pre_hash` stays NULL for Move: a Move never reads the
-- file, so there is no content hash to record (see the fingerprint
-- note below).
--
-- Additive, nullable, NO default, NO backfill -- BY DESIGN, and for the
-- same reason 003 gave:
--   - Non-Move rows (write/append/edit/edit_range/delete) leave every
--     column below NULL forever. They are not "missing" values; those
--     operations have no second endpoint.
--   - Rows created before this migration stay exactly as they are and
--     keep reading through the same store unchanged.
-- A row is a Move iff `destination_path` is non-NULL. That one column
-- is the discriminator; the store refuses a partially-filled set.
--
-- Fingerprints, not hashes. Move authorizes on {dev, ino, size,
-- mtime_ns} per endpoint, because a Move does not read the file:
-- hashing a multi-gigabyte source in order to rename it would make the
-- cost of the operation proportional to the size of a file whose bytes
-- never move.
--
-- dev/ino are TEXT, and that is load-bearing rather than stylistic: an
-- observed Windows volume serial exceeds a signed 64-bit integer (this
-- tree measured st_dev = 17729686738252587219), so INTEGER columns
-- would silently misrepresent them. size/mtime_ns are ordinary 64-bit
-- values and stay INTEGER.
--
-- Booleans are INTEGER 0/1, the SQLite idiom already used nowhere else
-- in this table simply because it had no booleans before.
--
-- destination_* fingerprint columns are NULL exactly when
-- destination_was_present is 0: an absent destination is recorded as
-- absent. A placeholder would be a fingerprint nothing ever observed,
-- and the approval-time check that compares against it would be
-- comparing against a fiction.

ALTER TABLE pending_writes ADD COLUMN destination_path TEXT;
ALTER TABLE pending_writes ADD COLUMN overwrite INTEGER;
ALTER TABLE pending_writes ADD COLUMN destination_was_present INTEGER;

ALTER TABLE pending_writes ADD COLUMN source_dev TEXT;
ALTER TABLE pending_writes ADD COLUMN source_ino TEXT;
ALTER TABLE pending_writes ADD COLUMN source_size INTEGER;
ALTER TABLE pending_writes ADD COLUMN source_mtime_ns INTEGER;

ALTER TABLE pending_writes ADD COLUMN destination_dev TEXT;
ALTER TABLE pending_writes ADD COLUMN destination_ino TEXT;
ALTER TABLE pending_writes ADD COLUMN destination_size INTEGER;
ALTER TABLE pending_writes ADD COLUMN destination_mtime_ns INTEGER;

-- Not a Move column. `preview` has been the operator's view of a staged
-- edit since BL-084 AP-2, but whether that view was CUT was computed in
-- the Router and only ever reached the requester -- the operator, who is
-- the one deciding on it, was shown a possibly-truncated diff with
-- nothing saying so. Recording the flag beside the preview it describes
-- is what lets the pending surface say it. NULL on pre-006 rows means
-- "never recorded", which is not the same as "not truncated".
ALTER TABLE pending_writes ADD COLUMN preview_truncated INTEGER;
