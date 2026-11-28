const $=s=>document.querySelector(s);
const icons={home:'M3 10 12 3l9 7v10H3Z M9 20v-7h6v7',scan:'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5 M8 12h8m-4-4v8',cat:'M4 11 3 3l6 4h6l6-4-1 8v5c0 7-16 7-16 0Z M8 13h.1m7.9 0h.1M10 17h4',history:'M3 11a9 9 0 1 1 2 7 M3 4v7h7 M12 7v6l4 2',trend:'M3 3v18h18 M6 15l5-5 4 3 6-8',settings:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2',arrow:'M4 12h16m-6-6 6 6-6 6',shield:'M12 2 3 6v6c0 6 9 10 9 10s9-4 9-10V6Z M8 12l3 3 5-6',calendar:'M4 5h16v16H4Z M8 2v6m8-6v6M4 11h16',plus:'M12 5v14M5 12h14',leaf:'M20 3C5 1 2 10 8 16s15 1 12-13ZM5 21 16 9'};
const icon=n=>`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${icons[n]||icons.cat}"/></svg>`;
const catArt=`<svg viewBox="0 0 380 290" xmlns="http://www.w3.org/2000/svg"><circle cx="204" cy="151" r="125" fill="#dce6ca"/><ellipse cx="208" cy="278" rx="139" ry="16" fill="#cfdbbd"/><path d="M88 274Q70 192 142 185Q204 157 265 207Q296 241 282 286H98" fill="#c69462"/><path d="M253 258Q346 179 335 260Q327 287 268 280" fill="none" stroke="#bc8554" stroke-width="28" stroke-linecap="round"/><path d="M113 120 107 46Q108 31 122 40l58 42 46-5 54-43q14-8 14 9l-5 91Q314 215 215 229Q109 235 100 172Z" fill="#d9ac77"/><path d="m121 105-3-50 45 37m75-1 44-42-5 59" fill="#b78061"/><path d="M177 83 190 116l14-37m12 0 8 33 13-29" fill="#b7804e"/><path d="m108 144 30 7-33 9m185-20-28 12 30 5" fill="#b7804e"/><path d="M177 188Q150 158 140 195Q148 219 192 214Q221 224 255 205Q271 174 234 174Q214 175 210 188" fill="#f4dfbb"/><path d="M138 148q15-13 31 0m62 0q16-13 31 0" fill="none" stroke="#574c39" stroke-width="5" stroke-linecap="round"/><path d="m188 177 24 0-12 12Z" fill="#9e7057"/><path d="M200 188v8m0 0q-9 9-18 0m18 0q10 9 18 0" fill="none" stroke="#856048" stroke-width="2.5"/><g stroke="#987b57" stroke-width="1.5" opacity=".75"><path d="m164 182-65-9m63 18-67 8m139-15 72-16m-70 23 72 4"/></g><path d="M157 224q-4 30 5 63h70q7-36-6-61" fill="#eed3a9"/><path d="m131 258 13 24m100-26-3 24" stroke="#ac7b51" stroke-width="4"/><path d="M55 210q-22-23-25-52m25 52q7-35-8-50m8 50q-34-8-37-26" fill="none" stroke="#9db08b" stroke-width="4" stroke-linecap="round"/><g fill="#f8faf0"><path d="m319 89 3-10 4 10 10 4-10 3-4 10-3-10-10-3Z"/><circle cx="76" cy="89" r="4"/></g></svg>`;
const labels={low:'未见明显迹象',medium:'部分值得关注的迹象',high:'提示可能疼痛',unable:'无法判断'};
let state;try{state=JSON.parse(localStorage.getItem('petmind-prototype-v1'))}catch{};
if(!state)state={cat:{id:'cat-demo',name:'豆包',sex:'男孩子',birth:'2023-04-12',breed:'中华田园猫',coat:'橘色 · 短毛',weight:'4.5',neutered:'已绝育',condition:'无',surgery:'无'},records:[],training:false};
let page='home',range=7,filter='all',result=null,feedback='',visit='暂不填写',analysisToken=0,analysisRequest=null,previewUrl=null;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function persist(next) {
  try {
    localStorage.setItem('petmind-prototype-v1', JSON.stringify(next));
    state = next;
    return true;
  } catch {
    toast('无法保存本地数据，请检查浏览器存储设置后重试。');
    return false;
  }
}
const records=()=>state.records.filter(r=>r.catId===state.cat?.id);
const date=s=>new Date(s).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});
const toast=s=>{$('#toast').textContent=s;$('#toast').classList.add('show');setTimeout(()=>$('#toast').classList.remove('show'),2600)};
function go(nextPage) {
  analysisToken++;
  analysisRequest?.abort();
  analysisRequest = null;
  if (nextPage !== 'result' && previewUrl) {
    URL.revokeObjectURL(previewUrl);
    previewUrl = null;
  }
  page = nextPage;
  render();
  window.scrollTo(0, 0);
}
function trendCard() {
  const now = Date.now();
  const recent = records()
    .filter(r => !r.sample && now - new Date(r.date).getTime() < range * 86400000)
    .sort((a,b) => b.date.localeCompare(a.date));
  const count = risk => recent.filter(r => r.risk === risk).length;
  return `<section class="card">
    <div class="card-title"><h3>健康趋势</h3><div class="segments">${[7,30,90].map(n=>`<button data-range="${n}" aria-pressed="${range===n}" class="${range===n?'active':''}">${n}日</button>`).join('')}</div></div>
    ${recent.length ? `<div class="cat-details">
      <div><span>提示可能疼痛</span><b>${count('high')} 次</b></div>
      <div><span>未见明显迹象</span><b>${count('low')} 次</b></div>
      <div><span>无法判断</span><b>${count('unable')} 次</b></div>
    </div>
    ${page === 'trend' ? `<ul class="observation-timeline">
      ${recent.map(r => `<li><time datetime="${esc(r.date)}">${date(r.date)}</time>
        <span class="status ${r.risk}">${labels[r.risk]}</span>
        ${r.risk === 'unable' ? `<span class="muted">${qualityStatus(r)}</span>` : ''}
        <button class="text-button" data-record="${esc(r.id)}">查看 →</button></li>`).join('')}
    </ul>` : ''}
    ` : '<div class="empty">这个时段还没有照片观察记录</div>'}
  </section>`;
}
function qualityStatus(record) {
  if (record.sample) return '演示';
  if (record.status === 'poor_quality') {
    return {
      face_too_small:'猫脸太小', too_dark:'光线太暗', too_bright:'光线太强',
      blurry:'猫脸模糊', low_detail:'细节不清', face_region_missing_detail:'部分猫脸细节缺失', face_turned:'猫脸角度偏侧',
    }[record.faces?.[0]?.issue] || '需要重拍';
  }
  if (record.risk === 'unable') return '未检测到猫脸';
  return '可分析';
}
function historyTable(limit){let rs=records().filter(r=>limit ? !r.sample : filter==='all'||r.risk===filter).slice(0,limit||1000);return rs.length?`<table class="table"><thead><tr><th>观察时间</th><th>观察结果</th><th>照片质量</th><th>记录</th><th></th></tr></thead><tbody>${rs.map(r=>`<tr><td>${date(r.date)}</td><td><span class="status ${r.risk}">${labels[r.risk]}</span></td><td>${qualityStatus(r)}</td><td class="muted">${r.sample ? '演示数据' : '照片观察'}</td><td><button class="text-button" data-record="${r.id}">查看 →</button></td></tr>`).join('')}</tbody></table>`:'<div class="empty">还没有相关记录，开始一次新的观察吧。</div>'}
function home(){let c=state.cat,rs=records().filter(r=>!r.sample),last=rs[0];return `<div class="heading"><div><h1>每一点变化，都值得被看见。</h1><p>你好，${c?esc(c.name)+'的家长':'新朋友'}。一起读懂它没有说出口的小信号。</p></div><span class="pill">${icon('calendar')} ${new Date().toLocaleDateString('zh-CN',{month:'long',day:'numeric',weekday:'long'})}</span></div><section class="hero"><div class="hero-copy"><div class="eyebrow">A LITTLE ATTENTION. A LOT OF LOVE.</div><h2>它不说，但你可以<br>多懂它一点。</h2><p>一张清晰的猫脸照片，开启今天的健康观察。<br>陪伴的细节，藏着它的健康线索。</p><button class="btn" data-go="scan">${icon('scan')} 开始观察 ${icon('arrow')}</button><span class="tiny muted" style="margin-left:12px">约 30 秒 · 照片观察</span></div><div class="hero-art">${catArt}</div></section><div class="stats"><div class="stat"><div class="stat-icon">${icon('shield')}</div><div><p>最近观察状态</p><strong style="font-size:20px">${last?labels[last.risk]:'尚未观察'}</strong><small>${last?date(last.date):'等你开始'}</small></div></div><div class="stat"><div class="stat-icon">${icon('calendar')}</div><div><p>累计观察记录</p><strong>${rs.length}<em>次</em></strong><small>每次记录都有意义</small></div></div><div class="stat"><div class="stat-icon">${icon('leaf')}</div><div><p>近 7 日观察</p><strong>${new Set(rs.filter(r=>Date.now()-new Date(r.date)<7*86400000).map(r=>r.date.slice(0,10))).size}<em>天</em></strong><small>慢慢建立观察习惯</small></div></div></div><div class="grid">${trendCard()}<section class="card"><div class="card-title"><h3>我的猫咪</h3><span class="tag">${c?'专属健康档案':'等待加入'}</span></div>${c?`<div class="cat-summary"><div class="cat-avatar">${catArt}</div><div><h3>${esc(c.name)} <span style="font-size:13px;color:#91aaba">${c.sex==='男孩子'?'♂':'♀'}</span></h3><span class="muted tiny">${esc(c.breed)} · ${esc(c.coat)}</span></div></div><div class="cat-details"><div><span>年龄</span><b>${Math.max(0,Math.floor((Date.now()-new Date(c.birth))/31557600000))} 岁</b></div><div><span>体重</span><b>${esc(c.weight)||'未填'} kg</b></div><div><span>绝育状态</span><b>${esc(c.neutered)}</b></div></div>`:'<p class="muted">创建档案，留下属于它的每一次观察。</p>'}<button class="profile-link" data-go="profile">${c?'查看猫咪档案':'创建猫咪档案'} →</button></section></div><section class="card history-card"><div class="card-title"><h3>最近观察</h3><button class="text-button" data-go="history">查看全部 →</button></div>${historyTable(3)}</section>`}
const head=(title,sub)=>`<div class="heading"><div><h1>${title}</h1><p>${sub}</p></div></div>`;
function scan() {
  if (!state.cat) return head('先认识一下你的猫咪','创建专属档案后，再开始健康观察。') + '<button class="btn" data-go="profile">创建猫咪档案 →</button>';
  return head('开始健康观察', `为 ${esc(state.cat.name)} 选择一张清晰的猫脸照片`) + `<section class="card flow">
    <p class="muted">照片仅在本机用于这次分析。</p>
    <div class="upload">
      <h3>选择照片后自动分析</h3>
      <p class="muted">JPG、PNG、WebP 或 HEIC，最大 15 MB。请让双眼和双耳清晰可见。</p>
      <input type="file" accept="image/jpeg,image/png,image/webp,.heic,.heif" id="photo" aria-label="上传猫咪照片">
    </div>
    <label class="btn secondary camera-picker">拍一张照片
      <input type="file" id="camera" accept="image/*" capture="environment" aria-label="拍一张照片">
    </label>
  </section>`;
}

