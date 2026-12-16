// Package ext：扩展点（C 类，ADR 0003 第 1 节）。模型写清“做什么、何时能做”，这里实现“具体怎么做”。
// 假实现（Q-157）返回固定内容，不调用大模型、不花钱，是默认；真实模型见 llm.go（待办 05），服务启动时用 -ai=llm 打开。
package ext

import (
	"context"
	"fmt"
	"strings"
)

// Fact 是一条已录入的背景事实。
type Fact struct {
	No       string
	Category string
	Content  string
}

// Requirement 是起草和检查要读的项目要求（PS 写作要求）。
type Requirement struct {
	School, Program, Season string
	SchoolEn, ProgramEn     string // 英文官方名称，没有记录时为空（Q-161）
	Points                  []string
	AnswerMode              string // single / per_point
	WordLimit, CharLimit    *int
	PointWordLimit          *int
	Extra, Curriculum       string
}

// DraftInput 对应 act.apply.draft_ps 与 act.apply.revise_ps 的输入。
type DraftInput struct {
	StudentName string
	Requirement Requirement
	Facts       []Fact
	Standard    string   // PS 编写标准全文
	ReviewedPS  []string // 本学生其他项目的已审核的 PS
	PriorBody   string   // 修改时：上一版正文
	Feedback    []string // 修改时：这一版认同的修改意见
}

// DraftOutput 对应活动后置结果中写入的成员。
type DraftOutput struct {
	Language      string // zh / en
	Body          string
	DeliveryNotes string // 写作任务单 + 缺少的资料
	AnswerSeqs    []int  // 按要点分别作答时的回答序号
	CitedFacts    []string
	Usage         Usage
}

// Usage 是一次大模型调用的用量，写入运行记录（假实现为空）。
type Usage struct {
	Model   string
	In, Out int
	Seconds float64
}

func (u Usage) String() string {
	if u.Model == "" {
		return ""
	}
	return fmt.Sprintf("%s，输入 %d / 输出 %d tokens，%.0f 秒", u.Model, u.In, u.Out, u.Seconds)
}

// CheckOutput 是内容检查的结果。
type CheckOutput struct {
	Comments []Comment
	Usage    Usage
}

// Comment 是一条检查意见。
type Comment struct{ Text, Quote, Basis, Category string }

// CheckInput 对应 act.apply.check_ps_content 的输入。
type CheckInput struct {
	Body          string
	Requirement   Requirement
	Facts         []Fact
	Standard      string
	DeliveryNotes string   // 含写作任务单
	Insisted      []string // 此前驳回原因为“学生坚持要这么写”的意见所指原文
	StudentEdit   bool
}

// Drafter 实现起草与修改（act.apply.draft_ps、act.apply.revise_ps）。
type Drafter interface {
	Draft(ctx context.Context, in DraftInput) (DraftOutput, error)
	Revise(ctx context.Context, in DraftInput) (DraftOutput, error)
	// TaskList 只生成写作任务单，供没有任务单的版本（学生自改稿）在内容检查前使用（Q-161）。
	// 返回的文本以“## 写作任务单”开头。
	TaskList(ctx context.Context, in DraftInput) (string, Usage, error)
}

// ContentChecker 实现内容检查（act.apply.check_ps_content）。
type ContentChecker interface {
	Check(ctx context.Context, in CheckInput) (CheckOutput, error)
}

// Fake 是第一步的假实现。
type Fake struct{}

func (Fake) taskList(in DraftInput) (string, []int) {
	var b strings.Builder
	b.WriteString("【假实现，未调用大模型】\n## 写作任务单\n")
	var seqs []int
	for i, p := range in.Requirement.Points {
		fmt.Fprintf(&b, "%d. %s\n", i+1, p)
		if in.Requirement.AnswerMode == "per_point" {
			seqs = append(seqs, i+1)
		}
	}
	b.WriteString("## 缺少的资料\n（假实现不判断）\n")
	return b.String(), seqs
}

func (f Fake) Draft(_ context.Context, in DraftInput) (DraftOutput, error) {
	notes, seqs := f.taskList(in)
	var body strings.Builder
	for i, p := range in.Requirement.Points {
		if len(seqs) > 0 {
			fmt.Fprintf(&body, "Answer %d\n", i+1)
		}
		fmt.Fprintf(&body, "[Placeholder paragraph for: %s]\n\n", p)
	}
	var cited []string
	for _, fa := range in.Facts {
		cited = append(cited, fa.No)
	}
	return DraftOutput{Language: "en", Body: strings.TrimSpace(body.String()), DeliveryNotes: notes, AnswerSeqs: seqs, CitedFacts: cited}, nil
}

func (f Fake) TaskList(_ context.Context, in DraftInput) (string, Usage, error) {
	notes, _ := f.taskList(in)
	return notes, Usage{}, nil
}

func (f Fake) Revise(ctx context.Context, in DraftInput) (DraftOutput, error) {
	out, err := f.Draft(ctx, in)
	out.Body = "[Revised per " + fmt.Sprint(len(in.Feedback)) + " agreed comments]\n\n" + in.PriorBody
	return out, err
}

func (Fake) Check(_ context.Context, in CheckInput) (CheckOutput, error) {
	cs := []Comment{{Text: "【假实现】示例意见：第一段可以更具体。", Quote: firstLine(in.Body), Basis: "PS 编写标准", Category: "quality"}}
	if len(in.Requirement.Points) > 0 {
		cs = append(cs, Comment{Text: "【假实现】示例意见：请核对是否逐条回应了写作要点。", Basis: "项目要求.PS 写作要点", Category: "bottom_line"})
	}
	return CheckOutput{Comments: cs}, nil
}

func firstLine(s string) string {
	if i := strings.IndexByte(s, '\n'); i >= 0 {
		return s[:i]
	}
	return s
}
