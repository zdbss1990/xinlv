# RES-DOC-ENGINE-01 · 简历编辑引擎重新选型

状态：候选验证（不替换生产引擎）。用户反馈 PDF 重排后字体、符号、列表缩进不一致，拒绝继续基于 PDF 绘制坐标打补丁。

## 根因与决策

PDF 是固定版面交付格式，不能假定原文具有可恢复的 Word 段落/列表/分页样式或完整字体。旧实现 PyMuPDF 源页裁剪/重绘能保留未修改矢量内容，但无法确保修改段落的字体、符号、行高、自动分页完全一致。不得继续把 PDF 坐标作为可编辑源结构。

推荐以原生 DOCX（OOXML）作为编辑与版本权威，使用成熟 Writer 排版引擎 LibreOffice，后端已有 documents.convert_docx，复用其独立配置目录、超时与隔离处理。Python-docx 或受控 OOXML 作为编辑接口；禁止用 paragraph.text 重建混合样式段落。PDF.js 只显示由同一版本导出的 PDF。MinerU 用于 PDF 解析、结构与归属辅助，不负责原模板无损编辑；PDF 单独保存原始文件。未来可选 ONLYOFFICE Docs 作为浏览器可视化 Word 编辑器，非本次必须依赖。

## 方案区分

- 原生 DOCX / 行履模板：保留原始段落、命名样式、列表定义、图片、节、页眉页脚；针对明确段落 ID 修改文本；交给 Writer 自动换行分页；生成候选 DOCX+PDF，确认后事务提交版本，导出预览同一 PDF。混合样式修改要有明确范围与样式映射，不能任意清空 runs。
- 仅 PDF：导入为可编辑文档是独立、用户可预览的转换步骤。只有真实内容和视觉门禁通过的高保真转换器才可声明保留原模板；如果无法恢复，保留原版并由用户选择原始 DOCX、明确切换模板、或另行评估商业转换器。不能自动给用户换模板，也不能悄悄回退为坐标重绘。
- 当前生产 PDF 链路保持原状；本轮无生产改造，无新增生产依赖。下一步应先冻结任意 PDF 的高保真承诺，按来源逐步接入原生 DOCX 版本和候选预览。没有通过 PDF 高保真门禁的候选不能作为该场景默认实现。

## 本地实验（2026-12-13）

两个已有私人 PDF 样本 A(2页)、B(3页)，仅本地处理。表中字符覆盖是去空白后字符多重集召回，不代表阅读顺序、事实准确或视觉一致。

| 路径 | A 输出页 / 字符召回 | B 输出页 / 字符召回 | 观察 |
|---|---|---|---|
| MinerU 4.4.6 Standard→DOCX→LibreOffice | 4 / 96.06% | 5 / 94.52% | A 蓝色标题装饰与双列信息明显丢失；不可作为原模板替换 |
| pdf2docx 0.5.13→DOCX→LibreOffice | 4 / 86.98% | 4 / 99.09% | A 分栏错位、列表漂移、文字缺失；Artifex 已停止主动维护 |
| Aspose.PDF 26.11.0 EnhancedFlow | 未成功 | 未运行 | 免费本地评估，系统缺 libssl 兼容库，隔离尝试后又缺 libgdiplus；未购买许可证，不能评价其实际保真度 |
| 原生 DOCX→精确 run 更新→LibreOffice | 合成 fixture 1→2 页 | 不适用 | 原标题、邻接列表的 OOXML/渲染字体字号颜色保持一致，正文完整回读，自动分页通过 |

本地实验入口（需要本机 LibreOffice 与 Python python-docx；不安装到普通业务依赖）：
```bash
cd backend
python eval/document_engine_lab.py
python eval/document_engine_lab.py --compare /private/source.pdf /private/rendered.pdf
```

实际视觉比较只保留匿名指标；原文、转换产物、截图不入 Git、不上传第三方。没有调用 DeepSeek。

## 后续正式接入验收门禁

1. 导入：原始 DOCX 与渲染版的标题、列表、图片、页眉页脚、页边距、一/双栏与字体缺失记录；PDF importer 要人工标注内容完整性和样式保真。
2. 编辑：稳定段落 ID + 文档版本；只修改精确绑定的源段落，保留原有样式及未选范围；同义不换模板。
3. 排版：自动换行、列表缩进、字体匹配与嵌入、分页连续；真实用户版式多轮修改；禁止错字形、丢图、文字重叠；选区基于当前版本重新映射。
4. 交付：候选文档与预览绑定同一版本，确认后原子写入，撤销恢复上一份原生文档/导出版本；原始 PDF 永久独立于候选。
5. 中文、英文、双栏、文本框、表格、混合行内样式、跨页、扫描件、字体缺失、多账号权限回归。未达到门禁不切换生产默认。

参考：LibreOffice Writer 样式 https://help.libreoffice.org/latest/en-US/text/swriter/01/05130000.html ；MinerU 输出 https://opendatalab.github.io/MinerU/reference/output_files/ ；pdf2docx 项目状态 https://github.com/ArtifexSoftware/pdf2docx ；Aspose EnhancedFlow https://docs.aspose.com/pdf/python-net/convert-pdf-to-word/ ；ONLYOFFICE https://api.onlyoffice.com/docs/docs-api/get-started/how-it-works/converting-and-downloading-file 。
