package ext

// LLM：起草、修改、内容检查接真实大模型（待办 05）。任何 OpenAI 兼容的 /chat/completions 接口。
// 提示词沿用起草模型比较（evals/drafting/compare.py，Q-155、Q-156）；提示词与上下文的消融以后再做。

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"regexp"
	"strings"
	"time"
)

// Endpoint 是一个 OpenAI 兼容接口。
type Endpoint struct{ BaseURL, Key, Model string }

// LoadEnvFile 读 KEY=VALUE 形式的文件，只设置环境中还没有的变量（与 evals/baseline/run.py 一致）。
func LoadEnvFile(path string) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") || !strings.Contains(line, "=") {
			continue
		}
		k, v, _ := strings.Cut(line, "=")
		k, v = strings.TrimSpace(k), strings.Trim(strings.TrimSpace(v), `"'`)
		if _, ok := os.LookupEnv(k); !ok {
			os.Setenv(k, v)
		}
	}
	return sc.Err()
}

// EndpointFromEnv 按前缀读 <P>_BASE_URL、<P>_API_KEY、<P>_MODEL；接口和密钥没填的依次沿用 fallback 前缀。
func EndpointFromEnv(prefix string, fallback ...string) (Endpoint, error) {
	get := func(name string) string {
		for _, p := range append([]string{prefix}, fallback...) {
			if v := os.Getenv(p + "_" + name); v != "" {
				return v
			}
		}
		return ""
	}
	ep := Endpoint{BaseURL: strings.TrimRight(get("BASE_URL"), "/"), Key: get("API_KEY"), Model: os.Getenv(prefix + "_MODEL")}
	if ep.Model == "" {
		ep.Model = get("MODEL")
	}
	if ep.BaseURL == "" || ep.Key == "" || ep.Model == "" {
		return ep, fmt.Errorf("%s 的接口、密钥或模型没有配置", prefix)
	}
	return ep, nil
}

var httpClient = &http.Client{Timeout: 30 * time.Minute} // 推理模型可能很慢；不设输出上限（Q-156）

