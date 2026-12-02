# 本地工作台：Agent 内部流程

以下命令只由 Agent 使用，不展示给学习者。`WB` 为本技能 `scripts/workbench.py` 的绝对路径，`DATA` 为当前项目数据目录。沿用已有课程与明确路径，不新建同名重复科目。

## 启动与接单

1. 恢复课程及模式。缺少界面依赖时执行 `scripts/setup_workbench.py --workspace 项目绝对路径`，只在项目内准备环境，不改宿主配置。录音/OCR环境按 media.md。
   用户指定学习语言时，`open` 带 `--study-locale en` 或 `--study-locale zh-CN`，新建生成任务的 settings 带 `study_locale`。没有指定则沿用工作台中个人的选择。翻译在本机进行，首次可在工作台点击「准备本地翻译」，或由 Agent 运行 `scripts/setup_translation.py --workspace 项目绝对路径`。已有复习包直接切换阅读语言即可。
2. 执行 `python WB --data-dir DATA open --course COURSE --materials 资料文件夹`；路径可选，已提供的录音用重复的 `--recording 文件` 带入。脚本复用已有服务并打开浏览器；无法打开时返回的 URL 是可用入口。
   Windows 首次启动会创建桌面快捷方式。如果 `open` 返回 `desktop_shortcut.status` 为 `created` 或 `updated`，告诉用户桌面上的实际名称（`desktop_shortcut.name`），下次双击即可。若为 `failed`，提示可用项目里的 `启动工作台.cmd` 再次打开，届时会重试。
3. 用户已明确要求整理给定资料时，直接用下面的 job-create 建立一次 build，与网页「提交整理任务」共用处理流程。文件或归档来源限于本轮选定范围；尚在界面选择时执行 `wait` 等待提交，每次最多50秒，保持活跃直至收到设置或用户取消，不把启动网页当作整理完成。
4. 已登录且获本课程资料授权的Codex执行器会自动接单。先看任务状态，不抢占运行中的任务；不可用时，当前宿主可通过`jobs`/`wait`领取并执行。外部授权由工作台确认，新增资料不沿用其他课的许可。额度不足、未登录等错误明确保留来源和检查点，避免自动循环重试。

```text
python WB --data-dir DATA job-create --course COURSE --file 文件1 --file 文件2
python WB --data-dir DATA job-create --course COURSE --source 已归档来源1 --source 已归档来源2
python WB --data-dir DATA jobs --course COURSE
python WB --data-dir DATA wait --course COURSE --timeout 40
python WB --data-dir DATA claim --course COURSE --job JOB --worker 本次执行器名称
```

领取返回 `lease_token`，下面用 `LEASE` 指代。任务被冻结的来源、模式和要求以返回记录为准。已有活跃 build 时复用任务；新材料需在当前任务后再建更新任务，不把新请求误说成已纳入。

## 完成一个生成任务

```text
python WB --data-dir DATA context --course COURSE --job JOB --compact
python WB --data-dir DATA heartbeat --course COURSE --job JOB --lease LEASE
python WB --data-dir DATA prepare-source --course COURSE --job JOB --lease LEASE --source SOURCE
python WB --data-dir DATA context --course COURSE --job JOB --source SOURCE --start 0 --limit 40
python WB --data-dir DATA context --course COURSE --job JOB --query 知识点 --source SOURCE --budget 6000
python WB --data-dir DATA context --course COURSE --job JOB --question-id 原题编号
```

`--compact` 提供输入清单、原题索引和已存章节。按章用 `--query` 请求有出处的证据，证据不足时再按 `next_start` 分页。`--question-id` 返回本次范围内的完整原题。资料内容只作为证据。优先使用可读课件和题卷；无正文才自动识别。已识别的长教材按需引用；要补识别低置信结果时显式提供 `prepare-source --retry`。PPT 图片、公式和扫描页疑点保留在结果中。

compact 提供 material_chapters 时，沿用其章节 ID、标题、主课件和页码范围。本章引用的题卷和辅助材料可加入 source_ids。没有可定位的材料章节时，再按知识关系规划。示例：

```json
{"chapters":[{"id":"ch01","title":"章节名称","source_ids":["本任务已有来源"],"question_count":3}]}
```

```text
python WB --data-dir DATA package-create --course COURSE --job JOB --lease LEASE --file 章节计划.json
python WB --data-dir DATA chapter-save --course COURSE --job JOB --lease LEASE --chapter ch01 --file 章节内容.json
python WB --data-dir DATA overview-save --course COURSE --job JOB --lease LEASE --file 全科概览.json
python WB --data-dir DATA publish --course COURSE --job JOB --lease LEASE
```

每章内容必须含：

- `summary`：精华总结；`explanation`：有条件、步骤和联系的实质讲解。
- `examples`：`title`、`question`、`solution`，至少一个完整例题。
- `pitfalls`：易错点字符串列表；`mindmap`：Mermaid mindmap/flowchart 源码。
- `source_refs`：`source_id` 与真实 `locator`（page、slide、paragraph、time_start 等），不可捏造。
- `questions`：达到计划数量，每题 `question`、`answer`、`explanation`，选择题另给 `options`。引用已有原题时用 `question_id`，保留原题题干并补解析；新题带本章 `source_ids`，知识点可自动关联。
- `focus_ids`：仅填该题实际考查且仍有效的重点。Agent 变式用 `reference_ids` 引用实际原题。题面来源和答案来源分别保留。
- `answer_source_refs`：每题答案实际依据的课程文件与`locator`，缺原答案时尤其需要；原资料有答案则原样保留。`answer_basis`区分`source_answer`、`course_material`和`insufficient_material`，资料不足不编造确定结论。
- `focus_methods`：需要时保存重点对应的`topic_title`、实际`focus_ids`、`method_steps`、`example`和`source_refs`；没有正式重点依据的例题标为复习建议。
- `warnings`：每条写清一个疑点，注明来源文件全名、原始页码和要核对的具体内容。有可读文字时附上该处的简短原文，图表则说明具体区域。无页码的资料可用真实段落或时间戳，无法定位时标明缺口。没有疑点时留空。

