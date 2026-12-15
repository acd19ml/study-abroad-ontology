// Package httpapi：把生成的接口（api.StrictServerInterface）接到领域层和查询（A 类，手写阶段）。
// 命令只调用领域层的活动入口；查询只读，事实由规则函数现算（留存的事实另有表）。
package httpapi

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"

	"semantic/backend/api"
	"semantic/backend/internal/domain"
	"semantic/backend/internal/rules"
	"semantic/backend/internal/store"
)

// Server 实现 api.StrictServerInterface。
type Server struct {
	Svc    *domain.Service
	Labels map[string]map[string]string
	// 第一步只有顾问一个用户（Q-157）；接入登录后从请求取
	Actor domain.Actor
}

var _ api.StrictServerInterface = (*Server)(nil)

// conv 经 JSON 把领域或查询结果换成生成的接口类型。
func conv[T any](v any) T {
	var out T
	b, _ := json.Marshal(v)
	_ = json.Unmarshal(b, &out)
	return out
}

func key(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

func nstr(n sql.NullString) any {
	if !n.Valid {
		return nil
	}
	return n.String
}

func nint(n sql.NullInt64) any {
	if !n.Valid {
		return nil
	}
	return n.Int64
}

// outcome 把领域层的结果分成 200 / 404 / 409。
type outcome struct {
	receipt   *api.ReceiptJSONResponse
	notFound  *api.NotFoundJSONResponse
	violation *api.ViolationJSONResponse
}

func classify(r domain.Receipt, err error) (outcome, error) {
	var v *domain.Violation
	switch {
	case err == nil:
		rc := conv[api.ReceiptJSONResponse](r)
		return outcome{receipt: &rc}, nil
	case errors.As(err, &v):
		vv := api.ViolationJSONResponse{Element: v.Element, Kind: api.ViolationKind(v.Kind), Message: v.Message}
		return outcome{violation: &vv}, nil
	case errors.Is(err, domain.ErrNotFound), errors.Is(err, sql.ErrNoRows):
		return outcome{notFound: &api.NotFoundJSONResponse{Message: "对象不存在"}}, nil
	}
	return outcome{}, err
}

func counts(as *[]api.AnswerCount) map[int]*int {
	m := map[int]*int{}
	if as != nil {
		for _, a := range *as {
			m[a.Seq] = a.WordCount
		}
	}
	return m
}

// ---------- 命令 ----------

func (s *Server) DraftPs(ctx context.Context, req api.DraftPsRequestObject) (api.DraftPsResponseObject, error) {
	o, err := classify(s.Svc.DraftPs(ctx, s.Actor, key(req.Params.IdempotencyKey), req.Body.ApplicationId))
	switch {
	case o.receipt != nil:
		return api.DraftPs200JSONResponse{ReceiptJSONResponse: *o.receipt}, nil
	case o.violation != nil:
		return api.DraftPs409JSONResponse{ViolationJSONResponse: *o.violation}, nil
	case o.notFound != nil:
		return api.DraftPs404JSONResponse{NotFoundJSONResponse: *o.notFound}, nil
	}
	return nil, err
}

func (s *Server) RevisePs(ctx context.Context, req api.RevisePsRequestObject) (api.RevisePsResponseObject, error) {
	o, err := classify(s.Svc.RevisePs(ctx, s.Actor, key(req.Params.IdempotencyKey), req.Body.PsDocumentId))
	switch {
	case o.receipt != nil:
		return api.RevisePs200JSONResponse{ReceiptJSONResponse: *o.receipt}, nil
	case o.violation != nil:
		return api.RevisePs409JSONResponse{ViolationJSONResponse: *o.violation}, nil
	case o.notFound != nil:
		return api.RevisePs404JSONResponse{NotFoundJSONResponse: *o.notFound}, nil
	}
	return nil, err
}

func (s *Server) UploadStudentEdit(ctx context.Context, req api.UploadStudentEditRequestObject) (api.UploadStudentEditResponseObject, error) {
	b := req.Body
	o, err := classify(s.Svc.UploadStudentEdit(ctx, s.Actor, key(req.Params.IdempotencyKey), b.PsDocumentId, b.Body,
		key(b.SourceFile), b.WordCount, b.CharCount, counts(b.Answers)))
	switch {
	case o.receipt != nil:
		return api.UploadStudentEdit200JSONResponse{ReceiptJSONResponse: *o.receipt}, nil
	case o.violation != nil:
		return api.UploadStudentEdit409JSONResponse{ViolationJSONResponse: *o.violation}, nil
	case o.notFound != nil:
		return api.UploadStudentEdit404JSONResponse{NotFoundJSONResponse: *o.notFound}, nil
	}
	return nil, err
}

func (s *Server) RecordPsCounts(ctx context.Context, req api.RecordPsCountsRequestObject) (api.RecordPsCountsResponseObject, error) {
	b := req.Body
	o, err := classify(s.Svc.RecordPsCounts(ctx, s.Actor, key(req.Params.IdempotencyKey), b.PsVersionId, b.WordCount, b.CharCount, counts(b.Answers)))
	switch {
	case o.receipt != nil:
		return api.RecordPsCounts200JSONResponse{ReceiptJSONResponse: *o.receipt}, nil
	case o.violation != nil:
		return api.RecordPsCounts409JSONResponse{ViolationJSONResponse: *o.violation}, nil
	case o.notFound != nil:
		return api.RecordPsCounts404JSONResponse{NotFoundJSONResponse: *o.notFound}, nil
	}
	return nil, err
}

func (s *Server) HandleCheckComments(ctx context.Context, req api.HandleCheckCommentsRequestObject) (api.HandleCheckCommentsResponseObject, error) {
	b := req.Body
	var hs []domain.Handled
	if b.Handled != nil {
		for _, h := range *b.Handled {
			r := ""
			if h.RejectReason != nil {
				r = string(*h.RejectReason)
			}
			hs = append(hs, domain.Handled{Seq: h.Seq, Handling: string(h.Handling), RejectReason: r, Wording: key(h.Wording)})
		}
	}
	var as []domain.Added
	if b.Added != nil {
		for _, a := range *b.Added {
			as = append(as, domain.Added{Text: a.Text, Category: string(a.Category), Wording: key(a.Wording)})
		}
	}
	o, err := classify(s.Svc.HandleCheckComments(ctx, s.Actor, key(req.Params.IdempotencyKey), b.PsVersionId, hs, as))
	switch {
	case o.receipt != nil:
		return api.HandleCheckComments200JSONResponse{ReceiptJSONResponse: *o.receipt}, nil
	case o.violation != nil:
		return api.HandleCheckComments409JSONResponse{ViolationJSONResponse: *o.violation}, nil
	case o.notFound != nil:
		return api.HandleCheckComments404JSONResponse{NotFoundJSONResponse: *o.notFound}, nil
	}
	return nil, err
}

func (s *Server) RecordStudentReview(ctx context.Context, req api.RecordStudentReviewRequestObject) (api.RecordStudentReviewResponseObject, error) {
	b := req.Body
	o, err := classify(s.Svc.RecordStudentReview(ctx, s.Actor, key(req.Params.IdempotencyKey), b.PsVersionId, b.StudentReviewedOn.String()))
	switch {
	case o.receipt != nil:
		return api.RecordStudentReview200JSONResponse{ReceiptJSONResponse: *o.receipt}, nil
	case o.violation != nil:
		return api.RecordStudentReview409JSONResponse{ViolationJSONResponse: *o.violation}, nil
	case o.notFound != nil:
		return api.RecordStudentReview404JSONResponse{NotFoundJSONResponse: *o.notFound}, nil
	}
	return nil, err
}

func (s *Server) RecordFinalConfirmation(ctx context.Context, req api.RecordFinalConfirmationRequestObject) (api.RecordFinalConfirmationResponseObject, error) {
	o, err := classify(s.Svc.RecordFinalConfirmation(ctx, s.Actor, key(req.Params.IdempotencyKey), req.Body.PsVersionId))
	switch {
	case o.receipt != nil:
		return api.RecordFinalConfirmation200JSONResponse{ReceiptJSONResponse: *o.receipt}, nil
	case o.violation != nil:
		return api.RecordFinalConfirmation409JSONResponse{ViolationJSONResponse: *o.violation}, nil
	case o.notFound != nil:
		return api.RecordFinalConfirmation404JSONResponse{NotFoundJSONResponse: *o.notFound}, nil
	}
	return nil, err
}

// ---------- 查询 ----------

func (s *Server) GetModelLabels(context.Context, api.GetModelLabelsRequestObject) (api.GetModelLabelsResponseObject, error) {
	return api.GetModelLabels200JSONResponse(s.Labels), nil
}

func (s *Server) q() *store.Queries { return store.New(s.Svc.DB) }

func (s *Server) ListStudents(ctx context.Context, _ api.ListStudentsRequestObject) (api.ListStudentsResponseObject, error) {
	rows, err := s.q().ListStudents(ctx)
	if err != nil {
		return nil, err
	}
	out := []map[string]any{}
	for _, r := range rows {
		out = append(out, map[string]any{"id": r.ID, "name": r.Name, "study_status": nstr(r.StudyStatus)})
	}
	return conv[api.ListStudents200JSONResponse](out), nil
}

func (s *Server) GetStudent(ctx context.Context, req api.GetStudentRequestObject) (api.GetStudentResponseObject, error) {
	q := s.q()
	st, err := q.GetStudent(ctx, req.Id)
	if errors.Is(err, sql.ErrNoRows) {
		return api.GetStudent404JSONResponse{NotFoundJSONResponse: api.NotFoundJSONResponse{Message: "对象不存在"}}, nil
	} else if err != nil {
		return nil, err
	}
	fs, err := q.ListFactsByStudent(ctx, req.Id)
	if err != nil {
		return nil, err
	}
	apps, err := q.ListApplicationsByStudent(ctx, req.Id)
	if err != nil {
		return nil, err
	}
	facts := []map[string]any{}
	for _, f := range fs {
		facts = append(facts, map[string]any{"id": f.ID, "fact_no": f.FactNo, "category": nstr(f.Category), "content": nstr(f.Content), "source": nstr(f.Source)})
	}
	as := []map[string]any{}
	for _, a := range apps {
		as = append(as, map[string]any{"id": a.ID, "status": a.Status, "school": a.School, "program_name": a.ProgramName,
			"season": a.Season, "ps_document_id": nstr(a.PsDocumentID)})
	}
	return conv[api.GetStudent200JSONResponse](map[string]any{"id": st.ID, "name": st.Name, "study_status": nstr(st.StudyStatus),
		"responsible_consultant": nstr(st.ResponsibleConsultant), "background_facts": facts, "applications": as}), nil
}

func (s *Server) GetApplication(ctx context.Context, req api.GetApplicationRequestObject) (api.GetApplicationResponseObject, error) {
	q := s.q()
	a, err := q.GetApplication(ctx, req.Id)
	if errors.Is(err, sql.ErrNoRows) {
		return api.GetApplication404JSONResponse{NotFoundJSONResponse: api.NotFoundJSONResponse{Message: "对象不存在"}}, nil
	} else if err != nil {
		return nil, err
	}
	r, err := q.GetRequirement(ctx, a.ProgramRequirementID)
	if err != nil {
		return nil, err
	}
	var points []string
	_ = json.Unmarshal([]byte(r.PsPoints.String), &points)
	return conv[api.GetApplication200JSONResponse](map[string]any{
		"id": a.ID, "status": a.Status, "student_id": a.StudentID, "student_name": a.StudentName,
		"school": a.School, "program_name": a.ProgramName, "season": a.Season,
		"ps_document_id": nstr(a.PsDocumentID),
		"facts":          map[string]any{"not_submitted": rules.NotSubmitted(a.Status)},
		"program_requirement": map[string]any{
			"id": r.ID, "ps_points": points, "ps_answer_mode": nstr(r.PsAnswerMode), "ps_point_word_limit": nint(r.PsPointWordLimit),
			"ps_submission": nstr(r.PsSubmission), "ps_extra": nstr(r.PsExtra), "curriculum": nstr(r.Curriculum),
			"ps_word_limit": nint(r.PsWordLimit), "ps_char_limit": nint(r.PsCharLimit), "ps_limit_certainty": nstr(r.PsLimitCertainty),
			"source_page": nstr(r.SourcePage), "verified_at": nstr(r.VerifiedAt),
			"facts": map[string]any{"ps_limit_usable": rules.PSLimitUsable(domain.RuleRequirement(r))},
		},
	}), nil
}

func (s *Server) GetPsDocument(ctx context.Context, req api.GetPsDocumentRequestObject) (api.GetPsDocumentResponseObject, error) {
	q := s.q()
	d, err := q.GetPsDocument(ctx, req.Id)
	if errors.Is(err, sql.ErrNoRows) {
		return api.GetPsDocument404JSONResponse{NotFoundJSONResponse: api.NotFoundJSONResponse{Message: "对象不存在"}}, nil
	} else if err != nil {
		return nil, err
	}
	a, err := q.GetApplication(ctx, d.ApplicationID)
	if err != nil {
		return nil, err
	}
	r, err := q.GetRequirement(ctx, a.ProgramRequirementID)
	if err != nil {
		return nil, err
	}
	vs, err := q.ListVersionsByDocument(ctx, d.ID)
	if err != nil {
		return nil, err
	}
	nos := domain.IntNos(vs)
	versions := []map[string]any{}
	for _, v := range vs {
		ans, err := q.ListAnswersByVersion(ctx, v.ID)
		if err != nil {
			return nil, err
		}
		cms, err := q.ListCommentsByVersion(ctx, v.ID)
		if err != nil {
			return nil, err
		}
		al := []map[string]any{}
		for _, x := range ans {
			al = append(al, map[string]any{"seq": x.Seq, "word_count": nint(x.WordCount)})
		}
		cl := []map[string]any{}
		handled := []bool{}
		for _, c := range cms {
			handled = append(handled, c.Handling.Valid)
			cl = append(cl, map[string]any{"seq": c.Seq, "text": nstr(c.Text), "quote": nstr(c.Quote), "basis": nstr(c.Basis), "category": nstr(c.Category),
				"origin": nstr(c.Origin), "handling": nstr(c.Handling), "reject_reason": nstr(c.RejectReason), "wording": nstr(c.Wording)})
		}
		versions = append(versions, map[string]any{
			"id": v.ID, "version_no": v.VersionNo, "status": v.Status, "language": nstr(v.Language), "origin": nstr(v.Origin),
			"body": nstr(v.Body), "source_file": nstr(v.SourceFile), "word_count": nint(v.WordCount), "char_count": nint(v.CharCount),
			"student_reviewed_on": nstr(v.StudentReviewedOn), "delivery_notes": nstr(v.DeliveryNotes), "created_at": v.CreatedAt,
			"answers": al, "check_comments": cl,
			"facts": map[string]any{
				"ps_over_limit":      rules.PSOverLimit(domain.RuleVersion(v, ans), domain.RuleRequirement(r)),
				"is_current_version": rules.IsCurrentVersion(int(v.VersionNo), nos),
				"comments_handling":  rules.CommentsHandling(v.SubmittedForReviewAt.Valid, handled),
			},
			"submitted_for_review_at": nstr(v.SubmittedForReviewAt),
		})
	}
	return conv[api.GetPsDocument200JSONResponse](map[string]any{"id": d.ID, "application_id": d.ApplicationID, "versions": versions}), nil
}