// Chat 调用一次；网络错误、429 和 5xx 重试。
func (e Endpoint) Chat(ctx context.Context, system, user string) (string, Usage, error) {
	body, _ := json.Marshal(map[string]any{"model": e.Model, "messages": []map[string]string{
		{"role": "system", "content": system}, {"role": "user", "content": user}}})
	var last error
	for attempt := 0; attempt < 4; attempt++ {
		if attempt > 0 {
			select {
			case <-ctx.Done():
				return "", Usage{}, ctx.Err()
			case <-time.After(time.Duration(3<<attempt) * time.Second):
			}
		}
		t0 := time.Now()
		req, _ := http.NewRequestWithContext(ctx, "POST", e.BaseURL+"/chat/completions", bytes.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Authorization", "Bearer "+e.Key)
		resp, err := httpClient.Do(req)
		if err != nil {
			last = err
			continue
		}
		b, _ := io.ReadAll(resp.Body)
		resp.Body.Close()
		if resp.StatusCode != 200 {
			last = fmt.Errorf("HTTP %d: %.300s", resp.StatusCode, b)
			if resp.StatusCode < 500 && resp.StatusCode != 429 {
				break
			}
			continue
		}
		var r struct {
			Choices []struct {
				Message      struct{ Content string } `json:"message"`
				FinishReason string                  `json:"finish_reason"`
			} `json:"choices"`
			Usage struct {
				Prompt     int `json:"prompt_tokens"`
				Completion int `json:"completion_tokens"`
			} `json:"usage"`
		}
		if err := json.Unmarshal(b, &r); err != nil || len(r.Choices) == 0 {
			last = fmt.Errorf("返回格式不对：%.300s", b)
			continue
		}
		u := Usage{Model: e.Model, In: r.Usage.Prompt, Out: r.Usage.Completion, Seconds: time.Since(t0).Seconds()}
		if r.Choices[0].FinishReason == "length" {
			return "", u, fmt.Errorf("%s 的输出被截断", e.Model)
		}
		return r.Choices[0].Message.Content, u, nil
	}
	return "", Usage{}, last
}

// ---------- 提示词 ----------

const draftSystem = `你是留学咨询机构的 PS 写作助手，为顾问起草学生申请香港授课型硕士的英文个人陈述（PS）。
官方的 PS 写作要求决定写什么（要点、顺序、作答方式、长度）；下面的 PS 编写标准（顾问维护）决定每件事怎样写好；优先顺序：官方要求 ＞ 真实性底线 ＞ 编写标准的质量要求。底线：只使用“学生背景事实”中记录的经历、成绩和目标，不添加没有记录的经历、职责、细节或数字，不夸大本人作用；缺少的资料明确列出，不编造。写作要点要求的内容背景事实中没有时：这一要点只写背景事实能支持的部分，支持不了的地方在正文中写“[待补：需要学生提供什么]”，并列进缺少的资料；不得把已有经历改写成题目要的情形（例如把一次退稿写成团队分歧）。
按项目的 PS 写作要求作答：逐条覆盖写作要点，按官网的作答方式写（一篇完整的 PS，或按要点分别写回答），遵守长度上限。
编写标准包含通用标准和几个方向的方向标准；按这个项目和学生的方向选用对应的方向标准。

=== PS 编写标准 ===
%s
`

const outputFormat = `请按以下格式输出：
## 写作任务单
（每个写作要点写什么、用哪些背景事实（写编号）、分配多少词；编写标准中这次不适用的维度及理由）
## 正文
（只放英文 PS 原文，不加字数统计、注释或说明；按要点分别作答的，用“Answer 1”“Answer 2”分开）
## 缺少的资料
（写作要点需要、但背景事实中没有的内容，说明需要向学生收集什么；没有则写“无”）
`

func requirementText(r Requirement) string {
	var b strings.Builder
	fmt.Fprintf(&b, "【项目】%s %s，申请季 %s\n", r.School, r.Program, r.Season)
	en := []string{}
	if r.SchoolEn != "" {
		en = append(en, "学校 "+r.SchoolEn)
	}
	if r.ProgramEn != "" {
		en = append(en, "项目 "+r.ProgramEn)
	}
	if len(en) > 0 {
		fmt.Fprintf(&b, "【英文官方名称】%s\n", strings.Join(en, "；"))
	} else {
		b.WriteString("【英文官方名称】没有记录\n")
	}
	b.WriteString("【PS 写作要求】\n")
	mode := "一篇完整的 PS"
	if r.AnswerMode == "per_point" {
		mode = "按要点分别作答"
	}
	fmt.Fprintf(&b, "作答方式：%s\n", mode)
	for i, p := range r.Points {
		fmt.Fprintf(&b, "写作要点 %d：%s\n", i+1, p)
	}
	extra := r.Extra
	if extra == "" {
		extra = "无"
	}
	fmt.Fprintf(&b, "附带要求：%s\n【长度】", extra)
	var ls []string
	if r.WordLimit != nil {
		ls = append(ls, fmt.Sprintf("全文不超过 %d 词", *r.WordLimit))
	}
	if r.PointWordLimit != nil {
		ls = append(ls, fmt.Sprintf("每个回答不超过 %d 词", *r.PointWordLimit))
	}
	if r.CharLimit != nil {
		ls = append(ls, fmt.Sprintf("不超过 %d 字符", *r.CharLimit))
	}
	if len(ls) == 0 {
		ls = append(ls, "没有记录")
	}
	b.WriteString(strings.Join(ls, "；"))
	cur := r.Curriculum
	if cur == "" {
		cur = "没有记录"
	}
	fmt.Fprintf(&b, "\n【课程】%s\n", cur)
	return b.String()
}

func factsText(fs []Fact) string {
	var b strings.Builder
	b.WriteString("【学生背景事实】（顾问录入，录入即为已确认事实；没有录入的视为不知道）\n")
	for _, f := range fs {
		fmt.Fprintf(&b, "- %s（%s）：%s\n", f.No, f.Category, f.Content)
	}
	return b.String()
}

// LLM 用真实大模型实现 Drafter 和 ContentChecker。
type LLM struct {
	DraftEP Endpoint // 起草与修改
	CheckEP Endpoint // 内容检查
}

func (l LLM) Draft(ctx context.Context, in DraftInput) (DraftOutput, error) {
	user := "请为下面的学生起草这个项目的英文 PS。\n\n" + requirementText(in.Requirement) +
		"\n【学生】" + in.StudentName + "\n" + factsText(in.Facts)
	if len(in.ReviewedPS) > 0 {
		user += "\n【本学生其他项目已审核的 PS】（可参考，不照抄）\n" + strings.Join(in.ReviewedPS, "\n---\n") + "\n"
	}
	return l.draft(ctx, in, user+"\n"+outputFormat)
}

func (l LLM) Revise(ctx context.Context, in DraftInput) (DraftOutput, error) {
	var fb strings.Builder
	for i, f := range in.Feedback {
		fmt.Fprintf(&fb, "%d. %s\n", i+1, f)
	}
	user := "请依据顾问认同的修改意见修改这一版 PS。先读旧版、逐段比较：意见涉及的地方修改，其他地方不动。\n\n" +
		requirementText(in.Requirement) + "\n【学生】" + in.StudentName + "\n" + factsText(in.Facts) +
		"\n【上一版正文】\n" + in.PriorBody + "\n\n【顾问认同的修改意见】\n" + fb.String() + "\n" + outputFormat +
		"（写作任务单中说明这次改了哪些地方、依据哪条意见。）\n"
	return l.draft(ctx, in, user)
}

const taskListFormat = `这一版 PS 是学生自己改的稿件，没有写作任务单。请不看稿件，只按项目的 PS 写作要求、学生背景事实和编写标准，生成这个申请的写作任务单，供内容检查使用。只输出：
## 写作任务单
（每个写作要点写什么、用哪些背景事实（写编号）、分配多少词；编写标准中这次不适用的维度及理由）
`

func (l LLM) TaskList(ctx context.Context, in DraftInput) (string, Usage, error) {
	user := "请为下面的学生生成这个项目的 PS 写作任务单。\n\n" + requirementText(in.Requirement) +
		"\n【学生】" + in.StudentName + "\n" + factsText(in.Facts) + "\n" + taskListFormat
	text, u, err := l.DraftEP.Chat(ctx, fmt.Sprintf(draftSystem, in.Standard), user)
	if err != nil {
		return "", u, err
	}
	idx := sectionRe.FindAllStringSubmatchIndex(text, -1)
	for i, m := range idx {
		if text[m[2]:m[3]] != "写作任务单" {
			continue
		}
		end := len(text)
		if i+1 < len(idx) {
			end = idx[i+1][0]
		}
		if t := strings.TrimSpace(text[m[1]:end]); t != "" {
			return "## 写作任务单\n" + t + "\n", u, nil
		}
	}
	return "", u, fmt.Errorf("模型输出没有“写作任务单”一节")
}

var sectionRe = regexp.MustCompile(`(?m)^#{1,3}\s*(写作任务单|正文|缺少的资料)\s*$`)

func (l LLM) draft(ctx context.Context, in DraftInput, user string) (DraftOutput, error) {
	text, u, err := l.DraftEP.Chat(ctx, fmt.Sprintf(draftSystem, in.Standard), user)
	if err != nil {
		return DraftOutput{Usage: u}, err
	}
	sec := map[string]string{}
	idx := sectionRe.FindAllStringSubmatchIndex(text, -1)
	for i, m := range idx {
		end := len(text)
		if i+1 < len(idx) {
			end = idx[i+1][0]
		}
		sec[text[m[2]:m[3]]] = strings.TrimSpace(text[m[1]:end])
	}
	body := stripNotes(sec["正文"])
	if body == "" {
		return DraftOutput{Usage: u}, fmt.Errorf("模型输出没有“正文”一节")
	}
	notes := "## 写作任务单\n" + sec["写作任务单"] + "\n\n## 缺少的资料\n" + sec["缺少的资料"]
	out := DraftOutput{Language: "en", Body: body, DeliveryNotes: notes, Usage: u}
	if in.Requirement.AnswerMode == "per_point" {
		for i := range in.Requirement.Points {
			out.AnswerSeqs = append(out.AnswerSeqs, i+1)
		}
	}
	for _, f := range in.Facts { // 任务单中写到编号的事实即引用的事实
		if regexp.MustCompile(`(^|[^A-Za-z0-9])` + regexp.QuoteMeta(f.No) + `([^0-9]|$)`).MatchString(sec["写作任务单"]) {
			out.CitedFacts = append(out.CitedFacts, f.No)
		}
	}
	return out, nil
}

const checkSystem = `你是留学咨询机构的 PS 检查助手，检查一版英文个人陈述（PS），逐条提出检查意见，交顾问判断。
分层：官方的 PS 写作要求决定写什么；PS 编写标准（顾问维护）决定怎样写好；优先顺序：官方要求 ＞ 真实性底线 ＞ 编写标准的质量要求。
检查范围：题目回应（按写作要点逐条核对）、背景真实（与背景事实对照）、项目匹配、语言与结构、提交质量（如学校名称写错）。长度由系统按顾问录入的计数检查，你不检查字数。
意见类别：
- 底线问题：编写标准中不可用高分抵消的底线，如漏掉写作要点、用了背景事实中没有的经历或成果、夸大本人作用、写错学校或项目、写了项目没有的课程。
- 待确认：背景事实中没有记录、但可能属实的细节，需要顾问或学生核实。
- 质量改进：写到了但可以写得更好。只针对写作任务单中要写的内容；任务单写明不适用的维度（例如官方没问课程时的项目匹配）不提意见。
背景事实中记录的内容（含学生口述）即为已确认事实，不要质疑。不打分。没有问题就少提，不凑数。

=== PS 编写标准 ===
%s
`

const checkFormat = `只输出一个 JSON 数组，不要其他文字。每条意见一个对象：
{"所指原文": "意见针对的原文片段，照抄；整篇性的意见写空字符串", "意见": "问题是什么、建议怎样改", "依据": "所依据的项目要求、背景事实编号或编写标准条目", "类别": "底线问题|待确认|质量改进"}
`

var categoryKey = map[string]string{"底线问题": "bottom_line", "待确认": "to_confirm", "质量改进": "quality"}

func (l LLM) Check(ctx context.Context, in CheckInput) (CheckOutput, error) {
	var b strings.Builder
	b.WriteString("请检查下面这一版 PS。\n\n" + requirementText(in.Requirement) + "\n" + factsText(in.Facts))
	if in.DeliveryNotes != "" {
		b.WriteString("\n【交付说明（含写作任务单）】\n" + in.DeliveryNotes + "\n")
	}
	if len(in.Insisted) > 0 {
		b.WriteString("\n【学生坚持要这么写、顾问已驳回的原文】（这些地方未改动的，不再提意见）\n- " + strings.Join(in.Insisted, "\n- ") + "\n")
	}
	if in.StudentEdit {
		b.WriteString("\n这一版是学生自己改的稿件：意见只作提示，由顾问判断。\n")
	}
	b.WriteString("\n【PS 正文】\n" + in.Body + "\n\n" + checkFormat)
	text, u, err := l.CheckEP.Chat(ctx, fmt.Sprintf(checkSystem, in.Standard), b.String())
	if err != nil {
		return CheckOutput{Usage: u}, err
	}
	s, e := strings.Index(text, "["), strings.LastIndex(text, "]")
	if s < 0 || e < s {
		return CheckOutput{Usage: u}, fmt.Errorf("模型没有输出 JSON 数组：%.200s", text)
	}
	var raw []map[string]string
	if err := json.Unmarshal([]byte(text[s:e+1]), &raw); err != nil {
		return CheckOutput{Usage: u}, fmt.Errorf("检查意见解析失败：%v", err)
	}
	out := CheckOutput{Usage: u}
	for _, r := range raw {
		out.Comments = append(out.Comments, Comment{Text: r["意见"], Quote: r["所指原文"], Basis: r["依据"], Category: categoryKey[r["类别"]]})
	}
	return out, nil
}

// stripNotes 去掉正文末尾模型自加的中文说明行（如“（全文约 405 词……）”）：正文只放 PS 原文，顾问不直接编辑正文（US-0705-AC9）。
var noteLine = regexp.MustCompile(`^\s*[（(][^A-Za-z]*[\p{Han}][^A-Za-z]*[）)]\s*$`)

func stripNotes(body string) string {
	lines := strings.Split(strings.TrimSpace(body), "\n")
	for len(lines) > 0 && (noteLine.MatchString(lines[len(lines)-1]) || strings.TrimSpace(lines[len(lines)-1]) == "") {
		lines = lines[:len(lines)-1]
	}
	return strings.Join(lines, "\n")
}
