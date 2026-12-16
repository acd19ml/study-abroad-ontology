package domain

// 用例路径测试（切片 2 第一步，Q-157）：建库 → 导入一条申请 → 起草 → 录入计数 → 检查 → 处理意见 → 修改 → 最终确认。
// 期望值来自模型：状态转换、规则（final_confirm_checked_current、over_limit_not_pass）、策略（录入计数即检查、新版本即检查内容、内容检查完成即交顾问确认）。

import (
	"context"
	"strings"
	"database/sql"
	"errors"
	"os"
	"path/filepath"
	"testing"

	_ "modernc.org/sqlite"

	"semantic/backend/internal/ext"
	"semantic/backend/internal/modelinfo"
	"semantic/backend/internal/store"
)

func setup(t *testing.T, mode string, wordLimit, pointLimit any) (*Service, string) {
	t.Helper()
	root := filepath.Join("..", "..", "..")
	db, err := sql.Open("sqlite", filepath.Join(t.TempDir(), "t.db")+"?_pragma=foreign_keys(1)")
	if err != nil {
		t.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	schema, _ := os.ReadFile(filepath.Join(root, "backend/db/schema.sql"))
	if _, err := db.Exec(string(schema)); err != nil {
		t.Fatal(err)
	}
	c := "'t','t','t','t'"
	for _, q := range []string{
		`INSERT INTO program (id, school, program_name, created_at, updated_at, updated_by, model_version) VALUES ('p','S','P',` + c + `)`,
		`INSERT INTO program_requirement (id, program_id, season, ps_points, ps_answer_mode, ps_word_limit, ps_point_word_limit, ps_limit_certainty, created_at, updated_at, updated_by, model_version)
		 VALUES ('r','p','2027','["a","b"]',?,?,?,'found',` + c + `)`,
		`INSERT INTO student (id, name, created_at, updated_at, updated_by, model_version) VALUES ('s','X',` + c + `)`,
		`INSERT INTO application (id, student_id, program_requirement_id, status, created_at, updated_at, updated_by, model_version) VALUES ('a','s','r','preparing',` + c + `)`,
		`INSERT INTO ps_writing_standard (id, version, content, created_at, updated_at, updated_by, model_version) VALUES ('w','1','std',` + c + `)`,
	} {
		var err error
		if q[12:31] == "program_requirement" {
			_, err = db.Exec(q, mode, wordLimit, pointLimit)
		} else {
			_, err = db.Exec(q)
		}
		if err != nil {
			t.Fatal(err, q)
		}
	}
	info, err := modelinfo.Load(root)
	if err != nil {
		t.Fatal(err)
	}
	return &Service{DB: db, MV: "test", Info: info, Drafter: ext.Fake{}, Checker: ext.Fake{}}, "a"
}

var me = Actor{RoleConsultant, "t"}

func n(i int) *int { return &i }

func status(t *testing.T, s *Service, id string) string {
	v, err := store.New(s.DB).GetVersion(context.Background(), id)
	if err != nil {
		t.Fatal(err)
	}
	return v.Status
}

func wantViolation(t *testing.T, err error, element string) {
	t.Helper()
	var v *Violation
	if !errors.As(err, &v) || v.Element != element {
		t.Fatalf("want violation %s, got %v", element, err)
	}
}

func TestSinglePSChain(t *testing.T) {
	ctx := context.Background()
	s, app := setup(t, "single", 500, nil)

	r, err := s.DraftPs(ctx, me, "k1", app)
	if err != nil {
		t.Fatal(err)
	}
	v1 := r.ObjectID
	if r.Transition == nil || r.Transition.To != "pending_check" {
		t.Fatalf("draft transition: %+v", r.Transition)
	}
	// 策略链：新版本即检查内容 → 内容检查完成即交顾问确认
	if len(r.Followed) != 1 || r.Followed[0].Activity != "act.apply.check_ps_content" ||
		len(r.Followed[0].Followed) != 1 || r.Followed[0].Followed[0].Activity != "act.apply.submit_for_review" {
		t.Fatalf("followed: %+v", r.Followed)
	}
	// 交顾问确认记下时间（Q-160）
	if v, _ := store.New(s.DB).GetVersion(ctx, v1); !v.SubmittedForReviewAt.Valid {
		t.Fatal("submitted_for_review_at not recorded")
	}
	// 幂等：同一键重放返回同一回执，不再建版本
	r2, _ := s.DraftPs(ctx, me, "k1", app)
	if r2.ObjectID != v1 {
		t.Fatal("idempotency key not honoured")
	}

	// 超长 → 检查不合格；不能最终确认
	if _, err := s.RecordPsCounts(ctx, me, "", v1, n(520), n(3000), nil); err != nil {
		t.Fatal(err)
	}
	if got := status(t, s, v1); got != "check_failed" {
		t.Fatalf("want check_failed, got %s", got)
	}
	_, err = s.RecordFinalConfirmation(ctx, me, "", v1)
	wantViolation(t, err, "rule.apply.final_confirm_checked_current")

	// 改正计数 → 回到待检查 → 自动检查合格
	r, err = s.RecordPsCounts(ctx, me, "", v1, n(480), n(2900), nil)
	if err != nil || r.Transition == nil || r.Transition.To != "pending_check" {
		t.Fatalf("recount: %+v %v", r.Transition, err)
	}
	if got := status(t, s, v1); got != "check_passed" {
		t.Fatalf("want check_passed, got %s", got)
	}

	// 处理意见 → 修改意见
	r, err = s.HandleCheckComments(ctx, me, "", v1, []Handled{{Seq: 1, Handling: "agreed", Wording: "w1"}, {Seq: 2, Handling: "rejected", RejectReason: "student_insists"}}, []Added{{Text: "x", Category: "quality"}})
	if err != nil || r.Outputs["发给学生的修改意见"] != "1. w1\n2. x\n" {
		t.Fatalf("handle: %+v %v", r.Outputs, err)
	}

	// 修改形成第 2 稿；旧版本不能最终确认
	r, err = s.RevisePs(ctx, me, "", r.ObjectID)
	if err == nil {
		t.Fatal("revise_ps takes a document id; a version id must not be found")
	}
	doc, _ := store.New(s.DB).GetPsDocumentByApplication(ctx, app)
	r, err = s.RevisePs(ctx, me, "", doc.ID)
	if err != nil {
		t.Fatal(err)
	}
	v2 := r.ObjectID
	_, err = s.RecordFinalConfirmation(ctx, me, "", v1)
	wantViolation(t, err, "rule.apply.final_confirm_checked_current")

	// 第 2 稿：录入计数 → 合格 → 学生核对 → 最终确认 → 不能再改计数
	if _, err := s.RecordPsCounts(ctx, me, "", v2, n(490), n(2950), nil); err != nil {
		t.Fatal(err)
	}
	if _, err := s.RecordStudentReview(ctx, me, "", v2, "2026-12-16"); err != nil {
		t.Fatal(err)
	}
	if r, err = s.RecordFinalConfirmation(ctx, me, "", v2); err != nil || r.Transition.To != "student_final_confirmed" {
		t.Fatalf("final: %+v %v", r, err)
	}
	_, err = s.RecordPsCounts(ctx, me, "", v2, n(1), nil, nil)
	wantViolation(t, err, "act.apply.record_ps_counts")
}

func TestPerPointAnswers(t *testing.T) {
	ctx := context.Background()
	s, app := setup(t, "per_point", nil, 200)
	r, err := s.DraftPs(ctx, me, "", app)
	if err != nil {
		t.Fatal(err)
	}
	v := r.ObjectID
	// 只录入一个回答的计数：另一个未录入 → 不判定 → 不合格（只有“否”才合格）
	if _, err := s.RecordPsCounts(ctx, me, "", v, nil, nil, map[int]*int{1: n(190)}); err != nil {
		t.Fatal(err)
	}
	if got := status(t, s, v); got != "check_failed" {
		t.Fatalf("one answer missing: want check_failed, got %s", got)
	}
	if _, err := s.RecordPsCounts(ctx, me, "", v, nil, nil, map[int]*int{1: n(190), 2: n(199)}); err != nil {
		t.Fatal(err)
	}
	if got := status(t, s, v); got != "check_passed" {
		t.Fatalf("both within limit: want check_passed, got %s", got)
	}
	if _, err := s.RecordPsCounts(ctx, me, "", v, nil, nil, map[int]*int{2: n(201)}); err != nil {
		t.Fatal(err)
	}
	if got := status(t, s, v); got != "check_failed" {
		t.Fatalf("answer 2 over: want check_failed, got %s", got)
	}
}

func TestSubmittedApplicationBlocksDraft(t *testing.T) {
	s, app := setup(t, "single", 500, nil)
	if _, err := s.DB.Exec(`UPDATE application SET status = 'submitted' WHERE id = ?`, app); err != nil {
		t.Fatal(err)
	}
	_, err := s.DraftPs(context.Background(), me, "", app)
	wantViolation(t, err, "act.apply.draft_ps")
}

// 学生自改稿没有写作任务单：内容检查先生成一份，写入这一版的交付说明（Q-161）。
func TestStudentEditGetsTaskList(t *testing.T) {
	ctx := context.Background()
	s, app := setup(t, "single", 500, nil)
	if _, err := s.DraftPs(ctx, me, "", app); err != nil {
		t.Fatal(err)
	}
	doc, _ := store.New(s.DB).GetPsDocumentByApplication(ctx, app)
	r, err := s.UploadStudentEdit(ctx, me, "", doc.ID, "My own words.", "", nil, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	v, _ := store.New(s.DB).GetVersion(ctx, r.ObjectID)
	if !strings.Contains(v.DeliveryNotes.String, "## 写作任务单") {
		t.Fatalf("student edit has no task list after content check: %q", v.DeliveryNotes.String)
	}
	if strings.Count(v.DeliveryNotes.String, "## 写作任务单") != 1 {
		t.Fatalf("task list written twice: %q", v.DeliveryNotes.String)
	}
}
