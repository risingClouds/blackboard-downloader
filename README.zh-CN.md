# Blackboard Downloader

[English README](README.md)

这是一个用于从上海科技大学（ShanghaiTech University）互动教学平台的 **Needs Grading（需要评分）** 页面批量下载学生提交附件的 Python 命令行工具，适合助教或教师在批改前把待评分作业快速拉取到本地。

## 功能

- 列出当前课程 **Needs Grading** 页面上的作业条目。
- 支持交互式选择，也支持命令行批量下载。
- 默认只下载最新一次提交，也可以切换为下载全部待评分尝试。
- 可按需包含 non-counting attempts。
- 每个作业目录都会生成一份 `download_manifest.csv`。
- 下载结果按学生和 attempt 分目录保存。

## 项目结构

```text
.
├── bb_downloader/          # 核心代码
├── tests/                  # 标准库 unittest 测试
├── bb_config.example.json  # 配置模板
├── download_submissions.py # 兼容入口脚本
├── pyproject.toml          # 包配置与 CLI 入口
└── README.md               # 默认英文说明
```

## 环境要求

- Python 3.10 及以上
- 可用的 Blackboard 登录态 Cookie
- 能访问课程对应的 **Needs Grading** 页面

## 安装

直接安装依赖：

```bash
pip install -r requirements.txt
```

## 配置

然后编辑 `bb_config.json`：

```json
{
  "needs_grading_url": "https://elearning.example.edu.cn:8443/webapps/gradebook/do/instructor/viewNeedsGrading?...&course_id=_COURSE_ID_&sortDir=ASCENDING",
  "cookie": "JSESSIONID=...; session_id=...; s_session_id=...; web_client_cache_guid=...",
  "default_output_root": "submit",
  "include_non_counting_attempts": true,
  "latest_attempt_only": true,
  "request_timeout_seconds": 30
}
```

### 配置项说明

- `needs_grading_url`：课程对应的 Blackboard Needs Grading 页面完整链接。
- `cookie`：从浏览器已登录 Blackboard 会话中复制出的 Cookie 头内容。
- `default_output_root`：默认下载根目录。
- `include_non_counting_attempts`：默认是否包含 non-counting attempts。
- `latest_attempt_only`：默认是否只下载最新 attempt。
- `request_timeout_seconds`：HTTP 请求超时时间，单位秒。

`bb_config.json` 已被加入 `.gitignore`，避免误提交敏感登录信息。

## 使用方式

```bash
python download_submissions.py --help
```

### 列出可下载作业

```bash
python download_submissions.py list-items
```

### 交互式下载

```bash
python download_submissions.py
```

### 指定条目下载

按序号：

```bash
python download_submissions.py download --item 1 --item 3
```

按 Blackboard `item_id`：

```bash
python download_submissions.py download --item _12345_1
```

按作业名称精确匹配：

```bash
python download_submissions.py download --item "Quiz 1"
```

### 下载所有当前可见条目

```bash
python download_submissions.py download --all-items
```
