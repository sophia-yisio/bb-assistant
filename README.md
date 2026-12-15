# BB 助手

从 Blackboard 下载课件，整理带页码的复习笔记，查看课程公告、作业截止时间和考试范围。提交前，还可以检查 ZIP 里有没有漏文件、PDF 是否超页、Notebook 是否保存了输出。

**用 Codex 安装**　复制下面这句话发给 Codex。

> 请用 $skill-installer 安装 https://github.com/sophia-yisio/bb-assistant/tree/main/bb-assistant

**手动安装**　[下载 BB 助手](https://github.com/sophia-yisio/bb-assistant/raw/refs/heads/main/bb-assistant.zip) · 解压后把 `bb-assistant` 文件夹放进项目的 `.agents/skills/`。

安装后在 Codex 打开项目，新建聊天试试。

> 用 $bb-assistant 下载这门课的期末复习资料，按考试范围整理知识点，标出对应的课件页码。

需要 Python 3.9+。访问 Blackboard 时请先登录。检查 PDF 时在技能目录运行 `python -m pip install -r requirements.txt`。助手不会代交作业。

[小组项目](https://github.com/ChenBalfour/Blackboard-Assistant) · MIT
