const supportedFormats = /\.(txt|md|pdf)$/i

export type ResumePageProgress = { completed: number; total: number }

export async function readResume(file: File, onPageProgress: (progress: ResumePageProgress) => void): Promise<string> {
  if (!supportedFormats.test(file.name)) {
    throw new Error('请选择 TXT、Markdown 或 PDF 简历。')
  }

  const body = /\.pdf$/i.test(file.name) ? await readPdf(file, onPageProgress) : await file.text()
  if (!body.trim()) throw new Error('简历内容为空，请选择其他文件。')
  return body
}

async function readPdf(file: File, onPageProgress: (progress: ResumePageProgress) => void): Promise<string> {
  const [{ getDocument, GlobalWorkerOptions }, { default: workerUrl }] = await Promise.all([
    import('pdfjs-dist'),
    import('pdfjs-dist/build/pdf.worker.min.mjs?url'),
  ])
  GlobalWorkerOptions.workerSrc = workerUrl

  const task = getDocument({ data: await file.arrayBuffer() })
  const pages: string[] = []
  try {
    const document = await task.promise
    onPageProgress({ completed: 0, total: document.numPages })
    for (let index = 1; index <= document.numPages; index++) {
      const page = await document.getPage(index)
      const content = await page.getTextContent()
      const text = content.items.map(item => 'str' in item
        ? item.str + (item.hasEOL ? '\n' : '')
        : '').join('').trim()
      if (text) pages.push(text)
      page.cleanup()
      onPageProgress({ completed: index, total: document.numPages })
    }
  } catch (error) {
    if (error instanceof Error && error.name === 'PasswordException') {
      throw new Error('PDF 已加密，请解锁后重新导入。')
    }
    throw new Error('无法读取 PDF，请检查文件，或改用 TXT、Markdown 简历。')
  } finally {
    await task.destroy()
  }

  if (!pages.length) {
    throw new Error('PDF 中没有可提取的文字。请换用有文本层的 PDF，或先将简历正文保存为 TXT。')
  }
  // Some East Asian fonts map ordinary text to Kangxi radical code points.
  return pages.join('\n\n').replace(/[\u2F00-\u2FD5]/g, radical => radical.normalize('NFKC'))
}
