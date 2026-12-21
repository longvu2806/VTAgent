-- A conversation may be pinned to the top of the list, and a deleted one goes to a trash first, from which it can be
-- restored until it is deleted for good.
ALTER TABLE conversations ADD COLUMN pinned_at TIMESTAMPTZ;
ALTER TABLE conversations ADD COLUMN deleted_at TIMESTAMPTZ;
CREATE INDEX conversations_trash ON conversations(deleted_at) WHERE deleted_at IS NOT NULL;
