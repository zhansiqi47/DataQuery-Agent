SET NAMES utf8mb4;
CREATE DATABASE IF NOT EXISTS meta
    DEFAULT CHARACTER SET utf8mb4
    COLLATE utf8mb4_general_ci;
GRANT ALL PRIVILEGES ON meta.* TO 'zhansiqi77'@'%';

USE meta;

DROP TABLE IF EXISTS table_info;
CREATE TABLE table_info
(
    id          VARCHAR(64) PRIMARY KEY COMMENT '表编号',
    name        VARCHAR(128) COMMENT '表名称',
    role        VARCHAR(32) COMMENT '表类型(fact/dim)',
    description TEXT COMMENT '表描述'
);



DROP TABLE IF EXISTS column_info;
CREATE TABLE column_info
(
    id          VARCHAR(64) PRIMARY KEY COMMENT '列编号',
    name        VARCHAR(128) COMMENT '列名称',
    type        VARCHAR(64) COMMENT '数据类型',
    role        VARCHAR(32) COMMENT '列类型(primary_key,foreign_key,measure,dimension)',
    examples    JSON COMMENT '数据示例',
    description TEXT COMMENT '列描述',
    alias       JSON COMMENT '列别名',
    table_id    VARCHAR(64) COMMENT '所属表编号'
);

DROP TABLE IF EXISTS metric_info;
CREATE TABLE metric_info
(
    id               VARCHAR(64) PRIMARY KEY COMMENT '指标编码',
    name             VARCHAR(128) COMMENT '指标名称',
    description      TEXT COMMENT '指标描述',
    relevant_columns JSON COMMENT '关联的列',
    alias            JSON COMMENT '指标别名'
);


DROP TABLE IF EXISTS column_metric;
CREATE TABLE column_metric
(
    column_id VARCHAR(64) COMMENT '列编号',
    metric_id VARCHAR(64) COMMENT '指标编号',
    PRIMARY KEY (column_id, metric_id)
);

DROP TABLE IF EXISTS chat_session;
CREATE TABLE chat_session (
    id CHAR(36) NOT NULL COMMENT '会话 ID，使用 UUID',

    user_id VARCHAR(64) NOT NULL
        COMMENT '会话所属用户 ID',

    title VARCHAR(255) DEFAULT NULL
        COMMENT '会话标题',

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        COMMENT '创建时间',

    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP
        COMMENT '最后更新时间',

    PRIMARY KEY (id),

    INDEX idx_user_updated (user_id, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
  COMMENT='问数会话表';

DROP TABLE IF EXISTS chat_message;
CREATE TABLE chat_message (
    id CHAR(36) NOT NULL COMMENT '消息 ID，使用 UUID',

    session_id CHAR(36) NOT NULL
        COMMENT '所属会话 ID',

    turn_id CHAR(36) NOT NULL
        COMMENT '所属问答轮次 ID',

    role VARCHAR(16) NOT NULL
        COMMENT '消息角色：user 或 assistant',

    content TEXT
        COMMENT '消息文字内容',

    presentation_json JSON NULL
        COMMENT '助手消息的查询解释、图表和执行信息',

    status VARCHAR(16) NOT NULL
        COMMENT '消息状态：running、success、failed 等',

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        COMMENT '创建时间',

    PRIMARY KEY (id),

    INDEX idx_session_created (session_id, created_at, id),

    CONSTRAINT fk_chat_message_session
        FOREIGN KEY (session_id)
        REFERENCES chat_session(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
  COMMENT='问数会话消息表';



CREATE TABLE IF NOT EXISTS app_user (
    id CHAR(36) NOT NULL,
    username VARCHAR(32) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_app_user_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS auth_session (
    token_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    user_id CHAR(36) NOT NULL,
    expires_at DATETIME NOT NULL,
    PRIMARY KEY (token_hash),
    KEY idx_auth_session_user (user_id),
    CONSTRAINT fk_auth_session_user
        FOREIGN KEY (user_id) REFERENCES app_user(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


CREATE TABLE IF NOT EXISTS chat_result_snapshot (
    session_id CHAR(36) NOT NULL,
    turn_id CHAR(36) NOT NULL,
    payload_json JSON NULL,
    PRIMARY KEY (session_id),
    CONSTRAINT fk_result_snapshot_session
        FOREIGN KEY (session_id) REFERENCES chat_session(id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
