# DC 的学习笔记网站

在 Obsidian 写好笔记和配图，将它们一起提交并推送到 main。GitHub Actions 自动构建首页、导航和搜索，并在 ENABLE_PAGES_DEPLOY 为 true 时部署到 https://ooohgod.github.io/Study_Notes/ 。

自动收录以下目录及其子目录中的非空 Markdown 文件。

- 生成式软件工程
- AI/AI Agent学习
- AI/LLM大模型学习
- AI/Python查缺补漏
- AI/AI 工具学习

文件名或路径含草稿、私密、面试、未命名、README 的笔记不收录。工作、留学、附件、源码、MokioAgent-theory 和以下划线或点开头的目录不收录。可在笔记开头添加以下属性跳过网站收录。

```yaml
---
publish: false
---
```

仓库本身公开。跳过网站收录无法隐藏 GitHub 上的文件，敏感资料请勿上传。引用的图片也需要提交。重名的 Obsidian 图片应写明相对路径。PDF 不嵌入。旧笔记未发布的链接在日志中提示。

本地验证可在仓库根目录运行以下命令。

```powershell
python -m pip install -r mkdocs-site网站/requirements.txt
python -m mkdocs build -f mkdocs-site网站/mkdocs.yml --strict
```

新增栏目时修改 mkdocs_hooks.py 中的 SECTIONS。发布失败时查看 Actions 中对应提交的 build 和 deploy 日志。
