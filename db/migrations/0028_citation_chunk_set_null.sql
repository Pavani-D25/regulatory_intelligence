-- An Ask AI answer's citation keeps its regulation when the cited passage (document_chunks row) is rebuilt.
--
-- Passages are deleted and rebuilt whenever a document is re-read: a changed web page (Malaysia's JPJ / DOE pages are
-- versioned by content), a re-split notification, a corrected text extraction. regtrack/pipeline/chunk.py cleared the
-- citations' passage link before its own rebuild, but repo.detach (classification moving a document's parts) did not,
-- so re-processing a page someone had asked about failed with a foreign-key violation and the page stayed stuck at
-- stage 'text' (found 2026-12-01 on MY-JPJ-VTA-APPLICATION-PROCEDURE). With ON DELETE SET NULL the database clears
-- the link wherever a passage is deleted; assistant_message_citations.regulation_id still names the source.

ALTER TABLE assistant_message_citations DROP CONSTRAINT IF EXISTS assistant_message_citations_document_chunk_id_fkey;
ALTER TABLE assistant_message_citations
  ADD CONSTRAINT assistant_message_citations_document_chunk_id_fkey
  FOREIGN KEY (document_chunk_id) REFERENCES document_chunks(id) ON DELETE SET NULL;
