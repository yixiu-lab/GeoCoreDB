import L from 'leaflet'
import base from './wuhan.json'

export const latLng=([lng,lat])=>[lat,lng]
export const coord = row => row.GEOM?.sdo_point || row.GEOM?.SDO_POINT || row.GEOM?.coordinates || row.GEOM?.sdo_ordinates
export function safeText(value) {
  const el=document.createElement('span')
  el.textContent=value
  return el
}

export function basemap(map) {
  const pane=map.createPane('districts')
  pane.style.zIndex=260
  pane.style.pointerEvents='none'
  const renderer=L.canvas({pane:'districts',padding:.4})
  const opts={renderer,interactive:false,pane:'districts'}
  const colors=['#ecf2e8','#f3efe2','#e8f0e9','#e6eeeb','#f6f0df','#ebf2e3']
  const landscape=L.layerGroup()
  let i=0
  L.geoJSON(base.districts,{...opts,style:()=>({...opts,color:'#9fb9ac',weight:1.2,fillColor:colors[i++%colors.length],fillOpacity:1})}).addTo(landscape)
  for(const [color,weight] of [['#d9d9c8',3.4],['#fffefa',2]]){
    L.polyline(base.roads.map(path=>path.map(latLng)),{...opts,color,weight}).addTo(landscape)
  }
  const labels=[[114.31,30.636],[114.255,30.598],[114.207,30.587],[114.216,30.54],[114.322,30.554],[114.408,30.654],[114.383,30.49],[114.151,30.66],[114.08,30.32],[113.99,30.546],[114.32,30.348],[114.37,30.88],[114.79,30.83]]
  labels.forEach((pt,i)=>L.marker(latLng(pt),{interactive:false,keyboard:false,pane:'districts',icon:L.divIcon({className:'area-label',html:base.districts[i].properties.name,iconSize:[80,20]})}).addTo(landscape))
  landscape.addTo(map)
  const streets=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19})
  map.attributionControl.setPrefix(false)
  map.attributionControl.addAttribution('© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · ODbL')
  return {landscape,streets}
}

const colors=['#267858','#dc6837','#7b5abb','#c59419','#bd4576','#288d87']
export function overlay(group,type,data) {
  group.clearLayers()
  if(!data) return
  const line=(pts,color='#ad5832',polygon=false,weight=2)=>{
    if(pts?.length>1) (polygon?L.polygon:L.polyline)(pts.map(latLng),{color,weight,fillOpacity:.15,interactive:false}).addTo(group)
  }
  const dot=(p,color,r=6,fillOpacity=.9)=>{
    if(p) L.circleMarker(latLng(p),{radius:r,color:'#fff',weight:r>10?0:1,fillColor:color,fillOpacity,interactive:false}).addTo(group)
  }
  if(type==='buffer'){
    L.geoJSON(data.geometry,{style:{color:'#1a7359',weight:2,fillOpacity:.1},interactive:false}).addTo(group)
    for(const row of [...data.companies,...data.customers]) dot(coord(row),'#e36a2d')
  } else if(type==='knn'){
    for(const row of data.results) {
      const p=coord({GEOM:row.geom})
      line([data.target,p]);dot(p,'#bd5026',8)
    }
  } else if(type==='hull') data.areas.forEach(a=>line(a.hull_coords,'#126847',true))
  else if(type==='audit') data.violations.forEach(v=>dot(v.customer_coord,'#b53625'))
  else if(type==='voronoi') data.cells.forEach((c,i)=>line(c.polygon,colors[i%6],true,1.5))
  else if(type==='delaunay') data.edges.forEach(pair=>line(pair.map(idx=>data.nodes[idx].coord),'#8559a5',false,1.3))
  else if(type==='path'){
    line(data.dijkstra.path_coords,'#f8af63',false,8)
    line(data.astar.path_coords,'#7b3f2b',false,3)
    data.astar.path_coords.forEach(p=>dot(p,'#bf4524',5))
  } else if(type==='heatmap'){
    for(const p of data.points){
      dot(p.coord,'#ff9231',11+p.weight*19,.13)
      dot(p.coord,'#d33b1c',5+p.weight*10,.22)
    }
  } else {
    data.points.forEach(p=>dot(p.coord,p.label<0?'#a1a59d':colors[p.label%6],4.6))
    data.centers?.forEach(p=>{dot(p,'#192c23',11);dot(p,'#eaff8d',5)})
  }
}
