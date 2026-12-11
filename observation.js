/* PetMind observation page. Helpers are also exported for Node contract tests. */
(function (global) {
  'use strict';
  const ACTIONS = [
    ['ear', '耳朵位置'], ['eye', '眼眶收紧'], ['muzzle', '口鼻张力'],
    ['whisker', '胡须变化'], ['head', '头部位置']
  ];
  // CatFLW's original index order; these groups are display aids, not FGS scores.
  function landmarkRegion(index) {
    if (index >= 22 && index <= 31) return 'ear';
    if (index === 1 || (index >= 3 && index <= 11) || (index >= 36 && index <= 41)) return 'eye';
    return 'muzzle';
  }
  const REGION_COLORS = {ear:'#83caff',eye:'#ffe07d',muzzle:'#7effd0'};
  const MAX_BYTES = 8 * 1024 * 1024;
  const PAIN_STORE_KEY = 'petmind.pain.observations.v1';
  const STORE_KEY = 'petmind.observations.v1';

  function normalizeDragBox(start, end, width, height) {
    const clamp = (value, limit) => Math.round(Math.max(0, Math.min(limit, value)));
    return [clamp(Math.min(start[0], end[0]), width), clamp(Math.min(start[1], end[1]), height),
      clamp(Math.max(start[0], end[0]), width), clamp(Math.max(start[1], end[1]), height)];
  }

  function validateBox(values, width, height) {
    if (!Array.isArray(values) || values.length !== 4 || values.some(value => value === '' || value == null)) {
      throw new Error('请先在照片上拖动框选猫脸。');
    }
    const box = values.map(Number);
    if (box.some(value => !Number.isFinite(value)) || box[0] < 0 || box[1] < 0 ||
        box[2] > width || box[3] > height || box[2] <= box[0] || box[3] <= box[1]) {
      throw new Error('猫脸框须位于照片内，右下角坐标须大于左上角坐标。');
    }
    return box;
  }

  function buildAssessment(values, reasons, catId, raterId) {
    const cat_id = String(catId || '').trim();
    const rater_id = String(raterId || '').trim();
    if (!cat_id || !rater_id) throw new Error('请填写猫咪编号和观察者编号。');
    const scores = {};
    const cleanReasons = {};
    for (const [key, label] of ACTIONS) {
      const value = values[key];
      if (value === 'unscorable') {
        const reason = String(reasons[key] || '').trim();
        if (!reason) throw new Error(`请填写「${label}」无法评分的原因。`);
        scores[key] = null;
        cleanReasons[key] = reason;
      } else if (['0', '1', '2'].includes(value)) {
        scores[key] = Number(value);
      } else {
        throw new Error(`请选择「${label}」的评分或无法评分。`);
      }
    }
    return { scores, reasons: cleanReasons, cat_id, rater_id };
  }

  function createRevisionGate() {
    let revision = 0;
    return { current: () => revision, advance: () => ++revision, isCurrent: token => token === revision };
  }

  function makeRecord({ file, width, height, bbox, landmarks, input, assessment, createdAt, imageId }) {
    return JSON.parse(JSON.stringify({
      schema_version: 1, created_at: createdAt || new Date().toISOString(),
      cat_id: input.cat_id, rater_id: input.rater_id,
      image: { name: file.name, size_bytes: file.size, type: file.type, width, height, sha256: imageId || null },
      bbox: bbox || null, landmark_prediction: landmarks || null,
      automatic_pain_assessment: { status: 'awaiting_labels', scores: null },
      manual_assessment: { ...assessment, reasons: input.reasons }
    }));
  }

  function makeExport(record) {
    const annotations = [];
    const points = record.landmark_prediction;
    if (record.image?.sha256 && record.bbox && points?.landmarks?.length === 48 && record.manual_assessment?.scores) {
      const action_units = {};
      for (const [key] of ACTIONS) action_units[key] = {score:record.manual_assessment.scores[key], reason:record.manual_assessment.reasons?.[key] || ''};
      annotations.push({schema_version:'petmind.fgs.annotation.v1',cat_id:record.cat_id,rater_id:record.rater_id,
        image_id:record.image.sha256,bbox:record.bbox,keypoints:points.landmarks,keypoint_source:'model',
        model_version:points.model_version,action_units,metadata:{created_at:record.created_at,image:record.image}});
    }
    return JSON.parse(JSON.stringify({schema_version:1,annotations,observations:[record]}));
  }

  function validateImageFile(file) {
    if (!file || !['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      throw new Error('请选择 JPEG、PNG 或 WebP 图片。');
    }
    if (!file.size || file.size > MAX_BYTES) throw new Error('图片须大于 0 字节且不超过 8 MB。');
  }

  function makeVisionExport(result, imageId, filename) {
    if (!result || result.source !== 'deepseek_api' || result.image_sha256 !== imageId ||
        typeof result.analysis !== 'string' || !result.analysis.trim()) throw new Error('识别结果与当前照片不匹配。');
    return JSON.parse(JSON.stringify({schema_version:'petmind.vision.v1',image_sha256:imageId,
      filename,exported_at:new Date().toISOString(),result}));
  }
  function boxHandles(b) {
    const [l,t,r,d]=b,x=(l+r)/2,y=(t+d)/2;
    return {nw:[l,t],n:[x,t],ne:[r,t],e:[r,y],se:[r,d],s:[x,d],sw:[l,d],w:[l,y]};
  }
  function hitFaceBox(box,p,tolerance) {
    if(!box) return 'draw';
    for(const [mode,q] of Object.entries(boxHandles(box))) if(Math.abs(p[0]-q[0])<=tolerance && Math.abs(p[1]-q[1])<=tolerance) return mode;
    const [l,t,r,b]=box;
    if(p[1]>=t && p[1]<=b){if(Math.abs(p[0]-l)<=tolerance)return 'w';if(Math.abs(p[0]-r)<=tolerance)return 'e';}
    if(p[0]>=l && p[0]<=r){if(Math.abs(p[1]-t)<=tolerance)return 'n';if(Math.abs(p[1]-b)<=tolerance)return 's';}
    return p[0]>=l && p[0]<=r && p[1]>=t && p[1]<=b?'move':'draw';
  }
  function editFaceBox(box,mode,start,point,width,height) {
    if(mode==='draw') return normalizeDragBox(start,point,width,height);
    let [l,t,r,b]=box;const dx=point[0]-start[0],dy=point[1]-start[1];
    const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
    if(mode==='move') {const x=clamp(dx,-l,width-r),y=clamp(dy,-t,height-b);return [l+x,t+y,r+x,b+y].map(Math.round);}
    const minX=Math.min(8,r-l),minY=Math.min(8,b-t);
    if(mode.includes('w'))l=clamp(l+dx,0,r-minX);
    if(mode.includes('e'))r=clamp(r+dx,l+minX,width);
    if(mode.includes('n'))t=clamp(t+dy,0,b-minY);
    if(mode.includes('s'))b=clamp(b+dy,t+minY,height);
    return [l,t,r,b].map(Math.round);
  }
  function makePainRecord(result,file,imageId) {
    makeVisionExport(result,imageId,file.name);
    if (result.schema_version!=='petmind.pain.v1' || !result.pain_estimate ||
        result.pain_estimate.source!=='model_unvalidated' || result.clinical_validation!==false ||
        !['estimated','unable'].includes(result.pain_estimate.status)) throw new Error('痛苦程度观察返回格式不正确。');
    return JSON.parse(JSON.stringify({schema_version:'petmind.pain_record.v1',created_at:new Date().toISOString(),
      image:{name:file.name,sha256:imageId},result}));
  }
  function importPainRecord(data) {
    const isRecord=data?.schema_version==='petmind.pain_record.v1';
    if(!isRecord && data?.schema_version!=='petmind.vision.v1') throw new Error('请选择模型观察导出的 JSON 文件。');
    const imageId=isRecord?data.image?.sha256:data.image_sha256;
    const filename=isRecord?data.image?.name:data.filename;
    if(typeof filename!=='string' || !filename.trim() || typeof imageId!=='string' || !imageId) throw new Error('缺少照片标识。');
    const record=makePainRecord(data.result,{name:filename},imageId),pain=record.result.pain_estimate;
    if(typeof pain.summary!=='string') throw new Error('缺少观察摘要。');
    for(const [key] of ACTIONS) {
      const unit=pain.action_units?.[key];
      if(!unit || ![0,1,2,null].includes(unit.score) || typeof unit.evidence!=='string') throw new Error('评分或证据格式不正确。');
    }
    for(const key of ['unable_reasons','quality_issues','limitations']) {
      if(pain[key]!==undefined && (!Array.isArray(pain[key]) || pain[key].some(v=>typeof v!=='string'))) throw new Error('观察限制格式不正确。');
    }
    const scores=ACTIONS.map(([key])=>pain.action_units[key].score).filter(v=>v!==null);
    if(pain.status==='estimated' && (scores.length<4 || pain.scorable_count!==scores.length ||
      pain.total!==scores.reduce((a,b)=>a+b,0) || pain.max_score!==scores.length*2 ||
      pain.ratio!==pain.total/pain.max_score)) throw new Error('汇总分数与逐项评分不一致。');
    const savedAt=isRecord?data.created_at:data.result.created_at;
    if(typeof savedAt==='string' && Number.isFinite(Date.parse(savedAt))) record.created_at=savedAt;
    return record;
  }
  function savePainHistory(records, record) {
    const requestId = record.result?.request_id;
    const remaining = requestId ? records.filter(row =>
      row.result?.request_id !== requestId || row.image?.sha256 !== record.image?.sha256) : records;
    return [record, ...remaining].slice(0, 50);
  }
  function removePainHistory(records, index) {
    if (!Number.isInteger(index) || index < 0 || index >= records.length) throw new Error('记录已变更，请刷新后重试。');
    return records.filter((_, i) => i !== index);
  }
  function visionErrorMessage(error) {
    if(error?.name==="TypeError" && /fetch|network|load failed/i.test(error.message||"")) return "无法连接本机观察服务（127.0.0.1:5174）。请启动本机服务并刷新状态后再试；连接中断不代表服务商未收到照片，请勿连续点击重试。";
    return error?.message || "请求失败，请检查本机服务状态。";
  }
  const helpers = { visionErrorMessage, importPainRecord, savePainHistory, removePainHistory, makePainRecord, editFaceBox, hitFaceBox, makeVisionExport, landmarkRegion, normalizeDragBox, validateBox, buildAssessment, createRevisionGate, makeRecord, validateImageFile, makeExport };
  if (typeof module !== 'undefined' && module.exports) module.exports = helpers;
  if (typeof document === 'undefined') return;

  const $ = id => document.getElementById(id);
  const state = { file: null, image: null, bbox: null, prediction: null, assessment: null,
    assessmentInput: null, ready: false, busy: false, scoring: false, records: [], imageId:null, boxKind:null };
  const imageGate = createRevisionGate();
  const boxGate = createRevisionGate();
  const scoreGate = createRevisionGate();
  let visionController = null;
  let visionResult = null;
  let candidates = [];
  let landmarkController = null;
  let scoreController = null;
  let imageURL = null;
  let drag = null;
  let activePointer = null;
  const canvas = $('photo-canvas');
  const ctx = canvas.getContext('2d');

  function announce(text, error = false) {
    $('feedback').textContent = text;
    $('feedback').classList.toggle('error', error);
  }
  function updateButtons() {
    $('analyze').disabled = !state.image || state.busy || !state.ready || !$('upload-consent').checked;
    $('assess').disabled = !state.image || state.scoring;
    $('save-record').disabled = !state.assessment || state.scoring;
    $('export-record').disabled = !state.assessment || state.scoring;
    $('clear-box').disabled = !state.image;
    $('whole-image').disabled = !state.image;
    $('analyze').textContent = state.busy ? '正在定位…' : (state.bbox && state.boxKind!=='preset' ? '按当前框定位 48 点' : '自动框选并定位 48 点');
    $('assess').textContent = state.scoring ? '正在汇总…' : '汇总人工观察';
  }
  function clearAssessment() {
    const hadAssessment = Boolean(state.assessment);
    scoreGate.advance();
    if (scoreController) scoreController.abort();
    state.scoring = false;
    state.assessment = null;
    state.assessmentInput = null;
    $('manual-result').hidden = true;
    updateButtons();
    if (hadAssessment) announce('观察内容已修改，请重新汇总。');
  }
  function clearPrediction() {
    candidates=[];
    $('face-candidates').replaceChildren();
    boxGate.advance();
    if (landmarkController) landmarkController.abort();
    state.busy = false;
    state.prediction = null;
    $('landmark-result').hidden = true;
    updateButtons();
  }

  function renderPhoto() {
    if (!state.image) return;
    renderDetail();
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(state.image, 0, 0, canvas.width, canvas.height);
    const sx = canvas.width / state.image.naturalWidth;
    const sy = canvas.height / state.image.naturalHeight;
    const auxiliaryOpen=$('auxiliary-tools').open;
    (auxiliaryOpen?candidates:[]).forEach((box,i)=>{
      ctx.strokeStyle='#ffe07d';ctx.lineWidth=3;
      ctx.strokeRect(box[0]*sx,box[1]*sy,(box[2]-box[0])*sx,(box[3]-box[1])*sy);
      ctx.fillStyle='#142820';ctx.fillRect(box[0]*sx,box[1]*sy,70,24);
      ctx.fillStyle='white';ctx.font='16px system-ui';ctx.fillText(`候选 ${i+1}`,box[0]*sx+4,box[1]*sy+18);
    });
    if (state.bbox && auxiliaryOpen) {
      const [x1, y1, x2, y2] = state.bbox;
      ctx.fillStyle = '#14282058';
      ctx.beginPath();
      ctx.rect(0, 0, canvas.width, canvas.height);
      ctx.rect(x1 * sx, y1 * sy, (x2 - x1) * sx, (y2 - y1) * sy);
      ctx.fill('evenodd');
      ctx.strokeStyle = '#e8ffae';
      ctx.lineWidth = 3;
      ctx.strokeRect(x1 * sx, y1 * sy, (x2 - x1) * sx, (y2 - y1) * sy);
      const handleSize=12*canvas.width/Math.max(1,canvas.getBoundingClientRect().width);
      for(const [x,y] of Object.values(boxHandles(state.bbox))) {
        ctx.fillStyle='white';ctx.fillRect(x*sx-handleSize/2,y*sy-handleSize/2,handleSize,handleSize);
        ctx.strokeStyle='#386851';ctx.lineWidth=2;ctx.strokeRect(x*sx-handleSize/2,y*sy-handleSize/2,handleSize,handleSize);
      }
    }
    if (auxiliaryOpen && state.prediction && $('show-points').checked) {
      state.prediction.landmarks.forEach(([x, y], i) => {
        if ($('region-select').value !== 'all' && $('region-select').value !== landmarkRegion(i)) return;
        ctx.beginPath();
        ctx.arc(x * sx, y * sy, 3.8, 0, Math.PI * 2);
        ctx.fillStyle = REGION_COLORS[landmarkRegion(i)];
        ctx.fill();
        ctx.strokeStyle = '#203c29';
        ctx.lineWidth = 1.5;
        ctx.stroke();
        if ($('show-labels').checked) {
          ctx.font = '12px system-ui';
          ctx.lineWidth = 3;
          ctx.strokeText(String(i + 1), x * sx + 6, y * sy - 5);
          ctx.fillText(String(i + 1), x * sx + 6, y * sy - 5);
        }
      });
    }
  }
  function renderDetail() {
    if (!state.prediction || !state.image) return;
    let [x1,y1,x2,y2] = state.prediction.crop_bbox;
    const region=$('region-select').value;
    if (region !== 'all') {
      const points=state.prediction.landmarks.filter((point,i)=>landmarkRegion(i)===region);
      const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
      const margin=Math.max(20, (x2-x1)*.1);
      const left=Math.max(x1,Math.min(...xs)-margin), top=Math.max(y1,Math.min(...ys)-margin);
      const right=Math.min(x2,Math.max(...xs)+margin),bottom=Math.min(y2,Math.max(...ys)+margin);
      if(right>left && bottom>top) [x1,y1,x2,y2]=[left,top,right,bottom];
    }
    const width=x2-x1, height=y2-y1;
    for (const id of ['face-original','face-detail']) {
      const panel=$(id); panel.width=640; panel.height=Math.round(640*height/width);
      const context=panel.getContext('2d');
      context.drawImage(state.image,x1,y1,width,height,0,0,panel.width,panel.height);
      if (id==='face-detail' && $('show-points').checked) {
        state.prediction.landmarks.forEach(([x,y],i)=>{
          if (region !== 'all' && region !== landmarkRegion(i)) return;
          const px=(x-x1)*640/width, py=(y-y1)*640/width;
          context.beginPath();context.arc(px,py,3,0,Math.PI*2);
          context.fillStyle=REGION_COLORS[landmarkRegion(i)];context.fill();context.strokeStyle='#142820';context.lineWidth=1;context.stroke();
          if ($('show-labels').checked) {
            context.font='bold 13px system-ui';context.lineWidth=3;context.strokeText(String(i+1),px+5,py-5);
            context.fillStyle='white';context.fillText(String(i+1),px+5,py-5);
          }
        });
      }
    }
  }
  function syncBoxSummary() {
    $('bbox-summary').textContent=state.bbox ? (state.boxKind==='preset'?'预设调整框（尚未识别）：可直接拖动，也可点击自动检测。':'拖动框内移动位置，拖动白色手柄或边缘调整范围。') : '在照片上拖动画出猫脸框，或点击重新自动检测。';
  }
  function pointFromEvent(event) {
    const rect = canvas.getBoundingClientRect();
    return [(event.clientX - rect.left) / rect.width * state.image.naturalWidth,
      (event.clientY - rect.top) / rect.height * state.image.naturalHeight];
  }
  function setBox(box) {
    clearPrediction();
    state.bbox = box;
    state.boxKind='manual';
    syncBoxSummary();
    renderPhoto();
    updateButtons();
  }
  $('auxiliary-tools').addEventListener('toggle',renderPhoto);
  canvas.addEventListener('pointerdown', event => {
    if (!state.image || !$('auxiliary-tools').open || event.button !== 0 || activePointer !== null) return;
    event.preventDefault();activePointer=event.pointerId;canvas.setPointerCapture(event.pointerId);
    const point=pointFromEvent(event),tolerance=(event.pointerType==='touch'?22:12)*state.image.naturalWidth/canvas.getBoundingClientRect().width;
    drag={start:point,box:state.bbox?.slice(),kind:state.boxKind,mode:hitFaceBox(state.bbox,point,tolerance)};
    clearPrediction();
  });
  canvas.addEventListener('pointermove', event => {
    if(!state.image)return;
    if(!$('auxiliary-tools').open){canvas.style.cursor='default';return;}
    const point=pointFromEvent(event);
    if (!drag || event.pointerId !== activePointer) {
      const mode=hitFaceBox(state.bbox,point,12*state.image.naturalWidth/canvas.getBoundingClientRect().width);
      canvas.style.cursor=mode==='draw'?'crosshair':mode==='move'?'move':`${mode}-resize`;return;
    }
    state.bbox=editFaceBox(drag.box,drag.mode,drag.start,point,state.image.naturalWidth,state.image.naturalHeight);
    state.boxKind='manual';syncBoxSummary();renderPhoto();
  });
  function endDrag(event) {
    if(event.pointerId!==activePointer || !drag)return;
    if(event.type==='pointercancel') {state.bbox=drag.box;state.boxKind=drag.kind;}
    else {
      const point=pointFromEvent(event);
      if(Math.abs(point[0]-drag.start[0])+Math.abs(point[1]-drag.start[1])>1){
        const box=editFaceBox(drag.box,drag.mode,drag.start,point,state.image.naturalWidth,state.image.naturalHeight);
        state.bbox=box[2]-box[0]>=Math.min(8,state.image.naturalWidth) && box[3]-box[1]>=Math.min(8,state.image.naturalHeight)?box:drag.box;
        state.boxKind='manual';
      }
    }
    drag=null;activePointer=null;if(canvas.hasPointerCapture(event.pointerId))canvas.releasePointerCapture(event.pointerId);
    syncBoxSummary();renderPhoto();updateButtons();
  }
  canvas.addEventListener('pointerup',endDrag);
  canvas.addEventListener('pointercancel',endDrag);

  $('photo-file').addEventListener('change', async event => {
    const file = event.target.files[0];
    if (!file) return;
    const revision = imageGate.advance();
    cancelVision();
    visionResult=null;
    $('deepseek-export').disabled=true;
    $('pain-save').disabled=true;$('pain-result').hidden=true;
    $('deepseek-consent').checked=false;
    $('deepseek-output').textContent='';
    $('deepseek-status').textContent='';
    clearPrediction();
    clearAssessment();
    state.image = null;
    state.file = null;
    state.imageId = null;
    $('upload-consent').checked = false;
    state.bbox = null;
    drag = null;
    activePointer = null;
    $('score-form').reset();
    ACTIONS.forEach(([key]) => { $(`reason-wrap-${key}`).hidden = true; $(`reason-${key}`).required = false; });
    $('photo-placeholder').hidden = false;
    $('photo-editor').hidden = true;
    $('photo-metadata').textContent = 'JPEG / PNG / WebP · 最大 8 MB';
    syncBoxSummary();
    updateButtons();
    if (imageURL) URL.revokeObjectURL(imageURL);
    imageURL = null;
    try {
      validateImageFile(file);
      const url = URL.createObjectURL(file);
      imageURL = url;
      const img = new Image();
      img.src = url;
      await img.decode();
      if (!imageGate.isCurrent(revision)) return;
      if (!img.naturalWidth || !img.naturalHeight || img.naturalWidth * img.naturalHeight > 25000000) {
        throw new Error('照片尺寸过大，请缩小到 2500 万像素以内后重试。');
      }
      const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
      if (!imageGate.isCurrent(revision)) return;
      state.imageId = Array.from(new Uint8Array(digest)).map(value=>value.toString(16).padStart(2,'0')).join('');
      state.file = file;
      state.image = img;
      const scale = Math.min(1, 1400 / Math.max(img.naturalWidth, img.naturalHeight));
      canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
      $('photo-placeholder').hidden = true;
      $('photo-editor').hidden = false;
      $('photo-metadata').textContent = `${file.name} · ${img.naturalWidth} × ${img.naturalHeight} 像素`;
      state.bbox=normalizeDragBox([img.naturalWidth*.15,img.naturalHeight*.15],[img.naturalWidth*.85,img.naturalHeight*.85],img.naturalWidth,img.naturalHeight);
      state.boxKind='preset';syncBoxSummary();
      renderPhoto();
      announce('照片已载入。可评估面部疼痛表现，或展开辅助工具调整猫脸框。');
    } catch (error) {
      if (imageGate.isCurrent(revision)) announce(error.message || '无法解码图片，请更换图片。', true);
    }
    updateButtons();
  });
  $('redetect').addEventListener('click',()=>{ setBox(null); $('analyze').click(); });
  $('clear-box').addEventListener('click', () => setBox(null));
  $('whole-image').addEventListener('click', () => setBox([0, 0, state.image.naturalWidth, state.image.naturalHeight]));
  $('region-select').addEventListener('change', renderPhoto);
  $('show-points').addEventListener('change', renderPhoto);
  $('show-labels').addEventListener('change', renderPhoto);
  $('upload-consent').addEventListener('change', updateButtons);

  async function parseResponse(response) {
    const data = await response.json().catch(() => null);
    if (!response.ok) throw new Error(data && typeof data.detail === 'string' ? data.detail : `请求失败（${response.status}），请检查本机服务。`);
    if (!data) throw new Error('服务返回了无法识别的数据，请稍后重试。');
    return data;
  }
  $('analyze').addEventListener('click', async () => {
    if (!state.image || state.busy || !$('upload-consent').checked) return;
    const imageToken = imageGate.current();
    const boxToken = boxGate.advance();
    if (landmarkController) landmarkController.abort();
    landmarkController = new AbortController();
    state.busy = true;
    state.prediction = null;
    $('landmark-result').hidden = true;
    renderPhoto();
    updateButtons();
    const form = new FormData();
    form.append('image', state.file);
    if (state.bbox && state.boxKind!=='preset') form.append('bbox', JSON.stringify(state.bbox));
    announce('正在通过本机模型定位猫脸关键点…');
    try {
      const data = await parseResponse(await fetch('/api/landmarks', { method: 'POST', body: form, signal: landmarkController.signal }));
      if (!imageGate.isCurrent(imageToken) || !boxGate.isCurrent(boxToken)) return;
      if (data.status === 'selection_required') {
        if (!Array.isArray(data.candidates) || !data.candidates.length) throw new Error('候选猫脸数据无效。');
        state.bbox=null;state.boxKind=null;syncBoxSummary();
        candidates=data.candidates.map(box=>validateBox(box,state.image.naturalWidth,state.image.naturalHeight));
        $('face-candidates').replaceChildren();
        candidates.forEach((box,i)=>{
          const button=document.createElement('button');button.className='secondary';button.textContent=`选择候选猫脸 ${i+1}`;
          button.addEventListener('click',()=>{setBox(box);announce('已选择候选框，请核对范围后点击定位。');});
          $('face-candidates').append(button);
        });
        renderPhoto();announce(data.message || '请选择候选猫脸。');
        $('face-candidates').scrollIntoView({block:'center'});
        return;
      }
      if (data.status !== 'ok' || !Array.isArray(data.landmarks) || data.landmarks.length !== 48 ||
        data.landmarks.some(point => !Array.isArray(point) || point.length !== 2 || !point.every(Number.isFinite))) {
        throw new Error('模型返回的关键点格式不完整，未展示结果。');
      }
      state.prediction = data;
      state.bbox = data.bbox;state.boxKind=data.bbox_source;
      syncBoxSummary();
      $('landmark-result').hidden = false;
      $('box-source').textContent = data.bbox_source === 'automatic' ? '猫脸框：自动检测，请核对是否包含耳朵与下巴。' : '猫脸框：手工指定。';
      $('model-version').textContent = data.model_version || '版本未提供';
      renderPhoto();
      $('landmark-result').scrollIntoView({behavior:'smooth',block:'start'});
      announce('48 个关键点已显示。请检查定位是否贴合猫脸；人工观察仍需单独填写。');
    } catch (error) {
      if (error.name !== 'AbortError' && imageGate.isCurrent(imageToken) && boxGate.isCurrent(boxToken)) announce(error.message, true);
    } finally {
      if (imageGate.isCurrent(imageToken) && boxGate.isCurrent(boxToken)) { state.busy = false; updateButtons(); }
    }
  });

  function cancelVision() {
    if(visionController) visionController.abort();
    visionController=null;
    $('deepseek-analyze').disabled=false;
    $('deepseek-cancel').disabled=true;
  }
  $('deepseek-cancel').addEventListener('click',()=>{cancelVision();$('deepseek-status').textContent='已取消等待，未生成结果。';});
  function openPainExport(data) {
    $('pain-export-json').value=JSON.stringify(data,null,2);
    $('pain-export-dialog').showModal();
  }
  $('pain-export-close').addEventListener('click',()=>$('pain-export-dialog').close());
  $('pain-export-download').addEventListener('click',()=>{
    const url=URL.createObjectURL(new Blob([$('pain-export-json').value],{type:'application/json'}));
    const a=document.createElement('a');a.href=url;a.download='petmind-pain-observation.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
  $('deepseek-export').addEventListener('click',()=>{
    try {openPainExport(makeVisionExport(visionResult,state.imageId,state.file.name));}
    catch(error){announce(error.message,true);}
  });
  $('deepseek-analyze').addEventListener('click',async()=>{
    if (!state.file) { announce('请先选择猫咪照片。',true);return; }
    if (!$('deepseek-consent').checked) { announce('请先确认将照片发送至 DeepSeek。',true);return; }
    cancelVision();
    const controller=new AbortController();visionController=controller;
    const token=imageGate.current();
    visionResult=null;$('deepseek-export').disabled=true;$('pain-save').disabled=true;$('pain-result').hidden=true;
    $('deepseek-analyze').disabled=true;$('deepseek-cancel').disabled=false;
    $('deepseek-output').textContent='';$('deepseek-status').textContent='正在调用 DeepSeek 图片接口…';
    const form=new FormData();form.append('image',state.file);
    try {
      const data=await parseResponse(await fetch('/api/pain/estimate',{method:'POST',body:form,signal:controller.signal}));
      if (!imageGate.isCurrent(token) || visionController!==controller) return;
      makePainRecord(data,state.file,state.imageId);
      visionResult=data;$('deepseek-export').disabled=false;$('pain-save').disabled=false;renderPain(data.pain_estimate);
      $('deepseek-output').textContent=data.analysis;
      $('deepseek-status').textContent=`来源：DeepSeek API · ${data.model} · 请求：${data.request_id || '未提供'} · 未经临床验证`;
    } catch(error) {
      if(imageGate.isCurrent(token) && visionController===controller && error.name!=='AbortError') $('deepseek-status').textContent=visionErrorMessage(error);
    } finally { if(visionController===controller) cancelVision(); }
  });

  function renderPain(pain) {
    $('pain-result').hidden=false;
    $('pain-score').textContent=pain.status==='estimated' ? `${pain.total} / ${pain.max_score}` : '无法判断';
    $('pain-score-detail').textContent=pain.status==='estimated' ? `FGS 面部评分参考（模型估计） · ${pain.scorable_count}/5 项可评分 · 归一化 ${pain.ratio.toFixed(2)}` : '不输出总分，不将缺失项目当作零分。';
    $('pain-summary-text').textContent=[pain.marker_text,pain.summary].filter(Boolean).join(' · ');
    $('pain-limits').textContent=[...(pain.unable_reasons||[]),...(pain.quality_issues||[]),...(pain.limitations||[]),pain.message].filter(Boolean).join('；');
    $('pain-units').replaceChildren();
    for(const [key,label] of ACTIONS) {
      const unit=pain.action_units[key],card=document.createElement('div');card.className='pain-unit';
      const heading=document.createElement('strong');heading.textContent=`${label}：${unit.score===null?'无法评分':`${unit.score}/2`}`;
      const evidence=document.createElement('p');evidence.textContent=unit.evidence;
      const uncertainty=document.createElement('small');uncertainty.textContent=[unit.reason,unit.uncertainty].filter(Boolean).join('；');
      card.append(heading,evidence,uncertainty);$('pain-units').append(card);
    }
    $('pain-card').scrollIntoView({behavior:'smooth',block:'start'});
  }
  function renderPainHistory(records) {
    $('pain-history').replaceChildren();
    for(const record of records) {
      const li=document.createElement('li'),details=document.createElement('details'),summary=document.createElement('summary'),pre=document.createElement('pre');
      summary.textContent=`${new Date(record.created_at).toLocaleString('zh-CN')} · ${record.image.name} · 模型观察 · ${record.result.pain_estimate.status==='unable'?'无法判断':`${record.result.pain_estimate.total}/${record.result.pain_estimate.max_score}`}`;
      pre.textContent=JSON.stringify(record,null,2);pre.style.whiteSpace='pre-wrap';pre.style.overflowWrap='anywhere';details.append(summary,pre);const exportButton=document.createElement('button');exportButton.className='secondary';exportButton.textContent='导出此记录';exportButton.addEventListener('click',()=>{try{openPainExport(makeVisionExport(record.result,record.image.sha256,record.image.name));}catch(error){announce(error.message,true);}});const viewButton=document.createElement('button');viewButton.className='secondary';viewButton.textContent='查看此记录';viewButton.addEventListener('click',()=>{
        try {
          if(state.imageId!==record.image.sha256) throw new Error('请先载入这条记录对应的原图，再查看结构化结果。');
          makePainRecord(record.result,state.file,state.imageId);cancelVision();visionResult=record.result;
          $('deepseek-output').textContent=record.result.analysis;$('deepseek-export').disabled=false;$('pain-save').disabled=false;
          $('deepseek-status').textContent=`历史模型观察 · ${record.result.model} · 请求：${record.result.request_id || '未提供'} · 非新调用`;
          renderPain(record.result.pain_estimate);
        }catch(error){announce(error.message,true);}
      });
      const deleteButton=document.createElement('button');
      deleteButton.className='secondary';deleteButton.textContent='删除此记录';
      deleteButton.addEventListener('click',()=>{
        if(deleteButton.dataset.confirmed!=='yes') {
          deleteButton.dataset.confirmed='yes';deleteButton.textContent='确认删除此记录';
          cancelDelete.hidden=false;return;
        }
        try {
          const current=painHistory();
          const index=current.findIndex(row=>JSON.stringify(row)===JSON.stringify(record));
          const remaining=removePainHistory(current,index);
          localStorage.setItem(PAIN_STORE_KEY,JSON.stringify(remaining));
          renderPainHistory(remaining);announce('已删除模型观察记录。');
        } catch(error){announce(`未删除：${error.message}`,true);}
      });
      const cancelDelete=document.createElement('button');cancelDelete.className='secondary';
      cancelDelete.textContent='取消删除';cancelDelete.hidden=true;
      cancelDelete.addEventListener('click',()=>{deleteButton.dataset.confirmed='';deleteButton.textContent='删除此记录';cancelDelete.hidden=true;});
      li.append(details,viewButton,exportButton,deleteButton,cancelDelete);$('pain-history').append(li);
    }
    if(!records.length)$('pain-history').textContent='暂无模型观察记录。';
  }
  function painHistory() {
    try {const rows=JSON.parse(localStorage.getItem(PAIN_STORE_KEY)||'[]');return Array.isArray(rows)?rows.filter(r=>r?.schema_version==='petmind.pain_record.v1' && r?.result?.pain_estimate && r?.image?.name).slice(0,50):[];}
    catch{return [];}
  }
  $('pain-save').addEventListener('click',()=>{
    try {const record=makePainRecord(visionResult,state.file,state.imageId);const records=savePainHistory(painHistory(),record);
      localStorage.setItem(PAIN_STORE_KEY,JSON.stringify(records));renderPainHistory(records);announce('模型观察已保存，未写入人工训练标签。');}
    catch(error){announce(`未保存：${error.message}，可改用导出。`,true);}
  });
  $('pain-import').addEventListener('change',async event=>{
    const file=event.target.files?.[0];if(!file) return;
    try {
      if(file.size>2*1024*1024) throw new Error('备份文件不能超过2 MB。');
      const record=importPainRecord(JSON.parse(await file.text()));
      const records=savePainHistory(painHistory(),record);
      localStorage.setItem(PAIN_STORE_KEY,JSON.stringify(records));renderPainHistory(records);
      announce('模型观察已从备份恢复，未调用外部接口或写入人工标签。');
    } catch(error){announce(`未导入：${error.message}`,true);}
    finally{event.target.value='';}
  });
  renderPainHistory(painHistory());

  $('score-fields').innerHTML = ACTIONS.map(([key, label], i) => `<div class="action-unit"><div class="unit-heading"><span class="unit-number">0${i + 1}</span><label for="score-${key}">${label}</label></div><select id="score-${key}" name="${key}" required><option value="">选择评分</option><option value="0">0 分</option><option value="1">1 分</option><option value="2">2 分</option><option value="unscorable">无法评分</option></select><div id="reason-wrap-${key}" class="reason" hidden><label for="reason-${key}">无法评分的原因</label><input id="reason-${key}" maxlength="300" placeholder="例如：遮挡、角度不足"></div></div>`).join('');
  ACTIONS.forEach(([key]) => {
    $(`score-${key}`).addEventListener('change', () => {
      const unscorable = $(`score-${key}`).value === 'unscorable';
      $(`reason-wrap-${key}`).hidden = !unscorable;
      $(`reason-${key}`).required = unscorable;
      if (!unscorable) $(`reason-${key}`).value = '';
    });
  });
  $('score-form').addEventListener('input', clearAssessment);
  $('score-form').addEventListener('change', clearAssessment);
  $('score-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!state.image || state.scoring) return;
    const token = scoreGate.advance();
    const imageToken = imageGate.current();
    const values = {};
    const reasons = {};
    ACTIONS.forEach(([key]) => { values[key] = $(`score-${key}`).value; reasons[key] = $(`reason-${key}`).value; });
    try {
      const input = buildAssessment(values, reasons, $('cat-id').value, $('rater-id').value);
      state.scoring = true;
      state.assessment = null;
      $('manual-result').hidden = true;
      updateButtons();
      scoreController = new AbortController();
      const data = await parseResponse(await fetch('/api/pain/assess', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input), signal: scoreController.signal
      }));
      if (!scoreGate.isCurrent(token) || !imageGate.isCurrent(imageToken)) return;
      if (data.source !== 'manual' || !['scored', 'unable'].includes(data.status)) throw new Error('服务返回的观察汇总格式不正确。');
      state.assessment = data;
      state.assessmentInput = input;
      $('manual-result').hidden = false;
      $('score-value').textContent = data.status === 'scored' && Number.isFinite(data.ratio) ? data.ratio.toFixed(2) : '无法汇总';
      $('score-denominator').textContent = data.status === 'scored' ? `${data.total} / ${data.max_score} · ${data.scorable_count} 项可评分` : `${data.scorable_count} 项可评分，至少需要 4 项`;
      $('score-message').textContent = data.message || '此结果由人工填写的观察值汇总。';
      announce('人工观察已汇总，可以保存记录或导出 JSON。');
    } catch (error) {
      if (error.name !== 'AbortError' && scoreGate.isCurrent(token) && imageGate.isCurrent(imageToken)) announce(error.message, true);
    } finally {
      if (scoreGate.isCurrent(token) && imageGate.isCurrent(imageToken)) { state.scoring = false; updateButtons(); }
    }
  });

  function currentRecord() {
    if (!state.assessment || !state.file || !state.assessmentInput) throw new Error('请先汇总人工观察。');
    return makeRecord({ file: state.file, width: state.image.naturalWidth, height: state.image.naturalHeight,
      bbox: state.bbox, landmarks: state.prediction, input: state.assessmentInput, assessment: state.assessment, imageId:state.imageId });
  }
  function download(record) {
    const url = URL.createObjectURL(new Blob([JSON.stringify(makeExport(record), null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `petmind-observation-${new Date().toISOString().replace(/[:.]/g, '-')}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  $('save-record').addEventListener('click', () => {
    try {
      const record = currentRecord();
      const records = [record, ...state.records].slice(0, 100);
      localStorage.setItem(STORE_KEY, JSON.stringify(records));
      state.records = records;
      renderHistory();
      announce('观察记录已保存在此浏览器。记录不包含照片文件，请保留原图。');
    } catch (error) { announce(`记录未保存：${error.message}。可以改用导出 JSON。`, true); }
  });
  $('export-record').addEventListener('click', () => { try { download(currentRecord()); } catch (error) { announce(error.message, true); } });
  $('delete-history').addEventListener('click', () => {
    if (!confirm('清空此浏览器中保存的真实观察记录？请先导出需要保留的数据。')) return;
    localStorage.removeItem(STORE_KEY);
    state.records = [];
    renderHistory();
    announce('此浏览器中的真实观察记录已清空。');
  });
  function renderHistory() {
    $('history-empty').hidden = state.records.length > 0;
    $('history-list').replaceChildren();
    $('history-count').textContent = `${state.records.length} 条记录`;
    state.records.slice(0, 8).forEach(record => {
      const row = document.createElement('li');
      const description = document.createElement('div');
      const title = document.createElement('strong');
      title.textContent = `${record.cat_id} · ${record.rater_id}`;
      const subtitle = document.createElement('span');
      subtitle.textContent = `${new Date(record.created_at).toLocaleString('zh-CN')} · 人工观察 · ${record.manual_assessment.status === 'scored' ? '已汇总' : '无法汇总'}`;
      description.append(title, subtitle);
      const button = document.createElement('button');
      button.className = 'text-button';
      button.textContent = '导出 JSON';
      button.addEventListener('click', () => download(record));
      row.append(description, button);
      $('history-list').append(row);
    });
  }
  async function checkHealth() {
    $('refresh-health').disabled = true;
    try {
      const data = await parseResponse(await fetch('/api/health'));
      state.ready = data.landmark_model && data.landmark_model.ready === true;
      $('model-state').textContent = state.ready ? '辅助定位服务已就绪' : '辅助定位未就绪，疼痛参考可独立使用';
      $('model-state').classList.toggle('ready', state.ready);
      $('model-detail').textContent = state.ready ? `猫脸检测：${data.face_detector?.ready ? data.face_detector.version : '不可用'} · 关键点：${data.landmark_model.version || '未提供'}` : '暂未找到可用模型权重。完成本机训练后，点击刷新状态。人工观察可独立使用。';
    } catch (error) {
      state.ready = false;
      $('model-state').textContent = '本机服务未连接';
      $('model-state').classList.remove('ready');
      $('model-detail').textContent = '请启动 PetMind 本机服务，再刷新状态。照片预览和框选仍可使用。';
    } finally { $('refresh-health').disabled = false; updateButtons(); }
  }
  $('refresh-health').addEventListener('click', checkHealth);
  try {
    const records = JSON.parse(localStorage.getItem(STORE_KEY) || '[]');
    state.records = Array.isArray(records) ? records.filter(record => record && record.schema_version === 1 && record.manual_assessment).slice(0, 100) : [];
  } catch { announce('无法读取浏览器历史记录；本次观察仍可导出 JSON。', true); }
  renderHistory();
  checkHealth();
}(typeof window === 'undefined' ? globalThis : window));
