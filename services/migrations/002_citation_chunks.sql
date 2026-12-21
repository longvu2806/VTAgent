-- The web UI opens a cited passage by its chunk id and names its document.
ALTER TABLE citations ADD COLUMN chunk_id TEXT NOT NULL DEFAULT '';
ALTER TABLE citations ADD COLUMN document_title TEXT NOT NULL DEFAULT '';
