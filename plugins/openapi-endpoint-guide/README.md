# OpenAPI 接口速查（OpenAPI Endpoint Guide）

把本地 OpenAPI 3 / Swagger 2 JSON 规范整理为端点清单与 shell 安全的 curl 示例；纯本地确定性解析，不联网、不写文件、零依赖。

## English

Turn a local OpenAPI 3 or Swagger 2 JSON spec into an endpoint reference table and ready-to-edit curl examples. Deterministic, offline and dependency-free.

## 核心能力

- **端点清单**：按方法 + 路径排序，输出说明、原文响应码、认证与请求体声明。
- **可编辑 curl 示例**：命令用 `shlex.quote` 转义，必填路径/查询/请求头参数与请求体以占位符标出，不臆造具体取值。
- **地址来源透明**：优先取 OpenAPI 3 `servers[0].url` 或 Swagger 2 `schemes + host + basePath`；缺失时使用 `https://api.example.com` 并以 `base_url_source="default"` 标明为示例地址（`base_url_source` 取值 `spec` / `input` / `default`）。
- **诚实降级**：非法 JSON、不支持的版本、非法路径/操作均返回明确 `error` 或计入跳过数量，不编造规范里没有的接口。
- **纯本地只读**：纯标准库实现，不联网、不写盘、不起子进程、无三方依赖。

## 组件

| 组件 | 名称 | 职责 |
| --- | --- | --- |
| Skill | `openapi-endpoint-guide` | 引导用户提供规范文本，规定按工具真实返回值呈现并提示替换占位符 |
| Tool | `OpenApiEndpointGuideTool` (`openapi_endpoint_guide`) | 确定性解析 JSON 规范并渲染 Markdown 清单与 curl 示例；无参构造，只读 |

工作流：用户提供 `spec` → Skill 指导调用 `openapi_endpoint_guide` → Tool 返回 `markdown` / `counts` / `items` → 呈现清单并提醒占位符与地址来源。

## 典型用法

```json
{"spec": "{\"openapi\":\"3.0.0\",\"servers\":[{\"url\":\"https://api.example.com\"}],\"paths\":{\"/pets/{petId}\":{\"get\":{\"summary\":\"查询宠物\",\"parameters\":[{\"name\":\"petId\",\"in\":\"path\",\"required\":true}]}}}}"}
```

可选参数：`base_url`（合法 http(s) URL，覆盖规范地址）、`method`（如 `get`）、`max_endpoints`（1-100，默认 50）。输入上限 200,000 字符。

## 安全边界

- 仅只读，不调用网络、不启动子进程、不写任何文件；curl 示例中的路径、查询串与请求头均经 `shlex.quote` 转义。
- 全部通过 `docs/review-checklist.md` 可执行代码安全项与 `scripts/validate.py` L0/L1 静态校验。

## 开发参考

- 插件包规范见仓库 [docs/plugin-spec.md](../../docs/plugin-spec.md)。
