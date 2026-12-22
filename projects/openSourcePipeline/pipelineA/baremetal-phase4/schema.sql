CREATE DATABASE IF NOT EXISTS bmc_tickets CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE bmc_tickets;

CREATE TABLE IF NOT EXISTS app_meta (
    meta_key VARCHAR(100) PRIMARY KEY,
    meta_value TEXT NOT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS processed_events (
    event_id VARCHAR(64) PRIMARY KEY,
    event_ts DATETIME(6) NOT NULL,
    serial_number VARCHAR(128) NULL,
    base_key VARCHAR(255) NULL,
    decision VARCHAR(32) NULL,
    processed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_processed_event_ts (event_ts),
    INDEX idx_processed_base_key (base_key),
    INDEX idx_processed_serial (serial_number)
);

CREATE TABLE IF NOT EXISTS open_incidents (
    base_key VARCHAR(255) PRIMARY KEY,
    sequence_num INT NOT NULL,
    correlation_key VARCHAR(300) NOT NULL,
    serial_number VARCHAR(128) NULL,
    host_id VARCHAR(128) NULL,
    ip_address VARCHAR(64) NULL,
    hostname VARCHAR(255) NULL,
    category VARCHAR(64) NOT NULL,
    highest_severity VARCHAR(32) NOT NULL,
    first_seen DATETIME(6) NOT NULL,
    last_seen DATETIME(6) NOT NULL,
    event_count INT NOT NULL DEFAULT 0,
    service_now_sys_id VARCHAR(64) NOT NULL,
    service_now_number VARCHAR(64) NOT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_open_serial (serial_number),
    INDEX idx_open_category (category)
);

CREATE TABLE IF NOT EXISTS ticket_history (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    base_key VARCHAR(255) NOT NULL,
    sequence_num INT NOT NULL,
    correlation_key VARCHAR(300) NOT NULL UNIQUE,
    service_now_sys_id VARCHAR(64) NOT NULL,
    service_now_number VARCHAR(64) NOT NULL,
    serial_number VARCHAR(128) NULL,
    host_id VARCHAR(128) NULL,
    ip_address VARCHAR(64) NULL,
    hostname VARCHAR(255) NULL,
    category VARCHAR(64) NOT NULL,
    highest_severity VARCHAR(32) NOT NULL,
    priority VARCHAR(16) NOT NULL,
    summary TEXT NOT NULL,
    description MEDIUMTEXT NULL,
    log_section MEDIUMTEXT NULL,
    first_seen DATETIME(6) NOT NULL,
    last_seen DATETIME(6) NOT NULL,
    event_count INT NOT NULL DEFAULT 0,
    last_action VARCHAR(32) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_ticket_history_serial (serial_number),
    INDEX idx_ticket_history_number (service_now_number),
    INDEX idx_ticket_history_created (created_at),
    INDEX idx_ticket_history_category (category)
);