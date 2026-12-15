# BB 助手

从 Blackboard 下载课件、核对公告和截止时间、整理带页码的笔记。交作业前可检查 ZIP 漏件、PDF 页数和 Notebook 输出，也能按需留存教师原件，比较新版和自己的修改。

[下载 BB 助手](https://github.com/sophia-yisio/bb-assistant/raw/refs/heads/main/bb-assistant.zip) · 解压后把 `bb-assistant` 文件夹放进项目的 `.agents/skills/`。升级时替换原文件夹，在 Codex 打开项目并新建聊天。

> 用 $bb-assistant 对照最新公告和我的班别检查 submission.zip，列出缺项、依据和修改建议。

需要 Python 3.9+。访问 Blackboard 时请先登录。检查 PDF 时在技能目录运行 `python -m pip install -r requirements.txt`。助手不会代交作业。

[小组原项目](https://github.com/ChenBalfour/Blackboard-Assistant) · MIT
