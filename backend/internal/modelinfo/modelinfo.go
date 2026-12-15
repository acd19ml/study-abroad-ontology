// Package modelinfo：运行时读取模型，取元素的名称和说明（B 类：读模型运行的代码，不含业务内容）。
// 接口返回的说明文字从这里取，改名不用改代码。
package modelinfo

import (
	"fmt"
	"os"
	"path/filepath"

	"gopkg.in/yaml.v3"
)

// Element 是模型元素的名称与说明。
type Element struct {
	ID   string `yaml:"id"`
	Name string `yaml:"name"`
	Pre  string `yaml:"pre"`
}

// Info 按元素 ID 索引。
type Info struct{ byID map[string]Element }

// Load 读取 model/contexts/*/*.yaml 中所有带 id 和 name 的元素。
func Load(repoRoot string) (*Info, error) {
	files, err := filepath.Glob(filepath.Join(repoRoot, "model", "contexts", "*", "*.yaml"))
	if err != nil {
		return nil, err
	}
	in := &Info{byID: map[string]Element{}}
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			return nil, err
		}
		var doc map[string][]Element
		if yaml.Unmarshal(b, &doc) != nil {
			continue
		}
		for _, list := range doc {
			for _, e := range list {
				if e.ID != "" {
					in.byID[e.ID] = e
				}
			}
		}
	}
	return in, nil
}

// Name 返回元素名称；找不到时返回 ID。
func (in *Info) Name(id string) string {
	if e, ok := in.byID[id]; ok && e.Name != "" {
		return e.Name
	}
	return id
}

// Pre 返回活动的前置条件原文。
func (in *Info) Pre(id string) string { return in.byID[id].Pre }

// Labels 返回页面用的名称表（键用编号，值是模型中的名称和含义），由模型推出，不在代码里维护：
//   <对象>            → 对象名称
//   <对象>.<成员>      → 记录属性名称；<对象>.<成员>.<取值> → 取值名称
//   <对象>.status.<取值> → 状态名称
//   <事实>（名称部分）  → 事实名称；<活动>（名称部分）→ 活动名称；完整元素 ID → 名称
func Labels(repoRoot string) (map[string]map[string]string, error) {
	files, err := filepath.Glob(filepath.Join(repoRoot, "model", "contexts", "*", "*.yaml"))
	if err != nil {
		return nil, err
	}
	out := map[string]map[string]string{}
	put := func(k, name, meaning string) {
		out[k] = map[string]string{"name": name}
		if meaning != "" {
			out[k]["meaning"] = meaning
		}
	}
	type val struct {
		Key  string `yaml:"key"`
		Name string `yaml:"name"`
	}
	type attr struct {
		Key     string `yaml:"key"`
		Name    string `yaml:"name"`
		Meaning string `yaml:"meaning"`
		Values  []any  `yaml:"values"`
	}
	type elem struct {
		ID          string `yaml:"id"`
		Name        string `yaml:"name"`
		Description string `yaml:"description"`
		Attributes  []attr `yaml:"attributes"`
		States      *struct {
			Values []val `yaml:"values"`
		} `yaml:"states"`
		Values []any `yaml:"values"`
	}
	short := func(id string) string {
		for i := len(id) - 1; i >= 0; i-- {
			if id[i] == '.' {
				return id[i+1:]
			}
		}
		return id
	}
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			return nil, err
		}
		var doc map[string][]elem
		if yaml.Unmarshal(b, &doc) != nil {
			continue
		}
		for _, list := range doc {
			for _, e := range list {
				if e.ID == "" {
					continue
				}
				s := short(e.ID)
				put(e.ID, e.Name, e.Description)
				put(s, e.Name, e.Description)
				for _, a := range e.Attributes {
					put(s+"."+a.Key, a.Name, a.Meaning)
					for _, v := range a.Values {
						if m, ok := v.(map[string]any); ok {
							put(s+"."+a.Key+"."+fmt.Sprint(m["key"]), fmt.Sprint(m["name"]), "")
						}
					}
				}
				if e.States != nil {
					for _, v := range e.States.Values {
						put(s+".status."+v.Key, v.Name, "")
					}
				}
				for _, v := range e.Values {
					if m, ok := v.(map[string]any); ok {
						put(s+"."+fmt.Sprint(m["key"]), fmt.Sprint(m["name"]), "")
					}
				}
			}
		}
	}
	return out, nil
}
