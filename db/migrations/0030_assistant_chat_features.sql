-- 0030: Ask Regulatory AI as a chat app (dashboard/src/portal/pages/AskAI.jsx): a conversation can be renamed and
-- pinned to the top of the history; an answer can be rated (thumbs up / down) by the person who asked.
ALTER TABLE assistant_conversations
  ADD COLUMN IF NOT EXISTS title  TEXT,
  ADD COLUMN IF NOT EXISTS pinned BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE assistant_messages
  ADD COLUMN IF NOT EXISTS feedback SMALLINT CHECK (feedback IN (-1, 1));
