# 继续更新动画库

此目录存放后续样片拆解、改进提案和待整理条目。将 [新增动效模板](animation-entry.md) 复制为独立 Markdown 文件，一条动效或一组连续动作各保留稳定编号。可以通过 GitHub 分支与拉取请求一起评审。

## 录入顺序

1. 选横屏、竖屏 A 或竖屏 B，填写参考片和源时间码。
2. 写清「触发点、初始状态、变化过程、结束状态」，并附能核对动作的前后参考帧。
3. 验证素材能否独立打开。把评审通过的内容放回飞书对应章节。
4. 从飞书刷新同步，再提交生成内容。仓库保留 Git 版本历史，可按提交回看变化。

## 从飞书刷新

准备 Python 3 和已经登录的飞书 CLI，账号需有源文档和附件的读取权限。在仓库根目录执行：

~~~sh
python3 scripts/sync_feishu.py
python3 scripts/sync_feishu.py --verify
git diff --stat
~~~

同步脚本更新 library/ 和 assets/feishu/。它按文档内的图和附件清单下载原始文件，复用本地已校验的媒体，并生成 library/manifest.json 记录来源、版本、大小和哈希。运行带 --verify 的命令可离线复查。下载出现限流时可加 --workers 4。

updates/ 与 docs/ 用于人工维护，可随时追加使用说明、分镜草案与新风格规范。镜像中的正式内容以 [飞书原文](https://my.feishu.cn/docx/VsqydAN97o66VyxEbIqcGfVFntd) 为准。
