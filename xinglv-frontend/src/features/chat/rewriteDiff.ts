type Segment = { text: string; changed: boolean }

export function diffCharacters(original: string, revised: string): [Segment[], Segment[]] {
  const before = Array.from(original)
  const after = Array.from(revised)
  const left: Segment[] = []
  const right: Segment[] = []
  const append = (segments: Segment[], text: string, changed: boolean) => {
    if (!text) return
    const previous = segments.at(-1)
    if (previous?.changed === changed) previous.text += text
    else segments.push({ text, changed })
  }

  let start = 0
  while (start < before.length && before[start] === after[start]) start++
  let endBefore = before.length
  let endAfter = after.length
  while (endBefore > start && endAfter > start && before[endBefore - 1] === after[endAfter - 1]) {
    endBefore--
    endAfter--
  }
  const prefix = before.slice(0, start).join('')
  append(left, prefix, false)
  append(right, prefix, false)

  const rows = endBefore - start + 1
  const columns = endAfter - start + 1
  // Large, unrelated spans are displayed as replacements to bound render cost.
  if (rows * columns > 1_000_000) {
    append(left, before.slice(start, endBefore).join(''), true)
    append(right, after.slice(start, endAfter).join(''), true)
  } else {
    const lengths = new Uint16Array(rows * columns)
    for (let i = rows - 2; i >= 0; i--) {
      for (let j = columns - 2; j >= 0; j--) {
        const offset = i * columns + j
        lengths[offset] = before[start + i] === after[start + j]
          ? lengths[offset + columns + 1] + 1
          : Math.max(lengths[offset + columns], lengths[offset + 1])
      }
    }
    let i = 0
    let j = 0
    while (i < rows - 1 || j < columns - 1) {
      if (i < rows - 1 && j < columns - 1 && before[start + i] === after[start + j]) {
        append(left, before[start + i++], false)
        append(right, after[start + j++], false)
      } else if (i < rows - 1 && (j === columns - 1 || lengths[(i + 1) * columns + j] >= lengths[i * columns + j + 1])) {
        append(left, before[start + i++], true)
      } else {
        append(right, after[start + j++], true)
      }
    }
  }

  const suffix = before.slice(endBefore).join('')
  append(left, suffix, false)
  append(right, suffix, false)
  return [left, right]
}
