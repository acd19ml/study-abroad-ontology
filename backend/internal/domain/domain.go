// Package domain：领域层（A 类，按设计编写，ADR 0003 第 1 节；入口顺序见 docs/design/architecture.md 第 2 节）。
//
// 每个业务活动一个入口，顺序固定：检查权限 → 检查前置条件与约束 → 调用扩展点 → 写入（只写活动后置结果中列出的成员）
// → 状态转换 → 发布事件 → 写运行记录。入口之外没有写库代码。
// 写入之后按执行后的结果判定作用于对象的不变量（未决项 26），违反则整体回滚。
// 事件按策略触发后续活动（pol.apply.*），在同一请求内由系统执行，回执中列在 Followed。
package domain

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"semantic/backend/internal/ext"
	"semantic/backend/internal/meta"
	"semantic/backend/internal/modelinfo"
	"semantic/backend/internal/rules"
	"semantic/backend/internal/store"
)

// 角色（成员编号取角色 ID 的名称部分）。
const (
	RoleConsultant = "consultant"
	RoleAI         = "ai_assistant"
	RoleSystem     = "system"
)

// permissions：角色 × 业务活动推出的权限点 `<角色>:<活动>`。
// AI 活动由顾问在页面上发起（页面地图第 4 节问题 1 的建议，待确认），执行角色仍是 AI 助手。
var permissions = map[string]bool{
	"consultant:upload_student_edit":       true,
	"consultant:record_ps_counts":          true,
	"consultant:handle_check_comments":     true,
	"consultant:record_student_review":     true,
	"consultant:record_final_confirmation": true,
	"consultant:draft_ps":                  true, // 发起
	"consultant:revise_ps":                 true, // 发起
	"ai_assistant:draft_ps":                true,
	"ai_assistant:revise_ps":               true,
	"ai_assistant:check_ps_content":        true,
	"system:check_ps":                      true,
	"system:submit_for_review":             true,
}

// ErrNotFound 表示对象不存在。
var ErrNotFound = errors.New("not found")

// Violation 表示前置条件、约束或权限不满足。
type Violation struct {
	Element string
	Kind    string // precondition / constraint / permission
	Message string
}

func (v *Violation) Error() string { return v.Kind + " " + v.Element + ": " + v.Message }

// Transition 是一次状态转换。
type Transition struct {
	From *string `json:"from"`
	To   string  `json:"to"`
}

// Receipt 是活动回执。
type Receipt struct {
	Activity     string            `json:"activity"`
	ObjectID     string            `json:"object_id"`
	Transition   *Transition       `json:"transition,omitempty"`
	Written      []string          `json:"written"`
	Events       []string          `json:"events"`
	Outputs      map[string]string `json:"outputs,omitempty"`
	Followed     []Receipt         `json:"followed,omitempty"`
	ModelVersion string            `json:"model_version"`
}

// Service 是领域层入口。
type Service struct {
	DB      *sql.DB
	MV      string
	Info    *modelinfo.Info
	Drafter ext.Drafter
	Checker ext.ContentChecker
}

// Actor 是发起人：角色加用户。
type Actor struct{ Role, User string }

func (a Actor) String() string { return a.Role + ":" + a.User }

type pending struct {
	event    string
	objectID string
}

// tx 是一次活动执行的上下文。
type tx struct {
	ctx     context.Context
	q       *store.Queries
	s       *Service
	actor   Actor
	now     string
	r       *Receipt
	pending []pending
}

func ns(s string) sql.NullString { return sql.NullString{String: s, Valid: s != ""} }
func ni(p *int) sql.NullInt64 {
	if p == nil {
		return sql.NullInt64{}
	}
	return sql.NullInt64{Int64: int64(*p), Valid: true}
}
func ip(n sql.NullInt64) *int {
	if !n.Valid {
		return nil
	}
	v := int(n.Int64)
	return &v
}
func sp(n sql.NullString) *string {
	if !n.Valid {
		return nil
	}
	return &n.String
}

func (t *tx) write(members ...string) { t.r.Written = append(t.r.Written, members...) }

func (t *tx) transition(from *string, to string) { t.r.Transition = &Transition{From: from, To: to} }

func (t *tx) emit(event, objectID string, payload map[string]any) error {
	b, _ := json.Marshal(payload)
	if err := t.q.InsertEvent(t.ctx, store.InsertEventParams{ID: meta.NewID(), EventType: event, ObjectID: objectID,
		Payload: string(b), OccurredAt: t.now, ModelVersion: t.s.MV}); err != nil {
		return err
	}
	t.r.Events = append(t.r.Events, "evt.apply."+event)
	t.pending = append(t.pending, pending{event, objectID})
	return nil
}

