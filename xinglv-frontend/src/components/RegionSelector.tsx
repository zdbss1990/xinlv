import { Cascader } from 'antd'
import data from 'china-area-data/data.json'

type Option = { value: string; label: string; children?: Option[] }
const regions = data as Record<string, Record<string, string>>
function children(code: string, depth = 0): Option[] {
  return Object.entries(regions[code] ?? {}).map(([value, label]) => {
    const nested = depth < 2 ? children(value, depth + 1) : []
    return { value, label, ...(nested.length ? { children: nested } : {}) }
  })
}
const options = children('86')
export function cityPath(address:string, fallback:string): string[] {
  for(const province of options){
    if(address.startsWith(province.label)){const city=province.children?.find(item=>address.slice(province.label.length).startsWith(item.label));return city?[province.value,city.value]:[province.value]}
    const city=province.children?.find(item=>address.startsWith(item.label)||address.startsWith(item.label.replace(/市$/,'')))
    if(city)return [province.value,city.value]
  }
  const labels=fallback.split(' / ')
  for(const province of options){
    if(province.label===labels[0]){const city=province.children?.find(item=>item.label===labels[1]);return city?[province.value,city.value]:[province.value]}
  }
  return []
}
export function cityName(codes:string[]):string {const p=options.find(x=>x.value===codes[0]);const name=p?.children?.find(x=>x.value===codes[1])?.label;return !name||['市辖区','县'].includes(name)?p?.label||'':name}

export function regionNames(codes:string[]):string[] {
  let list=options;const names:string[]=[]
  for(const code of codes){const option=list.find(x=>x.value===code);if(!option)break;names.push(option.label);list=option.children||[]}
  return names.filter(name=>!['市辖区','县'].includes(name))
}

export function RegionSelector({ value, disabled, onChange, label='工作地点', cityOnly=false }: { value?: string[]; disabled?: boolean; label?:string;cityOnly?:boolean; onChange: (codes: string[], names: string[]) => void }) {
  return <Cascader aria-label={label} options={cityOnly?options.map(p=>({...p,children:p.children?.map(c=>({...c,children:undefined}))})):options} value={value} disabled={disabled} changeOnSelect showSearch allowClear
    placeholder={cityOnly?"选择省 / 市":"请选择省 / 市 / 区"} onChange={(codes, selected) => onChange(codes ?? [], (selected ?? []).map(item => item.label))}/>
}
