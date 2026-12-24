-- ============================================================================
-- Safe Additive Migration: 001_auth_and_approval_tables.sql
-- Database: loan_servicing_agent (MySQL 8.0)
-- IMPORTANT: Does NOT drop, truncate, or modify any of the 18 existing tables.
-- ============================================================================

USE loan_servicing_agent;

-- 1. user_accounts (Customer & Bank Manager authentication)
CREATE TABLE IF NOT EXISTS user_accounts (
    id                    INT          NOT NULL AUTO_INCREMENT,
    username              VARCHAR(64)  NOT NULL,
    password_hash         VARCHAR(255) NOT NULL,
    display_name          VARCHAR(150) NOT NULL,
    role                  ENUM('CUSTOMER', 'BANK_MANAGER') NOT NULL,
    customer_id           VARCHAR(32)  NULL,
    is_active             BOOLEAN      NOT NULL DEFAULT TRUE,
    must_change_password  BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at            DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    last_login_at         DATETIME     NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_user_username (username),
    UNIQUE KEY uq_user_customer (customer_id),
    KEY idx_user_role (role),
    CONSTRAINT fk_user_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 2. chat_conversations (Customer & Manager chat sessions)
CREATE TABLE IF NOT EXISTS chat_conversations (
    id               INT          NOT NULL AUTO_INCREMENT,
    conversation_id  VARCHAR(64)  NOT NULL,
    customer_id      VARCHAR(32)  NULL,
    user_account_id  INT          NOT NULL,
    status           ENUM('ACTIVE', 'COMPLETED') NOT NULL DEFAULT 'ACTIVE',
    pending_workflow JSON         NULL,
    summary          TEXT         NULL,
    created_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    ended_at         DATETIME     NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_conv_id (conversation_id),
    KEY idx_conv_customer (customer_id),
    KEY idx_conv_user (user_account_id),
    CONSTRAINT fk_conv_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_conv_user FOREIGN KEY (user_account_id) REFERENCES user_accounts (id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 3. chat_messages (Structured chatbot messages)
CREATE TABLE IF NOT EXISTS chat_messages (
    id               INT          NOT NULL AUTO_INCREMENT,
    conversation_id  VARCHAR(64)  NOT NULL,
    request_id       VARCHAR(64)  NULL,
    sender_type      ENUM('CUSTOMER', 'MANAGER', 'AGENT', 'SYSTEM') NOT NULL,
    message_text     TEXT         NOT NULL,
    message_type     VARCHAR(32)  NOT NULL DEFAULT 'TEXT',
    agent_name       VARCHAR(64)  NULL,
    ui_action        VARCHAR(64)  NOT NULL DEFAULT 'TEXT',
    action_payload   JSON         NULL,
    created_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_msg_conv (conversation_id, created_at),
    KEY idx_msg_req (request_id),
    CONSTRAINT fk_msg_conv FOREIGN KEY (conversation_id) REFERENCES chat_conversations (conversation_id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 4. uploaded_documents (Documents uploaded directly via chatbot)
CREATE TABLE IF NOT EXISTS uploaded_documents (
    id                   INT           NOT NULL AUTO_INCREMENT,
    document_id          VARCHAR(64)   NOT NULL,
    customer_id          VARCHAR(32)   NOT NULL,
    application_id       VARCHAR(36)   NULL,
    document_type        VARCHAR(64)   NOT NULL,
    original_filename    VARCHAR(255)  NOT NULL,
    stored_filename      VARCHAR(255)  NOT NULL,
    storage_path         VARCHAR(500)  NOT NULL,
    mime_type            VARCHAR(100)  NOT NULL,
    file_size            BIGINT        NOT NULL,
    upload_status        ENUM('UPLOADED', 'FAILED') NOT NULL DEFAULT 'UPLOADED',
    verification_status  ENUM(
        'AVAILABLE_AND_VERIFIED',
        'AVAILABLE_PENDING_VERIFICATION',
        'AVAILABLE_UNVERIFIED',
        'MISSING',
        'FILE_NOT_FOUND',
        'EXPIRED',
        'REJECTED',
        'TEST_ONLY_UNVERIFIED',
        'NOT_APPLICABLE',
        'REQUIREMENT_UNRESOLVED'
    ) NOT NULL DEFAULT 'AVAILABLE_PENDING_VERIFICATION',
    extracted_text_preview TEXT        NULL,
    uploaded_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    verified_at          DATETIME      NULL,
    verification_notes   VARCHAR(500)  NULL,
    uploaded_by          INT           NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_up_doc_id (document_id),
    UNIQUE KEY uq_up_stored_name (stored_filename),
    KEY idx_up_customer (customer_id),
    KEY idx_up_type (document_type),
    CONSTRAINT fk_up_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_up_user FOREIGN KEY (uploaded_by) REFERENCES user_accounts (id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 5. approval_requests (Bank manager approval queue)
CREATE TABLE IF NOT EXISTS approval_requests (
    id                    INT          NOT NULL AUTO_INCREMENT,
    approval_request_id   VARCHAR(64)  NOT NULL,
    customer_id           VARCHAR(32)  NOT NULL,
    application_id        VARCHAR(36)  NULL,
    loan_id               VARCHAR(36)  NULL,
    servicing_request_id  VARCHAR(64)  NULL,
    request_type          ENUM(
        'NEW_LOAN',
        'TOP_UP_LOAN',
        'EMI_MODIFICATION',
        'TENURE_CHANGE',
        'PREPAYMENT',
        'DATE_CHANGE',
        'INTEREST_MODIFICATION',
        'RESTRUCTURING',
        'POLICY_EXCEPTION'
    ) NOT NULL,
    requested_change      VARCHAR(500) NOT NULL,
    proposed_values       JSON         NULL,
    evidence_reference    JSON         NULL,
    calculation_reference JSON         NULL,
    agent_recommendation  VARCHAR(500) NULL,
    assigned_manager_id   INT          NULL,
    approval_status       ENUM(
        'PENDING_MANAGER_APPROVAL',
        'APPROVED',
        'REJECTED',
        'INFO_REQUESTED'
    ) NOT NULL DEFAULT 'PENDING_MANAGER_APPROVAL',
    manager_comments      VARCHAR(500) NULL,
    idempotency_key       VARCHAR(100) NULL,
    created_at            DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at           DATETIME     NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_appr_id (approval_request_id),
    UNIQUE KEY uq_appr_idem (idempotency_key),
    KEY idx_appr_customer (customer_id),
    KEY idx_appr_status (approval_status),
    CONSTRAINT fk_appr_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_appr_app FOREIGN KEY (application_id) REFERENCES loan_applications (application_id)
        ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_appr_loan FOREIGN KEY (loan_id) REFERENCES loans (loan_id)
        ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_appr_manager FOREIGN KEY (assigned_manager_id) REFERENCES user_accounts (id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 6. approval_history (Immutable decision history)
CREATE TABLE IF NOT EXISTS approval_history (
    id                   INT          NOT NULL AUTO_INCREMENT,
    approval_request_id  VARCHAR(64)  NOT NULL,
    manager_user_id      INT          NOT NULL,
    action               ENUM('APPROVED', 'REJECTED', 'INFO_REQUESTED') NOT NULL,
    comments             VARCHAR(500) NULL,
    created_at           DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_ah_req (approval_request_id),
    CONSTRAINT fk_ah_req FOREIGN KEY (approval_request_id) REFERENCES approval_requests (approval_request_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_ah_manager FOREIGN KEY (manager_user_id) REFERENCES user_accounts (id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 7. servicing_requests (Existing-loan modification requests)
CREATE TABLE IF NOT EXISTS servicing_requests (
    id                INT          NOT NULL AUTO_INCREMENT,
    request_id        VARCHAR(64)  NOT NULL,
    customer_id       VARCHAR(32)  NOT NULL,
    loan_id           VARCHAR(36)  NOT NULL,
    request_type      ENUM('EMI_INCREASE', 'PREPAYMENT', 'FORECLOSURE', 'DATE_CHANGE', 'TENURE_CHANGE', 'INTEREST_MODIFICATION', 'RESTRUCTURING') NOT NULL,
    current_values    JSON         NOT NULL,
    proposed_values   JSON         NOT NULL,
    estimated_impact  JSON         NULL,
    request_status    ENUM('DRAFT', 'PENDING_CONFIRMATION', 'PENDING_MANAGER_APPROVAL', 'APPROVED', 'REJECTED', 'INFO_REQUESTED') NOT NULL DEFAULT 'PENDING_MANAGER_APPROVAL',
    created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_sr_req_id (request_id),
    KEY idx_sr_customer (customer_id),
    KEY idx_sr_loan (loan_id),
    CONSTRAINT fk_sr_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_sr_loan FOREIGN KEY (loan_id) REFERENCES loans (loan_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 8. agent_tasks (Inter-agent communication & execution tracking)
CREATE TABLE IF NOT EXISTS agent_tasks (
    id                INT          NOT NULL AUTO_INCREMENT,
    task_id           VARCHAR(64)  NOT NULL,
    conversation_id   VARCHAR(64)  NULL,
    request_id        VARCHAR(64)  NOT NULL,
    customer_id       VARCHAR(32)  NULL,
    requesting_agent  VARCHAR(64)  NOT NULL,
    target_agent      VARCHAR(64)  NOT NULL,
    task_type         VARCHAR(64)  NOT NULL,
    task_payload      JSON         NULL,
    result_payload    JSON         NULL,
    status            ENUM('WAITING', 'IN_PROGRESS', 'COMPLETED', 'FAILED', 'REQUIRES_INPUT', 'WAITING_FOR_APPROVAL') NOT NULL DEFAULT 'WAITING',
    duration_ms       INT          NULL,
    retry_count       INT          NOT NULL DEFAULT 0,
    created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at      DATETIME     NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_at_task_id (task_id),
    KEY idx_at_req (request_id),
    KEY idx_at_conv (conversation_id)
) ENGINE=InnoDB;

-- 9. customer_notifications (Customer-facing updates)
CREATE TABLE IF NOT EXISTS customer_notifications (
    id                  INT          NOT NULL AUTO_INCREMENT,
    customer_id         VARCHAR(32)  NOT NULL,
    related_request_id  VARCHAR(64)  NULL,
    notification_type   VARCHAR(64)  NOT NULL,
    message             VARCHAR(500) NOT NULL,
    read_status         BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_notif_customer (customer_id, read_status),
    CONSTRAINT fk_notif_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;