func (s *Service) pre(activity string, ok bool) error {
	if ok {
		return nil
	}
	id := "act.apply." + activity
	return &Violation{Element: id, Kind: "precondition", Message: s.Info.Name(id) + "：" + s.Info.Pre(id)}
}

func (s *Service) constraint(ruleID string) error {
	return &Violation{Element: ruleID, Kind: "constraint", Message: s.Info.Name(ruleID)}
}

// run 执行一个活动：权限 → 事务内执行 → 运行记录；随后按策略执行后续活动。
func (s *Service) run(ctx context.Context, activity string, actor Actor, idemKey string,
	body func(t *tx) error) (Receipt, error) {
	return s.runWith(ctx, activity, actor, idemKey, nil, body)
}

// runWith 在事务之前多一步 prep：读取输入、查前置条件、调用扩展点（大模型调用可能要一分钟，
// 不能占着数据库写事务）。body 在事务内重新查前置条件后写入。
func (s *Service) runWith(ctx context.Context, activity string, actor Actor, idemKey string,
	prep func(t *tx) error, body func(t *tx) error) (Receipt, error) {
	start := time.Now()
	q := store.New(s.DB)
	if idemKey != "" {
		if rr, err := q.GetRunByIdempotencyKey(ctx, ns(idemKey)); err == nil && rr.Outcome == "ok" && rr.Receipt.Valid {
			var r Receipt
			if json.Unmarshal([]byte(rr.Receipt.String), &r) == nil {
				return r, nil
			}
		}
	}
	r := Receipt{Activity: "act.apply." + activity, Written: []string{}, Events: []string{}, ModelVersion: s.MV}
	var pend []pending
	err := func() error {
		if !permissions[actor.Role+":"+activity] {
			return &Violation{Element: "act.apply." + activity, Kind: "permission",
				Message: "没有权限：" + actor.Role + ":" + activity}
		}
		if prep != nil {
			pt := &tx{ctx: ctx, q: q, s: s, actor: actor, now: meta.Now(), r: &r}
			if err := prep(pt); err != nil {
				return err
			}
		}
		dbtx, err := s.DB.BeginTx(ctx, nil)
		if err != nil {
			return err
		}
		defer dbtx.Rollback()
		t := &tx{ctx: ctx, q: store.New(dbtx), s: s, actor: actor, now: meta.Now(), r: &r}
		if err := body(t); err != nil {
			return err
		}
		pend = t.pending
		return dbtx.Commit()
	}()
	s.record(ctx, activity, actor, idemKey, &r, err, start)
	if err != nil {
		return r, err
	}
	// 策略：事件触发后续活动
	for _, p := range pend {
		for _, f := range s.follow(ctx, p) {
			r.Followed = append(r.Followed, f)
		}
	}
	return r, nil
}

func (s *Service) record(ctx context.Context, activity string, actor Actor, idemKey string, r *Receipt, err error, start time.Time) {
	outcome, violated := "ok", ""
	var v *Violation
	switch {
	case errors.As(err, &v):
		outcome, violated = "rejected", v.Element
	case err != nil:
		outcome, violated = "failed", err.Error()
	}
	w, _ := json.Marshal(r.Written)
	e, _ := json.Marshal(r.Events)
	tr := ""
	if r.Transition != nil {
		from := ""
		if r.Transition.From != nil {
			from = *r.Transition.From
		}
		tr = from + "→" + r.Transition.To
	}
	rc := ""
	if err == nil {
		b, _ := json.Marshal(r)
		rc = string(b)
	}
	key := ns(idemKey)
	if outcome != "ok" {
		key = sql.NullString{} // 只有成功的执行占用幂等键
	}
	_ = store.New(s.DB).InsertRun(ctx, store.InsertRunParams{ID: meta.NewID(), Activity: activity, Actor: actor.String(),
		IdempotencyKey: key, ObjectID: ns(r.ObjectID), Outcome: outcome, Violated: ns(violated), Written: ns(string(w)),
		Transition: ns(tr), Events: ns(string(e)), Receipt: ns(rc), StartedAt: start.UTC().Format(time.RFC3339Nano),
		Seconds: sql.NullFloat64{Float64: time.Since(start).Seconds(), Valid: true}, ModelVersion: s.MV})
}

// follow 按策略执行事件触发的后续活动（由系统或 AI 助手执行）。
func (s *Service) follow(ctx context.Context, p pending) []Receipt {
	var out []Receipt
	do := func(r Receipt, err error) {
		if err == nil {
			out = append(out, r)
		}
	}
	switch p.event {
	case "ps_counts_recorded": // pol.apply.check_on_counts
		do(s.CheckPs(ctx, Actor{RoleSystem, "policy"}, p.objectID))
	case "ps_version_created": // pol.apply.check_content_on_new_version
		do(s.CheckPsContent(ctx, Actor{RoleAI, "policy"}, p.objectID))
	case "ps_content_checked": // pol.apply.review_after_content_check
		do(s.SubmitForReview(ctx, Actor{RoleSystem, "policy"}, p.objectID))
	}
	return out
}

