ALTER TABLE meta.chat_message
    ADD COLUMN presentation_json JSON NULL
        COMMENT '助手消息的查询解释、图表和执行信息';
