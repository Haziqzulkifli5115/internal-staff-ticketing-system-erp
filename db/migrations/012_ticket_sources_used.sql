ALTER TABLE ticket_sources ADD COLUMN used boolean NOT NULL DEFAULT true;

UPDATE ticket_sources s SET used = false
FROM ticket_messages m
WHERE m.id = s.message_id AND m.author_type = 'ai' AND m.body LIKE 'I have passed your question to %';
