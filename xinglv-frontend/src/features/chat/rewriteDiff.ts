type Segment = { text: string; changed: boolean }

function diffCore(original: string, revised: string): [Segment[], Segment[]] {
  if (canonical(original) === canonical(revised)) return [[{text:original,changed:false}],[{text:revised,changed:false}]]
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

// Compare non-whitespace characters, then project the change flags onto the exact display text.
export function diffCharacters(original: string, revised: string): [Segment[], Segment[]] {
  const [a,b] = diffCore(canonical(original), canonical(revised))
  const project = (text:string, segments:Segment[]) => {
    const flags = segments.flatMap(segment => Array.from(segment.text, () => segment.changed))
    let i=0
    const out:Segment[]=[]
    for(const c of Array.from(text)){
      const changed = /\s/u.test(c) ? false : Boolean(flags[i++])
      const last=out.at(-1)
      if(last?.changed===changed) last.text+=c
      else out.push({text:c,changed})
    }
    return out
  }
  return [project(original,a),project(revised,b)]
}

const canonical = (text: string) => text.replace(/\s+/gu, '')

// Recognize source layout labels, including PDF vertical-bar decorations.
const logicalLabel = (text:string) => /^(?:[|｜丨I]\s*)?([\p{Script=Han}A-Za-z0-9 _+／/（）()-]{1,30})[：:]/u.exec(text)?.[1]?.trim()
const sentenceEnded = (text:string) => /[。！？.!?；;]$/.test(text.trim())

export function logicalParagraphs<T extends {text:string; list?:string; heading?:boolean}>(items:T[]):T[] {
  const result:T[]=[]
  for(const item of items){
    if(!item.text.trim()) continue
    const previous=result.at(-1)
    const startsUnit=Boolean(item.list || item.heading || logicalLabel(item.text))
    // A visual row can be split inside any labeled paragraph, not just a
    // bullet, and blank extraction slots are not writing boundaries.
    const wrapped=previous && !previous.heading && !sentenceEnded(previous.text) &&
      (previous.list || logicalLabel(previous.text) || previous.text.length>=40 || /[、，；：及与的为]$/.test(previous.text))
    if(!startsUnit && wrapped){
      const join=/[A-Za-z0-9]$/.test(previous.text)&&/^[A-Za-z0-9]/.test(item.text)?' ':''
      result[result.length-1]={...previous,text:previous.text+join+item.text}
    }else result.push(item)
  }
  return result
}

/** A PDF can wrap one prose paragraph into several rows, including blank
 * extraction slots. Merge only when the other side proves exact content
 * equivalence; never merge list items/headings or hide actual text changes. */
function coalesceExactWraps<T extends {text: string; list?: string; heading?: boolean}>(source: T[], target: T[]): T[] {
  const plain = (item:T) => !item.list && !item.heading
  const counts = new Map<string,number>()
  for (const item of target) if (plain(item)) {
    const key=canonical(item.text)
    counts.set(key,(counts.get(key)??0)+1)
  }
  const result:T[]=[]
  for(let i=0;i<source.length;){
    const first=source[i]
    let text=first.text, end=i+1, matched=i+1, merged=text
    if(plain(first) && !counts.has(canonical(text))){
      while(end<source.length && end-i<8 && plain(source[end])){
        const next=source[end++].text
        text+=/[A-Za-z0-9]$/.test(text)&&/^[A-Za-z0-9]/.test(next)?' '+next:next
        if(counts.get(canonical(text))===1){matched=end;merged=text;break}
      }
    }
    result.push(matched>i+1?{...first,text:merged}:first)
    i=matched
  }
  return result
}

/** Stable monotonic paragraph alignment: blank lines never offset later paragraphs. */
export function alignParagraphs<T extends {text: string; list?: string; heading?: boolean}>(before: T[], after: T[]): [T | undefined, T | undefined][] {
  before=logicalParagraphs(before)
  after=logicalParagraphs(after)
  before=coalesceExactWraps(before,after)
  after=coalesceExactWraps(after,before)
  const a = before.map(x => canonical(x.text)), b = after.map(x => canonical(x.text))
  const n = a.length, m = b.length
  const labelsA=before.map(x=>logicalLabel(x.text)), labelsB=after.map(x=>logicalLabel(x.text))
  const countLabels=(labels:(string|undefined)[])=>{
    const counts=new Map<string,number>()
    for(const label of labels) if(label) counts.set(label,(counts.get(label)??0)+1)
    return counts
  }
  const countA=countLabels(labelsA), countB=countLabels(labelsB)
  const match=(i:number,j:number)=>a[i]===b[j] || Boolean(labelsA[i] && labelsA[i]===labelsB[j] &&
    countA.get(labelsA[i]!)===1 && countB.get(labelsB[j]!)===1)
  const exact = new Uint16Array((n+1)*(m+1))
  const at = (i:number,j:number) => i*(m+1)+j
  for (let i=n-1;i>=0;i--) for(let j=m-1;j>=0;j--)
    exact[at(i,j)] = match(i,j) ? exact[at(i+1,j+1)]+1 : Math.max(exact[at(i+1,j)],exact[at(i,j+1)])
  const anchors: [number,number][] = []
  let i=0,j=0
  while(i<n&&j<m){
    if(match(i,j)) {anchors.push([i++,j++]);continue}
    if(exact[at(i+1,j)]>=exact[at(i,j+1)]) i++; else j++
  }
  anchors.push([n,m])
  const out: [T|undefined,T|undefined][]=[]
  let x=0,y=0
  for(const [p,q] of anchors){
    // Pair only the unmatched ranges between unchanged anchors, not global row indices.
    for(let k=0;k<Math.max(p-x,q-y);k++) out.push([x+k<p?before[x+k]:undefined,y+k<q?after[y+k]:undefined])
    if(p<n&&q<m) out.push([before[p],after[q]])
    x=p+1;y=q+1
  }
  return out
}