// ---------- 读取上下文 ----------

type versionCtx struct {
	v    store.PsVersion
	doc  store.PsDocument
	app  store.GetApplicationRow
	req  store.ProgramRequirement
	nos  []int
	ans  []store.PsAnswer
	cmts []store.CheckComment
}

func (t *tx) loadVersion(id string) (*versionCtx, error) {
	v, err := t.q.GetVersion(t.ctx, id)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, ErrNotFound
	} else if err != nil {
		return nil, err
	}
	c := &versionCtx{v: v}
	if c.doc, err = t.q.GetPsDocument(t.ctx, v.PsDocumentID); err != nil {
		return nil, err
	}
	if c.app, err = t.q.GetApplication(t.ctx, c.doc.ApplicationID); err != nil {
		return nil, err
	}
	if c.req, err = t.q.GetRequirement(t.ctx, c.app.ProgramRequirementID); err != nil {
		return nil, err
	}
	vs, err := t.q.ListVersionsByDocument(t.ctx, v.PsDocumentID)
	if err != nil {
		return nil, err
	}
	for _, x := range vs {
		c.nos = append(c.nos, int(x.VersionNo))
	}
	if c.ans, err = t.q.ListAnswersByVersion(t.ctx, id); err != nil {
		return nil, err
	}
	if c.cmts, err = t.q.ListCommentsByVersion(t.ctx, id); err != nil {
		return nil, err
	}
	return c, nil
}

// RuleVersion 把版本换成规则函数的输入。
func RuleVersion(v store.PsVersion, ans []store.PsAnswer) rules.Version {
	rv := rules.Version{Status: v.Status, Language: v.Language.String, VersionNo: int(v.VersionNo),
		WordCount: ip(v.WordCount), CharCount: ip(v.CharCount)}
	for _, a := range ans {
		rv.Answers = append(rv.Answers, rules.Answer{Seq: int(a.Seq), WordCount: ip(a.WordCount)})
	}
	return rv
}

// RuleRequirement 把项目要求换成规则函数的输入。
func RuleRequirement(r store.ProgramRequirement) rules.Requirement {
	return rules.Requirement{Certainty: sp(r.PsLimitCertainty), WordLimit: ip(r.PsWordLimit),
		CharLimit: ip(r.PsCharLimit), PointWordLimit: ip(r.PsPointWordLimit)}
}

// IntNos 把版本列表换成版本号列表。
func IntNos(vs []store.PsVersion) []int {
	var n []int
	for _, v := range vs {
		n = append(n, int(v.VersionNo))
	}
	return n
}

func extRequirement(app store.GetApplicationRow, r store.ProgramRequirement) ext.Requirement {
	var points []string
	_ = json.Unmarshal([]byte(r.PsPoints.String), &points)
	return ext.Requirement{School: app.School, Program: app.ProgramName, SchoolEn: app.SchoolEn.String, ProgramEn: app.ProgramNameEn.String, Season: app.Season, Points: points,
		AnswerMode: r.PsAnswerMode.String, WordLimit: ip(r.PsWordLimit), CharLimit: ip(r.PsCharLimit),
		PointWordLimit: ip(r.PsPointWordLimit), Extra: r.PsExtra.String, Curriculum: r.Curriculum.String}
}

func (t *tx) facts(studentID string) ([]ext.Fact, error) {
	fs, err := t.q.ListFactsByStudent(t.ctx, studentID)
	var out []ext.Fact
	for _, f := range fs {
		out = append(out, ext.Fact{No: f.FactNo, Category: f.Category.String, Content: f.Content.String})
	}
	return out, err
}

// ---------- 活动入口 ----------

