-- Same schema as ../0001_init.sql. Dates stay in text, and comparisons are case-sensitive as in SQLite.
-- Statements are split on semicolons: none allowed inside a comment or a string.
CREATE TABLE IF NOT EXISTS schema_migrations (
    version BIGINT PRIMARY KEY,
    applied_at VARCHAR(40) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS json_imports (
    filename VARCHAR(255) PRIMARY KEY,
    imported_at VARCHAR(40) NOT NULL,
    sha256 VARCHAR(255) NOT NULL,
    row_count BIGINT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS chats (
    id BIGINT PRIMARY KEY,
    type VARCHAR(255) NOT NULL,
    title VARCHAR(255),
    username VARCHAR(255),
    last_seen_at VARCHAR(40)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS bibine_subscribers (
    user_id BIGINT PRIMARY KEY,
    first_name VARCHAR(255) NOT NULL,
    username VARCHAR(255),
    created_at VARCHAR(40) NOT NULL DEFAULT (DATE_FORMAT(UTC_TIMESTAMP(), '%Y-%m-%d %H:%i:%s'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS bibine_state (
    `key` VARCHAR(191) PRIMARY KEY,
    value TEXT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS bibine_polls (
    chat_id BIGINT NOT NULL,
    message_id BIGINT NOT NULL,
    type VARCHAR(255) NOT NULL,
    payload MEDIUMTEXT NOT NULL,
    created_at VARCHAR(40) NOT NULL DEFAULT (DATE_FORMAT(UTC_TIMESTAMP(), '%Y-%m-%d %H:%i:%s')),
    PRIMARY KEY (chat_id, message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS bibine_place_state (
    chat_id BIGINT NOT NULL,
    week_iso VARCHAR(255) NOT NULL,
    poll_message_id BIGINT,
    proposals MEDIUMTEXT NOT NULL,
    PRIMARY KEY (chat_id, week_iso)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS princesse_pool (
    chat_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    first_name VARCHAR(255) NOT NULL,
    username VARCHAR(255),
    updated_at VARCHAR(40) NOT NULL DEFAULT (DATE_FORMAT(UTC_TIMESTAMP(), '%Y-%m-%d %H:%i:%s')),
    PRIMARY KEY (chat_id, user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS princesse_state (
    `key` VARCHAR(191) PRIMARY KEY,
    value TEXT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS princesse_history (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    sent_at VARCHAR(40) NOT NULL,
    chat_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    voice_file VARCHAR(255) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS admin_sessions (
    sid VARCHAR(255) PRIMARY KEY,
    user_id BIGINT NOT NULL,
    created_at VARCHAR(40) NOT NULL DEFAULT (DATE_FORMAT(UTC_TIMESTAMP(), '%Y-%m-%d %H:%i:%s')),
    expires_at VARCHAR(40) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;

CREATE TABLE IF NOT EXISTS broadcast_log (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    sent_at VARCHAR(40) NOT NULL,
    sent_by BIGINT NOT NULL,
    target_chat_id BIGINT NOT NULL,
    message_preview VARCHAR(255) NOT NULL,
    success BIGINT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin;
