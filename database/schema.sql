-- ============================================================================
-- Integrated Loan Servicing Environment - MySQL 8.0 Schema (18 Tables)
-- Database: loan_servicing_agent
-- Reference Date: 2026-12-23
-- ============================================================================

DROP DATABASE IF EXISTS loan_servicing_agent;
CREATE DATABASE loan_servicing_agent
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE loan_servicing_agent;

-- ----------------------------------------------------------------------------
-- 1. customers
-- ----------------------------------------------------------------------------
CREATE TABLE customers (
    customer_id      VARCHAR(32)  NOT NULL,
    full_name        VARCHAR(150) NOT NULL,
    date_of_birth    DATE         NOT NULL,
    phone_number     VARCHAR(25)  NOT NULL,
    email            VARCHAR(150) NOT NULL,
    address          VARCHAR(255) NOT NULL,
    city             VARCHAR(100) NOT NULL,
    state            VARCHAR(100) NOT NULL,
    postal_code      VARCHAR(20)  NOT NULL,
    customer_status  ENUM('ACTIVE', 'INACTIVE', 'SUSPENDED', 'CLOSED') NOT NULL DEFAULT 'ACTIVE',
    created_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (customer_id),
    UNIQUE KEY uq_customers_email (email)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 2. customer_employment
-- ----------------------------------------------------------------------------
CREATE TABLE customer_employment (
    employment_id          VARCHAR(36)    NOT NULL,
    customer_id            VARCHAR(32)    NOT NULL,
    employment_type        ENUM('SALARIED', 'SELF_EMPLOYED', 'BUSINESS', 'FREELANCE', 'OTHER') NOT NULL,
    employer_name          VARCHAR(150)   NOT NULL,
    monthly_income         DECIMAL(12, 2) NOT NULL,
    employment_start_date  DATE           NOT NULL,
    work_experience_years  DECIMAL(4, 1)  NOT NULL,
    salary_credit_day      TINYINT        NOT NULL,
    employment_status      ENUM('ACTIVE', 'PAST', 'ON_LEAVE', 'TERMINATED') NOT NULL DEFAULT 'ACTIVE',
    active_customer_guard  VARCHAR(32)    GENERATED ALWAYS AS (
        CASE WHEN employment_status = 'ACTIVE' THEN customer_id ELSE NULL END
    ) STORED,
    created_at             DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (employment_id),
    UNIQUE KEY uq_one_active_employment (active_customer_guard),
    KEY idx_emp_customer_id (customer_id),
    CONSTRAINT fk_emp_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_emp_income CHECK (monthly_income >= 0),
    CONSTRAINT chk_emp_salary_day CHECK (salary_credit_day BETWEEN 1 AND 31)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 3. customer_income_transactions
-- ----------------------------------------------------------------------------
CREATE TABLE customer_income_transactions (
    income_transaction_id   VARCHAR(36)    NOT NULL,
    customer_id             VARCHAR(32)    NOT NULL,
    employment_id           VARCHAR(36)    NOT NULL,
    transaction_date        DATE           NOT NULL,
    transaction_type        ENUM('SALARY_CREDIT', 'BONUS', 'OTHER_INCOME') NOT NULL DEFAULT 'SALARY_CREDIT',
    amount                  DECIMAL(12, 2) NOT NULL,
    transaction_reference   VARCHAR(64)    NOT NULL,
    transaction_description VARCHAR(255)   NULL,
    transaction_status      ENUM('CREDITED', 'PENDING', 'REVERSED') NOT NULL DEFAULT 'CREDITED',
    created_at              DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (income_transaction_id),
    UNIQUE KEY uq_income_tx_ref (transaction_reference),
    KEY idx_income_customer_date (customer_id, transaction_date),
    KEY idx_income_employment (employment_id),
    CONSTRAINT fk_income_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_income_employment FOREIGN KEY (employment_id) REFERENCES customer_employment (employment_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_income_amount CHECK (amount > 0)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 4. loan_applications
-- ----------------------------------------------------------------------------
CREATE TABLE loan_applications (
    application_id           VARCHAR(36)    NOT NULL,
    customer_id              VARCHAR(32)    NOT NULL,
    loan_type                ENUM('PERSONAL', 'HOME', 'VEHICLE') NOT NULL,
    requested_amount         DECIMAL(15, 2) NOT NULL,
    requested_tenure_months  INT            NOT NULL,
    application_date         DATE           NOT NULL,
    application_status       ENUM('DRAFT', 'PENDING_DOCUMENTS', 'UNDER_REVIEW', 'APPROVED', 'REJECTED') NOT NULL,
    purpose                  VARCHAR(255)   NULL,
    decision_date            DATE           NULL,
    rejection_reason         VARCHAR(255)   NULL,
    created_at               DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (application_id),
    KEY idx_app_customer_id (customer_id),
    KEY idx_app_status (application_status),
    CONSTRAINT fk_app_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_app_amount CHECK (requested_amount > 0),
    CONSTRAINT chk_app_tenure CHECK (requested_tenure_months > 0)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 5. loans
-- ----------------------------------------------------------------------------
CREATE TABLE loans (
    loan_id              VARCHAR(36)    NOT NULL,
    application_id       VARCHAR(36)    NOT NULL,
    customer_id          VARCHAR(32)    NOT NULL,
    loan_type            ENUM('PERSONAL', 'HOME', 'VEHICLE') NOT NULL,
    principal_amount     DECIMAL(15, 2) NOT NULL,
    interest_rate        DECIMAL(5, 2)  NOT NULL,
    tenure_months        INT            NOT NULL,
    emi_amount           DECIMAL(12, 2) NOT NULL,
    outstanding_balance  DECIMAL(15, 2) NOT NULL,
    loan_start_date      DATE           NOT NULL,
    maturity_date        DATE           NOT NULL,
    loan_status          ENUM('ACTIVE', 'CLOSED', 'DEFAULTED', 'SETTLED') NOT NULL DEFAULT 'ACTIVE',
    created_at           DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (loan_id),
    UNIQUE KEY uq_loans_application (application_id),
    KEY idx_loans_customer_id (customer_id),
    KEY idx_loans_status (loan_status),
    CONSTRAINT fk_loans_application FOREIGN KEY (application_id) REFERENCES loan_applications (application_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_loans_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_loans_principal CHECK (principal_amount > 0),
    CONSTRAINT chk_loans_balance CHECK (outstanding_balance >= 0)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 6. repayment_schedule
-- ----------------------------------------------------------------------------
CREATE TABLE repayment_schedule (
    schedule_id         VARCHAR(36)    NOT NULL,
    loan_id             VARCHAR(36)    NOT NULL,
    installment_number  INT            NOT NULL,
    due_date            DATE           NOT NULL,
    principal_due       DECIMAL(12, 2) NOT NULL,
    interest_due        DECIMAL(12, 2) NOT NULL,
    total_due           DECIMAL(12, 2) NOT NULL,
    amount_paid         DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    payment_status      ENUM('PENDING', 'PAID', 'PARTIALLY_PAID', 'OVERDUE') NOT NULL DEFAULT 'PENDING',
    paid_date           DATE           NULL,
    created_at          DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (schedule_id),
    UNIQUE KEY uq_loan_installment (loan_id, installment_number),
    KEY idx_sched_loan_id (loan_id),
    KEY idx_sched_due_date (due_date),
    KEY idx_sched_status (payment_status),
    CONSTRAINT fk_sched_loan FOREIGN KEY (loan_id) REFERENCES loans (loan_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_sched_amounts CHECK (principal_due >= 0 AND interest_due >= 0 AND total_due >= 0 AND amount_paid >= 0)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 7. loan_payments
-- ----------------------------------------------------------------------------
CREATE TABLE loan_payments (
    payment_id         VARCHAR(36)    NOT NULL,
    loan_id            VARCHAR(36)    NOT NULL,
    schedule_id        VARCHAR(36)    NOT NULL,
    payment_date       DATE           NOT NULL,
    payment_amount     DECIMAL(12, 2) NOT NULL,
    payment_method     ENUM('UPI', 'BANK_TRANSFER', 'AUTO_DEBIT', 'OTHER') NOT NULL,
    payment_status     ENUM('SUCCESS', 'FAILED', 'PENDING', 'REVERSED') NOT NULL,
    payment_reference  VARCHAR(64)    NOT NULL,
    failure_reason     VARCHAR(255)   NULL,
    created_at         DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (payment_id),
    UNIQUE KEY uq_payment_ref (payment_reference),
    KEY idx_pay_loan_id (loan_id),
    KEY idx_pay_schedule_id (schedule_id),
    KEY idx_pay_date (payment_date),
    CONSTRAINT fk_pay_loan FOREIGN KEY (loan_id) REFERENCES loans (loan_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_pay_schedule FOREIGN KEY (schedule_id) REFERENCES repayment_schedule (schedule_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_pay_amount CHECK (payment_amount > 0)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 8. loan_transactions
-- ----------------------------------------------------------------------------
CREATE TABLE loan_transactions (
    transaction_id      VARCHAR(36)    NOT NULL,
    loan_id             VARCHAR(36)    NOT NULL,
    payment_id          VARCHAR(36)    NULL,
    transaction_type    ENUM('EMI_PAYMENT', 'PROCESSING_FEE', 'LATE_FEE', 'REFUND', 'INTEREST_CHARGE', 'ADJUSTMENT') NOT NULL,
    amount              DECIMAL(12, 2) NOT NULL,
    transaction_date    DATE           NOT NULL,
    reference_number    VARCHAR(64)    NOT NULL,
    transaction_status  ENUM('COMPLETED', 'PENDING', 'REVERSED', 'FAILED') NOT NULL DEFAULT 'COMPLETED',
    description         VARCHAR(255)   NULL,
    created_at          DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (transaction_id),
    UNIQUE KEY uq_loan_tx_ref (reference_number),
    KEY idx_tx_loan_id (loan_id),
    KEY idx_tx_payment_id (payment_id),
    KEY idx_tx_date (transaction_date),
    CONSTRAINT fk_tx_loan FOREIGN KEY (loan_id) REFERENCES loans (loan_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_tx_payment FOREIGN KEY (payment_id) REFERENCES loan_payments (payment_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_tx_amount CHECK (amount > 0)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 9. credit_assessments
-- ----------------------------------------------------------------------------
CREATE TABLE credit_assessments (
    assessment_id     VARCHAR(36)  NOT NULL,
    customer_id       VARCHAR(32)  NOT NULL,
    credit_score      INT          NOT NULL,
    credit_bureau     VARCHAR(100) NOT NULL,
    assessment_date   DATE         NOT NULL,
    score_valid_until DATE         NOT NULL,
    report_reference  VARCHAR(64)  NOT NULL,
    consent_reference VARCHAR(64)  NOT NULL,
    assessment_notes  VARCHAR(500) NULL,
    created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (assessment_id),
    UNIQUE KEY uq_credit_report_ref (report_reference),
    KEY idx_credit_customer_id (customer_id),
    KEY idx_credit_date (assessment_date),
    CONSTRAINT fk_credit_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_credit_score CHECK (credit_score BETWEEN 300 AND 900)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 10. credit_report_accounts
-- ----------------------------------------------------------------------------
CREATE TABLE credit_report_accounts (
    credit_account_id        VARCHAR(36)    NOT NULL,
    assessment_id            VARCHAR(36)    NOT NULL,
    account_type             VARCHAR(64)    NOT NULL,
    lender_name              VARCHAR(150)   NOT NULL,
    outstanding_balance      DECIMAL(15, 2) NOT NULL,
    monthly_obligation       DECIMAL(12, 2) NOT NULL,
    account_status           ENUM('ACTIVE', 'CLOSED', 'DELINQUENT', 'WRITTEN_OFF') NOT NULL,
    payment_history_summary  VARCHAR(255)   NULL,
    created_at               DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (credit_account_id),
    KEY idx_cra_assessment_id (assessment_id),
    CONSTRAINT fk_cra_assessment FOREIGN KEY (assessment_id) REFERENCES credit_assessments (assessment_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 11. document_types
-- ----------------------------------------------------------------------------
CREATE TABLE document_types (
    document_type_id      VARCHAR(36)  NOT NULL,
    document_name         VARCHAR(100) NOT NULL,
    document_category     ENUM('IDENTITY', 'INCOME', 'BANKING', 'EMPLOYMENT', 'PROPERTY', 'VEHICLE', 'TAX') NOT NULL,
    description           VARCHAR(255) NULL,
    applicable_loan_type  ENUM('PERSONAL', 'HOME', 'VEHICLE', 'COMMON') NOT NULL,
    is_active             BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at            DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (document_type_id),
    UNIQUE KEY uq_doc_type_name (document_name)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 12. loan_document_requirements
-- ----------------------------------------------------------------------------
CREATE TABLE loan_document_requirements (
    requirement_id                VARCHAR(36)  NOT NULL,
    loan_type                     ENUM('PERSONAL', 'HOME', 'VEHICLE') NOT NULL,
    document_type_id              VARCHAR(36)  NOT NULL,
    is_mandatory                  BOOLEAN      NOT NULL DEFAULT TRUE,
    trigger_condition             VARCHAR(255) NULL,
    alternative_document_type_id  VARCHAR(36)  NULL,
    validity_days                 INT          NULL,
    required_verification_status  ENUM('PENDING', 'VERIFIED') NOT NULL DEFAULT 'VERIFIED',
    effective_from                DATE         NOT NULL,
    effective_until               DATE         NULL,
    requirement_description       VARCHAR(255) NULL,
    PRIMARY KEY (requirement_id),
    UNIQUE KEY uq_loan_doc_req (loan_type, document_type_id, effective_from),
    KEY idx_req_doc_type_id (document_type_id),
    CONSTRAINT fk_req_doc_type FOREIGN KEY (document_type_id) REFERENCES document_types (document_type_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_req_alt_doc_type FOREIGN KEY (alternative_document_type_id) REFERENCES document_types (document_type_id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 13. customer_documents (Section 6 exact fields)
-- ----------------------------------------------------------------------------
CREATE TABLE customer_documents (
    document_id               VARCHAR(36)  NOT NULL,
    customer_id               VARCHAR(32)  NOT NULL,
    document_type_id          VARCHAR(36)  NOT NULL,
    document_reference_number VARCHAR(64)  NOT NULL,
    file_name                 VARCHAR(255) NOT NULL,
    file_path                 VARCHAR(500) NOT NULL,
    file_extension            VARCHAR(20)  NOT NULL,
    file_size                 BIGINT       NOT NULL,
    issue_date                DATE         NOT NULL,
    document_period           VARCHAR(64)  NULL,
    expiry_date               DATE         NULL,
    uploaded_at               DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    verification_status       ENUM('PENDING', 'VERIFIED', 'REJECTED', 'EXPIRED', 'TEST_ONLY_UNVERIFIED') NOT NULL DEFAULT 'PENDING',
    is_active                 BOOLEAN      NOT NULL DEFAULT TRUE,
    PRIMARY KEY (document_id),
    UNIQUE KEY uq_doc_ref_num (document_reference_number),
    UNIQUE KEY uq_file_name (file_name),
    KEY idx_cust_doc_customer (customer_id),
    KEY idx_cust_doc_type (document_type_id),
    CONSTRAINT fk_cust_doc_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_cust_doc_type FOREIGN KEY (document_type_id) REFERENCES document_types (document_type_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 14. loan_eligibility_rules
-- ----------------------------------------------------------------------------
CREATE TABLE loan_eligibility_rules (
    rule_id               VARCHAR(36)    NOT NULL,
    loan_type             ENUM('PERSONAL', 'HOME', 'VEHICLE') NOT NULL,
    minimum_income        DECIMAL(12, 2) NOT NULL,
    minimum_credit_score  INT            NOT NULL,
    minimum_employment_months INT        NOT NULL DEFAULT 6,
    max_dti_ratio_pct     DECIMAL(5, 2)  NOT NULL DEFAULT 50.00,
    minimum_age           INT            NOT NULL,
    maximum_age           INT            NOT NULL,
    minimum_tenure        INT            NOT NULL,
    maximum_tenure        INT            NOT NULL,
    effective_from        DATE           NOT NULL,
    effective_until       DATE           NULL,
    rule_description      VARCHAR(500)   NULL,
    is_active             BOOLEAN        NOT NULL DEFAULT TRUE,
    PRIMARY KEY (rule_id),
    KEY idx_rule_loan_type (loan_type, is_active)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 15. customer_consents
-- ----------------------------------------------------------------------------
CREATE TABLE customer_consents (
    consent_id      VARCHAR(36)  NOT NULL,
    customer_id     VARCHAR(32)  NOT NULL,
    consent_type    ENUM('CREDIT_ASSESSMENT', 'DOCUMENT_PROCESSING', 'DATA_SHARING', 'COMMUNICATION') NOT NULL,
    consent_status  ENUM('GRANTED', 'REVOKED', 'EXPIRED') NOT NULL DEFAULT 'GRANTED',
    consent_date    DATE         NOT NULL,
    expiry_date     DATE         NULL,
    purpose         VARCHAR(255) NOT NULL,
    created_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (consent_id),
    KEY idx_consent_customer (customer_id),
    CONSTRAINT fk_consent_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 16. audit_logs
-- ----------------------------------------------------------------------------
CREATE TABLE audit_logs (
    audit_id         VARCHAR(36)  NOT NULL,
    customer_id      VARCHAR(32)  NULL,
    action_type      VARCHAR(64)  NOT NULL,
    table_name       VARCHAR(64)  NOT NULL,
    record_id        VARCHAR(64)  NOT NULL,
    performed_by     VARCHAR(100) NOT NULL,
    action_timestamp DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    description      VARCHAR(500) NOT NULL,
    PRIMARY KEY (audit_id),
    KEY idx_audit_customer (customer_id),
    KEY idx_audit_timestamp (action_timestamp),
    CONSTRAINT fk_audit_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 17. policy_documents
-- ----------------------------------------------------------------------------
CREATE TABLE policy_documents (
    policy_id       VARCHAR(36)  NOT NULL,
    policy_name     VARCHAR(150) NOT NULL,
    loan_type       ENUM('PERSONAL', 'HOME', 'VEHICLE', 'COMMON') NOT NULL,
    policy_version  VARCHAR(20)  NOT NULL,
    file_path       VARCHAR(500) NOT NULL,
    effective_from  DATE         NOT NULL,
    effective_until DATE         NULL,
    is_active       BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (policy_id)
) ENGINE=InnoDB;

-- ----------------------------------------------------------------------------
-- 18. policy_evaluation_results
-- ----------------------------------------------------------------------------
CREATE TABLE policy_evaluation_results (
    evaluation_id           VARCHAR(64)  NOT NULL,
    customer_id             VARCHAR(32)  NOT NULL,
    application_id          VARCHAR(36)  NULL,
    loan_id                 VARCHAR(36)  NULL,
    policy_id               VARCHAR(36)  NOT NULL,
    policy_version          VARCHAR(20)  NOT NULL,
    rule_id                 VARCHAR(64)  NOT NULL,
    required_condition      VARCHAR(255) NOT NULL,
    actual_value            VARCHAR(255) NOT NULL,
    evaluation_result       ENUM('PASS', 'FAIL', 'MISSING_DOCUMENT', 'MANUAL_REVIEW') NOT NULL,
    explanation             VARCHAR(500) NOT NULL,
    source_reference        VARCHAR(255) NOT NULL,
    recommended_next_action VARCHAR(255) NOT NULL,
    evaluated_at            DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (evaluation_id),
    KEY idx_eval_customer (customer_id),
    KEY idx_eval_policy (policy_id),
    KEY idx_eval_result (evaluation_result),
    CONSTRAINT fk_eval_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_eval_application FOREIGN KEY (application_id) REFERENCES loan_applications (application_id)
        ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_eval_loan FOREIGN KEY (loan_id) REFERENCES loans (loan_id)
        ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_eval_policy FOREIGN KEY (policy_id) REFERENCES policy_documents (policy_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;
