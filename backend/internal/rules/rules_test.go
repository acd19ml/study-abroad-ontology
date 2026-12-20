package rules

// 正反例对照：model/cases.yaml 中本包实现的元素，在 Go 侧逐条跑（docs/design/architecture.md 第 4 节“规则两边一致”）。
// 用例里的取值是名称，这里按模型换成取值编号。

import (
	"os"
	"path/filepath"
	"testing"

	"gopkg.in/yaml.v3"
)

var nameToKey = map[string]string{
	// PS 版本.状态
	"待检查": "pending_check", "检查合格": "check_passed", "检查不合格": "check_failed", "学生已最终确认": "student_final_confirmed",
	// 申请.状态
	"准备中": "preparing", "待递交": "ready_to_submit", "已递交": "submitted", "已放弃": "abandoned",
	// 项目要求.取得方式
	"规则解析": "rule_parsed", "AI 抽取待核对": "ai_unverified", "AI 抽取已核对": "ai_verified",
	// PS 长度要求确定程度
	"已查明": "found", "没找到限制": "not_found", "官方明确没有限制": "officially_unlimited", "暂无记录": "not_queried",
	// PS 版本.语言
	"中文": "zh", "英文": "en",
}

var overLimitName = map[string]string{"yes": "是", "no": "否", "undetermined": "不判定"}

type caseItem struct {
	ID     string         `yaml:"id"`
	Target string         `yaml:"target"`
	Given  map[string]any `yaml:"given"`
	Expect any            `yaml:"expect"`
}

func key(v any) string {
	s, _ := v.(string)
	if k, ok := nameToKey[s]; ok {
		return k
	}
	return s
}

func intp(v any) *int {
	switch n := v.(type) {
	case int:
		return &n
	case float64:
		i := int(n)
		return &i
	}
	return nil
}

func strp(v any) *string {
	if v == nil {
		return nil
	}
	s := key(v)
	return &s
}

func versionOf(g map[string]any) Version {
	v := Version{Status: key(g["PS 版本.状态"]), Language: key(g["PS 版本.语言"]),
		WordCount: intp(g["PS 版本.词数"]), CharCount: intp(g["PS 版本.字符数"])}
	if n := intp(g["PS 版本.版本号"]); n != nil {
		v.VersionNo = *n
	}
	if as, ok := g["PS 版本.PS 回答"].([]any); ok {
		for i, a := range as {
			m, _ := a.(map[string]any)
			v.Answers = append(v.Answers, Answer{Seq: i + 1, WordCount: intp(m["PS 回答.词数"])})
		}
	}
	return v
}

func requirementOf(g map[string]any) Requirement {
	return Requirement{ObtainedBy: key(g["项目要求.取得方式"]),
		Certainty: strp(g["项目要求.PS 长度要求确定程度"]), WordLimit: intp(g["项目要求.PS 词数上限"]),
		CharLimit: intp(g["项目要求.PS 字符数上限"]), PointWordLimit: intp(g["项目要求.每个回答的词数上限"])}
}

func versionNos(g map[string]any) []int {
	var ns []int
	if vs, ok := g["PS 稿件.PS 版本"].([]any); ok {
		for _, x := range vs {
			m, _ := x.(map[string]any)
			if n := intp(m["PS 版本.版本号"]); n != nil {
				ns = append(ns, *n)
			}
		}
	}
	return ns
}

func deny(b bool) string {
	if b {
		return "deny"
	}
	return "不触发"
}

func satisfied(b bool) string {
	if b {
		return "满足"
	}
	return "不满足"
}

// evaluate 返回用例目标在 Go 侧的结果；ok=false 表示本包未实现该目标。
func evaluate(c caseItem) (string, bool) {
	g := c.Given
	switch c.Target {
	case "fact.apply.ps_limit_usable":
		return PSLimitUsable(requirementOf(g)), true
	case "fact.apply.ps_over_limit":
		return overLimitName[PSOverLimit(versionOf(g), requirementOf(g))], true
	case "fact.apply.is_current_version":
		return IsCurrentVersion(versionOf(g).VersionNo, versionNos(g)), true
	case "fact.apply.not_submitted":
		return NotSubmitted(key(g["申请.状态"])), true
	case "fact.apply.comments_handling":
		var hs []bool
		cs, _ := g["PS 版本.检查意见"].([]any)
		for _, x := range cs {
			m, _ := x.(map[string]any)
			hs = append(hs, m["检查意见.处理结果"] != nil)
		}
		return CommentsHandling(g["PS 版本.交顾问确认时间"] != nil, hs), true
	case "fact.apply.reviewed_ps":
		return ReviewedPS(versionOf(g)), true
	case "rule.apply.over_limit_not_pass":
		return deny(OverLimitNotPass(key(g["PS 版本.状态"]), map[string]string{"是": "yes", "否": "no", "不判定": "undetermined"}[g["PS 版本.是否超长"].(string)])), true
	case "rule.apply.final_confirm_checked_current":
		v := versionOf(g)
		return deny(FinalConfirmCheckedCurrent(v.Status, IsCurrentVersion(v.VersionNo, versionNos(g)))), true
	case "act.apply.draft_ps", "act.apply.revise_ps", "act.apply.upload_student_edit", "act.apply.record_student_review":
		ns, given := g["申请.还没递交"].(string) // 用例可以直接给出事实的取值
		if !given {
			ns = NotSubmitted(key(g["申请.状态"]))
		}
		return satisfied(ns == "是"), true
	case "act.apply.record_final_confirmation":
		v := versionOf(g)
		return satisfied(!FinalConfirmCheckedCurrent(v.Status, IsCurrentVersion(v.VersionNo, versionNos(g)))), true
	case "act.apply.record_ps_counts":
		return satisfied(key(g["PS 版本.状态"]) != "student_final_confirmed"), true
	case "act.apply.check_ps":
		return satisfied(key(g["PS 版本.状态"]) == "pending_check"), true
	}
	return "", false
}

func TestCasesParity(t *testing.T) {
	b, err := os.ReadFile(filepath.Join("..", "..", "..", "model", "cases.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	var doc struct {
		Cases []caseItem `yaml:"cases"`
	}
	if err := yaml.Unmarshal(b, &doc); err != nil {
		t.Fatal(err)
	}
	n := 0
	for _, c := range doc.Cases {
		got, ok := evaluate(c)
		if !ok {
			continue
		}
		n++
		if got != c.Expect.(string) {
			t.Errorf("%s %s: got %q, want %q", c.ID, c.Target, got, c.Expect)
		}
	}
	t.Logf("Go 侧跑了 %d 条正反例", n)
	if n == 0 {
		t.Fatal("没有跑到任何正反例")
	}
}