// newVersion 建一个新版本（起草、修改、上传学生自改稿共用）：状态从无到“待检查”。
func (t *tx) newVersion(docID string, nos []int, out ext.DraftOutput, origin string, source string,
	wc, cc *int, answers map[int]*int, standardID string) (string, error) {
	no := 1
	for _, n := range nos {
		if n >= no {
			no = n + 1
		}
	}
	id := meta.NewID()
	if err := t.q.InsertVersion(t.ctx, store.InsertVersionParams{ID: id, PsDocumentID: docID, VersionNo: int64(no),
		Status: "pending_check", Language: ns(out.Language), Origin: ns(origin), Body: ns(out.Body), SourceFile: ns(source),
		WordCount: ni(wc), CharCount: ni(cc), DeliveryNotes: ns(out.DeliveryNotes), PsWritingStandardID: ns(standardID),
		CreatedAt: t.now, UpdatedAt: t.now, UpdatedBy: t.actor.String(), ModelVersion: t.s.MV}); err != nil {
		return "", err
	}
	for seq, w := range answers {
		if err := t.q.InsertAnswer(t.ctx, store.InsertAnswerParams{ID: meta.NewID(), PsVersionID: id, Seq: int64(seq),
			WordCount: ni(w), CreatedAt: t.now, UpdatedAt: t.now, UpdatedBy: t.actor.String(), ModelVersion: t.s.MV}); err != nil {
			return "", err
		}
	}
	t.r.ObjectID = id
	t.transition(nil, "pending_check")
	return id, nil
}

// DraftPs 实现 act.apply.draft_ps。扩展点（起草）在事务之前调用，事务内重新查前置条件再写入。
func (s *Service) DraftPs(ctx context.Context, actor Actor, idemKey, applicationID string) (Receipt, error) {
	var out ext.DraftOutput
	var stdID string
	return s.runWith(ctx, "draft_ps", actor, idemKey, func(t *tx) error {
		app, err := t.draftable(applicationID)
		if err != nil {
			return err
		}
		req, err := t.q.GetRequirement(t.ctx, app.ProgramRequirementID)
		if err != nil {
			return err
		}
		facts, err := t.facts(app.StudentID)
		if err != nil {
			return err
		}
		std, err := t.q.GetStandardCurrent(t.ctx)
		if err != nil {
			return err
		}
		stdID = std.ID
		out, err = s.Drafter.Draft(t.ctx, ext.DraftInput{StudentName: app.StudentName, Requirement: extRequirement(app, req),
			Facts: facts, Standard: std.Content.String})
		t.usage(out.Usage)
		return err
	}, func(t *tx) error {
		app, err := t.draftable(applicationID)
		if err != nil {
			return err
		}
		doc, err := t.q.GetPsDocumentByApplication(t.ctx, applicationID)
		if errors.Is(err, sql.ErrNoRows) {
			doc = store.PsDocument{ID: meta.NewID(), ApplicationID: applicationID}
			if err := t.q.InsertPsDocument(t.ctx, store.InsertPsDocumentParams{ID: doc.ID, ApplicationID: applicationID,
				CreatedAt: t.now, UpdatedAt: t.now, UpdatedBy: t.actor.String(), ModelVersion: s.MV}); err != nil {
				return err
			}
		} else if err != nil {
			return err
		}
		vs, err := t.q.ListVersionsByDocument(t.ctx, doc.ID)
		if err != nil {
			return err
		}
		answers := map[int]*int{}
		for _, seq := range out.AnswerSeqs {
			answers[seq] = nil
		}
		id, err := t.newVersion(doc.ID, IntNos(vs), out, "ai_draft", "", nil, nil, answers, stdID)
		if err != nil {
			return err
		}
		if err := t.citeFacts(id, app.StudentID, out.CitedFacts); err != nil {
			return err
		}
		t.write("ps_version.version_no", "ps_version.language", "ps_version.origin", "ps_version.body", "ps_version.delivery_notes", "ps_answer.seq")
		return t.emit("ps_version_created", id, map[string]any{"ps_document": doc.ID})
	})
}

func (t *tx) draftable(applicationID string) (store.GetApplicationRow, error) {
	app, err := t.q.GetApplication(t.ctx, applicationID)
	if errors.Is(err, sql.ErrNoRows) {
		return app, ErrNotFound
	} else if err != nil {
		return app, err
	}
	return app, t.s.pre("draft_ps", rules.NotSubmitted(app.Status) == "是")
}

// usage 把大模型用量写进回执（运行记录随之保存）。
func (t *tx) usage(u ext.Usage) {
	if u.Model == "" {
		return
	}
	if t.r.Outputs == nil {
		t.r.Outputs = map[string]string{}
	}
	if prev := t.r.Outputs["AI 调用"]; prev != "" { // 一次活动调用多次大模型时依次记下
		t.r.Outputs["AI 调用"] = prev + "；" + u.String()
		return
	}
	t.r.Outputs["AI 调用"] = u.String()
}

// citeFacts 记下新版本引用的背景事实（rel.apply.version_cites_facts）。
func (t *tx) citeFacts(versionID, studentID string, nos []string) error {
	if len(nos) == 0 {
		return nil
	}
	fs, err := t.q.ListFactsByStudent(t.ctx, studentID)
	if err != nil {
		return err
	}
	want := map[string]bool{}
	for _, n := range nos {
		want[n] = true
	}
	for _, f := range fs {
		if want[f.FactNo] {
			if err := t.q.InsertVersionFact(t.ctx, store.InsertVersionFactParams{PsVersionID: versionID, BackgroundFactID: f.ID}); err != nil {
				return err
			}
		}
	}
	return nil
}

