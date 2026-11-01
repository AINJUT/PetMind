"""Build a self-contained local review page from existing labelled test failures."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('--metrics',default='artifacts/mvp-acceptance-20261026/metrics.json')
args=parser.parse_args()
m=json.loads((ROOT/'artifacts/catflw/manifest.json').read_text())
a=json.loads((ROOT/args.metrics).read_text())
if a['dataset_fingerprint']!=m['dataset_fingerprint']:raise ValueError('Review split fingerprint mismatch')
lookup={r['id']:r for r in m['records']}
groups=[('未检出',lambda r:r['candidates']==0,8),('多个候选',lambda r:r['candidates']>1,4),('单框位置错误',lambda r:r['candidates']==1 and r['best_iou']<.5,4),('点位偏差较大',lambda r:r['candidates']==1 and r['best_iou']>=.5 and r.get('auto_nme',0)>.05,4)]
items=[]
for category,predicate,limit in groups:
 for sample in [s for s in a['samples'] if predicate(s)][:limit]:
  row=lookup[sample['id']];path=Path(m['data_root'])/row['image'];raw=path.read_bytes()
  if hashlib.sha256(raw).hexdigest()!=row['sha256']:raise ValueError('Image changed')
  im=Image.open(path).convert('RGB');im.thumbnail((900,900));b=io.BytesIO();im.save(b,format='JPEG',quality=85)
  items.append({'id':row['id'],'category':category,'width':row['width'],'height':row['height'],'sha256':row['sha256'],'original_bbox':row['bbox'],'bbox':row['bbox'].copy(),'candidates':sample['boxes'],'image':'data:image/jpeg;base64,'+base64.b64encode(b.getvalue()).decode(),'reviewed':False})
page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>猫脸框复核</title><style>
body{font:16px system-ui;background:#f4f5ee;color:#284438;max-width:1050px;margin:auto;padding:24px}article{background:white;padding:20px;margin:20px 0;border-radius:16px}svg{display:block;width:100%;height:460px;background:#19251e;touch-action:none}button{padding:12px 20px;background:#386851;color:white;border:0;border-radius:8px;cursor:pointer}header{position:sticky;top:0;background:#f4f5ee;padding:12px;z-index:1}p{line-height:1.7}.handle{fill:white;stroke:#386851}.edit{fill:transparent;stroke:#8fff9a;stroke-width:3;vector-effect:non-scaling-stroke;cursor:move}label{display:block;margin:14px 0}small{color:#647366}@media(max-width:600px){svg{height:330px}}
</style><header><h1>猫脸框复核</h1><p>绿色：数据集已有标注，可拖动调整。红色：模型检测候选。拖动绿框移动，拖动四角缩放。确认后勾选，只导出已复核项目。</p><button id="export">导出已复核的框</button><span id="status" role="status"></span></header><main id="list"></main><script>
const rows=DATA;
const ns='http://www.w3.org/2000/svg';
function elem(name,attrs){const e=document.createElementNS(ns,name);for(const [k,v]of Object.entries(attrs))e.setAttribute(k,v);return e;}
rows.forEach(row=>{
const card=document.createElement('article');const title=document.createElement('h2');title.textContent=row.category+' · '+row.id;card.append(title);
const svg=elem('svg',{viewBox:`0 0 ${row.width} ${row.height}`,'aria-label':row.id+' 猫脸框复核'});svg.append(elem('image',{href:row.image,width:row.width,height:row.height}));
for(const b of row.candidates)svg.append(elem('rect',{x:b[0],y:b[1],width:b[2]-b[0],height:b[3]-b[1],fill:'none',stroke:'#ff5368','stroke-width':2,'vector-effect':'non-scaling-stroke'}));
const rect=elem('rect',{class:'edit'});svg.append(rect);const handles=['nw','ne','se','sw'].map(mode=>{const h=elem('rect',{class:'handle','data-mode':mode});h.style.cursor=mode+'-resize';svg.append(h);return h;});
const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.onchange=()=>row.reviewed=check.checked;label.append(check,document.createTextNode(' 我已复核这张图的猫脸框'));
function draw(){const [l,t,r,b]=row.bbox;for(const [k,v]of Object.entries({x:l,y:t,width:r-l,height:b-t}))rect.setAttribute(k,v);const size=Math.max(row.width,row.height)*.025;[[l,t],[r,t],[r,b],[l,b]].forEach((p,i)=>{for(const [k,v]of Object.entries({x:p[0]-size/2,y:p[1]-size/2,width:size,height:size}))handles[i].setAttribute(k,v);});}
const point=e=>{const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());return [p.x,p.y];};let drag=null;
svg.onpointerdown=e=>{if(e.target!==rect&&!handles.includes(e.target))return;e.preventDefault();svg.setPointerCapture(e.pointerId);drag={id:e.pointerId,p:point(e),box:row.bbox.slice(),reviewed:row.reviewed,mode:e.target.getAttribute('data-mode')||'move'};};
svg.onpointermove=e=>{if(!drag||drag.id!==e.pointerId)return;const p=point(e),dx=p[0]-drag.p[0],dy=p[1]-drag.p[1];let[l,t,r,b]=drag.box;const clamp=(v,a,z)=>Math.max(a,Math.min(z,v));if(drag.mode==='move'){const x=clamp(dx,-l,row.width-r),y=clamp(dy,-t,row.height-b);l+=x;r+=x;t+=y;b+=y;}else{if(drag.mode.includes('w'))l=clamp(l+dx,0,r-8);if(drag.mode.includes('e'))r=clamp(r+dx,l+8,row.width);if(drag.mode.includes('n'))t=clamp(t+dy,0,b-8);if(drag.mode.includes('s'))b=clamp(b+dy,t+8,row.height);}row.bbox=[l,t,r,b].map(Math.round);row.reviewed=false;check.checked=false;draw();};
function end(e){if(!drag||drag.id!==e.pointerId)return;if(e.type==='pointercancel'){row.bbox=drag.box;row.reviewed=drag.reviewed;check.checked=row.reviewed;draw();}drag=null;if(svg.hasPointerCapture(e.pointerId))svg.releasePointerCapture(e.pointerId);}
svg.onpointerup=end;svg.onpointercancel=end;
const reset=document.createElement('button');reset.textContent='恢复数据集原标注';reset.onclick=()=>{row.bbox=row.original_bbox.slice();row.reviewed=false;check.checked=false;draw();};card.append(svg,label,reset);document.getElementById('list').append(card);draw();
});
document.getElementById('export').onclick=()=>{const selected=rows.filter(r=>r.reviewed).map(({image,candidates,reviewed,...r})=>({...r,source:'human_review_of_catflw',reviewed:true}));if(!selected.length){document.getElementById('status').textContent='请先复核并勾选至少一张图片。';return;}const data={schema_version:'petmind.face_box_review.v1',evaluation_partition:'existing_development_test_not_new_holdout',annotations:selected};const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='petmind-face-box-review.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);document.getElementById('status').textContent=`已导出 ${selected.length} 张复核结果。`;};
</script></html>'''
page=page.replace('const rows=DATA;', 'const rows='+json.dumps(items,ensure_ascii=False).replace('<','\\u003c')+';')
(ROOT/'artifacts/face-box-review.html').write_text(page)
print(json.dumps({'review_images':len(items),'output':'artifacts/face-box-review.html'},ensure_ascii=False))