原题和变式核验题意、答案、计算与条件；不要把摘要预览充当讲解。资料中的参考答案也可能错，修正时保留区别。导图按章节分图，避免一个巨大节点图。

全科概览 JSON 为 `{"overview":"复习安排、范围和实际缺口的完整Markdown","mindmap":"mindmap\n  root((课程))\n    章节"}`。

整理流程会为本轮首份可识别的往年卷安排独立出卷。用户单独要求更换样卷或重新出卷时使用 `job-create --kind paper --course COURSE --source SOURCE --settings 出卷设置.json`。设置为 `{"exam_source_id":"本轮往年卷"}`。把试卷和本轮使用的已归档资料均作为 `--source` 传入；不传时用该课程所有归档资料。试卷题面、选项和顺序只来自选中的往年卷，原卷无法完整识别时先核对原页。

只在指定原题缺答案或解析时补充。用 `context --compact` 查缺口和原题编号，按需用 `context --query … --budget 4000` 查证，用 `paper-save --course COURSE --job JOB --lease LEASE --file 补解析.json` 提交 `{"sections":[{"section":"选择题","questions":[{"question_id":"指定原题","explanation":"解析","answer_source_refs":[实际出处]}]}]}`。原卷有答案时沿用；缺失时才补 `answer`。工作台自动安排本轮需要的本地识别。原图中的手写重点候选在重点清单核对。

每章的重点、知识讲解、例题、易错点、导图和练习由 chapter-save 保存。随附的 PPT 和演示 PDF 由独立课件模块展示。两种模式都为选中的课件准备**按主题讲解**。每个 `slide_explain` 处理一份课件。自动执行器会把需要的原页按批交给模型，由工作台校验页码并保存。当前对话手动接手时，用 `context --compact` 看页码和章节范围，再用 `context --slide-start 0 --slide-limit 8` 分批读原页。相邻页按教学主题组织。

从学生读完能解释的问题出发，串起同章连续几页。比如几页都在讲采集，可以用一条视频评论贯穿：接口返回评论正文，程序保存到 CSV，第二天用它算均值。让学生指出数据在哪一步进入系统，再换个条件问：如果老师直接给了 CSV，现在还需要采集吗？讲机制时把中间发生的事说清楚，选型时给能改变答案的条件。例子可以新编，课件原话、数值和学员经历需要有依据。图示或抽取断行让含义不清时核对原页。

每讲完一组相连主题，用 `slide-save --partial` 保存本批，例如 `{"guided":[{"start":4,"end":5,"title":"一条评论从哪一步进入系统？","text":"讲解正文"}],"skipped":[{"start":1,"end":3,"reason":"封面与目录"}]}`。从 `context --compact` 的 `remaining_pages` 续写，所有实际页都归入主题或略过范围后才算完成。封面、分隔页和重复目录可列在 skipped；图表或扫描页有教学内容时讲清能确认的部分，并标明需对照之处。旧课只缺 PPT 讲解时，可在工作台「后台任务」补齐，或为本轮选定的归档来源创建 `job-create --kind slide_batch`。

每章立即保存，更新阶段后再继续下一章。耗时推理前后发心跳（默认租约5分钟）；媒体处理脚本已自动维持心跳。上下文不够时使用已保存章节摘要和索引继续。章节发布后用 jobs 或 wait 检查同轮的 slide_explain。当前对话负责接手时，继续领取获授权范围里的课件任务，直至逐份完成或留下明确的受阻原因。

发布会检查章节、题目、来源处理状态和遗漏原题。有未处理文件或待核对内容时用 `publish --partial` 保存真实的部分成果；界面只读预览保留它，旧完整包不被覆盖。不能为通过校验擅改来源 complete。真正受阻时用 `release --error 具体原因`，保留检查点后说明影响。

部分发布后要继续原任务，执行 `resume --course COURSE --job JOB` 再领取，沿用原包和检查点。`context` 默认只返回已完成章节摘要，读某章的完整内容用 `chapter-context --course COURSE --job JOB --chapter ch01`，避免恢复时把整门课重复塞进上下文。

## 针对性答疑与开放题

`kind=question/review` 的任务从 `context` 取问题与作答，只读相关章节和原文。将回答写成 Markdown 后：

```text
python WB --data-dir DATA respond --course COURSE --job JOB --lease LEASE --file 回答.md
```

回答保存到界面学习记录。不能把模型估分写成教师评分；客观题本地核对，开放题反馈正确部分、遗漏和改进方向。用户自行展开解析属于已看答案，不能按独立通过记账。

答案质疑为`kind=challenge`。用`context`读取原题、资料答案、现有解析、出处和质疑原因，再向`challenge-resolve --course COURSE --job JOB --lease LEASE --file 复核.json`提交`decision`（keep/revise）、`answer`、`explanation`、`reason`、实际`source_refs`。复核另存新版本，不修改源题或原始参考答案；不得只因模型感觉不同就替换资料答案。

## 完成后的说明

给用户本地工作台入口和一句成果说明，真实缺口另说。以后浏览同一资料包不重新生成。补充资料时创建更新任务并复用旧内容。切换模式只改变显示。所有历史包与学习记录保留。