// RevisePs 实现 act.apply.revise_ps：依据当前版本中顾问认同的意见修改，形成新版本。
func (s *Service) RevisePs(ctx context.Context, actor Actor, idemKey, docID string) (Receipt, error) {
	var out ext.DraftOutput
	var stdID, baseID string
	load := func(t *tx) (*versionCtx, error) {
		if _, err := t.q.GetPsDocument(t.ctx, docID); errors.Is(err, sql.ErrNoRows) {
			return nil, ErrNotFound
		} else if err != nil {
			return nil, err
		}
		vs, err := t.q.ListVersionsByDocument(t.ctx, docID)
		if err != nil || len(vs) == 0 {
			return nil, ErrNotFound
		}
		c, err := t.loadVersion(vs[len(vs)-1].ID)
		if err != nil {
			return nil, err
		}
		return c, s.pre("revise_ps", rules.NotSubmitted(c.app.Status) == "是")
	}
	return s.runWith(ctx, "revise_ps", actor, idemKey, func(t *tx) error {
		c, err := load(t)
		if err != nil {
			return err
		}
		baseID = c.v.ID
		facts, err := t.facts(c.app.StudentID)
		if err != nil {
			return err
		}
		std, err := t.q.GetStandardCurrent(t.ctx)
		if err != nil {
			return err
		}
		stdID = std.ID
		var feedback []string
		for _, cm := range c.cmts {
			if cm.Handling.String == "agreed" {
				w := cm.Wording.String
				if w == "" {
					w = cm.Text.String
				}
				feedback = append(feedback, w)
			}
		}
		out, err = s.Drafter.Revise(t.ctx, ext.DraftInput{StudentName: c.app.StudentName, Requirement: extRequirement(c.app, c.req),
			Facts: facts, Standard: std.Content.String, PriorBody: c.v.Body.String, Feedback: feedback})
		t.usage(out.Usage)
		if out.Language == "" {
			out.Language = c.v.Language.String
		}
		return err
	}, func(t *tx) error {
		c, err := load(t)
		if err != nil {
			return err
		}
		if c.v.ID != baseID { // 修改期间又产生了新版本：这次修改依据的已不是当前版本
			return s.pre("revise_ps", false)
		}
		answers := map[int]*int{}
		for _, seq := range out.AnswerSeqs {
			answers[seq] = nil
		}
		id, err := t.newVersion(docID, c.nos, out, "feedback_revision", "", nil, nil, answers, stdID)
		if err != nil {
			return err
		}
		if err := t.citeFacts(id, c.app.StudentID, out.CitedFacts); err != nil {
			return err
		}
		t.write("ps_version.version_no", "ps_version.origin", "ps_version.body", "ps_answer.seq")
		return t.emit("ps_version_created", id, map[string]any{"ps_document": docID})
	})
}

// UploadStudentEdit 实现 act.apply.upload_student_edit。
func (s *Service) UploadStudentEdit(ctx context.Context, actor Actor, idemKey, docID, body, sourceFile string,
	wc, cc *int, answers map[int]*int) (Receipt, error) {
	return s.run(ctx, "upload_student_edit", actor, idemKey, func(t *tx) error {
		doc, err := t.q.GetPsDocument(t.ctx, docID)
		if errors.Is(err, sql.ErrNoRows) {
			return ErrNotFound
		} else if err != nil {
			return err
		}
		app, err := t.q.GetApplication(t.ctx, doc.ApplicationID)
		if err != nil {
			return err
		}
		if err := s.pre("upload_student_edit", rules.NotSubmitted(app.Status) == "是"); err != nil {
			return err
		}
		vs, err := t.q.ListVersionsByDocument(t.ctx, docID)
		if err != nil {
			return err
		}
		lang := "en"
		if len(vs) > 0 && vs[len(vs)-1].Language.Valid {
			lang = vs[len(vs)-1].Language.String
		}
		id, err := t.newVersion(docID, IntNos(vs), ext.DraftOutput{Language: lang, Body: body}, "student_edit", sourceFile, wc, cc, answers, "")
		if err != nil {
			return err
		}
		t.write("ps_version.version_no", "ps_version.origin", "ps_version.source_file", "ps_version.body", "ps_version.word_count", "ps_version.char_count",
			"ps_answer.seq", "ps_answer.word_count")
		if err := t.emit("ps_version_created", id, map[string]any{"ps_document": docID}); err != nil {
			return err
		}
		return t.emit("ps_counts_recorded", id, map[string]any{})
	})
}

