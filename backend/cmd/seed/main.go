// seed：把金标实例中的虚构数据导入本地数据库（切片 2 第一步，Q-157：学生、背景事实、项目要求先导入，页面只查看）。
// 只用于本地试用；读取 YAML，不把实例内容写进代码。
package main

import (
	"database/sql"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"
	_ "modernc.org/sqlite"

	"semantic/backend/internal/meta"
)

// 实例数据用业务语言记录，这里按模型换成取值编号（A 类映射）。
var (
	answerMode = map[string]string{"一篇完整的 PS": "single", "按要点分别作答": "per_point"}
	submission = map[string]string{"填入网申系统": "fill_in", "单独上传文档": "upload"}
	certainty  = map[string]string{"已查明": "found", "没找到限制": "not_found", "官方明确没有限制": "officially_unlimited"}
	category   = map[string]string{"经历": "experience", "成绩": "grade", "语言成绩": "language_score", "其他": "other"}
	appStatus  = map[string]string{"准备中": "preparing", "待递交": "ready_to_submit", "已递交": "submitted", "已放弃": "abandoned"}
)

func prefixMatch(m map[string]string, s string) any {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool { return len(keys[i]) > len(keys[j]) })
	for _, k := range keys {
		if strings.HasPrefix(s, k) {
			return m[k]
		}
	}
	return nil
}

var leadingInt = regexp.MustCompile(`^\d+`)
var dateRe = regexp.MustCompile(`\d{4}-\d{2}-\d{2}`)

func num(v any) any {
	switch x := v.(type) {
	case int:
		return x
	case string:
		if s := leadingInt.FindString(x); s != "" {
			n, _ := strconv.Atoi(s)
			return n
		}
	}
	return nil
}

func str(v any) string { s, _ := v.(string); return s }

// nz 把空字符串写成 NULL。
func nz(s string) any {
	if s == "" {
		return nil
	}
	return s
}

func nullIf(s string, empty ...string) any {
	if s == "" {
		return nil
	}
	for _, e := range empty {
		if s == e {
			return nil
		}
	}
	return s
}

func main() {
	root := flag.String("root", "..", "仓库根目录")
	dbPath := flag.String("db", "../var/app.db", "数据库文件")
	flag.Parse()

	b, err := os.ReadFile(filepath.Join(*root, "evals/golden/instances/ps-v0.1.yaml"))
	if err != nil {
		log.Fatal(err)
	}
	var inst map[string]any
	if err := yaml.Unmarshal(b, &inst); err != nil {
		log.Fatal(err)
	}
	schema, err := os.ReadFile(filepath.Join(*root, "backend/db/schema.sql"))
	if err != nil {
		log.Fatal(err)
	}
	_ = os.Remove(*dbPath)
	_ = os.MkdirAll(filepath.Dir(*dbPath), 0o755)
	db, err := sql.Open("sqlite", *dbPath)
	if err != nil {
		log.Fatal(err)
	}
	defer db.Close()
	if _, err := db.Exec(string(schema)); err != nil {
		log.Fatal(err)
	}
	mv, now, by := meta.ModelVersion(*root), meta.Now(), "seed"
	common := []any{now, now, by, mv}
	exec := func(q string, args ...any) {
		if _, err := db.Exec(q, args...); err != nil {
			log.Fatalf("%v\n%s", err, q)
		}
	}

	reqID := map[string]string{} // 项目编号 → 项目要求 id
	for _, p := range inst["项目"].([]any) {
		m := p.(map[string]any)
		pid := meta.NewID()
		exec(`INSERT INTO program (id, school, program_name, school_en, program_name_en, created_at, updated_at, updated_by, model_version) VALUES (?,?,?,?,?,?,?,?,?)`,
			append([]any{pid, str(m["学校"]), str(m["项目"]), nz(str(m["学校英文名"])), nz(str(m["项目英文名"]))}, common...)...)
		w, _ := m["PS写作要求"].(map[string]any)
		l, _ := m["PS长度"].(map[string]any)
		points, _ := json.Marshal(w["写作要点"])
		var courses []string
		for _, c := range m["课程"].([]any) {
			courses = append(courses, str(c))
		}
		rid := meta.NewID()
		reqID[str(m["编号"])] = rid
		pointLimit := num(l["每个回答词数上限"])
		exec(`INSERT INTO program_requirement (id, program_id, season, ps_points, ps_answer_mode, ps_point_word_limit, ps_submission, ps_extra,
			curriculum, ps_word_limit, ps_char_limit, ps_limit_certainty, source_page, verified_at, created_at, updated_at, updated_by, model_version)
			VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`,
			append([]any{rid, pid, str(m["申请季"]), string(points), prefixMatch(answerMode, str(w["作答方式"])), pointLimit,
				prefixMatch(submission, str(w["提交方式"])), nullIf(str(w["附带要求"]), "无"), strings.Join(courses, "; "),
				num(l["词数上限"]), num(l["字符数上限"]), certainty[str(l["状态"])], str(w["出处"]), nullIf(dateRe.FindString(str(w["出处"])))}, common...)...)
	}

	for _, s := range inst["学生"].([]any) {
		m := s.(map[string]any)
		sid := meta.NewID()
		study := any(nil)
		if strings.Contains(str(m["本科"]), "毕业") {
			study = "graduated"
		}
		exec(`INSERT INTO student (id, name, study_status, responsible_consultant, created_at, updated_at, updated_by, model_version) VALUES (?,?,?,?,?,?,?,?)`,
			append([]any{sid, str(m["姓名"]), study, "consultant"}, common...)...)
		for _, f := range m["背景事实"].([]any) {
			fm := f.(map[string]any)
			src := "student_verbal"
			if strings.HasPrefix(str(fm["来源"]), "学生上传") {
				src = "student_file"
			}
			exec(`INSERT INTO background_fact (id, student_id, fact_no, category, content, source, created_at, updated_at, updated_by, model_version) VALUES (?,?,?,?,?,?,?,?,?,?)`,
				append([]any{meta.NewID(), sid, str(fm["编号"]), category[str(fm["类别"])], str(fm["内容"]), src}, common...)...)
		}
		for _, a := range m["申请"].([]any) {
			am := a.(map[string]any)
			exec(`INSERT INTO application (id, student_id, program_requirement_id, status, created_at, updated_at, updated_by, model_version) VALUES (?,?,?,?,?,?,?,?)`,
				append([]any{meta.NewID(), sid, reqID[str(am["项目"])], appStatus[str(am["状态"])]}, common...)...)
		}
	}

	// PS 编写标准：仓库中的当前版本，通用标准在前，方向标准在后
	dir := filepath.Join(*root, "docs/ps-writing-standard")
	files, _ := filepath.Glob(filepath.Join(dir, "*质量标准.md"))
	more, _ := filepath.Glob(filepath.Join(dir, "方向", "*.md"))
	var parts []string
	for _, f := range append(files, more...) {
		c, _ := os.ReadFile(f)
		rel, _ := filepath.Rel(dir, f)
		parts = append(parts, "<!-- "+rel+" -->\n"+string(c))
	}
	exec(`INSERT INTO ps_writing_standard (id, version, content, created_at, updated_at, updated_by, model_version) VALUES (?,?,?,?,?,?,?)`,
		append([]any{meta.NewID(), "1.1", strings.Join(parts, "\n\n")}, common...)...)

	var n int
	_ = db.QueryRow(`SELECT COUNT(*) FROM background_fact`).Scan(&n)
	fmt.Printf("导入完成：%s（模型版本 %s），背景事实 %d 条\n", *dbPath, mv, n)
}
