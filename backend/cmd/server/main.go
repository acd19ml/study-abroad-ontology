// server：PS 链后端（只监听本机）。接口见 api/openapi.yaml；页面在 app/web。
package main

import (
	"database/sql"
	"flag"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"path/filepath"

	_ "modernc.org/sqlite"

	"semantic/backend/api"
	"semantic/backend/internal/domain"
	"semantic/backend/internal/ext"
	"semantic/backend/internal/httpapi"
	"semantic/backend/internal/meta"
	"semantic/backend/internal/modelinfo"
)

func main() {
	root := flag.String("root", "..", "仓库根目录")
	dbPath := flag.String("db", "../var/app.db", "数据库文件（先运行 go run ./cmd/seed）")
	addr := flag.String("addr", "127.0.0.1:8766", "监听地址")
	ai := flag.String("ai", "fake", "起草、修改、内容检查的实现：fake（假实现，不花钱）或 llm（真实模型，按次计费）")
	agent := flag.String("agent", "http://127.0.0.1:8765", "问 AI 的语义服务（app/agent/server.py）；/api/ask 等转给它")
	envFile := flag.String("env", "../evals/baseline/.env", "-ai=llm 时读取的接口配置（DRAFT_*、CHECK_*，没填的沿用 JUDGE_*、BASELINE_*）")
	flag.Parse()

	db, err := sql.Open("sqlite", *dbPath+"?_pragma=foreign_keys(1)&_pragma=busy_timeout(5000)")
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1) // SQLite 单写
	info, err := modelinfo.Load(*root)
	if err != nil {
		log.Fatal(err)
	}
	svc := &domain.Service{DB: db, MV: meta.ModelVersion(*root), Info: info, Drafter: ext.Fake{}, Checker: ext.Fake{}}
	aiDesc := "AI 为假实现"
	if *ai == "llm" {
		_ = ext.LoadEnvFile(*envFile)
		d, err := ext.EndpointFromEnv("DRAFT", "BASELINE")
		if err != nil {
			log.Fatal(err)
		}
		c, err := ext.EndpointFromEnv("CHECK", "JUDGE", "BASELINE")
		if err != nil {
			log.Fatal(err)
		}
		l := ext.LLM{DraftEP: d, CheckEP: c}
		svc.Drafter, svc.Checker = l, l
		aiDesc = "起草 " + d.Model + "，检查 " + c.Model + "（按次计费）"
	}
	labels, err := modelinfo.Labels(*root)
	if err != nil {
		log.Fatal(err)
	}
	srv := &httpapi.Server{Svc: svc, Labels: labels, Actor: domain.Actor{Role: domain.RoleConsultant, User: "consultant"}}
	mux := http.NewServeMux()
	api.HandlerFromMuxWithBaseURL(api.NewStrictHandler(srv, nil), mux, "/api")
	if u, err := url.Parse(*agent); err == nil {
		px := httputil.NewSingleHostReverseProxy(u)
		for _, p := range []string{"/api/ask", "/api/feedback", "/api/element", "/api/focus"} {
			mux.Handle(p, px)
		}
	}
	mux.Handle("/", http.FileServer(http.Dir(filepath.Join(*root, "app/web/dist"))))
	log.Printf("PS 链后端：http://%s （模型版本 %s，%s）", *addr, svc.MV, aiDesc)
	log.Fatal(http.ListenAndServe(*addr, mux))
}
