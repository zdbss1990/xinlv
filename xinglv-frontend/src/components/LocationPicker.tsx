import { Button, Input, Modal, Alert } from 'antd'
import { MapPin, Map as MapIcon, CircleDot } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { RegionSelector, cityPath, cityName } from './RegionSelector'
import { apiFetch } from '../lib/api'

export type Point = { lat: number; lng: number }
type Place = { name: string; address: string; point?: Point }
type MapInstance = { centerAndZoom: (p: unknown, zoom: number) => void; addEventListener: (name: string, fn: (e: {point: Point})=>void)=>void; removeEventListener: (name: string, fn: (e: {point: Point})=>void)=>void; clearOverlays: ()=>void; addOverlay: (marker: unknown)=>void; setViewport?: (points:unknown[])=>void; destroy?: ()=>void }
type MapAPI = { Map: new(el: string)=>MapInstance; Point: new(lng:number,lat:number)=>unknown; Marker: new(point:unknown)=>unknown; Polyline: new(points:unknown[], options:unknown)=>unknown }
let mapLoad: Promise<MapAPI> | undefined
export function loadMap(): Promise<MapAPI> {
  const key = import.meta.env.VITE_XINGLV_BAIDU_BROWSER_AK
  if (!key) return Promise.reject(new Error('未配置浏览器地图 AK'))
  const w = window as Window & { BMap?: MapAPI; BMapGL?: MapAPI; xinglvMapReady?: ()=>void }
  if (w.BMap || w.BMapGL) return Promise.resolve((w.BMap || w.BMapGL)!)
  if (!mapLoad) mapLoad = new Promise((resolve,reject)=>{
    const script = document.createElement('script')
    const fail = ()=>{clearTimeout(timer); script.remove(); delete w.xinglvMapReady; mapLoad=undefined; reject(new Error('地图加载失败，请检查浏览器 AK 和域名白名单'))}
    const timer = window.setTimeout(fail, 12000)
    w.xinglvMapReady=()=>{clearTimeout(timer); delete w.xinglvMapReady; const api=w.BMap||w.BMapGL; if(api) resolve(api); else fail()}
    script.onerror=fail
    script.src='https://api.map.baidu.com/api?v=4.0&ak='+encodeURIComponent(key)+'&callback=xinglvMapReady'
    document.head.append(script)
  })
  return mapLoad
}
export function LocationPicker({ label, value, point, city, disabled, onChange }: {label:string;value:string;point?:Point;city:string;disabled:boolean;onChange:(address:string,point?:Point)=>void}) {
  const [open,setOpen]=useState(false)
  const [query,setQuery]=useState('')
  const [region,setRegion]=useState('')
  const [regionCodes,setRegionCodes]=useState<string[]>([])
  const [selected,setSelected]=useState<Place>()
  const [items,setItems]=useState<Place[]>([])
  const [hint,setHint]=useState('')
  const [mapHint,setMapHint]=useState('')
  const [busy,setBusy]=useState(false)
  const map=useRef<MapInstance | undefined>(undefined)
  const api=useRef<MapAPI | undefined>(undefined)
  const container=useRef<HTMLDivElement>(null)
  const request=useRef<AbortController | undefined>(undefined)
  const start=()=>{setQuery(value);const codes=cityPath(value,city);setRegion(cityName(codes));setRegionCodes(codes);setSelected(value?{name:value,address:value,point}:undefined);setOpen(true)}
  const close=()=>{request.current?.abort();setBusy(false);setOpen(false)}
  useEffect(()=>{
    if(!open)return
    setMapHint('')
    let disposed=false
    let click: ((e:{point:Point})=>void)|undefined
    loadMap().then(lib=>{
      if(disposed||!container.current)return
      api.current=lib
      const instance=new lib.Map(container.current.id)
      map.current=instance
      const center=point||{lat:39.915,lng:116.404}
      instance.centerAndZoom(new lib.Point(center.lng,center.lat),point?16:11)
      if(point)instance.addOverlay(new lib.Marker(new lib.Point(point.lng,point.lat)))
      click=({point:p})=>{
        request.current?.abort();const controller=new AbortController();request.current=controller
        setBusy(true);setSelected(undefined);setHint('')
        instance.clearOverlays();instance.addOverlay(new lib.Marker(new lib.Point(p.lng,p.lat)))
        void apiFetch('/api/maps/reverse?'+new URLSearchParams({lat:String(p.lat),lng:String(p.lng)}),{signal:controller.signal}).then(async res=>{
          if(!res.ok)throw Error();const body=await res.json();if(!controller.signal.aborted&&body.address)setSelected({name:body.address,address:body.address,point:p})
        }).catch(()=>{if(!controller.signal.aborted)setHint('地点解析失败，请重新选点或搜索')}).finally(()=>{if(!controller.signal.aborted)setBusy(false)})
      }
      instance.addEventListener('click',click)
    }).catch(e=>{if(!disposed)setMapHint(String(e.message||e))})
    return ()=>{disposed=true;request.current?.abort();if(click)map.current?.removeEventListener('click',click);map.current?.destroy?.();map.current=undefined;api.current=undefined}
  },[open])
  useEffect(()=>{
    if(!open||query.trim().length<2){setItems([]);return}
    const c=new AbortController();const timer=window.setTimeout(async()=>{
      try{const r=await apiFetch('/api/maps/suggestions?'+new URLSearchParams({query:query.trim(),city:region||'全国'}),{signal:c.signal});if(!r.ok)throw Error();const d=await r.json();if(c.signal.aborted)return;setItems(d.items||[]);setHint(d.available?(d.items.length?'':'未找到地点'):'地图服务未配置，可手动填写')}
      catch{if(!c.signal.aborted)setHint('地点查询失败，可手动填写')}
    },550)
    return()=>{window.clearTimeout(timer);c.abort()}
  },[open,query,region])
  function choose(item:Place){request.current?.abort();setBusy(false);setSelected(item);if(item.point&&map.current&&api.current){const p=new api.current.Point(item.point.lng,item.point.lat);map.current.centerAndZoom(p,16);map.current.clearOverlays();map.current.addOverlay(new api.current.Marker(p))}}
  return <><div className="location-field"><Input aria-label={label} value={value} disabled={disabled} placeholder="输入或地图选点" prefix={label==='出发地'?<CircleDot size={14}/>:<MapPin size={14}/>} onChange={e=>onChange(e.target.value.slice(0,200))} allowClear/><Button disabled={disabled} icon={<MapIcon size={14}/>} onClick={start}>地图选点</Button></div>
    <Modal open={open} title={'选择'+label} width={880} onCancel={close} destroyOnHidden footer={<div className="location-footer"><span>{selected?.address||'请选择地点'}</span><Button onClick={close}>取消</Button><Button type="primary" disabled={!selected||busy} onClick={()=>{if(selected)onChange(selected.address||selected.name,selected.point);close()}}>确认地点</Button></div>}>
      {open&&<><div className="location-search"><RegionSelector label="搜索城市" cityOnly value={regionCodes} onChange={(codes,names)=>{setRegionCodes(codes);setRegion(names.at(-1)||'');setItems([])}}/><Input aria-label="搜索地点" value={query} onChange={e=>{setQuery(e.target.value);setSelected(undefined);setItems([]);setHint('')}} placeholder="搜索小区、公司或地铁站" allowClear/></div>
      <div className="location-body"><div className="location-results">{hint&&<Alert type="info" message={hint}/>} {items.map((item,i)=><button type="button" key={i} className={'location-result '+(selected===item?'selected':'')} onClick={()=>choose(item)}><strong>{item.name}</strong><span>{item.address}</span></button>)}{query.trim()&&<Button onClick={()=>choose({name:query,address:query})}>使用手动地址</Button>}</div><div className="location-map-wrap"><div id={'xinglv-map-'+(label==='出发地'?'origin':'destination')} ref={container} className="location-map"/>{mapHint&&<div className="location-map-failure"><Alert type="warning" message={mapHint} description="仍可使用地点搜索或手动地址。"/></div>}</div></div></>}
    </Modal></>
}

