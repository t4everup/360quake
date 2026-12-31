# 360Quake 查询工具

一个基于 PySide6 开发的 360 Quake 网络空间测绘引擎查询工具，提供了简单直观的图形界面，支持多种数据导出格式。

[![GitHub license](https://img.shields.io/github/license/RiderTimeDecade/360quake)](https://github.com/RiderTimeDecade/360quake/blob/main/LICENSE)
[![Python Version](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![PySide Version](https://img.shields.io/badge/PySide-6-green.svg)](https://pypi.org/project/PySide6/)

## 功能特点

- 对齐 Quake 官网的界面风格（深色顶栏、品牌绿主色、搜索栏与结果表格）
- 查询框旁内置「历史查询」与「语法提示」：历史记录保存最近 30 条查询语句，点击填充；语法提示分组展示常用语法与可点击用例
- 支持大规模数据查询（每页最多100,000条）与结果分页（上一页/下一页，已访问页本地缓存不重复请求）
- 实时查询进度显示
- 多种导出格式（JSON、CSV、URL）
- 支持 Cookie 与 API Key（X-QuakeToken）双认证，API Key 模式下顶部显示月度/长效余额并支持点击刷新
- Cookie 配置保存时和程序启动时自动进行真实接口验证，顶部显示 Cookie 验证中、有效或失效状态
- 支持配置 HTTP/HTTPS 代理，主查询、聚合、Cookie 验证、余额查询和导出请求统一走代理
- 左侧 Cookie 聚合兼容多层响应结构和字段别名，并区分网络超时、接口拒绝、空数据与 Cookie 失效提示
- 导出格式默认为 CSV（可切换 JSON / URL 格式）
- 支持月活/半年活/年活/全部活跃时间筛选（参考 FOFA）
- 跨平台支持（Windows、macOS、Linux）
- 异步查询，避免界面卡顿
- 支持查询结果表格排序和过滤
- 左侧筛选栏（ICON、端口、服务协议、操作系统、国家、省份、城市、运营商、ASN、网站服务器、标题、应用、类别、类型、层级、厂商），支持点击筛选；ICON 分类展示 favicon 图片（支持 base64 与 s3_url 后台加载）
- 结果表格展示 IP/端口/域名/标题/服务/地理位置/测绘时间，左键单击任意字段即可复制并提示「已复制」，右侧内置详情面板
- 数据详情结构化树形展示（关键字段摘要、按类型着色、搜索过滤、字段复制）
- 浅色/深色双主题，支持跟随系统自动切换

## 安装说明

### 使用预编译版本

直接从 [Releases](https://github.com/RiderTimeDecade/360quake/releases) 页面下载对应平台的可执行文件：

- Windows: `360Quake查询工具_windows.exe`
- macOS Apple Silicon（M1/M2/M3/M4）：`360Quake查询工具.app`
- Linux：`360Quake查询工具_linux`

### 从源码构建

1. 克隆仓库并进入目录：
```bash
git clone https://github.com/RiderTimeDecade/360quake.git
cd 360quake
```

2. 安装依赖：
```bash
pip install -r requirements.txt
```

3. 运行程序：
```bash
python main.py
```

4. 构建可执行文件：
```bash
python build.py
```

在 M4 Mac 上构建原生 Apple Silicon 版本（当前依赖固定版本建议使用 Python 3.12）：
```bash
brew install python@3.12
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python build.py --platform macos
```

构建结果位于 `releases/macos/360Quake查询工具.app`，架构为 `arm64`。首次打开时如果 macOS 提示无法验证开发者，可在「系统设置 → 隐私与安全性」中允许打开。

## 使用说明

### 程序界面

![360Quake查询工具界面](assets/image.png)

1. 启动程序后，点击右上角「认证设置」选择认证方式并填写凭据（API Key 模式下顶部会显示「余额：月度 xxx · 长效 xxx」，点击可刷新）：
   - **Cookie**：输入浏览器请求头中的 360 Quake Cookie；保存后会自动验证，程序下次启动也会再次验证
   - **API Key**：输入个人中心的 API Key（通过 `X-QuakeToken` 调用官方 v3 接口）
   - API Key + Cookie 模式下，辅助 Cookie 同样会显示验证状态；Cookie 失效时不影响 API Key 主查询，但网页端 ICON 和左侧聚合不可用
   - 认证设置窗口可勾选「启用 HTTP/HTTPS 代理」，填写代理地址，例如 `http://127.0.0.1:7890`；支持 `http://用户名:密码@主机:端口` 格式
2. 在顶部搜索栏输入查询语句（支持标准的 Quake 查询语法）；点击「历史查询」可回看/填充最近 30 条查询；点击「语法提示」可查看常用语法和示例，点示例会自动插入到查询框并把光标定位到引号内
3. 在筛选栏设置每页数量（1-100000）、活跃时间（全部 / 月活近30天 / 半年活近180天 / 年活近365天）、输出格式，以及最新数据 / 忽略缓存选项；结果超过每页数量时可通过底部「上一页 / 下一页」翻页查看，已查看过的页会本地缓存，返回不重复请求/扣积分；点击右上角「导出结果」可选择「导出当前页」、「导出指定数量...」或「导出全部」（例如共 1050 条时可输入自定义数量如 500 只导出前 500 条，或导出全部 1050 条；会自动补全未加载页并显示进度，范围内的已缓存页不重复请求）
4. 点击「查询」按钮或按回车开始查询
5. 查询完成后左侧筛选栏会展示 ICON、端口、服务协议、操作系统、国家等统计，点击任意选项会自动把筛选条件追加到查询语句并重新查询；在表格中点击行可在右侧详情面板查看结构化字段，双击打开详情弹窗
6. 鼠标左键点击结果字段会立即复制该字段内容，并在鼠标位置与状态栏显示「已复制」提示；点击右上角「导出结果」导出 JSON、CSV 或 URL 格式

### 查询语法说明

工具支持完整的 360 Quake 查询语法。输入规则：

- 输入完整查询语句（含 `字段: "值"` 或 `字段="值"` 字段符，或 `AND`/`OR`/`NOT` 逻辑运算）时，语句将**原样透传**至服务端
- 仅输入裸关键词（如 `example.com`）时，默认按 `domain` 字段查询
- 建议为字段值加英文双引号，尤其是值中包含空格、冒号或中文时

### 查询语法示例

**基础字段查询**

| 场景 | 示例 |
|------|------|
| 域名 | `domain: "example.com"` |
| IP / CIDR | `ip: "1.1.1.1"` / `ip: "1.1.1.0/24"` |
| 端口 | `port: "443"` |
| 服务 | `service: "http"` |
| 应用组件 | `app: "Apache"` |
| 主机名 | `hostname: "example.com"` |
| 备案号 | `icp="京ICP证030173号"` |
| 证书 | `cert: "example.com"` |
| 网页标题 | `title: "后台登录"` |
| 响应体 | `body: "keywords"` |

**地理位置与组织**

| 场景 | 示例 |
|------|------|
| 国家 | `country: "CN"` |
| 省份 | `province: "Beijing"` |
| 城市 | `city: "Shanghai"` |
| 组织 | `org: "Alibaba"` |

**组合与逻辑查询**

```text
service: "http" AND country: "CN"
port: "8080" AND service: "tomcat"
domain: "example.com" AND NOT port: "443"
(ip: "1.1.1.1" OR domain: "example.com") AND service: "http"
```

**裸关键词**

```text
example.com        # 自动按 domain: "example.com" 查询
```

### 导出格式说明

1. JSON 格式：完整的查询结果，包含所有字段
2. CSV 格式：表格形式，包含常用字段，方便在 Excel 中处理
3. URL 格式：`protocol://ip:port` 格式，方便直接访问服务

## 项目结构

```
360quake/
├── main.py              # 程序入口
├── build.py            # 构建脚本
├── requirements.txt    # 依赖列表
├── src/
│   ├── config/        # 配置文件
│   ├── core/          # 核心功能
│   ├── ui/            # 用户界面
│   └── utils/         # 工具函数
└── assets/            # 资源文件
```

## 技术栈

- Python 3.9–3.12（当前固定依赖建议使用 Python 3.12）
- PySide6
- requests 2.31.0
- PyInstaller 6.3.0

## 常见问题

1. **支持哪些认证方式？**
   - **Cookie**：使用网页端接口，需要从浏览器复制登录后的 Cookie
   - **API Key**：使用官方 v3 接口，请求头携带 `X-QuakeToken`，更稳定，推荐优先使用

2. **如何获取 Cookie？**
   - 登录 [360 Quake](https://quake.360.net/)
   - 打开浏览器开发者工具（F12）
   - 在 Network 标签页中找到任意请求
   - 在请求头中复制 Cookie 字段的值

3. **如何获取 API Key？**
   - 登录 [360 Quake](https://quake.360.net/) 控制台
   - 进入「个人中心」→「API 管理」
   - 复制或生成 API Key，在程序中切换到 **API Key** 认证方式并填入

4. **活跃时间筛选如何工作？**
   - 参考 FOFA 的活跃时间筛选，提供全部、月活（近30天）、半年活（近180天）、年活（近365天）
   - 查询时自动在请求体中附加 `start_time` / `end_time`，并对结果中的时间字段做兜底过滤

5. **查询结果数量限制是多少？**
   - 单次查询最多支持 100,000 条结果
   - 实际可查询数量取决于您的 360 Quake 账户权限

6. **程序支持哪些平台？**
   - Windows 7 及以上版本
   - macOS 10.14 及以上版本
   - 主流 Linux 发行版

## 更新日志

### 2026-12-16

- **导出自定义数量**：导出菜单新增「导出指定数量...」，可输入 1 ~ 总结果数 之间的任意 N，按顺序导出前 N 条；需求范围与已缓存分页重叠时直接复用缓存，仅请求缺少的记录并提示预计额外积分消耗；同时保留导出当前页与导出全部
- **修复 Windows 任务栏无图标**：`assets/icon.ico` 改为标准 BMP/DIB 帧（原全 PNG 帧部分 Windows 任务栏不识别），并在启动时设置 AppUserModelID、尽早调用 `QApplication.setWindowIcon()`，确保任务栏与窗口图标正常显示
- **修复 Windows 下 ICON 无图片与深色标题栏白色问题**：ICON 筛选栏改为调用官网同款 `/api/query/icon/aggregation` 获取带 `data`/`s3_url` 的图标列表，仍保留本地结果兜底；Windows 下通过 DWM 将系统原生标题栏切换为深色，并为顶栏/中央容器启用 `WA_StyledBackground` 确保深色背景生效；「跟随系统」改用 Qt colorScheme 判断深浅色
- **应用图标更新为 Quake 官网 favicon**：exe 图标与窗口图标均使用 `https://quake.360.net/quake/static/index/favicon.ico`，已生成 16~256 多分辨率 ICO 并打包进程序
- **修复 CSV 中文乱码**：CSV 导出改用带 BOM 的 UTF-8（`utf-8-sig`），Windows Excel 直接打开 `location.country_cn` / `province_cn` / `city_cn` 等中文不再乱码；字段值为字典/列表时改为 JSON 字符串写入
- **ICON（favicon）展示图片**：ICON 分类在 hash 前展示 16×16 网站图标；优先使用接口返回的 base64 图片（兼容 `data:image/...;base64,` 前缀），只有 `s3_url` 时后台线程异步下载并回填，按 hash 缓存避免重复请求；支持 `service.http.favicon`、`service.favicon`、顶层 `favicon` 多种结构
- **导出默认格式改为 CSV**：启动时输出格式下拉框默认选中 CSV（可在下拉框切换 JSON / URL 格式）；旧配置中的默认 JSON 自动迁移为 CSV
- **查询与渲染性能优化**：
  - 左侧筛选栏聚合统计改为独立后台线程异步加载，不再阻塞查询结果显示；结果先到先用本地统计填充，服务端聚合返回后再刷新
  - 移除 JSON 视图标签页，减少大响应 JSON 序列化与文本渲染开销
  - 表格批量填充期间关闭排序/重绘/信号，复用颜色与字体对象，预先拆分字段路径，并移除全表 `resizeColumnsToContents()` 文本测量
  - 筛选栏重建时暂停重绘，按需计算本地统计，避免重复全量统计
  - 关闭 `QT_DEBUG_PLUGINS=1` 调试环境变量，减少启动与插件加载开销
- **字段单击复制**：左键单击结果表格任意单元格即复制字段内容到剪贴板，并在鼠标位置短暂显示「已复制」气泡、状态栏显示已复制内容；移除 JSON 视图以精简界面并提升性能
- **导出支持导出全部**：结果区右上角「导出结果」在存在多页时弹出菜单，可选「导出当前页（N 条）」或「导出全部（M 条）」；选择导出全部时会提示补全剩余数据预计额外消耗的积分，在后台自动拉取未加载页并显示进度，已缓存页直接复用不重复请求；导出完成后提示实际导出数量，若因接口可见深度/数据变化不足目标数量会给出警告；同步修复 URL 格式默认导出扩展名为 `.txt`
- **新增结果分页**：结果区底部新增「上一页 / 下一页」与分页信息（第 X / Y 页 · 共 N 条结果）；分页按偏移量请求下一页数据，已访问页本地缓存不再重复请求；左侧筛选栏统计在首次查询时加载并在翻页时复用；「结果数量」调整为「每页数量」
- **新增语法提示入口**：查询按钮旁新增「语法提示」按钮，弹窗按「基础字段 / 证书与组织 / 地理位置 / 逻辑与组合」分类展示 36 个常用语法示例（对齐官网 SearchSyntax 字段并补充 AND/OR/NOT、括号优先级、网段、时间等用例）；点击示例自动插入查询框，已有查询时按官网习惯用 AND 追加，并自动把光标定位到引号内方便直接输入值
- **新增 API Key 余额显示**：顶部栏新增余额按钮，API Key 模式下通过 `/api/v3/user/info` 查询并展示月度剩余额度与长效额度（兼容 `month_remaining_credit` / `constant_credit` 及旧字段 `credit` / `persistent_credit`），鼠标悬停显示用户名/邮箱等详情；支持点击刷新、认证保存后自动刷新、查询完成后自动刷新；Cookie 模式显示「余额：需 API Key」
- **新增 Quake 官网同款左侧筛选栏**：对接官方聚合接口 `/api/aggregations/quake_service`，展示 ICON（favicon）、端口、服务协议（含版本子项）、操作系统、国家、省份、城市、运营商、自治域编号、自治域名称、网站服务器、网站标题、应用（含版本子项）、类别、类型、层级、厂商；支持分类折叠/展开、图标展示，点击选项自动追加查询条件并重新查询；聚合接口不可用时自动回退为当前结果本地统计
- **界面重构为 Quake 官网风格**：采用 Quake 品牌色 `#00AB7A`、深色顶栏 `#1C1E26`、浅/深两套官网配色；顶部导航栏集中认证设置与主题切换
- **官网式查询区**：搜索栏（服务数据前缀 + 查询输入 + 绿色查询按钮）、筛选栏（结果数量 / 活跃时间 / 输出格式 / 最新数据 / 忽略缓存）与细进度条
- **官网式结果区**：中文表头表格（IP/端口/域名/标题/服务/省/市/测绘时间）、左键单击字段复制并提示「已复制」、选中行右侧详情面板、双击详情弹窗与顶部「导出结果」按钮
- **新增查询选项**：支持「最新数据」（latest）与「忽略缓存」（ignore_cache）开关，并持久化到本地配置
- **新增 API Key 认证**：认证设置支持 Cookie / API Key 切换；API Key 模式使用官方 v3 接口 `https://quake.360.net/api/v3/search/quake_service` 与 `X-QuakeToken` 请求头，持久化保存但不在日志中明文输出
- **新增活跃时间筛选**：查询设置新增「活跃时间」选项（全部 / 月活近30天 / 半年活近180天 / 年活近365天），请求体自动附带 `start_time` / `end_time`，并按结果时间字段进行客户端兜底过滤
- **修复并发分页查询**：此前每页查询未传入 `start` 偏移，导致多页请求重复返回第一页数据；现已正确分页
- **表格排序兼容修复**：填充数据期间暂停排序，避免行索引与数据错位；查询详情/复制行数据按原始数据索引取值
- **改进请求健壮性**：增加请求超时、接口业务错误码检查与错误信息提示；日志对 `X-QuakeToken` 等认证头脱敏
- 构建脚本与运行时钩子修正为 PySide6，补充 `src` 子模块收集

### 2026-10-14（三）

- **数据详情弹窗改为结构化树形视图**：原先直接显示原始 JSON 文本，现改为三段式布局（[main_window.py](src/ui/main_window.py) `DataDetailDialog`）
  - 摘要区：置顶展示域名/IP/端口/服务/标题/地理位置等关键字段
  - 树形区：递归呈现完整嵌套结构，`dict`/`list` 节点可展开折叠并显示条目数量，叶子值按数据类型着色（字符串/数值/布尔/空值）
  - 搜索框：按关键字过滤字段名或字段值，命中分支自动展开
  - 支持「展开全部/折叠全部」、复制单个字段值、复制完整 JSON，以及节点右键菜单
- [theme.py](src/ui/theme.py) 新增值类型着色令牌与 QTreeWidget/摘要区样式，深浅色主题均适配

### 2026-10-14（二）

- **新增主题系统**：样式重构为集中式管理，新增 [theme.py](src/ui/theme.py) 设计令牌（色板/语义化颜色）与全局 QSS 生成器，替代原先散落在各组件中的 26+ 处重复内联样式；组件通过 `objectName`（`#sectionTitle`/`#primaryButton`/`#dangerButton` 等）挂接语义化样式
- **支持浅色/深色双主题**：认证设置区新增"主题"下拉框（跟随系统/浅色/深色），切换立即生效并持久化到本地配置；"跟随系统"模式下自动响应系统深浅色变化（Qt 6.5+）
- 表格中 IP/域名字段的高亮色改为随主题令牌适配，深色模式下保持可读性
- 修正文档中框架描述：实际使用 PySide6（原误写为 PyQt6）

### 2026-10-14

- **修复查询语句被错误添加 `domain:` 前缀（issue #7）**：此前输入 `icp="xxx"` 等不含冒号的字段查询会被整体包裹成 `domain: "icp="xxx""`，导致查询结果与预期不符。现仅对裸关键词（无字段符、无逻辑运算符）补全 `domain:` 前缀，含 `field: value` 或 `field="value"` 字段符及 `AND/OR/NOT` 的查询语句原样透传（[main_window.py](src/ui/main_window.py) `_format_query`）
- **修复查询清理阶段误剥引号**：`_clean_query` 此前会剥掉查询末尾的引号（如 `icp="xxx"` 变成 `icp="xxx`），现仅当整句被双引号完整包裹时才移除外层引号；同时 `domain:` 开头的复合查询不再被整句裹入引号（[query_manager.py](src/core/query_manager.py) `_clean_query`）
- 验证：本地 9 条语句处理用例全部通过；真实接口验证裸关键词（`baidu.com`）与 `icp="京ICP证030173号"` 均正确命中目标数据

## 贡献

欢迎提交 Issue 和 Pull Request！

## 许可证

本项目采用 [MIT 许可证](LICENSE) 