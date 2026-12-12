import { Button, Input, Modal, Alert } from 'antd'
import { MapPin, Map as MapIcon, CircleDot, Plus, Minus, LocateFixed } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { RegionSelector, cityPath, cityName, regionNames } from './RegionSelector'
import { apiFetch } from '../lib/api'

export type Point = { lat: number; lng: number }
type Place = { name: string; address: string; point?: Point }
type MapInstance = { centerAndZoom: (p: unknown, zoom: number) => void; addEventListener: (name: string, fn: (e: {point: Point})=>void)=>void; removeEventListener: (name: string, fn: (e: {point: Point})=>void)=>void; clearOverlays: ()=>void; addOverlay: (marker: unknown)=>void; setViewport?: (points:unknown[])=>void; zoomIn?:()=>void; zoomOut?:()=>void; destroy?: ()=>void }
type MapAPI = { Map: new(el: string)=>MapInstance; Point: new(lng:number,lat:number)=>unknown; Marker: new(point:unknown)=>unknown; Polyline: new(points:unknown[], options:unknown)=>unknown; Geocoder?: new()=>{getPoint:(address:string,callback:(point:Point|null)=>void,city?:string)=>void} }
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
const mapErrors: Record<string,string> = {
  MAP_NOT_CONFIGURED:'后端地图未配置，请检查 backend/.env',
  MAP_BAIDU_210:'百度地图 IP 白名单校验失败（210）',
  MAP_BAIDU_203:'百度地图 AK 类型不正确（203）',
  MAP_BAIDU_240:'百度地图服务权限未开启（240）',
  MAP_BAIDU_201:'百度地图应用被禁用（201）',
  MAP_BAIDU_200:'百度地图 AK 无效（200）',
  MAP_BAIDU_211:'百度地图 SN 校验失败（211）',
  MAP_BAIDU_3:'百度地图服务鉴权失败（3）',
  MAP_BAIDU_5:'百度地图 AK 无效（5）',
  MAP_QUOTA_LIMIT:'地图调用限额已达上限',
  MAP_BAIDU_302:'百度地图日配额已用完（302）',
  MAP_PROVIDER_TIMEOUT:'地图服务请求超时',
  MAP_PROVIDER_NETWORK:'后端无法连接百度地图',
}
async function mapResponse(res:Response) {
  const body=await res.json()
  if(!res.ok) {
    const detail=typeof body.detail==='string'?body.detail:''
    throw new Error(mapErrors[detail]??(/^MAP_BAIDU_\d+$/.test(detail)?'百度地图返回错误（'+detail.slice(10)+'）':'地图服务暂不可用'))
  }
  return body
}
export function LocationPicker({ label, value, point, city, disabled, onChange }: {label:string;value:string;point?:Point;city:string;disabled:boolean;onChange:(address:string,point?:Point)=>void}) {
  const [open,setOpen]=useState(false)
  const [shown,setShown]=useState(false)
  const [query,setQuery]=useState('')
  const [region,setRegion]=useState('')
  const [regionCodes,setRegionCodes]=useState<string[]>([])
  const [selected,setSelected]=useState<Place>()
  const [items,setItems]=useState<Place[]>([])
  const [hint,setHint]=useState('')
  const [mapHint,setMapHint]=useState('')
  const [mapReady,setMapReady]=useState(false)
  const [regionHint,setRegionHint]=useState('')
  const regionSeq=useRef(0)
  const [busy,setBusy]=useState(false)
  const map=useRef<MapInstance | undefined>(undefined)
  const api=useRef<MapAPI | undefined>(undefined)
  const container=useRef<HTMLDivElement>(null)
  const request=useRef<AbortController | undefined>(undefined)
  const start=()=>{setQuery(value);const codes=cityPath(value,city);setRegion(cityName(codes));setRegionCodes(codes);setSelected(value?{name:value,address:value,point}:undefined);setOpen(true)}
  const close=()=>{regionSeq.current++;request.current?.abort();setBusy(false);setShown(false);setOpen(false)}
  function locateRegion(codes:string[]){
    const lib=api.current, instance=map.current, names=regionNames(codes), seq=++regionSeq.current
    if(!instance||!names.length)return
    setRegionHint('')
    if(!lib?.Geocoder){setRegionHint('地图暂不支持区域定位');return}
    const geocoder=new lib.Geocoder()
    geocoder.getPoint(names.join(''),p=>{if(seq!==regionSeq.current||map.current!==instance)return;if(p)instance.centerAndZoom(new lib.Point(p.lng,p.lat),codes.length>=3?13:codes.length===2||['北京市','天津市','上海市','重庆市'].includes(names[0])?11:8);else setRegionHint('区域定位失败，可搜索具体地点')},cityName(codes)||undefined)
  }
  useEffect(()=>{
    if(!open||!shown)return
    setMapHint('');setMapReady(false);setRegionHint('')
    let disposed=false
    let click: ((e:{point:Point})=>void)|undefined
    loadMap().then(lib=>{
      if(disposed||!container.current)return
      api.current=lib
      const instance=new lib.Map(container.current.id)
      map.current=instance;setMapReady(true)
      const center=point||{lat:39.915,lng:116.404}
      instance.centerAndZoom(new lib.Point(center.lng,center.lat),point?16:11)
      if(point)instance.addOverlay(new lib.Marker(new lib.Point(point.lng,point.lat)))
      else locateRegion(regionCodes)
      click=({point:p})=>{
        regionSeq.current++
        request.current?.abort();const controller=new AbortController();request.current=controller
        setBusy(true);setSelected(undefined);setHint('')
        instance.clearOverlays();instance.addOverlay(new lib.Marker(new lib.Point(p.lng,p.lat)))
        void apiFetch('/api/maps/reverse?'+new URLSearchParams({lat:String(p.lat),lng:String(p.lng)}),{signal:controller.signal}).then(async res=>{
          const body=await mapResponse(res);if(controller.signal.aborted)return;if(!body.address)throw new Error('地图未返回地址');setSelected({name:body.address,address:body.address,point:p})
        }).catch((error)=>{if(!controller.signal.aborted){const coords='地图选点（'+p.lat.toFixed(6)+', '+p.lng.toFixed(6)+'）';setSelected({name:coords,address:coords,point:p});setHint((error instanceof Error?error.message:'地点解析失败')+'；可确认坐标继续通勤查询')}}).finally(()=>{if(!controller.signal.aborted)setBusy(false)})
      }
      instance.addEventListener('click',click)
    }).catch(e=>{if(!disposed)setMapHint(String(e.message||e))})
    return ()=>{disposed=true;regionSeq.current++;request.current?.abort();if(click)map.current?.removeEventListener('click',click);map.current?.destroy?.();map.current=undefined;api.current=undefined}
  },[open,shown])
  useEffect(()=>{
    if(!open||query.trim().length<2){setItems([]);return}
    const c=new AbortController();const timer=window.setTimeout(async()=>{
      try{const r=await apiFetch('/api/maps/suggestions?'+new URLSearchParams({query:query.trim(),city:region||'全国'}),{signal:c.signal});const d=await mapResponse(r);if(c.signal.aborted)return;setItems(d.items||[]);setHint(d.available?(d.items.length?'':'未找到地点'):'地图服务未配置，可手动填写')}
      catch(error){if(!c.signal.aborted)setHint((error instanceof Error?error.message:'地点查询失败')+'；可手动填写')}
    },550)
    return()=>{window.clearTimeout(timer);c.abort()}
  },[open,query,region])
  function choose(item:Place){regionSeq.current++;request.current?.abort();setBusy(false);setSelected(item);if(item.point&&map.current&&api.current){const p=new api.current.Point(item.point.lng,item.point.lat);map.current.centerAndZoom(p,16);map.current.clearOverlays();map.current.addOverlay(new api.current.Marker(p))}}
  return <><div className="location-field"><Input aria-label={label} value={value} disabled={disabled} placeholder="输入或地图选点" prefix={label==='出发地'?<CircleDot size={14}/>:<MapPin size={14}/>} onChange={e=>onChange(e.target.value.slice(0,200))} allowClear/><Button disabled={disabled} icon={<MapIcon size={14}/>} onClick={start}>地图选点</Button></div>
    <Modal open={open} afterOpenChange={setShown} title={'选择'+label} width={880} onCancel={close} destroyOnHidden footer={<div className="location-footer"><span>{selected?.address||'请选择地点'}</span><Button onClick={close}>取消</Button><Button type="primary" disabled={!selected||busy} onClick={()=>{if(selected)onChange(selected.address||selected.name,selected.point);close()}}>确认地点</Button></div>}>
      {open&&<><div className="location-search"><RegionSelector label="搜索城市" value={regionCodes} onChange={(codes)=>{request.current?.abort();setBusy(false);setRegionCodes(codes);setRegion(cityName(codes));setItems([]);setHint('');locateRegion(codes)}}/><Input aria-label="搜索地点" value={query} onChange={e=>{request.current?.abort();setBusy(false);setQuery(e.target.value);setSelected(undefined);setItems([]);setHint('')}} placeholder="搜索小区、公司或地铁站" allowClear/></div>
      <div className="location-body"><div className="location-results">{hint&&<Alert type="info" message={hint}/>} {items.map((item,i)=><button type="button" key={i} className={'location-result '+(selected===item?'selected':'')} onClick={()=>choose(item)}><strong>{item.name}</strong><span>{item.address}</span></button>)}{query.trim()&&<Button onClick={()=>choose({name:query,address:query})}>使用手动地址</Button>}</div><div className="location-map-wrap"><div id={'xinglv-map-'+(label==='出发地'?'origin':'destination')} ref={container} className="location-map"/>{mapReady&&<div className="location-map-tools"><Button aria-label="定位所选区域" title="定位所选区域" disabled={!regionCodes.length} icon={<LocateFixed size={14}/>} onClick={()=>locateRegion(regionCodes)}/><Button aria-label="放大地图" title="放大地图" icon={<Plus size={14}/>} onClick={()=>map.current?.zoomIn?.()}/><Button aria-label="缩小地图" title="缩小地图" icon={<Minus size={14}/>} onClick={()=>map.current?.zoomOut?.()}/></div>}{regionHint&&<div className="location-region-hint">{regionHint}</div>}{mapHint&&<div className="location-map-failure"><Alert type="warning" message={mapHint} description="仍可使用地点搜索或手动地址。"/></div>}</div></div></>}
    </Modal></>
}

