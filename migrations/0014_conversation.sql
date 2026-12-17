CREATE TABLE conversation_messages (
    seq INTEGER PRIMARY KEY,
    message_id TEXT NOT NULL UNIQUE,
    conversation_id TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('web','astra')),
    text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 500),
    at TEXT NOT NULL,
    task_id TEXT NOT NULL REFERENCES tasks(task_id),
    reply_to TEXT REFERENCES conversation_messages(message_id),
    command_key TEXT,
    UNIQUE (task_id, channel),
    UNIQUE (channel, command_key),
    CHECK ((channel='web')=(command_key IS NOT NULL)),
    CHECK (channel='web' OR reply_to IS NOT NULL)
) STRICT;
CREATE INDEX conversation_recent ON conversation_messages(conversation_id,seq);
CREATE TRIGGER conversation_respond AFTER INSERT ON runtime_events
WHEN NEW.type IN ('research.completed','research.failed')
BEGIN
    INSERT INTO conversation_messages(message_id,conversation_id,channel,text,at,task_id,reply_to)
    SELECT lower(hex(randomblob(16))),m.conversation_id,'astra',
           CASE WHEN t.status='failed' THEN '离线模拟研究未完成，请查看任务状态。'
                WHEN json_type(t.result,'$.summary')='text' AND length(trim(json_extract(t.result,'$.summary')))>0
                THEN '离线模拟回复：' || substr(trim(json_extract(t.result,'$.summary')),1,300)
                ELSE '离线模拟研究已完成，请查看任务详情。' END,
           NEW.at,t.task_id,m.message_id
      FROM conversation_messages m JOIN tasks t ON t.task_id=m.task_id
     WHERE m.task_id=NEW.resource_id AND m.channel='web' AND t.conversation_id=m.conversation_id
       AND t.version=NEW.version AND NEW.type='research.' || t.status
    ON CONFLICT(task_id,channel) DO NOTHING;
END;
