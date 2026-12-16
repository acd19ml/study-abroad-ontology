-- Derived from the model (class A, written to the design, ADR 0003 sec. 1; docs/design/implementation.md): reads and writes for the PS chain; sqlc generates Go.
-- Write statements are called only from activity entry points in internal/domain (no bypass writes).
-- Keep this file ASCII: the sqlc SQLite parser slices statements by byte offset and breaks on multibyte comments.

-- name: ListStudents :many
SELECT id, name, study_status FROM student ORDER BY name;

-- name: GetStudent :one
SELECT * FROM student WHERE id = ?;

-- name: ListFactsByStudent :many
SELECT * FROM background_fact WHERE student_id = ? ORDER BY fact_no;

-- name: ListApplicationsByStudent :many
SELECT a.id, a.status, p.school, p.program_name, r.season, d.id AS ps_document_id
FROM application a
JOIN program_requirement r ON r.id = a.program_requirement_id
JOIN program p ON p.id = r.program_id
LEFT JOIN ps_document d ON d.application_id = a.id
WHERE a.student_id = ?
ORDER BY p.school;

-- name: GetApplication :one
SELECT a.id, a.status, a.student_id, s.name AS student_name, a.program_requirement_id,
       p.school, p.program_name, p.school_en, p.program_name_en, r.season, d.id AS ps_document_id
FROM application a
JOIN student s ON s.id = a.student_id
JOIN program_requirement r ON r.id = a.program_requirement_id
JOIN program p ON p.id = r.program_id
LEFT JOIN ps_document d ON d.application_id = a.id
WHERE a.id = ?;

-- name: GetRequirement :one
SELECT * FROM program_requirement WHERE id = ?;

-- name: GetPsDocument :one
SELECT * FROM ps_document WHERE id = ?;

-- name: GetPsDocumentByApplication :one
SELECT * FROM ps_document WHERE application_id = ?;

-- name: ListVersionsByDocument :many
SELECT * FROM ps_version WHERE ps_document_id = ? ORDER BY version_no;

-- name: GetVersion :one
SELECT * FROM ps_version WHERE id = ?;

-- name: ListAnswersByVersion :many
SELECT * FROM ps_answer WHERE ps_version_id = ? ORDER BY seq;

-- name: ListCommentsByVersion :many
SELECT * FROM check_comment WHERE ps_version_id = ? ORDER BY seq;

-- name: ListCommentsRejectedAsInsisted :many
SELECT c.* FROM check_comment c JOIN ps_version v ON v.id = c.ps_version_id
WHERE v.ps_document_id = ? AND c.reject_reason = 'student_insists';

-- name: GetStandardCurrent :one
SELECT * FROM ps_writing_standard ORDER BY version DESC LIMIT 1;

-- name: GetRunByIdempotencyKey :one
SELECT * FROM run_record WHERE idempotency_key = ?;

-- name: InsertPsDocument :exec
INSERT INTO ps_document (id, application_id, created_at, updated_at, updated_by, model_version)
VALUES (?, ?, ?, ?, ?, ?);

-- name: InsertVersion :exec
INSERT INTO ps_version (id, ps_document_id, version_no, status, language, origin, body, source_file,
  word_count, char_count, delivery_notes, ps_writing_standard_id, created_at, updated_at, updated_by, model_version)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);

-- name: UpdateVersionCounts :exec
UPDATE ps_version SET word_count = ?, char_count = ?, updated_at = ?, updated_by = ?, row_version = row_version + 1
WHERE id = ?;

-- name: UpdateVersionStatus :exec
UPDATE ps_version SET status = ?, updated_at = ?, updated_by = ?, row_version = row_version + 1 WHERE id = ?;

-- name: UpdateVersionDeliveryNotes :exec
UPDATE ps_version SET delivery_notes = ?, updated_at = ?, updated_by = ?, row_version = row_version + 1 WHERE id = ?;

-- name: SetVersionSubmittedForReview :exec
UPDATE ps_version SET submitted_for_review_at = ?, updated_at = ?, updated_by = ?, row_version = row_version + 1 WHERE id = ?;

-- name: UpdateVersionStudentReviewed :exec
UPDATE ps_version SET student_reviewed_on = ?, updated_at = ?, updated_by = ?, row_version = row_version + 1 WHERE id = ?;

-- name: InsertAnswer :exec
INSERT INTO ps_answer (id, ps_version_id, seq, word_count, created_at, updated_at, updated_by, model_version)
VALUES (?, ?, ?, ?, ?, ?, ?, ?);

-- name: UpdateAnswerCount :exec
UPDATE ps_answer SET word_count = ?, updated_at = ?, updated_by = ?, row_version = row_version + 1
WHERE ps_version_id = ? AND seq = ?;

-- name: InsertComment :exec
INSERT INTO check_comment (id, ps_version_id, seq, text, quote, basis, category, origin, wording, created_at, updated_at, updated_by, model_version)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);

-- name: UpdateCommentHandling :exec
UPDATE check_comment SET handling = ?, reject_reason = ?, wording = ?, updated_at = ?, updated_by = ?, row_version = row_version + 1
WHERE ps_version_id = ? AND seq = ?;

-- name: InsertFactOverLimit :exec
INSERT INTO fact_ps_over_limit (ps_version_id, value, basis, computed_at, model_version) VALUES (?, ?, ?, ?, ?);

-- name: InsertEvent :exec
INSERT INTO event (id, event_type, object_id, payload, occurred_at, model_version) VALUES (?, ?, ?, ?, ?, ?);

-- name: InsertRun :exec
INSERT INTO run_record (id, activity, actor, idempotency_key, object_id, outcome, violated, written, transition, events, receipt, started_at, seconds, model_version)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);

-- name: InsertVersionFact :exec
INSERT OR IGNORE INTO ps_version__background_fact (ps_version_id, background_fact_id) VALUES (?, ?);