async function analyzePhoto(file) {
  if (!file) return;
  if (file.size > 15 * 1024 * 1024) return toast('请选择 15 MB 以内的照片');
  go('analyzing');
  const token = analysisToken;
  const request = new AbortController();
  analysisRequest = request;
  const timeout = setTimeout(() => request.abort(new DOMException('分析超时', 'TimeoutError')), 45000);
  try {
    const response = await fetch('/predict', {method:'POST', body:file, signal:request.signal});
    if (!response.ok) {
      const message = response.status === 400 ? '请选择有效的 JPG、PNG、WebP 或 HEIC 图片，最多 2400 万像素。'
        : response.status === 413 ? '请选择 15 MB 以内的照片。' : '分析服务暂不可用，请重试。';
      throw new Error(message);
    }
    const prediction = await response.json();
    if (token !== analysisToken) return;
    const {faces, status} = prediction;
    const usable = Array.isArray(faces) && (
      (status === 'classified' && faces.length === 1 && ['pain','no_pain'].includes(faces[0]?.label))
      || (status === 'poor_quality' && faces.length === 1 && typeof faces[0]?.issue === 'string')
      || (status === 'no_face_detected' && faces.length === 0)
      || (status === 'multiple_faces' && faces.length > 1 && faces.every(face =>
        Array.isArray(face?.box) && face.box.length === 4 && face.box.every(Number.isFinite)
        && (['pain','no_pain'].includes(face.label) || typeof face.issue === 'string'))
        && Array.isArray(prediction.image_size) && prediction.image_size.length === 2
        && prediction.image_size.every(size => Number.isFinite(size) && size > 0))
    );
    if (!usable) throw new Error('暂时无法分析照片，请重试。');
    const risk = prediction.status === 'classified' && faces.length === 1
      ? (faces[0].label === 'pain' ? 'high' : 'low')
      : 'unable';
    result = {
      id:crypto.randomUUID(), catId:state.cat.id, date:new Date().toISOString(),
      risk, model:prediction.model, faces, status:prediction.status, sample:false,
    };
    if (prediction.status === 'multiple_faces') {
      const preview = prediction.preview_jpeg;
      const source = preview
        ? new Blob([Uint8Array.from(atob(preview), character => character.charCodeAt(0))], {type:'image/jpeg'})
        : file;
      previewUrl = URL.createObjectURL(source);
      result.imageSize = prediction.image_size;
    }
    feedback = '';
    visit = '暂不填写';
    go('result');
  } catch (error) {
    if (token !== analysisToken) return;
    go('scan');
    toast(error.name === 'TimeoutError' ? '分析超时，请重新选择照片。' :
      error instanceof TypeError || error instanceof SyntaxError ? '暂时无法分析照片，请重试。' : error.message);
  } finally {
    clearTimeout(timeout);
    if (analysisRequest === request) analysisRequest = null;
  }
}

