# dsh-video-lecture-note

把 B 站 / YouTube 的学习视频整理成带插图、带回看链接的中文讲义。这是 DeepSeek Harness 的原生插件，注册 `video_*` 工具与 `video-lecture-note` Skill，由当前对话模型撰写讲义，转写与 OCR 全部在本机完成。

| 项目 | 说明 |
| --- | --- |
| 宿主 | DeepSeek Harness 桌面版（Windows） |
| 平台 | Windows 10 / 11 x64 |
| 版本 | 1.1.0 |
| 许可证 | MIT |

## 功能

- **平台字幕优先**：B 站、YouTube 有字幕就直接抓取，保留秒级时间戳与回看链接。
- **无字幕离线转写**：本机 `faster-whisper`（small 模型）语音识别，首次使用需下载约 460 MB 模型。
- **画面与板书**：按场景变化抽帧，`RapidOCR` 识别投影、板书、代码，供撰写讲义时核对。
- **结构化讲义**：知识点、带秒数的原话、例题推导、操作结果、自测题与参考答案。
- **格式检查与归档**：用随包附带的 KaTeX 实际渲染公式，检查图片和回看链接格式。讲义与配图写入「视频学习资料库」，总索引指向最新生成版本，旧稿和手写批注保留在版本页。
- **重复使用更省时**：相同输入复用已经完成的材料；已抽取的画面和 OCR 直接复用。修改本地文件会重新准备，也可明确要求刷新。
- **时间点复查**：获取指定时间前后十秒的原字幕，供模型核对正文与回看位置是否对应。

格式检查通过不等于数学正确。`video_check` 的 `content_verified` 始终为 `false`：它不会证明定理、复算所有答案或自动判断字幕是否支持正文。参考答案仍需独立计算与来源核对；格式错误会阻止归档，内容疑点应在讲义中明确标注。

## 环境要求

1. DeepSeek Harness 桌面版，且至少启动过一次（使用默认的按用户安装位置）。
2. Node.js 22.12 或更新版本（YouTube 提取需要 JavaScript 运行时）。
3. FFmpeg，需包含 `ffmpeg` 与 `ffprobe` 并在 `PATH` 中。
4. Python 3.12 由 Harness 自带运行时提供，安装脚本据此创建独立虚拟环境。

## 安装

### 方式一：从源码安装（推荐）

