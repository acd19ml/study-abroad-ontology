// server：PS 链后端（只监听本机）。接口见 api/openapi.yaml；页面在 app/web。
package main

import (
	"database/sql"
	"flag"
	"log"
	"net/http"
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
	labels, err := modelinfo.Labels(*root)
	if err != nil {
		log.Fatal(err)
	}
	srv := &httpapi.Server{Svc: svc, Labels: labels, Actor: domain.Actor{Role: domain.RoleConsultant, User: "consultant"}}
	mux := http.NewServeMux()
	api.HandlerFromMuxWithBaseURL(api.NewStrictHandler(srv, nil), mux, "/api")
	mux.Handle("/", http.FileServer(http.Dir(filepath.Join(*root, "app/web/dist"))))
	log.Printf("PS 链后端：http://%s （模型版本 %s，AI 为假实现）", *addr, svc.MV)
	log.Fatal(http.ListenAndServe(*addr, mux))
}