const qualityGuidance = {
    face_too_small:'猫脸太小，请靠近一点再拍。',
    too_dark:'光线太暗，请到光线充足的地方重拍。',
    too_bright:'猫脸过亮，请避开直射光再拍。',
    blurry:'猫脸有些模糊，请稳住手机并对焦后重拍。',
    face_turned:'猫脸角度偏侧，请对准猫咪正脸重新拍摄。',
    face_region_missing_detail:'部分猫脸细节看不清，请让眼睛、耳朵和口鼻完整露出后重拍。',
    low_detail:'猫脸细节不清楚，请对准猫脸重新拍摄。',
  };

function facePreview(record) {
  if (!previewUrl || !record.imageSize) return '';
  const [width, height] = record.imageSize;
  return `<figure class="face-preview">
    <img src="${esc(previewUrl)}" onerror="this.closest('figure').hidden=true" alt="本次观察的照片，猫脸位置已自动编号">
    <svg viewBox="0 0 ${width} ${height}" aria-hidden="true">
      ${record.faces.map(({box}, index) => {
        const [left, top, right, bottom] = box;
        return `<rect x="${left}" y="${top}" width="${right-left}" height="${bottom-top}"/>
          <text x="${left + width * .012}" y="${top + width * .048}" font-size="${width * .042}">${index + 1}</text>`;
      }).join('')}
    </svg>
  </figure>`;
}
function modelSummary(r) {
  const title = {low:'照片中未见明显疼痛迹象',high:'照片提示可能存在疼痛迹象',unable:'这张照片暂时无法判断'}[r.risk];
  let detail = '未检测到猫脸，请使用五官清晰的正面照片。';
  if (r.status === 'multiple_faces') detail = '照片里有多张猫脸。请换一张只包含当前猫咪的照片，以便保存到正确的档案。';
  if (r.status === 'poor_quality') detail = qualityGuidance[r.faces[0]?.issue] || '请换一张清晰的猫脸照片。';
  if (r.risk === 'high') detail = '请留意猫咪的精神、食欲和活动。若异常持续或加重，请联系兽医。';
  if (r.risk === 'low') detail = '单张照片只能反映当时的面部表现。若精神、食欲或活动异常，请继续关注并咨询兽医。';
  return `<div class="result-top"><h2>${title}</h2><p class="muted">${detail}</p></div>
    ${r.status === 'multiple_faces' ? `${facePreview(r)}<ol>${r.faces.map(face => `<li>${face.issue ? '无法判断' : face.label === 'pain' ? '提示可能存在疼痛迹象' : '未发现明显疼痛迹象'}</li>`).join('')}</ol>` : ''}`;
}
function resultPage(){let r=result;if(!r)return '';
if(r.status==='multiple_faces') {
  return head('照片观察', '请为当前猫咪选择一张单猫照片。')+
    `<section class="flow card">${modelSummary(r)}
      <div class="actions"><button class="btn" data-go="scan">换一张照片</button></div>
    </section>`;
}
return head('认真观察，慢慢了解。',`${esc(state.cat?.name||'猫咪')} · ${date(r.date)} · ${r.sample ? '演示结果' : '观察结果'}`)+`<div class="flow card">${r.sample ? `<div class="result-top"><span class="status ${r.risk}">${labels[r.risk]} · 模拟结果</span><h2>${{low:'未发现明显疼痛相关迹象',medium:'发现部分值得关注的迹象',high:'发现较明显疼痛相关表现',unable:'这一次，我们还无法判断'}[r.risk]}</h2><p class="muted">${r.risk==='unable'?'照片质量不足，不输出 FGS 评分及风险结论。':`AI 可信度 ${r.confidence}% · 照片质量 ${r.quality}/100 · 均为演示数值`}</p></div>${r.risk!=='unable'?`<div class="scores">${['耳朵位置','眼眶收缩','口鼻紧张','胡须变化','头部位置'].map((s,i)=>`<div class="score">${s}<b>${r.scores[i]}<span class="tiny muted"> / 2</span></b><small>${['未见明显变化','轻度变化','明显变化'][r.scores[i]]}</small></div>`).join('')}</div><div class="insight">${r.risk==='low'?'示例说明：本次五项表现整体变化较少。单张照片不能排除健康问题，请结合日常状态持续观察。':'示例说明：眼睛、耳朵或口鼻区域呈现一定变化。请结合日常状态记录变化，必要时咨询兽医。'}</div>`:'<div class="insight">请重新拍摄清晰、正面、光线充足的猫脸照片，确保双耳与双眼完整可见。</div>'}` : modelSummary(r)}<div style="margin-top:25px"><p>这个结果符合你的观察吗？</p><div style="display:flex;gap:8px">${['基本符合','不符合','不确定'].map(s=>`<button class="choice ${feedback===s?'selected':''}" data-feedback="${s}">${s}</button>`).join('')}</div><div class="field"><label>之后是否前往医院？</label><select id="visit">${['暂不填写','没有','是'].map(s=>`<option ${visit===s?'selected':''}>${s}</option>`).join('')}</select></div></div><div class="actions">${state.records.some(x=>x.id===r.id)?'<button class="btn secondary" id="delete-record">删除记录</button>':''}<button class="btn secondary" data-go="scan">再次观察</button>${r.status === 'multiple_faces' ? '' : `<button class="btn" id="save">${state.records.some(x=>x.id===r.id)?'保存反馈':'保存观察记录'}</button>`}</div><p class="footer">本产品通过人工智能分析猫咪面部特征，为健康观察提供辅助信息。分析结果不能替代专业兽医检查、诊断或治疗。如果猫咪持续出现疼痛、食欲下降、活动减少、异常排泄、呼吸异常等情况，请及时咨询兽医。</p></div>`}
function profile(){let c=state.cat||{};return head('它的故事，从这里开始。','专属档案，让每一次观察都有迹可循。')+`<form id="profile-form" class="flow card"><div class="cat-summary"><div class="cat-avatar">${catArt}</div><div><h3>${esc(c.name||'新猫咪')}</h3><span class="muted tiny">猫咪健康档案</span></div></div><div class="form-grid">${[['name','猫咪名称 *','text',c.name],['birth','出生日期 *','date',c.birth],['breed','品种','text',c.breed],['coat','毛色 / 毛长','text',c.coat],['weight','体重（kg）','number',c.weight],['condition','慢性疾病','text',c.condition],['surgery','近期手术','text',c.surgery]].map(([k,l,t,v])=>`<div class="field"><label for="${k}">${l}</label><input id="${k}" name="${k}" type="${t}" value="${esc(v||'')}" ${['name','birth'].includes(k)?'required':''} ${t==='date'?`max="${new Date().toISOString().slice(0,10)}"`:''} ${t==='number'?'min="0.1" max="30" step="0.1"':''} ${t==='text'?'maxlength="100"':''}></div>`).join('')}<div class="field"><label>性别 *</label><select name="sex" required>${['男孩子','女孩子','未知'].map(s=>`<option ${s===c.sex?'selected':''}>${s}</option>`).join('')}</select></div><div class="field"><label>绝育状态</label><select name="neutered">${['未知','已绝育','未绝育'].map(s=>`<option ${s===c.neutered?'selected':''}>${s}</option>`).join('')}</select></div></div><div class="actions">${state.cat?'<button type="button" class="btn secondary" id="delete-cat">删除档案</button>':''}<button class="btn" type="submit">保存猫咪档案</button></div></form>`}
function settings(){return head('安心陪伴，也安心使用。','隐私与偏好，由你决定。')+`<section class="card flow"><div class="settings-row"><div><h3>游客体验</h3><p>观察记录保存在这台设备的浏览器中。</p></div><button class="btn secondary" id="login">游客说明</button></div><div class="settings-row"><div><h3>允许匿名用于改善 AI</h3><p>与照片分析授权分开，默认关闭。原型仅保存偏好，不会上传照片。</p></div><input type="checkbox" id="training" aria-label="允许匿名用于改善 AI" ${state.training?'checked':''}></div><div class="settings-row"><div><h3>删除全部本地数据</h3><p>删除猫咪档案、照片与观察记录。此操作无法恢复。</p></div><button class="btn secondary" id="clear">删除数据</button></div><div class="settings-row"><div><h3>关于 PetMind</h3><p>猫优先 · 疼痛优先 · 可解释 · 允许不知道<br>交互原型 V1.0 / 基于提供的 PRD 制作</p></div>${icon('cat')}</div></section>`}
function render(){const names={home:'健康概览',scan:'开始观察',analyzing:'开始观察',result:'观察结果',profile:'猫咪档案',history:'历史记录',trend:'健康趋势',settings:'设置与隐私'};$('#app').innerHTML=`<aside class="sidebar"><div class="brand"><div class="brand-mark">${icon('cat')}</div><div>PetMind<small>懂它，更多一点</small></div></div><nav class="nav">${[['home','home','健康概览'],['scan','scan','开始观察'],['profile','cat','猫咪档案'],['history','history','历史记录'],['trend','trend','健康趋势']].map(([p,i,l])=>`<button class="${page===p||p==='scan'&&['quality','result','analyzing'].includes(page)?'active':''}" data-go="${p}">${icon(i)}${l}</button>`).join('')}</nav><div class="side-note"><span style="color:#8c9d7d">${icon('leaf')}</span><br><strong>每一份在意，都有意义</strong><br><span class="muted">观察它的日常，记录细小变化。<br>让爱，多一份了解。</span></div><button class="account" data-go="settings"><span class="avatar">D</span><span>猫咪的守护者<br><span class="tiny muted">游客体验 · 设置与隐私</span></span></button></aside><main class="main"><header class="topbar"><div class="topbar-left">我的健康空间 <span>/</span> ${names[page]}</div><div style="display:flex;align-items:center;gap:14px"><span class="pill"><span class="dot"></span>本地观察</span><button data-go="settings" aria-label="设置与隐私">${icon('settings')}</button></div></header>${page==='home'?home():page==='scan'?scan():page==='result'?resultPage():page==='profile'?profile():page==='settings'?settings():page==='history'?head('每次观察，都留有足迹。','回看细小变化，为长期陪伴留下一份记录。')+`<section class="card"><div class="card-title"><h3>全部观察 · ${records().length} 次</h3><select id="filter" aria-label="筛选观察结果"><option value="all">全部状态</option>${Object.entries(labels).map(([k,v])=>`<option value="${k}" ${filter===k?'selected':''}>${v}</option>`).join('')}</select></div>${historyTable()}</section>`:page==='trend'?head('比起某一刻，更在意每一天。','持续记录，发现属于它自己的变化节奏。')+trendCard():head('正在整理这一次观察…','自动定位猫脸并分析疼痛迹象')+'<div class="flow card result-top"><div style="height:210px">'+catArt+'</div><h2>给我们一点点时间</h2><p class="muted">正在分析照片</p><div class="progress"><div></div></div><button class="btn secondary" data-go="scan">返回照片选择</button></div>'}<footer class="footer">${icon('shield')} 用观察，陪伴每一个平凡日常。PetMind 为健康观察提供辅助信息，不能替代兽医诊断。</footer></main>`;bind()}
function confirmBox(title,body,fn){$('#modal-root').innerHTML=`<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-label="${title}"><h2>${title}</h2><p class="muted">${body}</p><div class="actions"><button class="btn secondary" id="cancel-modal">取消</button><button class="btn danger" id="confirm-modal">确认删除</button></div></section></div>`;$('#cancel-modal').onclick=()=>$('#modal-root').innerHTML='';$('#confirm-modal').onclick=()=>{$('#modal-root').innerHTML='';fn()};$('#cancel-modal').focus()}
function bind(){document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>go(b.dataset.go));document.querySelectorAll('[data-range]').forEach(b=>b.onclick=()=>{range=+b.dataset.range;render()});document.querySelectorAll('[data-record]').forEach(b=>b.onclick=()=>{result=state.records.find(r=>r.id===b.dataset.record);feedback=result.feedback||'';visit=result.visit||'暂不填写';go('result')});document.querySelectorAll('[data-feedback]').forEach(b=>b.onclick=()=>{feedback=b.dataset.feedback;render()});const on=(s,e,f)=>{if($(s))$(s)[e]=f};on('#photo','onchange',e=>analyzePhoto(e.target.files[0]));on('#camera','onchange',e=>analyzePhoto(e.target.files[0]));on('#visit','onchange',e=>visit=e.target.value);on('#save','onclick',()=>{
  if(result.status === 'multiple_faces')return;
  const updated={...result,feedback,visit};
  const records=state.records.some(r=>r.id===updated.id)
    ? state.records.map(r=>r.id===updated.id ? updated : r)
    : [updated,...state.records];
  if(!persist({...state,records}))return;
  result=updated;
  filter='all';
  go('history');
  toast('观察记录与反馈已保存到当前浏览器');
});
on('#filter','onchange',e=>{filter=e.target.value;render()});
on('#profile-form','onsubmit',e=>{
  e.preventDefault();
  const data=Object.fromEntries(new FormData(e.target));
  const name=data.name.trim();
  if(!name)return toast('请输入猫咪名称');
  const cat={...data,name,id:state.cat?.id||crypto.randomUUID()};
  if(!persist({...state,cat}))return;
  go('home');
  toast('猫咪档案已保存');
});
on('#training','onchange',e=>{
  if(persist({...state,training:e.target.checked}))toast('隐私偏好已保存');
  else e.target.checked=state.training;
});
on('#clear','onclick',()=>confirmBox('删除全部本地数据？','猫咪档案、观察记录与偏好将永久删除。',()=>{
  if(!persist({cat:null,records:[],training:false}))return;
  result=null;
  go('home');
  toast('全部本地数据已删除');
}));
on('#delete-cat','onclick',()=>confirmBox('删除猫咪档案？','该猫咪的档案及全部关联观察记录将被删除。',()=>{
  if(!persist({...state,cat:null,records:state.records.filter(r=>r.catId!==state.cat.id)}))return;
  result=null;
  go('home');
}));
on('#delete-record','onclick',()=>confirmBox('删除这条观察记录？','该记录及反馈将从当前浏览器中删除。',()=>{
  if(!persist({...state,records:state.records.filter(r=>r.id!==result.id)}))return;
  result=null;
  go('history');
}));
on('#login','onclick',()=>{$('#modal-root').innerHTML=`<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-label="欢迎来到 PetMind"><button class="close" id="close-login" aria-label="关闭">×</button><div style="width:120px;height:110px;margin:auto">${catArt}</div><h2>欢迎来到 PetMind</h2><p class="muted">先从一次温柔的观察开始。</p><p class="insight">当前版本支持游客完整体验。手机号登录与云端同步将在接入账户服务后开放。</p><button class="btn" style="width:100%;margin-top:20px" id="guest">以游客身份继续 →</button></section></div>`;$('#close-login').onclick=()=>$('#modal-root').innerHTML='';$('#guest').onclick=()=>{$('#modal-root').innerHTML='';go('home')}})}
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('#modal-root').innerHTML=''});render();