// RecordPsCounts 实现 act.apply.record_ps_counts：录入或改正计数；改正后回到“待检查”，按策略重新检查。
func (s *Service) RecordPsCounts(ctx context.Context, actor Actor, idemKey, versionID string, wc, cc *int, answers map[int]*int) (Receipt, error) {
	return s.run(ctx, "record_ps_counts", actor, idemKey, func(t *tx) error {
		c, err := t.loadVersion(versionID)
		if err != nil {
			return err
		}
		if err := s.pre("record_ps_counts", c.v.Status != "student_final_confirmed"); err != nil {
			return err
		}
		t.r.ObjectID = versionID
		if err := t.q.UpdateVersionCounts(t.ctx, store.UpdateVersionCountsParams{WordCount: ni(wc), CharCount: ni(cc),
			UpdatedAt: t.now, UpdatedBy: t.actor.String(), ID: versionID}); err != nil {
			return err
		}
		existing := map[int]bool{}
		for _, a := range c.ans {
			existing[int(a.Seq)] = true
		}
		for seq, w := range answers {
			if existing[seq] {
				err = t.q.UpdateAnswerCount(t.ctx, store.UpdateAnswerCountParams{WordCount: ni(w), UpdatedAt: t.now,
					UpdatedBy: t.actor.String(), PsVersionID: versionID, Seq: int64(seq)})
			} else {
				err = t.q.InsertAnswer(t.ctx, store.InsertAnswerParams{ID: meta.NewID(), PsVersionID: versionID, Seq: int64(seq),
					WordCount: ni(w), CreatedAt: t.now, UpdatedAt: t.now, UpdatedBy: t.actor.String(), ModelVersion: s.MV})
			}
			if err != nil {
				return err
			}
		}
		t.write("ps_version.word_count", "ps_version.char_count", "ps_answer.word_count")
		if c.v.Status == "check_passed" || c.v.Status == "check_failed" {
			from := c.v.Status
			if err := t.q.UpdateVersionStatus(t.ctx, store.UpdateVersionStatusParams{Status: "pending_check", UpdatedAt: t.now,
				UpdatedBy: t.actor.String(), ID: versionID}); err != nil {
				return err
			}
			t.transition(&from, "pending_check")
		}
		return t.emit("ps_counts_recorded", versionID, map[string]any{})
	})
}

// CheckPs 实现 act.apply.check_ps：规则检查长度，结论体现为版本状态。
func (s *Service) CheckPs(ctx context.Context, actor Actor, versionID string) (Receipt, error) {
	return s.run(ctx, "check_ps", actor, "", func(t *tx) error {
		c, err := t.loadVersion(versionID)
		if err != nil {
			return err
		}
		if err := s.pre("check_ps", c.v.Status == "pending_check"); err != nil {
			return err
		}
		t.r.ObjectID = versionID
		over := rules.PSOverLimit(RuleVersion(c.v, c.ans), RuleRequirement(c.req))
		basis, _ := json.Marshal(map[string]any{"ps_version.word_count": ip(c.v.WordCount), "ps_version.char_count": ip(c.v.CharCount),
			"program_requirement.ps_word_limit": ip(c.req.PsWordLimit), "program_requirement.ps_char_limit": ip(c.req.PsCharLimit),
			"program_requirement.ps_point_word_limit": ip(c.req.PsPointWordLimit), "program_requirement.ps_limit_certainty": sp(c.req.PsLimitCertainty)})
		if err := t.q.InsertFactOverLimit(t.ctx, store.InsertFactOverLimitParams{PsVersionID: versionID, Value: over,
			Basis: string(basis), ComputedAt: t.now, ModelVersion: s.MV}); err != nil {
			return err
		}
		to := "check_failed"
		if over == "no" {
			to = "check_passed"
		}
		from := c.v.Status
		if err := t.q.UpdateVersionStatus(t.ctx, store.UpdateVersionStatusParams{Status: to, UpdatedAt: t.now,
			UpdatedBy: t.actor.String(), ID: versionID}); err != nil {
			return err
		}
		t.transition(&from, to)
		// 执行后的不变量：超过已查明长度限制的不得判为合格
		if rules.OverLimitNotPass(to, over) {
			return s.constraint("rule.apply.over_limit_not_pass")
		}
		t.r.Outputs = map[string]string{"fact.apply.ps_over_limit": over}
		return t.emit("ps_checked", versionID, map[string]any{"ps_over_limit": over})
	})
}

