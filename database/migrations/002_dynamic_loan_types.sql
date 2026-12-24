-- Safe non-destructive migration: allow Bank Manager to add custom loan types dynamically
ALTER TABLE loan_eligibility_rules MODIFY COLUMN loan_type VARCHAR(40) NOT NULL;
ALTER TABLE loan_document_requirements MODIFY COLUMN loan_type VARCHAR(40) NOT NULL;
ALTER TABLE policy_documents MODIFY COLUMN loan_type VARCHAR(40) NOT NULL;
ALTER TABLE loan_applications MODIFY COLUMN loan_type VARCHAR(40) NOT NULL;
ALTER TABLE loans MODIFY COLUMN loan_type VARCHAR(40) NOT NULL;