```powershell
git clone https://github.com/lilac1395/dsh-video-lecture-note.git
cd dsh-video-lecture-note
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

可先运行 `powershell -ExecutionPolicy Bypass -File .\install.ps1 -CheckOnly`，只检查宿主、Node.js、FFmpeg 环境，不安装依赖或修改插件。源码安装会按锁文件安装公式渲染器，再重新打包，避免误用旧 TGZ。

脚本会建立 `%USERPROFILE%\.dsh\video-lecture-runtime` 虚拟环境、安装 Python 依赖，并把插件加入 `desktop` profile。安装依赖需要联网，脚本仅在当前进程使用系统代理设置。

安装完成后**完全退出 Harness 再启动**，在新聊天里即可使用。

### 方式二：已准备好 Python 运行时

如果 `%USERPROFILE%\.dsh\video-lecture-runtime\Scripts\python.exe` 已经存在，可以只装插件本体：

```powershell
dsh plugin --profile desktop add github:lilac1395/dsh-video-lecture-note
```

## 使用

直接用自然语言提出需求即可，插件会自己挑工具：

- 把 https://www.bilibili.com/video/BV1ys411472E/?p=2 整理成讲义，归到线性代数
- 把 https://www.youtube.com/watch?v=fNk_zzaMoSs 整理成中文讲义，保留关键术语英文
- 用我提供的本地 MP4 和 SRT 整理讲义：`D:\课程\第一讲.mp4`、`D:\课程\第一讲.srt`
- 继续用同一节课的材料补充例题，不重新下载或转写
- 这节课的字幕更新了，请刷新材料再整理
- 把这份讲义归到“高等数学”，保留我的批注，并给我新版和历史版本入口

字幕或媒体也可以由用户提供本地路径；没有字幕时会提示首次离线识别需要下载模型。平台风控导致抓不到时，讲义流程会说明原因并给出已有的可用部分。

### 工具一览

| 工具 | 作用 |
| --- | --- |
| `video_prepare` | 获取材料：解析链接、抓字幕、下载媒体，无字幕时可再次调用启用离线转写 |
| `video_read` | 按时间顺序分页读取字幕、原话与回看链接 |
| `video_evidence` | 查看指定时间前后十秒的原字幕，供引用含义复查 |
| `video_frames` | 抽取关键画面，返回 OCR 文本、图片路径与对应时间 |
| `video_check` | 检查公式可渲染、插图及链接格式，返回错误与检查范围说明 |
| `video_archive` | 校验并把完整讲义与插图写入本地学习资料库 |

## 工作原理

1. `yt-dlp` 解析链接，优先取平台字幕与元数据。
2. 无字幕时下载音轨，用 `faster-whisper` 在本地转写，按句切片。
3. 对视频轨做场景变化检测抽帧，`RapidOCR` 输出候选文字。
4. 模型按 `LECTURE.md` 的讲义规范撰写，逐段对照字幕与画面。
5. `video_evidence` 提供原字幕供核对；`video_check` 做公式语法渲染和格式检查，`video_archive` 归档并保存检查记录。

长课可把 `video_read` 的 `limit` 调为 200、`max_chars` 调为 16000，仍按 `next` 顺序读完；默认值保持 65 条 / 4500 字符。返回 `read_until` 和 `total` 便于报告读取进度，这不是下载或转写进度。

## 文件位置

| 内容 | 路径 |
| --- | --- |
| 讲义与配图 | Windows 文档目录下的「视频学习资料库」，从「索引.md」进入 |
| 字幕、媒体与 OCR 中间材料 | `%USERPROFILE%\.dsh\video-lecture-runtime\materials` |
| 转写模型 | `%USERPROFILE%\.dsh\video-lecture-runtime\models\small` |
| Python 运行时 | `%USERPROFILE%\.dsh\video-lecture-runtime` |

删除对应的材料目录即可回收空间；已归档讲义有独立的图片副本，不受影响。重新生成过手写修改的讲义时，新内容另存为同目录下带「新版」的文件。

总索引打开最新生成版本，每讲的「版本.md」列出保留版本与原稿。重新指定主题会更新索引分类，磁盘上的原文件夹不移动。每个生成文件旁的「.检查.json」保存检查时间、文件指纹和检查范围；后续手写改动不属于该次检查。

完成材料的缓存位于 `materials`；本地输入根据绝对路径、大小与文件时间识别变更。远程字幕更新或文件内容变化但元数据不变时，用 `refresh=true`。刷新生成新材料目录，不破坏旧任务。删除缓存后会自动重建；缓存清理、整课队列和任务中断续跑尚未提供。

本地媒体回看链接仍依赖原文件绝对路径及阅读器的时间跳转支持。分享讲义或移动视频后，需要重新关联媒体；本版没有宣称课程包可直接迁移。

## 隐私与费用

- 转写与 OCR 在本机运行，插件不把媒体上传给外部转写或 OCR 服务。
- 撰写讲义时，插件把字幕文本与关键帧图片交给当前对话模型处理，具体去向取决于你在 Harness 中配置的模型服务。
- 模型用量按你自己的账号计费，本插件不发送任何遥测。
- 仓库与安装包都不包含 Whisper 模型、Python 依赖、FFmpeg 或 Node.js。

## 目录结构

```text
.
├── index.js            # 插件入口：注册工具与 Skill
├── worker.py           # 工具后端：prepare / read / evidence / frames / check / archive
├── validation.py       # Markdown 数学区域提取与渲染器调用
├── math_check.mjs      # 本地 KaTeX 公式语法渲染检查
├── source.py           # 链接解析、字幕抓取、下载、转写
├── frames.py           # 抽帧与 OCR
├── LECTURE.md          # 讲义写作规范（Skill 内容）
├── cordis.patch.yml    # Cordis 补丁：插入插件条目
├── requirements.txt    # Python 依赖
├── install.ps1         # 安装脚本
└── build_share.py      # 生成 Windows 分享包（ZIP + 校验）
```

## 打包

```powershell
npm ci --ignore-scripts      # 按锁文件安装随包附带的 KaTeX
npm pack                    # 生成包含 KaTeX 的 dsh-video-lecture-note-<version>.tgz
python build_share.py       # 生成 outputs/ 下的 Windows 分享包并校验
```

## 验证与后续计划

在装好 `requirements.txt` 的 Python 环境中运行 `python -m unittest discover -s tests -v`。测试包含真实 KaTeX 渲染、缓存失效与刷新失败恢复、旧版数据库兼容、批注保护及新版索引。

后续阶段和验收条件见 [ROADMAP.md](ROADMAP.md)。本版没有自动修正已经生成的讲义，也没有自动验证数学语义。

## 许可证

[MIT](LICENSE)
