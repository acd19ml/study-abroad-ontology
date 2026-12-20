// Package rules：模型中业务事实与约束的 Go 实现（A 类：按设计编写，ADR 0003 第 1 节；正反例两边一致，第 2 节）。
// 切片 2 第一步由编码 agent 按模型手写；正反例 model/cases.yaml 在 Python 与 Go 两边都要通过（rules_test.go）。
// 取值用取值编号；模型中没有编号的取值（如“可用”“是”）用名称。
// nil 表示“未录入”（数据库 NULL）。
package rules

// Version 是计算 PS 版本相关事实所需的取值。
type Version struct {
	Status    string // ps_version.status
	Language  string // ps_version.language
	VersionNo int    // 标识：版本号
	WordCount *int   // ps_version.word_count
	CharCount *int   // ps_version.char_count
	Answers   []Answer
}

// Answer 是 PS 回答。
type Answer struct {
	Seq       int
	WordCount *int
}

// Requirement 是项目要求中与长度有关的取值。
type Requirement struct {
	ObtainedBy     string  // obtained_by
	Certainty      *string // ps_limit_certainty
	WordLimit      *int    // ps_word_limit
	CharLimit      *int    // ps_char_limit
	PointWordLimit *int    // ps_point_word_limit
}

// PSLimitUsable 实现 fact.apply.ps_limit_usable：首次 AI 抽取待核对时不可用，单项解析失败沿用已核实的要求。
func PSLimitUsable(r Requirement) string {
	if r.ObtainedBy == "ai_unverified" {
		return "不可用"
	}
	if r.Certainty != nil && (*r.Certainty == "found" || *r.Certainty == "officially_unlimited") {
		return "可用"
	}
	return "不可用"
}

func gt(a, b *int) bool { return a != nil && b != nil && *a > *b }

// PSOverLimit 实现 fact.apply.ps_over_limit，返回取值编号 yes / no / undetermined。
func PSOverLimit(v Version, r Requirement) string {
	if PSLimitUsable(r) == "不可用" {
		return "undetermined"
	}
	if r.Certainty != nil && *r.Certainty == "officially_unlimited" {
		return "no"
	}
	answerOver := false
	for _, a := range v.Answers {
		if gt(a.WordCount, r.PointWordLimit) {
			answerOver = true
		}
	}
	if gt(v.WordCount, r.WordLimit) || gt(v.CharCount, r.CharLimit) || answerOver {
		return "yes"
	}
	answerMissing := len(v.Answers) == 0
	for _, a := range v.Answers {
		if a.WordCount == nil {
			answerMissing = true
		}
	}
	if (r.WordLimit != nil && v.WordCount == nil) ||
		(r.CharLimit != nil && v.CharCount == nil) ||
		(r.PointWordLimit != nil && answerMissing) {
		return "undetermined"
	}
	return "no"
}

// CommentsHandling 实现 fact.apply.comments_handling：没交顾问的为未交顾问；有意见没有处理结果的为待处理；其余已处理完。
func CommentsHandling(submittedForReview bool, handled []bool) string {
	if !submittedForReview {
		return "未交顾问"
	}
	for _, h := range handled {
		if !h {
			return "待处理"
		}
	}
	return "已处理完"
}

// IsCurrentVersion 实现 fact.apply.is_current_version：版本号是该稿件最大的。
func IsCurrentVersion(versionNo int, allVersionNos []int) string {
	max := 0
	for _, n := range allVersionNos {
		if n > max {
			max = n
		}
	}
	if versionNo == max {
		return "是"
	}
	return "否"
}

// NotSubmitted 实现 fact.apply.not_submitted：申请状态为准备中或待递交。
func NotSubmitted(applicationStatus string) string {
	if applicationStatus == "preparing" || applicationStatus == "ready_to_submit" {
		return "是"
	}
	return "否"
}

// ReviewedPS 实现 fact.apply.reviewed_ps：学生已最终确认的英文版本。
func ReviewedPS(v Version) string {
	if v.Status == "student_final_confirmed" && v.Language == "en" {
		return "是"
	}
	return "否"
}

// 约束：返回 true 表示违反（deny）。

// OverLimitNotPass 实现 rule.apply.over_limit_not_pass（作用于对象的不变量，按执行后的结果判定）。
func OverLimitNotPass(status, overLimit string) bool {
	return status == "check_passed" && overLimit == "yes"
}

// FinalConfirmCheckedCurrent 实现 rule.apply.final_confirm_checked_current。
func FinalConfirmCheckedCurrent(status, isCurrent string) bool {
	return status != "check_passed" || isCurrent == "否"
}