export type RouteResult = {minutes:number;distance_m:number;lines:Point[][];origin:string;destination:string;mode:string;limit:number|null;within_limit:boolean|null}
export function RouteCard({result}: {result:RouteResult}) {
  const [open,setOpen]=useState(false);const [error,setError]=useState('')
  const ref=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    if(!open)return
    let disposed=false;let instance:MapInstance|undefined
    setError('')
    loadMap().then(lib=>{
      if(disposed||!ref.current)return
      const points=result.lines.flatMap(line=>line.map(p=>new lib.Point(p.lng,p.lat)))
      if(!points.length){setError('地图服务未返回可绘制路线');return}
      instance=new lib.Map(ref.current.id)
      instance.centerAndZoom(points[0],13)
      for(const line of result.lines)instance.addOverlay(new lib.Polyline(line.map(p=>new lib.Point(p.lng,p.lat)),{strokeColor:'#1954ed',strokeWeight:5,strokeOpacity:.85}))
      instance.setViewport?.(points)
    }).catch(e=>{if(!disposed)setError(e.message)})
    return()=>{disposed=true;instance?.destroy?.()}
  },[open,result])
  return <div className="job-result-card"><strong>通勤结果 · 百度地图</strong><div>{result.origin} → {result.destination}</div><div className="job-result-salary">{result.minutes} 分钟 · {(result.distance_m/1000).toFixed(1)} 公里</div>{result.limit!==null&&<span>{result.within_limit?'符合':'超出'} {result.limit} 分钟通勤上限</span>}<Button disabled={!result.lines.length} onClick={()=>setOpen(true)}>查看详细路线</Button><Modal title="通勤详细路线" open={open} onCancel={()=>setOpen(false)} footer={<Button onClick={()=>setOpen(false)}>关闭</Button>} destroyOnHidden width={850}>{error&&<Alert type="warning" message={error}/>}<div id="xinglv-route-detail" ref={ref} className="location-map"/></Modal></div>
}