export type RouteResult = {minutes:number;distance_m:number;lines:Point[][];origin:string;destination:string;mode:string;limit:number|null;within_limit:boolean|null}
export function RouteCard({result}: {result:RouteResult}) {
  const [open,setOpen]=useState(false)
  const [shown,setShown]=useState(false)
  const [error,setError]=useState('')
  const [loading,setLoading]=useState(false)
  const id=useId()
  const ref=useRef<HTMLDivElement>(null)
  const map=useRef<MapInstance|undefined>(undefined)
  const show=()=>{setError('');setLoading(true);setOpen(true)}
  const close=()=>{setShown(false);setOpen(false)}
  useEffect(()=>{
    if(!open||!shown)return
    let disposed=false;let instance:MapInstance|undefined
    setError('');setLoading(true)
    if(!result.lines.some(line=>line.length>1)){setError('地图服务未返回可绘制路线，仍可查看本次通勤计算结果。');setLoading(false);return}
    loadMap().then(lib=>{
      if(disposed)return
      if(!ref.current)throw new Error('路线地图容器未就绪，请重新打开')
      const points=result.lines.flatMap(line=>line.map(p=>new lib.Point(p.lng,p.lat)))
      instance=new lib.Map(ref.current.id)
      map.current=instance
      instance.centerAndZoom(points[0],13)
      for(const line of result.lines)if(line.length>1)instance.addOverlay(new lib.Polyline(line.map(p=>new lib.Point(p.lng,p.lat)),{strokeColor:'#1954ed',strokeWeight:5,strokeOpacity:.85}))
      instance.addOverlay(new lib.Marker(points[0]))
      instance.addOverlay(new lib.Marker(points[points.length-1]))
      instance.setViewport?.(points)
    }).catch(e=>{if(!disposed)setError(e.message||'路线地图加载失败')}).finally(()=>{if(!disposed)setLoading(false)})
    return()=>{disposed=true;instance?.destroy?.();map.current=undefined}
  },[open,shown,result])
  const mode=({transit:'地铁 / 公交',driving:'驾车',cycling:'骑行'} as Record<string,string>)[result.mode]||result.mode
  return <div className="job-result-card"><strong>通勤结果 · 百度地图</strong><div>{result.origin} → {result.destination}</div><div className="job-result-salary">{result.minutes} 分钟 · {(result.distance_m/1000).toFixed(1)} 公里</div>{result.limit!==null&&<span>{result.within_limit?'符合':'超出'} {result.limit} 分钟通勤上限</span>}<Button onClick={show}>查看详细路线</Button>
    <Modal title="通勤详细路线" open={open} afterOpenChange={setShown} onCancel={close} footer={<Button onClick={close}>关闭</Button>} destroyOnHidden width={850}>
      {open&&<><div className="route-detail-summary" aria-label="本次通勤结果"><strong>{result.minutes} 分钟 · {(result.distance_m/1000).toFixed(1)} 公里</strong><span>{mode}{result.limit!==null?' · '+(result.within_limit?'符合':'超出')+result.limit+' 分钟通勤上限':''}</span><div>出发地：{result.origin}</div><div>目的地：{result.destination}</div></div>
      <div className="location-map-wrap"><div id={'xinglv-route-'+id} ref={ref} className="location-map" />{loading&&<div className="location-map-failure" role="status">正在加载路线地图…</div>}{error&&<div className="location-map-failure"><Alert type="warning" message={error}/></div>}{!loading&&!error&&<div className="location-map-tools"><Button aria-label="放大路线地图" icon={<Plus size={14}/>} onClick={()=>map.current?.zoomIn?.()}/><Button aria-label="缩小路线地图" icon={<Minus size={14}/>} onClick={()=>map.current?.zoomOut?.()}/></div>}</div>
      <p className="muted">数据为地图服务估算；逐段导航、换乘详情尚未接入。</p></>}
    </Modal></div>
}
