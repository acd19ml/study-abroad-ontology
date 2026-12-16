package ext

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// 用本地假接口检查提示词拼装与输出解析，不调用真实模型。
func stub(t *testing.T, reply string, seen *string) Endpoint {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var b struct {
			Messages []struct{ Content string } `json:"messages"`
		}
		_ = json.NewDecoder(r.Body).Decode(&b)
		*seen = b.Messages[1].Content
		_ = json.NewEncoder(w).Encode(map[string]any{
			"choices": []any{map[string]any{"message": map[string]string{"content": reply}, "finish_reason": "stop"}},
			"usage":   map[string]int{"prompt_tokens": 100, "completion_tokens": 50}})
	}))
	t.Cleanup(srv.Close)
	return Endpoint{BaseURL: srv.URL, Key: "k", Model: "stub"}
}

func TestDraftParse(t *testing.T) {
	var seen string
	reply := "## 写作任务单\n要点 1 用 F1；要点 2 用 F12。\n\n## 正文\nAnswer 1\nHello.\n\nAnswer 2\nWorld.\n\n## 缺少的资料\n无\n"
	l := LLM{DraftEP: stub(t, reply, &seen)}
	limit := 200
	out, err := l.Draft(context.Background(), DraftInput{StudentName: "X",
		Requirement: Requirement{School: "S", Program: "P", Points: []string{"a", "b"}, AnswerMode: "per_point", PointWordLimit: &limit},
		Facts:       []Fact{{No: "F1", Content: "c1"}, {No: "F2", Content: "c2"}, {No: "F12", Content: "c12"}}})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(out.Body, "Answer 1") || !strings.Contains(out.DeliveryNotes, "## 缺少的资料\n无") {
		t.Fatalf("解析不对：%+v", out)
	}
	if strings.Join(out.CitedFacts, ",") != "F1,F12" || len(out.AnswerSeqs) != 2 || out.Usage.In != 100 {
		t.Fatalf("引用、回答或用量不对：%+v", out)
	}
	if !strings.Contains(seen, "每个回答不超过 200 词") || !strings.Contains(seen, "按要点分别作答") {
		t.Fatalf("提示词缺少长度或作答方式：%s", seen)
	}
}

func TestCheckParse(t *testing.T) {
	var seen string
	reply := "好的：\n```json\n[{\"所指原文\":\"x\",\"意见\":\"漏了要点 2\",\"依据\":\"写作要点 2\",\"类别\":\"底线问题\"}," +
		"{\"所指原文\":\"\",\"意见\":\"可以更具体\",\"依据\":\"通用·三.1\",\"类别\":\"质量改进\"}]\n```"
	l := LLM{CheckEP: stub(t, reply, &seen)}
	out, err := l.Check(context.Background(), CheckInput{Body: "x", Insisted: []string{"keep me"}})
	if err != nil {
		t.Fatal(err)
	}
	if len(out.Comments) != 2 || out.Comments[0].Category != "bottom_line" || out.Comments[1].Category != "quality" {
		t.Fatalf("解析不对：%+v", out.Comments)
	}
	if !strings.Contains(seen, "keep me") {
		t.Fatal("提示词缺少学生坚持的原文")
	}
}

func TestStripNotes(t *testing.T) {
	in := "Para one.\n\nLast line (2025).\n（全文约 405 词，在 500 词与 4000 字符上限内。）\n"
	if got := stripNotes(in); got != "Para one.\n\nLast line (2025)." {
		t.Fatalf("%q", got)
	}
	// 正文末尾的“待补”占位要保留（Q-161）
	keep := "Answer 2\n[待补：需要学生提供一次团队分歧的经历]"
	if got := stripNotes(keep + "\n"); got != keep {
		t.Fatalf("placeholder stripped: %q", got)
	}
}

func TestTaskListParse(t *testing.T) {
	var seen string
	reply := "## 写作任务单\n要点 1 用 F1；官方没问课程，项目匹配不适用。\n"
	l := LLM{DraftEP: stub(t, reply, &seen)}
	tl, u, err := l.TaskList(context.Background(), DraftInput{StudentName: "X",
		Requirement: Requirement{School: "S", Program: "P", SchoolEn: "S Univ", Points: []string{"a"}}})
	if err != nil || !strings.HasPrefix(tl, "## 写作任务单\n要点 1") || u.In != 100 {
		t.Fatalf("解析不对：%q %+v %v", tl, u, err)
	}
	if !strings.Contains(seen, "S Univ") || !strings.Contains(seen, "不看稿件") {
		t.Fatalf("提示词缺少英文名称或任务说明：%s", seen)
	}
}