// CheckPsContent 实现 act.apply.check_ps_content：AI 逐条给出检查意见。扩展点在事务之前调用。
func (s *Service) CheckPsContent(ctx context.Context, actor Actor, versionID string) (Receipt, error) {
	var out ext.CheckOutput
	var newTaskList string // 这一版没有写作任务单时，检查前生成的任务单（Q-161）
	return s.runWith(ctx, "check_ps_content", actor, "", func(t *tx) error {
		c, err := t.loadVersion(versionID)
		if err != nil {
			return err
		}
		t.r.ObjectID = versionID
		facts, err := t.facts(c.app.StudentID)
		if err != nil {
			return err
		}
		std, err := t.q.GetStandardCurrent(t.ctx)
		if err != nil {
			return err
		}
		insisted, err := t.q.ListCommentsRejectedAsInsisted(t.ctx, c.doc.ID)
		if err != nil {
			return err
		}
		var quotes []string
		for _, i := range insisted {
			quotes = append(quotes, i.Quote.String)
		}
		notes := c.v.DeliveryNotes.String
		if !strings.Contains(notes, "## 写作任务单") {
			tl, u, err := s.Drafter.TaskList(t.ctx, ext.DraftInput{StudentName: c.app.StudentName, Requirement: extRequirement(c.app, c.req),
				Facts: facts, Standard: std.Content.String})
			t.usage(u)
			if err != nil {
				return err
			}
			newTaskList = tl
			notes = tl + notes
		}
		out, err = s.Checker.Check(t.ctx, ext.CheckInput{Body: c.v.Body.String, Requirement: extRequirement(c.app, c.req), Facts: facts,
			Standard: std.Content.String, DeliveryNotes: notes, Insisted: quotes, StudentEdit: c.v.Origin.String == "student_edit"})
		t.usage(out.Usage)
		return err
	}, func(t *tx) error {
		c, err := t.loadVersion(versionID)
		if err != nil {
			return err
		}
		t.r.ObjectID = versionID
		seq := len(c.cmts)
		for _, cm := range out.Comments {
			seq++
			if err := t.q.InsertComment(t.ctx, store.InsertCommentParams{ID: meta.NewID(), PsVersionID: versionID, Seq: int64(seq),
				Text: ns(cm.Text), Quote: ns(cm.Quote), Basis: ns(cm.Basis), Category: ns(cm.Category), Origin: ns("ai"), CreatedAt: t.now, UpdatedAt: t.now,
				UpdatedBy: t.actor.String(), ModelVersion: s.MV}); err != nil {
				return err
			}
		}
		t.write("check_comment.seq", "check_comment.text", "check_comment.quote", "check_comment.basis", "check_comment.category", "check_comment.origin")
		if newTaskList != "" && !strings.Contains(c.v.DeliveryNotes.String, "## 写作任务单") {
			if err := t.q.UpdateVersionDeliveryNotes(t.ctx, store.UpdateVersionDeliveryNotesParams{DeliveryNotes: ns(newTaskList + c.v.DeliveryNotes.String),
				UpdatedAt: t.now, UpdatedBy: t.actor.String(), ID: versionID}); err != nil {
				return err
			}
			t.write("ps_version.delivery_notes")
		}
		return t.emit("ps_content_checked", versionID, map[string]any{"comments": len(out.Comments)})
	})
}

// SubmitForReview 实现 act.apply.submit_for_review：当前版本的检查单交顾问确认，附上交付说明。
func (s *Service) SubmitForReview(ctx context.Context, actor Actor, versionID string) (Receipt, error) {
	return s.run(ctx, "submit_for_review", actor, "", func(t *tx) error {
		c, err := t.loadVersion(versionID)
		if err != nil {
			return err
		}
		if err := s.pre("submit_for_review", rules.IsCurrentVersion(int(c.v.VersionNo), c.nos) == "是"); err != nil {
			return err
		}
		t.r.ObjectID = versionID
		notes := c.v.DeliveryNotes.String
		notes += fmt.Sprintf("\n## 检查结果\n检查意见 %d 条，待顾问逐条处理。\n", len(c.cmts))
		if err := t.q.UpdateVersionDeliveryNotes(t.ctx, store.UpdateVersionDeliveryNotesParams{DeliveryNotes: ns(notes),
			UpdatedAt: t.now, UpdatedBy: t.actor.String(), ID: versionID}); err != nil {
			return err
		}
		if err := t.q.SetVersionSubmittedForReview(t.ctx, store.SetVersionSubmittedForReviewParams{SubmittedForReviewAt: ns(t.now),
			UpdatedAt: t.now, UpdatedBy: t.actor.String(), ID: versionID}); err != nil {
			return err
		}
		t.write("ps_version.delivery_notes", "ps_version.submitted_for_review_at")
		return nil
	})
}

