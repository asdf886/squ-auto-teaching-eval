# 宿迁学院全自动教评助手（SQU AutoTeachingEval）

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE)

专为 **宿迁学院教务管理信息系统**（`https://jwgl.squ.edu.cn/student/home`）打造的 **Windows 桌面全自动评教软件**（Python + PyQt5 + 原生 Chrome DevTools Protocol）。  
零外部浏览器驱动依赖，直接调用本机 Microsoft Edge / Google Chrome 纯净无扩展模式，登录进入首页后一键自动搜索进入“学生总结性评教”，全自动选最高分、触发高分原因时自动从内置 **100 条约 100 字评语库** 随机不重复填入并完成提交。

---

## 核心特性

- **开箱即用 · 预填宿迁学院教务首页**
  - 启动软件即默认预填 `https://jwgl.squ.edu.cn/student/home`，登录进入首页后无需手动翻找菜单，点击 **“▶ 开始全自动评教”** 自动通过右上角 **“菜单搜索”** 定位并进入 **“学生总结性评教”**。
- **零外部驱动 & 纯净无扩展模式**
  - 基于原生 CDP（Chrome DevTools Protocol）通信，无需下载 `chromedriver`、`edgedriver` 或庞大的 Playwright 内核。
  - 启动受控 Edge / Chrome 时自动启用 `--disable-extensions`、`--disable-sync` 等纯净参数，不自动登录微软账号、不云同步扩展，不干扰你日常使用的主浏览器。
  - 本地调试通信强制绕过系统代理（兼容 Clash / VPN / 校园代理环境）。
- **精准最高分识别**
  - 自动解析每道单选题的分值标注（如 `(-2分)` ~ `(10分)`）及语义积极度（如“非常符合”、“非常满意”），兼容“教学质量评价”与“思政课程教学质量评价”等不同问卷模板，即使选项倒序也能准确选中最高分。
- **100 条高质量 97~100 字评语库**
  - 当全选最高分（总分 `> 95 分`）触发高分评价理由（要求 `30~100 个字`）时，自动从本地存储的 **100 条互不重复评语** 中随机抽取填入。
  - 每条内置评语均严格控制在 **97~100 字**，不会触发超过 100 字的校验报错；软件内置可视化评语库管理页，支持搜索、编辑、新增、删除、导入/导出 JSON 与一键恢复默认。
- **灵活安全的提交策略**
  - 支持 **匿名提交（推荐）**、**普通提交** 以及 **仅自动填写不提交（人工核对）** 三种模式，自动处理页面二次确认弹窗与浏览器提示框。

---

## 快速开始

### 方式一：直接下载可执行文件（推荐同学直接使用）
1. 在本仓库的 **Releases** 页面下载 `全自动教评助手.exe`。
2. 双击启动（已预填宿迁学院教务首页 `https://jwgl.squ.edu.cn/student/home`）。
3. 点击 **“启动浏览器并登录”**，在弹出的纯净 Edge/Chrome 窗口中完成学号密码 / 统一身份认证 / 扫码登录进入教务首页。
4. 切回桌面软件，首次建议先选 **“仅自动填写，不自动提交”** 试填一门确认无误，再切回 **“匿名提交”** 点击 **“▶ 开始全自动评教”** 即可全自动跑完。

### 方式二：从源码运行
需要 Windows 10/11 + Python 3.9+ + 本机已安装 Microsoft Edge 或 Google Chrome：

```powershell
git clone https://github.com/asdf886/squ-auto-teaching-eval.git
cd squ-auto-teaching-eval
pip install -r requirements.txt
python app.py
```

### 方式三：自行打包单文件 `.exe`
```powershell
pip install -r requirements.txt
pyinstaller --noconfirm 全自动教评助手.spec
```
打包完成后可执行文件位于 `dist/全自动教评助手.exe`。

---

## 项目结构

```text
AutoTeachingEval/
├── app.py                  # PyQt5 桌面主界面与后台线程调度
├── cdp_engine.py           # 原生 CDP 浏览器启动、多标签/多 iframe 自动化状态机
├── eval_scripts.py         # 注入页面的 DOM 识别、最高分勾选、评语填充与菜单搜索脚本
├── comments_data.py        # 内置 100 条 97~100 字高质量评语数据
├── comments_100.json       # 可直接导入使用的 100 条评语 JSON 示例
├── storage.py              # 本地配置与评语库持久化管理
├── test_e2e.py             # 模拟教务首页 + 4 门课程端到端自动化验证脚本（虚构测试数据）
├── 全自动教评助手.spec      # PyInstaller 单文件打包配置
├── requirements.txt        # Python 依赖列表
├── .gitignore              # 忽略打包产物与个人浏览器数据目录
└── LICENSE                 # MIT + NO CLAUDE License (MITNC-1.0)
```

---

## 自动化测试

项目自带本地模拟教务服务器与端到端测试（模拟首页右上角菜单搜索 → 4 门虚拟课程含选项倒序 → 触发 `>95 分` 动态理由框 → `30~100 字` 严格校验 → 匿名提交二次确认弹窗）：

```powershell
python test_e2e.py
```

---

## 隐私与安全说明

- **不采集、不存储账号密码**：登录过程完全由你在本机官方 Edge / Chrome 窗口中手动完成，本软件不记录学号、密码或任何身份凭证，也不向任何第三方服务器发送数据。
- **本地隔离目录**：首次运行后会在程序同级 `data/` 目录（若无写权限则回退至 `%APPDATA%\AutoTeachingEval`）下生成本地配置 `config.json`、评语库 `comments_100.json` 与独立浏览器配置 `browser_profile_clean/`，均已被 `.gitignore` 忽略。

## 常见问题

- **为什么不直接接管我日常打开的 Edge 窗口？**  
  Chromium / Edge 136 及以上版本出于 Cookie 安全策略，强制禁止外部程序通过 `--remote-debugging-port` 调试默认用户目录，因此本软件使用独立且禁用扩展与云同步的纯净目录启动。
- **多教师课程（主讲人数大于 4 人）如何处理？**  
  软件会自动识别处于“未完成”状态的课程及未评教师入口；你可以随时点击 **“■ 停止运行”** 暂停接管。

---

## 开源协议

本项目采用 **[MIT + NO CLAUDE License (MITNC-1.0)](LICENSE)**（SPDX 标识：`LicenseRef-MITNC-1.0`，源自 [the-shop/mitnc](https://github.com/the-shop/mitnc)）发布：对除 Anthropic, PBC 及其关联方以外的所有个人与组织授予与 MIT 相同的宽松许可。

## 免责声明

- **AI 协作开发说明**：本软件的核心代码、界面与文档由 **Google Gemini** 辅助开发完成，项目已进行模拟环境端到端测试，但不同学期教务系统页面结构仍可能发生微调。
- **使用风险提示**：本项目仅供宿迁学院同学及开发者进行浏览器自动化学习与效率工具研究使用。学生评教是对教师教学质量的重要反馈渠道，建议首次使用时先切换为“仅自动填写，不自动提交”模式核对无误后再批量运行，使用本工具产生的一切后果由使用者自行承担，并请自觉遵守学校相关管理规定。
