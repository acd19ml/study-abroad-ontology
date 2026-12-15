// Package meta：模型版本与公共工具（B 类，不含业务内容）。
package meta

import (
	"crypto/rand"
	"fmt"
	"os/exec"
	"strings"
	"time"
)

// ModelVersion 按 ADR 0003 第 4 节：最近的 model-v* 标签加模型源所在提交的短哈希。
func ModelVersion(repoRoot string) string {
	git := func(args ...string) string {
		out, err := exec.Command("git", append([]string{"-C", repoRoot}, args...)...).Output()
		if err != nil {
			return ""
		}
		return strings.TrimSpace(string(out))
	}
	tag := git("describe", "--tags", "--abbrev=0", "--match", "model-v*")
	if tag == "" {
		tag = "model-v0"
	}
	hash := git("log", "-1", "--format=%h", "--", "model")
	if hash == "" {
		hash = "unknown"
	}
	return tag + "+" + hash
}

// NewID 生成 UUID v4。
func NewID() string {
	b := make([]byte, 16)
	_, _ = rand.Read(b)
	b[6] = b[6]&0x0f | 0x40
	b[8] = b[8]&0x3f | 0x80
	return fmt.Sprintf("%x-%x-%x-%x-%x", b[0:4], b[4:6], b[6:8], b[8:10], b[10:])
}

// Now 返回 RFC3339 时间字符串。
func Now() string { return time.Now().UTC().Format(time.RFC3339Nano) }