// Handled 是顾问对一条意见的处理。
type Handled struct {
	Seq          int
	Handling     string
	RejectReason string
	Wording      string
}

// Added 是顾问补充的一条意见。
type Added struct{ Text, Category, Wording string }

// HandleCheckComments 实现 act.apply.handle_check_comments：逐条认同或驳回，可补一条；输出发给学生的修改意见。
func (s *Service) HandleCheckComments(ctx context.Context, actor Actor, idemKey, versionID string, handled []Handled, added []Added) (Receipt, error) {
	return s.run(ctx, "handle_check_comments", actor, idemKey, func(t *tx) error {
		c, err := t.loadVersion(versionID)
		if err != nil {
			return err
		}
		t.r.ObjectID = versionID
		for _, h := range handled {
			reason := h.RejectReason
			if h.Handling != "rejected" {
				reason = ""
			}
			if err := t.q.UpdateCommentHandling(t.ctx, store.UpdateCommentHandlingParams{Handling: ns(h.Handling), RejectReason: ns(reason),
				Wording: ns(h.Wording), UpdatedAt: t.now, UpdatedBy: t.actor.String(), PsVersionID: versionID, Seq: int64(h.Seq)}); err != nil {
				return err
			}
		}
		seq := len(c.cmts)
		for _, a := range added {
			seq++
			if err := t.q.InsertComment(t.ctx, store.InsertCommentParams{ID: meta.NewID(), PsVersionID: versionID, Seq: int64(seq),
				Text: ns(a.Text), Category: ns(a.Category), Origin: ns("consultant"), Wording: ns(a.Wording), CreatedAt: t.now, UpdatedAt: t.now,
				UpdatedBy: t.actor.String(), ModelVersion: s.MV}); err != nil {
				return err
			}
			if err := t.q.UpdateCommentHandling(t.ctx, store.UpdateCommentHandlingParams{Handling: ns("agreed"), Wording: ns(a.Wording),
				UpdatedAt: t.now, UpdatedBy: t.actor.String(), PsVersionID: versionID, Seq: int64(seq)}); err != nil {
				return err
			}
		}
		t.write("check_comment.handling", "check_comment.reject_reason", "check_comment.wording", "check_comment.seq",
			"check_comment.text", "check_comment.category", "check_comment.origin")
		// 发给学生的修改意见：由认同的意见生成，系统不对外发送
		all, err := t.q.ListCommentsByVersion(t.ctx, versionID)
		if err != nil {
			return err
		}
		msg, n := "", 0
		for _, cm := range all {
			if cm.Handling.String == "agreed" {
				n++
				w := cm.Wording.String
				if w == "" {
					w = cm.Text.String
				}
				msg += fmt.Sprintf("%d. %s\n", n, w)
			}
		}
		t.r.Outputs = map[string]string{"发给学生的修改意见": msg}
		return nil
	})
}

// RecordStudentReview 实现 act.apply.record_student_review。
func (s *Service) RecordStudentReview(ctx context.Context, actor Actor, idemKey, versionID, on string) (Receipt, error) {
	return s.run(ctx, "record_student_review", actor, idemKey, func(t *tx) error {
		c, err := t.loadVersion(versionID)
		if err != nil {
			return err
		}
		if err := s.pre("record_student_review", rules.NotSubmitted(c.app.Status) == "是"); err != nil {
			return err
		}
		t.r.ObjectID = versionID
		if err := t.q.UpdateVersionStudentReviewed(t.ctx, store.UpdateVersionStudentReviewedParams{StudentReviewedOn: ns(on),
			UpdatedAt: t.now, UpdatedBy: t.actor.String(), ID: versionID}); err != nil {
			return err
		}
		t.write("ps_version.student_reviewed_on")
		return nil
	})
}

// RecordFinalConfirmation 实现 act.apply.record_final_confirmation。
func (s *Service) RecordFinalConfirmation(ctx context.Context, actor Actor, idemKey, versionID string) (Receipt, error) {
	return s.run(ctx, "record_final_confirmation", actor, idemKey, func(t *tx) error {
		c, err := t.loadVersion(versionID)
		if err != nil {
			return err
		}
		if rules.FinalConfirmCheckedCurrent(c.v.Status, rules.IsCurrentVersion(int(c.v.VersionNo), c.nos)) {
			return s.constraint("rule.apply.final_confirm_checked_current")
		}
		t.r.ObjectID = versionID
		from := c.v.Status
		if err := t.q.UpdateVersionStatus(t.ctx, store.UpdateVersionStatusParams{Status: "student_final_confirmed", UpdatedAt: t.now,
			UpdatedBy: t.actor.String(), ID: versionID}); err != nil {
			return err
		}
		t.transition(&from, "student_final_confirmed")
		return nil
	})
}
