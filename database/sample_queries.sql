-- ============================================================================
-- Integrated Loan Servicing Environment - Sample & Validation Queries
-- Database: loan_servicing_agent (MySQL 8.0) | Reference Date: 2026-12-23
-- ============================================================================

USE loan_servicing_agent;

-- 1. Complete customer overview (employment, latest synthetic credit score, loans/apps)
SELECT
    c.customer_id,
    c.full_name,
    TIMESTAMPDIFF(YEAR, c.date_of_birth, '2026-12-23') AS age_years,
    e.employer_name,
    e.monthly_income,
    ca.credit_score AS latest_synthetic_score,
    l.loan_id AS active_loan_id,
    l.outstanding_balance,
    la.application_id,
    la.application_status
FROM customers c
LEFT JOIN customer_employment e ON c.customer_id = e.customer_id AND e.employment_status = 'ACTIVE'
LEFT JOIN credit_assessments ca ON ca.assessment_id = (
    SELECT ca2.assessment_id FROM credit_assessments ca2
    WHERE ca2.customer_id = c.customer_id ORDER BY ca2.assessment_date DESC LIMIT 1
)
LEFT JOIN loans l ON c.customer_id = l.customer_id AND l.loan_status = 'ACTIVE'
LEFT JOIN loan_applications la ON c.customer_id = la.customer_id
ORDER BY c.customer_id;

-- 2. Salary history count & totals (expects 24 + 12 + 24 + 6 = 66 records)
SELECT
    customer_id,
    COUNT(*) AS salary_months,
    MIN(transaction_date) AS first_credit,
    MAX(transaction_date) AS latest_credit,
    SUM(amount) AS total_salary_credited
FROM customer_income_transactions
WHERE transaction_type = 'SALARY_CREDIT' AND transaction_status = 'CREDITED'
GROUP BY customer_id
ORDER BY customer_id;

-- 3. Loan repayment schedule & overdue check
SELECT
    l.customer_id,
    rs.loan_id,
    rs.installment_number,
    rs.due_date,
    rs.total_due,
    rs.amount_paid,
    rs.payment_status,
    rs.paid_date
FROM repayment_schedule rs
JOIN loans l ON rs.loan_id = l.loan_id
WHERE rs.due_date <= '2026-12-23'
ORDER BY l.customer_id, rs.installment_number;

-- 4. Loan payments & failed attempts vs posted financial transactions
SELECT
    l.customer_id,
    lp.payment_id,
    lp.payment_date,
    lp.payment_amount,
    lp.payment_method,
    lp.payment_status,
    lp.failure_reason,
    lt.transaction_id,
    lt.transaction_type
FROM loan_payments lp
JOIN loans l ON lp.loan_id = l.loan_id
LEFT JOIN loan_transactions lt ON lp.payment_id = lt.payment_id
ORDER BY l.customer_id, lp.payment_date;

-- 5. Outstanding balance verification (principal - paid principal_due)
SELECT
    l.loan_id,
    l.customer_id,
    l.principal_amount,
    l.outstanding_balance,
    ROUND(l.principal_amount - COALESCE(SUM(CASE WHEN rs.payment_status = 'PAID' THEN rs.principal_due ELSE 0 END), 0), 2) AS expected_balance
FROM loans l
LEFT JOIN repayment_schedule rs ON l.loan_id = rs.loan_id
GROUP BY l.loan_id, l.customer_id, l.principal_amount, l.outstanding_balance;

-- 6. Customer document inventory & verification status
SELECT
    cd.customer_id,
    dt.document_name,
    cd.document_reference_number,
    cd.file_name,
    cd.file_path,
    cd.verification_status,
    cd.issue_date,
    cd.expiry_date
FROM customer_documents cd
JOIN document_types dt ON cd.document_type_id = dt.document_type_id
WHERE cd.is_active = TRUE
ORDER BY cd.customer_id, dt.document_name;

-- 7. Missing mandatory documents for CUST003 (PERSONAL)
SELECT
    'CUST003' AS customer_id,
    dt.document_name,
    ldr.requirement_description
FROM loan_document_requirements ldr
JOIN document_types dt ON ldr.document_type_id = dt.document_type_id
WHERE ldr.loan_type = 'PERSONAL'
  AND ldr.is_mandatory = TRUE
  AND NOT EXISTS (
      SELECT 1 FROM customer_documents cd
      WHERE cd.customer_id = 'CUST003'
        AND cd.document_type_id = ldr.document_type_id
        AND cd.is_active = TRUE
        AND cd.verification_status IN ('VERIFIED', 'TEST_ONLY_UNVERIFIED')
  )
ORDER BY dt.document_name;

-- 8. Policy evaluation results summary by customer
SELECT
    per.customer_id,
    COALESCE(per.application_id, per.loan_id) AS target_id,
    per.policy_id,
    per.rule_id,
    per.required_condition,
    per.actual_value,
    per.evaluation_result,
    per.explanation,
    per.recommended_next_action
FROM policy_evaluation_results per
ORDER BY per.customer_id, per.rule_id;
