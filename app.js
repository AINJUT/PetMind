const $=s=>document.querySelector(s),api=new PetMindAPI();
const riskLabels={low:"观察信号较少",medium:"有值得关注的信号",high:"观察信号较明显",unable:"无法判断"};
const analysisStatusLabels={queued:"排队中",dispatching:"提交中",processing:"处理中",awaiting_provider:"等待模型服务",failed:"处理失败",cancelled:"已取消"};
let state={cats:[],cat:null,records:[],nextCursor:null,training:false,summary:null,capabilities:null},page="home",photo="",photoFile=null,scenario="low",result=null,busy=false,loadingMore=false,profileNew=false,catLoadId=0,forceReanalysis=false,trainingPending=false;
function setPhotoUrl(next){if(photo&&photo.startsWith("blob:")&&typeof URL!=="undefined"&&typeof URL.revokeObjectURL==="function")URL.revokeObjectURL(photo);photo=next;}
function clearPrivateDraft(){state={cats:[],cat:null,records:[],nextCursor:null,training:false,summary:null,capabilities:null,pilot:null};setPhotoUrl("");photoFile=null;forceReanalysis=false;result=null;busy=false;catLoadId++;}
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt=v=>new Date(v).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"});
const toast=m=>{const n=$("#toast");n.textContent=m;n.classList.add("show");setTimeout(()=>n.classList.remove("show"),2600)};
const pilotErrorHints={local_browse_only:"当前仅浏览模式，请启动观察Worker后再评估。",same_photo_analysis_pending:"同一照片正在分析，请到历史记录查看进度。",pilot_invitation_required:"请先使用邀请注册或激活试用。",pilot_registered_account_required:"请先登录受邀账户。",invalid_or_used_invitation:"邀请码无效、已使用或与邮箱不匹配。",pilot_window_closed:"试用期已结束，历史记录仍可查看。",pilot_paused:"试用暂时暂停，历史记录仍可查看。",pilot_not_configured:"试用尚未开放。",pilot_user_quota_exhausted:"本账户试用次数已用完。",pilot_total_quota_exhausted:"本轮试用总额度已用完。",pilot_pricing_not_verified:"费用依据尚未确认，暂停新评估。",pilot_cost_unknown:"无法确认费用，暂停新评估。",pilot_budget_insufficient:"试用预算不足，暂停新评估。",image_expired:"原图已过期，请重新拍摄。"};
const err=e=>pilotErrorHints[e?.detail]||({401:"登录状态已失效",403:"没有操作权限",409:"当前状态不允许此操作",422:"填写内容不完整",429:"操作过于频繁，请稍后再试"}[e?.status]||e?.message||"服务暂时不可用");
const catFrom=c=>c&&({id:c.id,name:c.name,birth:c.birth_date,breed:c.breed||"",coat:[c.coat_color,c.coat_length].filter(Boolean).join(" · "),coat_color:c.coat_color||"",coat_length:c.coat_length||"unknown",weight:c.weight_kg||"",sex:({male:"男孩子",female:"女孩子",unknown:"未知"}[c.sex]||"未知"),neutered:c.neutered==null?"未知":c.neutered?"已绝育":"未绝育",condition:c.chronic_conditions||"",surgery:c.recent_surgery||""});
const recordFrom=a=>({id:a.id,media_id:a.media_id,date:a.created_at,status:a.status,failure:a.failure_code,risk:a.status==="unable"?"unable":a.status==="succeeded"?a.risk_level:null,fgsSummary:a.fgs_summary||null,observation:a.observation||null,observationSummary:a.observation_summary||null,explanation:a.explanation||null,scores:a.fgs?[a.fgs.ear_score,a.fgs.orbital_score,a.fgs.muzzle_score,a.fgs.whisker_score,a.fgs.head_score]:null,confidence:a.confidence==null?null:Math.round(a.confidence*100),quality:a.quality_score==null?"—":a.quality_score,trace:a.provider_trace_id||null,contract:a.contract_version||null,cacheSource:a.cache_source_id||null,sourceCompleted:a.source_completed_at||null,imageExpired:a.image_expired||false,model:a.model_version||"reserved",dataset:a.dataset_version||"reserved",simulated:a.simulated,feedback:a.feedback});
const isLocalPainModel = model => ["petmind-pain-coco-v2", "petmind-v4.1-recall80"].includes(model);
const recordLabel=r=>r.observation?.local_prediction ? (r.observation.local_prediction.label==="pain"?"可能有疼痛表现":"未见明显疼痛表现") : analysisStatusLabels[r.status]||(r.simulated?"演示记录":r.observation?(!r.observation.image_usable||r.observationSummary?.scorable_count===0?"无法判断":r.observationSummary?.total==null?"部分观察":r.observationSummary.action==="contact_vet"?"建议咨询兽医":"AI 观察参考"):riskLabels[r.risk])||"等待结果";
async function loadCatData(catId){const loadId=++catLoadId;const [list,summary]=await Promise.all([api.analyses(catId),api.summary(catId)]);if(state.cat?.id!==catId||loadId!==catLoadId)return;state.records=list.items.map(recordFrom);state.nextCursor=list.next_cursor;state.summary=summary}
async function refresh(){const generation=catLoadId;let account;try{await api.ensureSession();account=api.tokens?.user_id;const [cats,consent,capabilities,pilot]=await Promise.all([api.cats(),api.consents(),api.capabilities(),typeof api.pilotStatus==="function"?api.pilotStatus():Promise.resolve(null)]);if(generation!==catLoadId||account!==api.tokens?.user_id)return;const selectedId=state.cat?.id;state.cats=cats.map(catFrom);state.cat=state.cats.find(cat=>cat.id===selectedId)||state.cats[0]||null;state.training=consent.training_consent;state.capabilities=capabilities;state.pilot=pilot;if(state.cat)await loadCatData(state.cat.id);else{state.records=[];state.nextCursor=null;state.summary=null}render()}catch(e){if(generation!==catLoadId||account!==api.tokens?.user_id)return;render();toast("无法连接服务："+err(e))}}
async function selectCat(catId){const cat=state.cats.find(item=>item.id===catId);if(!cat||cat.id===state.cat?.id)return;state.cat=cat;state.records=[];state.nextCursor=null;state.summary=null;result=null;setPhotoUrl("");photoFile=null;render();try{await loadCatData(catId);if(state.cat?.id===catId)render()}catch(e){toast(err(e))}}
let go=p=>{profileNew=p==="new-cat";page=profileNew?"profile":p;render();scrollTo(0,0)};
const header=(title,sub)=>`<div class="heading"><div><h1>${title}</h1><p>${sub}</p></div></div>`;
function table(showMore=false){return state.records.length?`<table class="table"><thead><tr><th>时间</th><th>结果</th><th>质量</th><th>来源</th><th></th></tr></thead><tbody>${state.records.map(r=>`<tr><td>${fmt(r.date)}</td><td><span class="status ${r.simulated?"pending":r.risk||"pending"}">${recordLabel(r)}</span></td><td>${r.simulated||r.quality==="—"?"—":r.quality+" / 100"}</td><td class="muted">${r.simulated?"合约模拟":r.model==="reserved"?"接口预留":isLocalPainModel(r.model)?"本地模型":"外部服务"}</td><td><button class="text-button" data-record="${r.id}">查看 →</button></td></tr>`).join("")}</tbody></table>${showMore&&state.nextCursor?'<button class="btn secondary" id="load-more">加载更多</button>':""}`:`<div class="empty">还没有观察记录</div>`}
function trend(){const rows=state.records.filter(r=>r.scores&&r.fgsSummary&&!r.simulated).slice(0,10).reverse();if(!rows.length){const hasMultimodal=state.records.some(r=>r.observation&&!r.simulated);return `<section class="card"><h3>健康趋势</h3><div class="empty">${hasMultimodal?"暂无可绘制记录（多模态日常观察暂不纳入连续评分趋势，请在历史记录中逐次对比）":"暂无可绘制记录"}</div></section>`;}const pts=rows.map((r,i)=>[45+i*510/Math.max(rows.length-1,1),120-r.scores.reduce((a,b)=>a+b,0)*9]);return `<section class="card"><div class="card-title"><h3>健康趋势 <span class="muted tiny">/ 已完成的真实观察</span></h3></div><svg class="chart" viewBox="0 0 600 150"><polyline points="${pts.map(p=>p.join(",")).join(" ")}" fill="none" stroke="#89a477" stroke-width="3"/>${pts.map(p=>`<circle cx="${p[0]}" cy="${p[1]}" r="4" fill="white" stroke="#89a477" stroke-width="2"/>`).join("")}</svg><div class="insight">趋势用于连续观察，不构成诊断或治疗建议。</div></section>`}
function home(){const s=state.summary,last=state.records[0];return header("每一点变化，都值得被看见。",state.cat?`你好，${esc(state.cat.name)}的家长。`:"先创建猫咪档案，开始第一次观察。")+`<section class="hero"><div class="hero-copy"><div class="eyebrow">A LITTLE ATTENTION. A LOT OF LOVE.</div><h2>它不说，但你可以<br>多懂它一点。</h2><p>${state.capabilities?.provider==="contract-demo"?"当前为流程演示，不会根据照片生成健康结论。":"上传一张照片，完成一次可追溯的健康观察记录。"}</p><button class="btn" data-go="scan">开始观察 →</button></div></section><div class="stats"><div class="stat"><div><p>最近观察</p><strong>${last?recordLabel(last):"尚未观察"}</strong></div></div><div class="stat"><div><p>累计记录</p><strong>${s?.total_observations||0}<em>次</em></strong></div></div><div class="stat"><div><p>近 7 日观察</p><strong>${s?.observed_days_last_7||0}<em>天</em></strong></div></div></div><div class="grid">${trend()}<section class="card"><div class="card-title"><h3>我的猫咪</h3></div>${state.cats.length>1?`<div class="field"><label for="cat-select">当前猫咪</label><select id="cat-select">${state.cats.map(cat=>`<option value="${esc(cat.id)}" ${cat.id===state.cat?.id?"selected":""}>${esc(cat.name)}</option>`).join("")}</select></div>`:""}${state.cat?`<h2>${esc(state.cat.name)}</h2><p class="muted">${esc(state.cat.breed||"未填写品种")} · ${esc(state.cat.coat||"未填写毛色")}</p><div class="cat-details"><div><span>体重</span><b>${esc(state.cat.weight||"—")} kg</b></div><div><span>性别</span><b>${state.cat.sex}</b></div><div><span>绝育</span><b>${state.cat.neutered}</b></div></div>`:"<p class='muted'>尚未创建档案</p>"}${state.cat?'<button class="profile-link" data-go="profile">编辑档案 →</button>':""}<button class="profile-link" data-go="new-cat">新增猫咪 →</button></section></div><section class="card history-card"><div class="card-title"><h3>最近观察</h3><button class="text-button" data-go="history">查看全部 →</button></div>${table()}</section>`}
function scan(){if(!state.cat)return header("先认识一下你的猫咪","创建档案后再开始观察。")+`<button class="btn" data-go="new-cat">创建档案</button>`;const demo=state.capabilities?.environment==="development"&&state.capabilities?.provider==="contract-demo";return header(demo?"验证观察流程":"开始一次健康观察",`为 ${esc(state.cat.name)} 上传照片`)+`<section class="flow card"><div class="card-title"><h3>选择猫脸照片</h3>${demo?'<span class="tag">开发环境合约验证</span>':""}</div><div class="upload ${photo?"has-photo":""}">${photo?`<p>已选择照片，点击此处更换</p>`:`<h3>JPG / PNG / WEBP</h3><p class="muted">最大 8MB</p>`}<input id="photo" type="file" accept="image/jpeg,image/png,image/webp"></div>${demo?'<button class="text-button" id="sample">生成示例图 →</button><div class="field"><label>模拟返回场景</label><select id="scenario">'+Object.entries(riskLabels).map(([k,v])=>`<option value="${k}" ${scenario===k?"selected":""}>${v}</option>`).join("")+'</select></div>':""}${imagePreviewSection()}${state.capabilities?.browse_only?`<p class="insight">当前仅浏览模式：可管理档案及历史，暂不能提交新的观察。</p>`:""}${state.pilot?.enabled?`<p class="insight">受邀试用剩余 ${esc(state.pilot.remaining)} 次（含在途预留）。${state.pilot.open?"合理拒判计次，技术失败不扣次。":"暂不能发起新评估，请检查邀请、期限、额度或联系负责人。历史记录仍可查看。"}</p>`:""}${state.pilot?.enabled?`<label class="check"><input id="upload-training" type="checkbox" ${state.training?"checked":""}>允许本账户照片进入待筛选训练池；关闭会撤回已有待筛选样本，不影响评估。模型评分仅为预标注。</label><p class="muted">原图及训练副本自首次上传保留30天；撤回训练不承诺消除已训练模型的影响。</p>`:""}${forceReanalysis?`<p class="insight">本次为主动重新分析。取得有效结果或合理拒判会占用一次额度。</p>`:""}<label class="check"><input id="consent" type="checkbox">${state.capabilities?.face_analysis?.observation?.external_processing?"我同意将照片交由配置的外部 AI 看图服务处理，用于本次观察参考。":"我同意将照片上传并仅用于本次分析。"}</label><div class="actions"><button class="btn" id="analyze" ${busy||state.capabilities?.browse_only||(state.pilot?.enabled&&!state.pilot.open)||(state.capabilities?.face_analysis?.observation?.enabled&&!state.capabilities.face_analysis.observation.configured)?"disabled":""}>上传并开始观察 →</button></div><p class="footer">${state.capabilities?.face_analysis?.observation?.configured?"系统自动定位猫脸及关键点，并保留完整照片进行观察；请拍到肩部。":state.capabilities?.face_analysis?.observation?.enabled?"AI 看图尚未配置完成，请在后台配置模型和密钥。":"健康评分尚未接入；关键点预览用于面部位置确认。"}</p></section>`}
function imagePreviewSection(){return photo?`<section class="face-box-panel"><img class="selected-photo" src="${esc(photo)}" alt="待观察的猫咪照片"><p class="muted">确认授权后，系统自动定位猫脸并分析；请尽量拍到双耳、胡须和肩部。</p></section>`:""}
async function bindAutomaticLocalization(){
  const canvas=$("#auto-face-canvas"),record=result,userId=api.tokens?.user_id;
  if(page!=="result"||!canvas||!canvas.getContext||!record?.observation?.localization||typeof api.mediaImage!=="function"||typeof PetMindFaceBox==="undefined")return;
  let url;
  try{
    const blob=await api.mediaImage(record.media_id);
    if(!canvas.isConnected||result?.id!==record.id||api.tokens?.user_id!==userId)return;
    url=URL.createObjectURL(blob);
    await PetMindFaceBox.show(canvas,url,record.observation.localization);
  }catch(e){if(canvas.isConnected){const label=$("#localization-image-status");if(label)label.textContent="照片暂时无法加载，定位记录及观察结果已保留。"}}
  finally{if(url)URL.revokeObjectURL(url)}
}
function profile(){const c=profileNew?{}:state.cat||{};const fields=[["name","猫咪名称 *","text",c.name],["birth","出生日期 *","date",c.birth],["breed","品种","text",c.breed],["coat_color","毛色","text",c.coat_color],["weight","体重（kg）","number",c.weight],["condition","慢性疾病","text",c.condition],["surgery","近期手术","text",c.surgery]];return header(profileNew?"新增猫咪档案":"猫咪档案","档案保存在当前账户中。")+`<form id="profile-form" class="flow card"><div class="form-grid">${fields.map(([k,l,t,v])=>`<div class="field"><label>${l}</label><input name="${k}" type="${t}" value="${esc(v||"")}" ${["name","birth"].includes(k)?"required":""}></div>`).join("")}<div class="field"><label>性别</label><select name="sex">${["男孩子","女孩子","未知"].map(v=>`<option ${v===c.sex?"selected":""}>${v}</option>`).join("")}</select></div><div class="field"><label>毛长</label><select name="coat_length">${[["unknown","未知"],["short","短毛"],["long","长毛"]].map(([value,label])=>`<option value="${value}" ${value===(c.coat_length||"unknown")?"selected":""}>${label}</option>`).join("")}</select></div><div class="field"><label>绝育状态</label><select name="neutered">${["未知","已绝育","未绝育"].map(v=>`<option ${v===c.neutered?"selected":""}>${v}</option>`).join("")}</select></div></div><div class="actions">${!profileNew&&state.cat?'<button type="button" class="btn secondary" id="delete-cat">删除档案</button>':""}<button class="btn">保存档案</button></div></form>`}
const observationFailureHints={
  face_not_present:"未找到清晰猫脸，请让猫咪面部进入画面。",
  face_angle_invalid:"面部角度较大，请尽量从正面拍摄。",
  image_blurry:"照片模糊，请对焦后重新拍摄。",
  brightness_invalid:"光线不足或过亮，请使用柔和、均匀的光线。",
  evaluation_deadline_exceeded:"本次评估超过2分钟，未取得结果，不扣用户次数。可主动重试。",
  face_occluded:"面部受到遮挡，请完整拍到双耳、眼睛和口鼻。",
  eyes_not_visible:"眼睛未清晰露出，请调整拍摄角度。",
  ears_not_visible:"耳朵未完整入镜，请稍微拉远镜头。",
  muzzle_not_visible:"口鼻未清晰露出，请避免遮挡。",
  out_of_distribution:"当前照片超出模型适用范围，本次无法判断。",
};
function multimodalObservation(record){
  const report=record.observation, summary=record.observationSummary;
  const complete=report.image_usable&&summary?.total!=null&&summary?.scorable_count>=4&&summary?.max_score===2*summary.scorable_count;
  const needsVet=complete&&summary.action==="contact_vet";
  const units=[["ears","耳朵位置"],["eyes","眼眶收紧"],["muzzle","口鼻紧张"],["whiskers","胡须位置"],["head","头部姿态"]];
  return `<div class="result-top"><span class="status pending">AI 日常观察参考</span><h2>${summary?.marker_text?esc(summary.marker_text):needsVet?"建议联系兽医":!report.image_usable?"这张照片无法用于观察":"本次照片中的可见表现"}</h2><p>${esc(report.summary)}</p><p class="muted">由多模态模型生成，未经临床验证；不代表疼痛概率。</p>${record.cacheSource?`<p class="muted">复用此前结果，未再次调用或扣次。原观察时间：${esc(fmt(record.sourceCompleted))}</p>`:""}${record.imageExpired?`<p class="muted">原图已过期，当前仅保留文字观察记录。</p>`:""}</div>
    ${complete?`<div class="insight"><strong>AI 估计 FGS 参考分：${esc(summary.total)} / ${esc(summary.max_score)}</strong><p>${needsVet?"达到联系兽医的参考阈值，请结合猫咪状态咨询兽医。":"参考分较低不等于没有疼痛，请留意食欲和活动变化。"}</p></div>`:'<div class="insight">可评分项目不足，未生成参考总分。</div>'}
    ${report.localization?`<section class="face-box-panel"><h3>自动识别与定位</h3><p>${esc(report.localization.note)}</p><canvas id="auto-face-canvas" aria-label="自动检测猫脸和关键点结果"></canvas><p id="localization-image-status" class="muted">定位由模型自动生成，仅供观察参考。</p></section>`:""}
    <p class="muted">可评分 ${esc(summary?.scorable_count??0)} / 5 项，缺失项不计零。模型：${esc(record.model)}，协议：${esc(record.contract||"历史记录")}，请求：${esc(record.trace||"未提供")}</p>
    <div class="observation-units">${units.map(([key,label])=>{const u=report.units[key];return `<div class="insight"><strong>${label} · ${report.image_usable&&Number.isInteger(u?.score)?`${u.score} / 2`:"无法判断"}</strong><p>${esc(u?.evidence||"未提供观察依据")}</p>${u?.unscorable_reason?`<p class="muted">原因：${esc(u.unscorable_reason)}</p>`:""}</div>`;}).join("")}</div>
    <div class="insight"><strong>下一步建议</strong>${report.next_steps.map(text=>`<p>${esc(text)}</p>`).join("")}</div>
    <div class="insight"><strong>本次观察的限制</strong>${report.limitations.map(text=>`<p>${esc(text)}</p>`).join("")}</div>`;
}
function ownerObservation(record){
  if(record.observation&&!record.simulated)return multimodalObservation(record);
  const complete=record.status==="succeeded"&&record.fgsSummary&&
    record.scores?.length===5&&record.scores.every(n=>Number.isInteger(n)&&n>=0&&n<=2);
  const summary=complete?record.fgsSummary:null;
  const needsVet=summary?.action==="contact_vet";
  const title=!summary?"这次照片还不足以形成完整参考":needsVet?"建议联系兽医":"本次参考分较低，继续留意日常变化";
  const evidence=record.explanation||"分析服务未提供具体可见表现，本次不补写观察依据。";
  const hint=observationFailureHints[record.failure]||"请在猫咪清醒、自然状态下，拍清双耳、眼睛、口鼻、胡须和肩部。";
  return `<div class="result-top"><span class="status ${summary?(needsVet?"medium":"low"):"pending"}">主人观察参考</span><h2>${title}</h2><p class="muted">用于日常留意变化；参考分不代表疼痛概率或整体健康程度。</p></div>
    <div class="insight"><strong>观察依据</strong><p>${esc(evidence)}</p></div>
    ${summary?`<div class="insight"><strong>FGS 参考分：${esc(summary.total)} / ${esc(summary.max_score)}</strong><p>${esc(summary.interpretation)}</p></div>`:`<div class="insight"><strong>未生成完整参考总分</strong><p>${esc(hint)}</p></div>`}
    <div class="scores">${["耳朵位置","眼眶收紧","口鼻紧张","胡须变化","头部位置"].map((name,i)=>`<div class="score">${name}<b>${summary?`${record.scores[i]} / 2`:"无法判断"}</b></div>`).join("")}</div>
    <div class="insight"><strong>下一步建议</strong><p>${needsVet?"将照片、近期变化和观察记录提供给兽医，咨询是否需要进一步评估。":"结合平时状态，留意食欲、活动、躲藏和互动是否发生变化；持续异常时联系兽医。"}</p><p>在相近光线和角度下再次拍摄，便于对照历史照片。低参考分不能单独排除疼痛。</p></div>`;
}
const analysisFailureHints={
  provider_auth_failed:"看图服务鉴权失败，请管理员检查后台 API 密钥和访问权限。",
  provider_not_configured:"看图服务尚未配置，请管理员填写后台模型和密钥。",
  external_consent_required:"本次照片缺少外部 AI 处理授权，请重新上传并确认授权。",
  provider_incomplete:"看图服务返回内容不完整，本次未生成观察结果，请稍后重新发起。",
  provider_refused:"看图服务未能分析这张照片，请换一张清晰的猫咪照片。",
  provider_contract_invalid:"看图服务返回格式不符合要求，本次未生成观察结果。",
  provider_unavailable:"看图服务暂不可用，请稍后再试；持续失败时请管理员检查服务配置与额度。",
  storage_unavailable:"照片读取暂时不可用，请稍后重试。",
  internal_error:"后台处理发生内部异常，本次未生成观察结果，请稍后重试。",
};
function resultPage(){if(!result)return "";if(result.simulated&&["succeeded","unable"].includes(result.status))return header("流程验证完成",fmt(result.date))+`<section class="flow card"><div class="result-top"><span class="status pending">演示记录</span><h2>本次仅验证上传与任务流程</h2><p class="muted">合约模拟 Provider 不读取照片，也不产生疼痛判断或健康评分。</p></div><div class="actions"><button class="btn secondary" id="delete-record">删除演示记录</button><button class="btn" data-go="history">查看历史记录</button></div><p class="footer">模型：${esc(result.model)} · 数据集：${esc(result.dataset)}</p></section>`;if(result.status!=="succeeded"&&result.status!=="unable")return header("观察任务",fmt(result.date))+`<section class="flow card"><div class="result-top"><span class="status pending">${recordLabel(result)}</span><h2>${recordLabel(result)}</h2><p class="muted">${result.status==="failed"&&analysisFailureHints[result.failure]?esc(analysisFailureHints[result.failure]):result.status==="failed"&&result.failure==="provider_timeout"?"模型服务响应超时，本次任务未产生健康观察结论。可稍后重新发起观察。":result.status==="failed"||result.status==="cancelled"?"本次任务未产生健康观察结论。":"任务已保存，可稍后刷新查看进度。"}</p></div><div class="actions"><button class="btn secondary" data-go="history">查看历史记录</button><button class="btn" id="refresh-analysis">刷新状态</button>${result.status==="failed"?`<button class="btn secondary" id="retry-analysis">主动重试</button>`:""}</div><p class="footer">任务编号：${esc(result.id)}</p></section>`;const fb=result.feedback,fbUnderstanding=fb?.understands_result===true?"yes":fb?.understands_result===false?"no":"",fbAgreement=fb?.agreement||"uncertain",fbVisit=fb?.vet_visit||"undisclosed";return header("日常观察参考",fmt(result.date))+`<section class="flow card">${ownerObservation(result)}${fb?'<p class="muted">已保存反馈，可按需修改后重新保存。</p>':""}<div class="field"><label for="understanding">你能理解评分标记及其依据吗？</label><select id="understanding"><option value="" ${fbUnderstanding===""?"selected":""}>暂不反馈</option><option value="yes" ${fbUnderstanding==="yes"?"selected":""}>能理解</option><option value="no" ${fbUnderstanding==="no"?"selected":""}>不能理解</option></select></div><div class="field"><label>结果是否符合你的观察？</label><select id="agreement"><option value="uncertain" ${fbAgreement==="uncertain"?"selected":""}>不确定</option><option value="agree" ${fbAgreement==="agree"?"selected":""}>基本符合</option><option value="disagree" ${fbAgreement==="disagree"?"selected":""}>不符合</option></select></div><div class="field"><label>之后是否前往医院？</label><select id="visit"><option value="undisclosed" ${fbVisit==="undisclosed"?"selected":""}>暂不填写</option><option value="no" ${fbVisit==="no"?"selected":""}>没有</option><option value="yes" ${fbVisit==="yes"?"selected":""}>是</option></select></div><div class="actions"><button class="btn secondary" id="delete-record">删除记录</button>${result.observation?`<button class="btn secondary" id="export-observation">导出模型观察</button><button class="btn secondary" id="retry-analysis">重新分析</button>`:""}<button class="btn" id="save-feedback">保存反馈</button></div><p class="footer">结果不能替代兽医检查、诊断或治疗。若猫咪持续异常，请及时咨询兽医。<br>模型：${esc(result.model)} · 数据集：${esc(result.dataset)}</p></section>`}
function settings(){const reg=api.tokens?.user_kind==="registered";return header("账户与隐私","管理登录、授权和数据。")+`<section class="flow card"><div class="settings-row"><div><h3>${reg?esc(api.tokens.email):"游客账户"}</h3><p>${reg?"可在其他设备登录。":"注册后保留当前游客数据。"}</p></div><button class="btn secondary" id="auth">登录 / 注册</button></div>${reg?`<div class="settings-row"><div><h3>退出当前设备</h3><p>撤销当前会话，云端数据保留。</p></div><button class="btn secondary" id="logout">退出</button></div>`:""}${state.pilot?.enabled&&!state.pilot.invited?`<div class="field"><label for="pilot-code">试用邀请码</label><input id="pilot-code" autocomplete="off"><button class="btn secondary" id="claim-pilot">激活邀请</button></div>`:""}<div class="settings-row"><div><h3>允许用于改善 AI</h3><p>新试用用户默认开启，上传前可关闭；关闭不影响评估，既有选择继续保留。</p></div><input id="training" type="checkbox" ${state.training?"checked":""}></div><div class="settings-row"><div><h3>删除账户与全部数据</h3><p>此操作不可恢复。</p></div><button class="btn danger" id="clear">删除全部数据</button></div></section>`}
function render(){const body=page==="home"?home():page==="scan"?scan():page==="profile"?profile():page==="result"?resultPage():page==="settings"?settings():page==="history"?header("历史记录",state.cat?`查看 ${esc(state.cat.name)} 的所有已保存记录。`:"请先创建猫咪档案。")+`<section class="card">${table(true)}</section>`:page==="trend"?header("健康趋势",state.cat?`持续记录 ${esc(state.cat.name)} 的变化。`:"请先创建猫咪档案。")+trend():header("任务处理中","照片已上传，等待任务服务返回。")+`<section class="flow card result-top"><h2>请稍候</h2><div class="progress"><div></div></div></section>`;$("#app").innerHTML=`<aside class="sidebar"><div class="brand">PetMind<small>懂它，更多一点</small></div><nav class="nav">${[["home","健康概览"],["scan","开始观察"],["profile","猫咪档案"],["history","历史记录"],["trend","健康趋势"]].map(([p,l])=>`<button class="${page===p?"active":""}" data-go="${p}">${l}</button>`).join("")}</nav><button class="account" data-go="settings"><span class="avatar">${esc(api.tokens?.email?.[0]?.toUpperCase()||"访")}</span><span>${api.tokens?.user_kind==="registered"?"已登录":"游客账户"}</span></button></aside><main class="main"><header class="topbar"><div class="topbar-left">我的健康空间 / ${page}</div><div><span class="pill"><span class="dot"></span>${state.capabilities?.face_analysis?.observation?.configured?"AI 看图已配置 · 日常观察参考":state.capabilities?.face_analysis?.observation?.enabled?"AI 看图待配置":state.capabilities?.face_analysis?.landmark_preview?.available?"关键点预览已接入 · 健康评分待接入":"API 已接入 · 识别接口待接入"}</span><button data-go="settings">设置</button></div></header>${body}<footer class="footer">PetMind 只提供健康观察辅助信息，不能替代兽医诊断。</footer></main>`;bind()}
function confirmBox(title,body,fn){$("#modal-root").innerHTML=`<div class="modal-backdrop"><section class="modal"><h2>${title}</h2><p class="muted">${body}</p><div class="actions"><button class="btn secondary" id="cancel">取消</button><button class="btn danger" id="confirm">确认删除</button></div></section></div>`;$("#cancel").onclick=()=>$("#modal-root").innerHTML="";$("#confirm").onclick=async()=>{try{await fn();$("#modal-root").innerHTML=""}catch(e){toast(err(e))}}}
async function exportModelObservation(){
 const id=result?.id,catId=state.cat?.id,accountId=api.tokens?.user_id,session=api.tokens;
 const sameAccount=()=>accountId?api.tokens?.user_id===accountId:api.tokens===session;
 const current=()=>sameAccount()&&result?.id===id&&state.cat?.id===catId&&page==="result";
 try {
  const data=await api.exportObservation(id);
  if(!current())return;
  $("#modal-root").innerHTML=`<div class="modal-backdrop"><section class="modal"><h2>导出模型观察</h2><p>保留图片标识与模型来源，不包含人工训练标签。可复制 JSON 或下载备份。</p><textarea id="model-export-json" aria-label="模型观察 JSON" readonly style="width:100%;height:260px"></textarea><div class="actions"><button class="btn secondary" id="close-export">关闭</button><button class="btn" id="download-export">下载 JSON</button></div></section></div>`;
  const content=JSON.stringify(data,null,2);$("#model-export-json").value=content;
  $("#close-export").onclick=()=>$("#modal-root").innerHTML="";
  $("#download-export").onclick=()=>{if(!current()){$("#modal-root").innerHTML="";return;}const url=URL.createObjectURL(new Blob([content],{type:"application/json"}));const a=document.createElement("a");a.href=url;a.download=`petmind-model-${id}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
 }catch(e){if(current())toast(err(e));}
}
function authModal(){const guest=api.tokens?.user_kind!=="registered";$("#modal-root").innerHTML=`<div class="modal-backdrop"><form class="modal" id="auth-form"><button type="button" class="close" id="close">×</button><h2>账户登录</h2><div class="field"><label>邮箱</label><input name="email" type="email" required></div><div class="field"><label>密码（至少 8 位）</label><input name="password" type="password" minlength="8" required></div><div class="field"><label>试用邀请码（受邀注册时填写）</label><input name="invite_code" autocomplete="off"></div><div class="actions"><button type="button" class="btn secondary" id="register">${guest?"注册并保留数据":"注册新账户"}</button><button class="btn">登录</button></div></form></div>`;$("#close").onclick=()=>$("#modal-root").innerHTML="";$("#auth-form").onsubmit=e=>authAction(e,"login");$("#register").onclick=()=>authAction({preventDefault(){},currentTarget:$("#auth-form")},guest?"upgrade":"register")}
async function authAction(e,mode){e.preventDefault();const d=Object.fromEntries(new FormData(e.currentTarget));try{await api[mode](d.email,d.password,d.invite_code||undefined);clearPrivateDraft();$("#modal-root").innerHTML="";await refresh();go("home");toast(mode==="login"?"登录成功":"账户创建成功")}catch(x){toast(err(x))}}
async function sampleFile(){const c=document.createElement("canvas");c.width=600;c.height=450;const x=c.getContext("2d");x.fillStyle="#eaf0df";x.fillRect(0,0,600,450);x.fillStyle="#c69462";x.beginPath();x.arc(300,225,130,0,Math.PI*2);x.fill();const b=await new Promise(r=>c.toBlob(r,"image/png"));return new File([b],"petmind-demo.png",{type:"image/png"})}
async function loadMore(){if(loadingMore||!state.cat||!state.nextCursor)return;loadingMore=true;const catId=state.cat.id,cursor=state.nextCursor;try{const next=await api.analyses(catId,cursor);if(state.cat?.id!==catId||state.nextCursor!==cursor)return;const seen=new Set(state.records.map(r=>r.id));state.records.push(...next.items.map(recordFrom).filter(r=>!seen.has(r.id)));state.nextCursor=next.next_cursor;render()}catch(e){toast(err(e))}finally{loadingMore=false}}
function bind(){bindAutomaticLocalization();document.querySelectorAll("[data-go]").forEach(b=>b.onclick=()=>go(b.dataset.go));document.querySelectorAll("[data-record]").forEach(b=>b.onclick=()=>{result=state.records.find(r=>r.id===b.dataset.record);go("result")});const on=(s,k,f)=>{if($(s))$(s)[k]=f};on("#load-more","onclick",loadMore);on("#retry-analysis","onclick",async()=>{
 const record=result,account=api.tokens?.user_id;
 try{const blob=await api.mediaImage(record.media_id);if(result!==record||api.tokens?.user_id!==account)return;
 photoFile=new File([blob],"retry-photo.jpg",{type:blob.type||"image/jpeg"});setPhotoUrl(URL.createObjectURL(photoFile));forceReanalysis=true;go("scan");
 }catch(e){toast("无法读取原图，请重新选择照片。"+err(e));}});on("#export-observation","onclick",exportModelObservation);on("#cat-select","onchange",e=>selectCat(e.target.value));on("#refresh-analysis","onclick",async()=>{const actor=api.tokens?.user_id,record=result;try{const received=await api.analysis(record.id);if(actor!==api.tokens?.user_id||result!==record)return;result=recordFrom(received);await refresh();if(actor===api.tokens?.user_id)go("result")}catch(e){toast(err(e))}});on("#photo","onchange",e=>{const f=e.target.files[0];if(!f)return;if(f.size>8*1024*1024)return toast("照片不能超过 8MB");photoFile=f;forceReanalysis=false;const r=new FileReader();r.onload=()=>{if(photoFile!==f)return;setPhotoUrl(r.result);render()};r.readAsDataURL(f)});on("#sample","onclick",async()=>{photoFile=await sampleFile();setPhotoUrl(URL.createObjectURL(photoFile));render()});on("#scenario","onchange",e=>scenario=e.target.value);on("#analyze","onclick",async()=>{if(trainingPending)return toast("正在保存训练偏好，请稍候");if(!photoFile)return toast("请先选择照片");if(!$("#consent").checked)return toast("请确认单次分析授权");const submittedAccount=api.tokens?.user_id,submittedCat=state.cat.id,submittedFile=photoFile;busy=true;go("analyzing");try{const demo=state.capabilities?.environment==="development"&&state.capabilities?.provider==="contract-demo";const received=await api.uploadAndAnalyze(photoFile,state.cat.id,demo?scenario:null,Boolean(state.capabilities?.face_analysis?.observation?.external_processing),Boolean(state.pilot?.enabled&&state.training),forceReanalysis);if(api.tokens?.user_id!==submittedAccount||state.cat?.id!==submittedCat||photoFile!==submittedFile){busy=false;return;}result=recordFrom(received);await refresh();busy=false;forceReanalysis=false;if(api.tokens?.user_id===submittedAccount&&state.cat?.id===submittedCat)go("result")}catch(e){busy=false;if(api.tokens?.user_id===submittedAccount&&state.cat?.id===submittedCat){go("scan");toast(err(e));}}});on("#save-feedback","onclick",async()=>{try{await api.feedback(result.id,{agreement:$("#agreement").value,vet_visit:$("#visit").value,understands_result:$("#understanding")?.value===""?null:$("#understanding")?.value==="yes",notes:null});await refresh();go("history");toast("反馈已保存")}catch(e){toast(err(e))}});on("#profile-form","onsubmit",async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target)),body={name:d.name.trim(),birth_date:d.birth,breed:d.breed||null,coat_color:d.coat_color||null,coat_length:d.coat_length,weight_kg:d.weight?Number(d.weight):null,sex:{男孩子:"male",女孩子:"female",未知:"unknown"}[d.sex],neutered:{已绝育:"yes",未绝育:"no",未知:"unknown"}[d.neutered],chronic_conditions:d.condition||null,recent_surgery:d.surgery||null};try{const saved=profileNew||!state.cat?await api.createCat(body):await api.updateCat(state.cat.id,body);state.cat=catFrom(saved);profileNew=false;await refresh();go("home");toast("档案已保存")}catch(x){toast(err(x))}});on("#upload-training","onchange",async e=>{const actor=api.tokens?.user_id;trainingPending=true;try{await api.updateConsent(e.target.checked);if(api.tokens?.user_id===actor)state.training=e.target.checked;}catch(x){e.target.checked=!e.target.checked;toast(err(x));}finally{trainingPending=false;}});on("#training","onchange",async e=>{try{await api.updateConsent(e.target.checked);state.training=e.target.checked;toast("偏好已保存")}catch(x){e.target.checked=!e.target.checked;toast(err(x))}});on("#claim-pilot","onclick",async()=>{try{await api.claimPilot($("#pilot-code").value);await refresh();toast("邀请已激活");}catch(e){toast(err(e));}});on("#auth","onclick",authModal);on("#logout","onclick",async()=>{await api.logout();clearPrivateDraft();$("#modal-root").innerHTML="";state={cats:[],cat:null,records:[],nextCursor:null,training:false,summary:null,capabilities:null};await refresh();go("home")});on("#delete-record","onclick",()=>confirmBox("删除观察记录？","记录、反馈和照片将被删除。",async()=>{await api.deleteAnalysis(result);result=null;await refresh();go("history")}));on("#delete-cat","onclick",()=>confirmBox("删除猫咪档案？","档案和关联记录将被删除。",async()=>{await api.deleteCat(state.cat.id);await refresh();go("home")}));on("#clear","onclick",()=>confirmBox("删除账户与全部数据？","此操作无法恢复。",async()=>{await api.deleteAccount();clearPrivateDraft();$("#modal-root").innerHTML="";state={cats:[],cat:null,records:[],nextCursor:null,training:false,summary:null,capabilities:null};await refresh();go("home")}))}
// Wave 2 bootstraps below.  Keeping the legacy helpers above maintains
// compatibility with persisted pre-contract records while the live UI uses
// the contract-first renderer.

const pmUI = typeof window !== "undefined" ? window.PetMindUI : null;
const pmQualityTier = score => pmUI?.qualityTier ? pmUI.qualityTier(score) : (Number(score) >= 80 ? "pass" : Number(score) >= 60 ? "caution" : "reject");
let pmQuality = null, pmQualityLoading = false, pmCaptureChecks = {cat:false,frontal:false,eyes:false,ears:false,muzzle:false,sharp:false,light:false};
let pmCameraStream = null, pmFaceBox = null, pmLandmarks = null, pmTrendDays = 7, pmTrendData = null, pmHistoryRisk = "", pmHistoryStatus = "";
let pmAnalysisStep = 0, pmCurrentAnalysis = null, pmCaptureTraining = true, pmAnalysisConsent = true, pmOpened = false, pmFeedbackAgreement = null;

function pmSafeTrack(eventName, payload = {}) {
  if (typeof api.trackEvent !== "function") return;
  Promise.resolve(api.trackEvent(eventName, payload)).catch(() => {});
}
function pmCat(raw) {
  const mapped = catFrom(raw);
  return Object.assign(mapped, {raw,age_months:raw.age_months ?? null,birth_date:raw.birth_date ?? null,recent_surgery:raw.recent_surgery ?? null,chronic_conditions:raw.chronic_conditions ?? null});
}
function pmRecord(raw) {
  return Object.assign(recordFrom(raw), {raw,units:raw.fgs?.units || null,fgs:raw.fgs || null,pain_score:raw.pain_score ?? null,completed_at:raw.completed_at ?? null});
}
function pmTop(title, subtitle = "", actions = "") {
  // The compact bar carries brand + cat context on mobile; the page heading is the single <h1>.
  const mark = pmUI?.logo ? pmUI.logo({size:28,className:"pm-topbar__mark"}) : "";
  const context = state.cat && !profileNew ? `<span class="pm-topbar__ctx">${esc(state.cat.name)}</span>` : "";
  return `<header class="pm-topbar"><div class="pm-topbar__brand">${mark}<span class="pm-topbar__title">PetMind</span>${context}</div><div class="pm-topbar__actions">${actions}</div></header><div class="pm-page-head"><h1>${title}</h1>${subtitle ? `<p>${subtitle}</p>` : ""}</div>`;
}
function pmIcon(name, size = 20) { return pmUI?.icon ? pmUI.icon(name,{size}) : ""; }
function pmEmpty(title, body, cta = "", compact = false) {
  const art = pmUI?.illustration ? pmUI.illustration("empty") : "";
  return `<div class="pm-empty${compact ? " pm-empty--compact" : ""}">${art}<h3>${title}</h3><p>${body}</p>${cta}</div>`;
}
// Simulated contract-demo records must never read like a clinical risk level.
function pmRecordBadge(row) {
  if (row.simulated) return `<span class="pm-pill pm-pill--sample">演示记录</span>`;
  if (!["succeeded","unable"].includes(row.status)) return `<span class="pm-pill pm-pill--outline">${esc(analysisStatusLabels[row.status] || "等待结果")}</span>`;
  if (isLocalPainModel(row.model)) return `<span class="pm-pill pm-pill--outline">${esc(recordLabel(row))}</span>`;
  return pmUI?.riskBadge ? pmUI.riskBadge(pmRisk(row.risk)) : esc(recordLabel(row));
}
function pmTrendEmptyReason(days) {
  const real = state.records.some(row => !row.simulated && row.status === "succeeded");
  const demo = state.records.some(row => row.simulated);
  const cta = `<button class="pm-btn pm-btn--secondary pm-btn--sm" data-go="capture">${pmIcon("camera",18)}开始观察</button>`;
  if (real) return {title:`近 ${days} 日暂无可绘制记录`,body:"可切换到更长的时间范围，或在相近光线下继续定期观察。",cta};
  if (demo) return {title:"演示记录不计入趋势",body:"当前为流程演示模式。演示结果不会进入疼痛风险趋势与个体基线，以免被误读为真实健康变化。",cta:""};
  return {title:"还没有可绘制的观察",body:"完成第一次健康观察后，这里会显示连续变化曲线。",cta};
}
function pmAvatar(cat, size = "lg") {
  return pmUI?.avatar ? pmUI.avatar({coat: cat?.coat_color || "ginger", size, name: cat?.name || "猫"}) : `<span class="pm-avatar pm-avatar--${size}">${esc(cat?.name?.slice(0,1) || "猫")}</span>`;
}
function pmCats() {
  return `<div class="pm-cat-switcher" aria-label="切换猫咪">${state.cats.map(cat => `<button class="pm-cat-chip ${cat.id === state.cat?.id ? "is-active" : ""}" data-cat="${esc(cat.id)}">${pmAvatar(cat,"sm")}<span>${esc(cat.name)}</span></button>`).join("")}<button class="pm-cat-chip pm-cat-chip--add" data-go="new-cat" aria-label="新增猫咪"><span class="pm-avatar pm-avatar--sm">${pmIcon("plus",22) || "＋"}</span><span>添加</span></button></div>`;
}
const pmQualityKeys = ["face_present","face_angle","blur","brightness","occlusion","eyes_visible","ears_visible","muzzle_visible"];
// QUALITY_DIMS is an array of {key,label}: map by its .key (Object.keys would yield "0".."7").
function pmDimensions(checks = {}, score = null) {
  const names = Array.isArray(pmUI?.QUALITY_DIMS) ? pmUI.QUALITY_DIMS.map(dim => dim.key) : pmQualityKeys;
  const tier = pmQualityTier(score);
  const state = value => pmUI?.qualityState ? pmUI.qualityState(value,tier) : value === true ? "ok" : value === false ? "fail" : tier === "pass" ? "ok" : "warn";
  return Object.fromEntries(names.map(key => [key, state((checks || {})[key])]));
}
function pmRisk(risk) { return pmUI?.normalizeRisk ? pmUI.normalizeRisk(risk) : (["low","medium","high"].includes(risk) ? risk : "unable"); }
function pmDate(value) { try { return value ? new Date(value).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"}) : "—"; } catch (_) { return "—"; } }
function pmStopCamera() { if (pmCameraStream?.getTracks) pmCameraStream.getTracks().forEach(track => track.stop()); pmCameraStream = null; }
function pmEventForAnalysis(row) {
  if (row.status === "unable") pmSafeTrack("analysis_uncertain", {cat_id:row.raw?.cat_id || state.cat?.id,analysis_id:row.id});
  if (row.status === "succeeded") {
    pmSafeTrack("analysis_success", {cat_id:row.raw?.cat_id || state.cat?.id,analysis_id:row.id});
    if (["low","medium","high"].includes(row.risk)) pmSafeTrack("risk_" + row.risk, {cat_id:row.raw?.cat_id || state.cat?.id,analysis_id:row.id});
  }
}

loadCatData = async function (catId) {
  const loadId = ++catLoadId;
  const [list, summary] = await Promise.all([api.analyses(catId), api.summary(catId)]);
  if (state.cat?.id !== catId || loadId !== catLoadId) return;
  state.records = (list.items || []).map(pmRecord);
  state.nextCursor = list.next_cursor;
  state.summary = summary;
};
refresh = async function (options = {createGuest:true}) {
  const generation = catLoadId;
  let account;
  try {
    const session = await api.ensureSession(options);
    if (options.createGuest === false && session === null) {
      state = {cats:[],cat:null,records:[],nextCursor:null,training:false,summary:null,capabilities:null,pilot:null};
      page = "launch"; render(); return;
    }
    account = api.tokens?.user_id;
    const pilot = typeof api.pilotStatus === "function" ? api.pilotStatus().catch(() => null) : Promise.resolve(null);
    const [cats, consent, capabilities, pilotStatus] = await Promise.all([api.cats(), api.consents(), api.capabilities(), pilot]);
    if (generation !== catLoadId || account !== api.tokens?.user_id) return;
    const selectedId = state.cat?.id;
    state.cats = (cats || []).map(pmCat);
    state.cat = state.cats.find(cat => cat.id === selectedId) || state.cats[0] || null;
    state.training = Boolean(consent?.training_consent);
    state.capabilities = capabilities || {};
    state.pilot = pilotStatus;
    if (state.cat) await loadCatData(state.cat.id);
    else { state.records=[]; state.nextCursor=null; state.summary=null; }
    if (!pmOpened) { pmOpened = true; pmSafeTrack("app_open"); }
    if (page === "launch") page = state.cat ? "home" : "profile";
    render();
  } catch (error) {
    if (generation !== catLoadId || (account && account !== api.tokens?.user_id)) return;
    render(); toast("无法连接服务：" + err(error));
  }
};
selectCat = async function (catId) {
  const cat = state.cats.find(item => item.id === catId);
  if (!cat || cat.id === state.cat?.id) return;
  state.cat = cat; state.records=[]; state.nextCursor=null; state.summary=null; result=null;
  pmQuality = null; pmTrendData = null; pmStopCamera(); setPhotoUrl(""); photoFile = null;
  render();
  try { await loadCatData(catId); if (state.cat?.id === catId) render(); } catch (error) { toast(err(error)); }
};
go = function (target) {
  const routes = {capture:"scan",me:"settings"};
  const next = routes[target] || target;
  profileNew = next === "new-cat";
  page = profileNew ? "profile" : next;
  if (page === "scan") pmSafeTrack("start_scan", {cat_id:state.cat?.id});
  if (page === "history") pmSafeTrack("open_history", {cat_id:state.cat?.id});
  if (page === "trend") { pmSafeTrack("open_trend", {cat_id:state.cat?.id}); pmLoadTrends(); }
  if (page === "settings") pmLoadSettings();
  render();
  if (typeof scrollTo === "function") scrollTo(0,0);
};

function pmHome() {
  const summary = state.summary || {};
  const latest = summary.latest_analysis || null;
  const today = summary.observed_today;
  const demoLatest = Boolean(latest?.simulated);
  const risk = pmRisk(summary.today_risk_level || latest?.risk_level);
  const values = (summary.recent_7d_points || []).map(point => Number(point.pain_score ?? point.value)).filter(Number.isFinite);
  const spark = values.length && pmUI?.sparkline ? pmUI.sparkline(values,{width:260,height:64,label:"近 7 日观察趋势"}) : "";
  const lastTime = `最近分析时间：${pmDate(summary.latest_observation_at)}`;
  let eyebrow = "今日观察", headline = "今天还没有进行健康观察。", line = "拍一张清晰的正脸照，大约 1 分钟即可完成。";
  if (!state.cat) { eyebrow = "开始之前"; headline = "先创建一份猫咪档案"; line = "档案用于组织属于这只猫咪的观察记录。"; }
  else if (today && demoLatest) { eyebrow = "今日观察 · 流程演示"; headline = "最近一次为演示记录"; line = `演示数据不生成疼痛风险结论。${lastTime}`; }
  else if (today) { eyebrow = "今日疼痛风险"; headline = pmUI?.riskBadge ? pmUI.riskBadge(risk,{large:true}) : esc(recordLabel({risk})); line = lastTime; }
  const quality = latest?.quality_score;
  const fact = (label,value,unit = "") => `<div class="pm-fact"><span class="pm-fact__label">${label}</span><strong class="pm-fact__value pm-num">${value}${unit ? `<em>${unit}</em>` : ""}</strong></div>`;
  const empty = pmTrendEmptyReason(7);
  return pmTop("健康概览",state.cat ? `今天也陪 ${esc(state.cat.name)} 好好观察。` : "先创建一份猫咪档案。") +
    `<div class="pm-stack pm-stack--lg">${pmCats()}<section class="pm-today"><div class="pm-today__main"><div class="pm-today__cat">${pmAvatar(state.cat,"lg")}<div><div class="pm-today__name">${esc(state.cat?.name || "你的猫咪")}</div><div class="pm-today__meta">${esc([state.cat?.breed || "待完善品种",state.cat?.coat_color,({short:"短毛",long:"长毛"})[state.cat?.coat_length]].filter(Boolean).join(" · "))}</div></div></div><div class="pm-today__status"><span class="pm-eyebrow">${eyebrow}</span><div class="pm-today__headline">${headline}</div><p class="pm-today__line">${line}</p></div></div><div class="pm-today__side"><div class="pm-today__facts">${fact("累计观察",summary.total_observations || 0,"次")}${fact("近 7 日",summary.observed_days_last_7 || 0,"天")}${fact("最近照片质量",quality == null ? "—" : esc(quality),quality == null ? "" : "/100")}</div><button class="pm-btn pm-btn--primary pm-btn--hero pm-btn--block" data-go="scan">${pmIcon("camera",22)}开始观察</button></div></section><div class="pm-home-grid"><section class="pm-card"><div class="pm-card__head"><div><h2 class="pm-card__title">最近 7 日趋势</h2><p class="pm-card__sub">连续观察比单次结果更有参考价值</p></div><button class="pm-link" data-go="trend">查看详情${pmIcon("chevronRight",16)}</button></div>${spark ? `<div class="pm-spark">${spark}</div>` : pmEmpty(empty.title,empty.body,"",true)}</section><section class="pm-card"><div class="pm-card__head"><h2 class="pm-card__title">最近观察</h2><button class="pm-link" data-go="history">全部记录${pmIcon("chevronRight",16)}</button></div>${pmHistoryList(false,3)}</section></div></div>`;
}
function pmProfile() {
  const cat = profileNew ? {} : state.cat || {};
  const field = (name,label,type,value,extra="") => `<label class="pm-field ${extra}"><span class="pm-label">${label}</span><input class="pm-input" name="${name}" type="${type}" ${type === "number" ? "step=\"any\"" : ""} value="${esc(value ?? "")}"></label>`;
  return pmTop(profileNew ? "新增猫咪档案" : "猫咪档案","资料只用于组织属于这只猫咪的观察记录。") +
    `<form id="profile-form" class="pm-card pm-stack"><div class="pm-form-grid">${field("name","猫咪名称 <i class=pm-req>*</i>","text",cat.name)}${field("birth","出生日期","date",cat.birth_date || cat.birth)}${field("age_months","年龄（月）","number",cat.age_months)}${field("breed","品种","text",cat.breed)}${field("coat_color","毛色","text",cat.coat_color)}<label class="pm-field"><span class="pm-label">毛长</span><select class="pm-select" name="coat_length">${[["unknown","未知"],["short","短毛"],["long","长毛"]].map(([v,l])=>`<option value="${v}" ${v === (cat.coat_length || "unknown") ? "selected" : ""}>${l}</option>`).join("")}</select></label><label class="pm-field"><span class="pm-label">性别 <i class=pm-req>*</i></span><select class="pm-select" name="sex">${[["male","男孩子"],["female","女孩子"],["unknown","未知"]].map(([v,l])=>`<option value="${l}" ${l === cat.sex ? "selected" : ""}>${l}</option>`).join("")}</select></label><label class="pm-field"><span class="pm-label">绝育状态</span><select class="pm-select" name="neutered">${["未知","已绝育","未绝育"].map(v=>`<option ${v === cat.neutered ? "selected" : ""}>${v}</option>`).join("")}</select></label>${field("weight","体重（kg）","number",cat.weight)}${field("condition","慢性疾病","text",cat.chronic_conditions || cat.condition)}${field("surgery","近期手术","text",cat.recent_surgery || cat.surgery)}</div><div class="pm-row pm-row--between">${!profileNew && state.cat ? `<button type="button" class="pm-btn pm-btn--danger-soft" id="delete-cat">删除猫咪</button>` : "<span></span>"}<button class="pm-btn pm-btn--primary" type="submit">保存档案</button></div></form>`;
}

function pmCapture() {
  if (!state.cat) return pmTop("先认识一下你的猫咪","创建档案后就可以开始观察。") + `<button class="pm-btn pm-btn--primary" data-go="new-cat">创建猫咪档案</button>`;
  const photoMarkup = pmCameraStream ? `<video id="camera-preview" autoplay muted playsinline></video>` : photo ? `<img src="${esc(photo)}" alt="待分析猫咪照片">` : "";
  const finder = pmUI?.captureViewfinder ? pmUI.captureViewfinder({checks:pmCaptureChecks,photo:photoMarkup,hint:"让猫咪正脸、双耳、双眼与口鼻清晰入镜。"}) : `<div class="pm-capture">${photoMarkup}</div>`;
  return pmTop("开始健康观察",`为 ${esc(state.cat.name)} 拍一张清晰的猫脸照片。`) +
    `<div class="pm-stack pm-stack--lg">${pmCats()}<section class="pm-card pm-card--flat pm-capture-card">${finder}${pmUI?.captureChecklist ? `<div class="pm-capture-checks"><p class="pm-capture-checks__title">质量检查会确认以下 7 项</p>${pmUI.captureChecklist(pmCaptureChecks)}</div>` : ""}<div class="pm-shutter-row"><button class="pm-btn pm-btn--secondary" id="start-camera">打开相机</button>${pmCameraStream ? `<button class="pm-shutter is-ready" id="take-camera-photo" aria-label="拍照"></button>` : ""}<label class="pm-btn pm-btn--tonal" for="photo">上传照片</label><input id="photo" type="file" accept="image/jpeg,image/png,image/webp" hidden></div><p class="pm-hint">支持 JPG / PNG / WEBP，最大 8MB。系统会自动完成质量检查与猫脸定位。</p></section>${photo ? `<section class="pm-card pm-stack"><div class="pm-row pm-row--between"><h2 class="pm-card__title">可选定位辅助</h2><button type="button" class="pm-link" id="toggle-face-helper">${pmFaceBox ? "收起" : "显示"}</button></div>${pmFaceBox ? `<canvas id="optional-face-box" aria-label="猫脸区域辅助预览"></canvas><button class="pm-btn pm-btn--secondary" id="preview-landmarks" ${pmFaceBox ? "" : "disabled"}>预览 48 点定位</button>${pmLandmarks ? `<p class="pm-notice pm-notice--sage">已获取 ${pmLandmarks.points?.length || 0} 个定位点；这只是非阻塞预览。</p>` : ""}` : `<p class="pm-hint">不需要此步骤也可继续，自动定位会在分析流程中完成。</p>`}</section>` : ""}${state.capabilities?.browse_only ? `<div class="pm-notice pm-notice--slate">当前服务为仅浏览模式，暂不能提交新分析。</div>` : ""}</div>`;
}
function pmPhotoConsent() {
  return `<div class="pm-stack pm-photo-consent">
    <label class="pm-consent"><input id="consent" type="checkbox" ${pmAnalysisConsent ? "checked" : ""}><span><span class="pm-consent__title">仅用于完成此次分析 <i class=pm-req>*</i></span><span class="pm-consent__desc">${state.capabilities?.face_analysis?.observation?.external_processing ? "同意将本张照片发送至外部 AI 服务，仅用于本次分析。" : "授权本次照片分析。"}训练授权可单独选择。</span></span></label>
    <label class="pm-consent"><input id="training-opt-in" type="checkbox" ${pmCaptureTraining ? "checked" : ""}><span><span class="pm-consent__title">允许匿名用于改善 AI</span><span class="pm-consent__desc">默认勾选，可取消。开始分析时将开启账号训练授权，可在设置中撤回。</span></span></label>
  </div>`;
}
function pmQualityPage() {
  const score = pmQuality?.quality_score;
  if (pmQualityLoading) return pmTop("正在检查照片质量","这一步会确认照片是否适合作为本次观察的输入。") + `<section class="pm-card"><div class="pm-skeleton pm-skeleton--text"></div><p>正在进行照片质量检测…</p></section>`;
  if (!pmQuality) return pmCapture();
  const tier = pmQualityTier(score);
  const gate = pmUI?.qualityGate ? pmUI.qualityGate({score,dimensions:pmDimensions(pmQuality.quality_checks || pmQuality.checks,score),guidance:[...(pmQuality.guidance || []),...(pmQuality.reasons || []),...(pmQuality.tips || [])]}) : `<h2>照片质量 ${score}/100</h2>`;
  const warning = tier === "caution" ? `<div class="pm-notice pm-notice--amber">可信度可能下降。你仍可继续分析，或重新拍摄更清晰的正脸照片。</div>` : "";
  const actions = tier === "reject" ? `<button class="pm-btn pm-btn--primary" id="quality-retry">重新拍摄</button>` : tier === "caution" ? `<button class="pm-btn pm-btn--secondary" id="quality-retry">重新拍摄</button><button class="pm-btn pm-btn--primary" id="analyze" ${pmAnalysisConsent ? "" : "disabled"}>仍然分析</button>` : `<button class="pm-btn pm-btn--secondary" id="quality-retry">重新拍摄</button><button class="pm-btn pm-btn--primary" id="analyze" ${pmAnalysisConsent ? "" : "disabled"}>开始 AI 分析</button>`;
  return pmTop("照片质量检查","先确认这张照片适合进行健康观察。") + `<div class="pm-stack pm-stack--lg"><section class="pm-card">${gate}${warning}${tier === "reject" ? "" : pmPhotoConsent()}<div class="pm-row pm-row--actions">${actions}</div></section></div>`;
}
function pmAnalyzing() {
  const photoMarkup = photo ? `<img src="${esc(photo)}" alt="正在处理的猫咪照片">` : "";
  const analyser = pmUI?.analyzingState ? pmUI.analyzingState({step:pmAnalysisStep,coat:state.cat?.coat_color || "ginger",photo:photoMarkup,title:"正在温和地分析",subtitle:"照片质量检测 → 猫脸定位 → 48点面部关键点 → FGS五项评估"}) : `<p>照片质量检测 → 猫脸定位 → 48点面部关键点 → FGS五项评估</p>`;
  return `<section class="pm-analyzing">${analyser}<div class="pm-row"><button class="pm-btn pm-btn--ghost" data-go="history">返回历史记录（任务会继续）</button></div></section>`;
}

const pmLegacyHome = home, pmLegacyProfile = profile, pmLegacyScan = scan, pmLegacyTable = table, pmLegacyTrend = trend, pmLegacyResultPage = resultPage, pmLegacySettings = settings;
function pmDayLabel(value) {
  const day = new Date(value);
  if (Number.isNaN(day.getTime())) return "日期未知";
  const now = new Date(), yesterday = new Date(now); yesterday.setDate(now.getDate() - 1);
  const base = day.toLocaleDateString("zh-CN",{month:"long",day:"numeric",weekday:"short"});
  return day.toDateString() === now.toDateString() ? `今天 · ${base}` : day.toDateString() === yesterday.toDateString() ? `昨天 · ${base}` : base;
}
function pmClock(value) { try { const text = new Date(value).toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"}); return text === "Invalid Date" ? "—" : text; } catch (_) { return "—"; } }
function pmHistoryList(showMore = false, limit = 0) {
  const filtered = state.records.filter(row => (!pmHistoryRisk || row.risk === pmHistoryRisk) && (!pmHistoryStatus || row.status === pmHistoryStatus));
  const rows = limit ? filtered.slice(0,limit) : filtered;
  if (!rows.length) {
    const filteredOut = state.records.length > 0;
    return pmEmpty(filteredOut ? "没有符合条件的记录" : "还没有观察记录",filteredOut ? "调整风险或状态筛选，查看更多历史观察。" : "完成第一次健康观察后，记录会按日期显示在这里。",filteredOut || !state.cat ? "" : `<button class="pm-btn pm-btn--secondary pm-btn--sm" data-go="capture">${pmIcon("camera",18)}开始观察</button>`,!showMore);
  }
  const unitNames = ["耳朵","眼眶","口鼻","胡须","头部"];
  let lastDay = "";
  return `<div class="pm-history-list">${rows.map(row => {
    const day = pmDayLabel(row.date), dayHead = limit || day === lastDay ? "" : `<h3 class="pm-history-day">${esc(day)}</h3>`;
    lastDay = day;
    const scores = row.scores?.map((score,index) => `<span class="pm-mini-score"><b>${score ?? "—"}</b>${unitNames[index]}</span>`).join("") || "";
    const fgs = row.explanation ? `<p class="pm-history-item__note">${esc(row.explanation)}</p>` : "";
    const feedback = row.feedback ? `<span class="pm-pill pm-pill--sage">${pmIcon("check",14)}已反馈</span>` : "";
    const when = limit ? pmDate(row.date) : pmClock(row.date);
    return `${dayHead}<article class="pm-history-item"><div class="pm-history-item__head"><button class="pm-history-item__row" data-record="${esc(row.id)}"><span class="pm-history-item__thumb">${pmAvatar(state.cat,"sm")}</span><span class="pm-history-item__body"><span class="pm-history-item__time">${esc(when)}</span><span class="pm-history-item__meta">${pmRecordBadge(row)}<span>质量 ${row.quality === "—" ? "—" : esc(row.quality)}</span>${feedback}</span></span><span class="pm-history-item__go">${pmIcon("chevronRight",18) || "›"}</span></button>${limit ? "" : `<button type="button" class="pm-history-item__toggle" data-history-toggle aria-expanded="false" aria-label="展开记录详情">${pmIcon("chevronDown",18) || "⌄"}</button>`}</div>${limit ? "" : `<div class="pm-history-item__detail"><div><div class="pm-history-item__inner">${scores ? `<div class="pm-mini-scores">${scores}</div>` : ""}${fgs}<div class="pm-row pm-row--wrap">${row.status === "succeeded" && !row.simulated ? `<button class="pm-btn pm-btn--sm pm-btn--secondary" data-export="${esc(row.id)}">导出 JSON</button>` : ""}<button class="pm-btn pm-btn--sm pm-btn--danger-soft" data-delete-record="${esc(row.id)}">删除</button></div></div></div></div>`}</article>`;
  }).join("")}</div>${showMore && state.nextCursor ? `<button class="pm-btn pm-btn--secondary pm-btn--block" id="load-more">加载更多</button>` : ""}`;
}
function pmHistoryPage() {
  return pmTop("历史记录",state.cat ? `查看 ${esc(state.cat.name)} 的历次健康观察。` : "请先创建猫咪档案。") +
    `<div class="pm-stack pm-stack--lg">${pmCats()}<section class="pm-filters"><select class="pm-select" id="history-risk"><option value="">全部风险</option><option value="low" ${pmHistoryRisk==="low"?"selected":""}>低风险</option><option value="medium" ${pmHistoryRisk==="medium"?"selected":""}>中风险</option><option value="high" ${pmHistoryRisk==="high"?"selected":""}>高风险</option><option value="unable" ${pmHistoryRisk==="unable"?"selected":""}>无法判断</option></select><select class="pm-select" id="history-status"><option value="">全部状态</option><option value="succeeded" ${pmHistoryStatus==="succeeded"?"selected":""}>已完成</option><option value="unable" ${pmHistoryStatus==="unable"?"selected":""}>无法判断</option><option value="processing" ${pmHistoryStatus==="processing"?"selected":""}>处理中</option><option value="failed" ${pmHistoryStatus==="failed"?"selected":""}>失败</option></select></section><section class="pm-card pm-card--flat">${pmHistoryList(true)}</section></div>`;
}
async function pmLoadTrends() {
  if (!state.cat || typeof api.getTrends !== "function") return;
  const catId = state.cat.id, days = pmTrendDays;
  try {
    const data = await api.getTrends(catId,days);
    if (state.cat?.id === catId && pmTrendDays === days) { pmTrendData = data; if (page === "trend") render(); }
  } catch (error) { if (page === "trend") toast(err(error)); }
}
function pmTrendPage() {
  const data = pmTrendData;
  const points = (data?.points || []).map(item => ({label: pmDate(item.observed_at).slice(0,5),value:item.pain_score == null ? null : Number(item.pain_score),risk:item.risk_level}));
  const baseline = data?.baseline;
  const plotted = points.filter(point => Number.isFinite(point.value));
  const empty = data && !plotted.length ? pmTrendEmptyReason(pmTrendDays) : null;
  const chart = empty ? pmEmpty(empty.title,empty.body,empty.cta) : data ? (pmUI?.trendChart ? pmUI.trendChart({points,width:760,height:280,baseline:baseline?.ready ? {mean:baseline.mean_pain_score,high:baseline.mean_pain_score + (baseline.deviation_delta || 0)} : null,catName:state.cat?.name}) : "") : `<div class="pm-skeleton pm-skeleton--text"></div>`;
  const baselineUI = baseline ? baseline.ready ? (pmUI?.baselineDeviation ? pmUI.baselineDeviation({catName:state.cat?.name,baselineMean:baseline.mean_pain_score,baselineHigh:(baseline.mean_pain_score || 0) + (baseline.deviation_delta || 0),today:baseline.latest_pain_score}) : "") : (pmUI?.baselineProgress ? pmUI.baselineProgress({count:baseline.valid_low_risk_count,target:10,catName:state.cat?.name}) : `<p>已积累 ${baseline.valid_low_risk_count}/10 次高质量低风险记录</p>`) : "";
  return pmTop("健康趋势","从连续记录中留意相对变化，不用于医疗诊断。") +
    `<div class="pm-stack pm-stack--lg">${pmCats()}<div class="pm-segmented" role="tablist">${[7,30,90].map(days=>`<button role="tab" data-trend-days="${days}" aria-selected="${pmTrendDays===days}">近 ${days} 日</button>`).join("")}</div><section class="pm-card"><div id="trend-chart" class="pm-trend${empty ? " pm-trend--empty" : ""}">${chart}</div>${empty ? "" : pmUI?.trendLegend ? pmUI.trendLegend({baseline:baseline?.ready}) : ""}</section>${baselineUI}</div>`;
}

function pmFeedbackCard(row) {
  const feedback = row.feedback || {};
  return `<section class="pm-card pm-feedback"><h2 class="pm-card__title">这个结果符合你的观察吗？</h2><div class="pm-chip-group" data-feedback-agreement><button class="pm-chip ${feedback.agreement==="agree"?"is-selected":""}" data-agreement="agree" aria-pressed="${feedback.agreement==="agree"}">基本符合</button><button class="pm-chip ${feedback.agreement==="disagree"?"is-selected":""}" data-agreement="disagree" aria-pressed="${feedback.agreement==="disagree"}">不符合</button><button class="pm-chip ${feedback.agreement==="unsure"?"is-selected":""}" data-agreement="unsure" aria-pressed="${feedback.agreement==="unsure"}">不确定</button></div><label class="pm-field"><span class="pm-label">之后是否前往医院？</span><select class="pm-select" id="visit"><option value="no" ${feedback.vet_visit==="no"?"selected":""}>没有</option><option value="yes" ${feedback.vet_visit==="yes"?"selected":""}>是</option><option value="skip" ${!feedback.vet_visit || feedback.vet_visit==="skip"?"selected":""}>暂不填写</option></select></label><label class="pm-field"><span class="pm-label">补充说明 <i class=pm-opt>可选</i></span><textarea class="pm-textarea" id="feedback-note" rows="3">${esc(feedback.note || "")}</textarea></label><button class="pm-btn pm-btn--primary" id="save-feedback">保存反馈</button></section>`;
}
// PRD traceability: which model/dataset produced this record, and its short id.
function pmTraceFooter(row) {
  const model = row.raw?.model_version || (row.model !== "reserved" ? row.model : null);
  const dataset = row.raw?.dataset_version || (row.dataset !== "reserved" ? row.dataset : null);
  // Simulated records keep internal pipeline identifiers out of user-facing copy.
  const items = [["模型版本",row.simulated ? "流程演示模型" : model],["数据集版本",row.simulated ? "合成演示数据" : dataset],["记录编号",row.id ? String(row.id).slice(0,8) : null]].filter(([,value]) => value);
  if (!items.length) return "";
  return `<footer class="pm-trace" aria-label="模型与分析追溯信息">${pmIcon("doc",16)}${items.map(([label,value]) => `<span><em>${label}</em><code>${esc(value)}</code></span>`).join("")}${row.simulated ? `<span class="pm-pill pm-pill--sample">演示数据 · 非临床结果</span>` : ""}</footer>`;
}
function pmLocalCard(row) {
  const prediction = row.observation?.local_prediction;
  const usable = row.status === "succeeded" && !!prediction;
  const alert = usable && prediction.label === "pain";
  const multiple = row.observation?.localization?.status === "multiple_faces";
  const title = !usable ? "这张照片看不清" : alert ? "猫咪可能有些疼" : "照片里没看出明显的疼痛表现";
  const note = !usable ? (multiple ? "画面里有多只猫，无法确定要观察哪一只。" : "没有找到清晰的猫脸，这次无法判断。")
    : alert ? "猫咪的表情可能和疼痛有关。建议联系兽医，描述你观察到的变化。"
    : "单凭一张照片，仍不能排除疼痛。请留意猫咪和平时相比有没有变化。";
  const tips = usable ? [["eye","留意日常变化","吃得比平时少、活动减少，或更常躲起来？"],
    ["heart",alert ? "和兽医沟通" : "发现异常时","如果你觉得猫咪不舒服，请咨询兽医，无需等下次拍照。"]]
    : [["camera","重新拍一张","让一只猫正对镜头，光线充足，双耳、眼睛和嘴巴都拍全。"]];
  return `<section class="pm-card pm-outcome" data-tone="${!usable ? "retry" : alert ? "attention" : "observe"}">
    <div class="pm-outcome-top">
      <svg viewBox="0 0 112 112" aria-hidden="true" width="104" height="104" fill="none">
        <circle cx="56" cy="56" r="54" fill="currentColor" opacity=".1"/>
        <g stroke="currentColor" stroke-width="3" stroke-linejoin="round" stroke-linecap="round">
          <path d="M23 52 22 23 43 37Q56 33 69 37L90 23 89 52C101 99 11 99 23 52Z" fill="white"/>
          <path d="M39 55v3m30-3v3M52 64h6l-3 3zM16 62l13 2m-11 8 11-3m65-7-13 2m12 8-12-3"/>
          <circle cx="86" cy="85" r="18" fill="currentColor" stroke="white"/>
          <path stroke="white" d="${!usable ? "M81 81a5 5 0 1 1 7 5l-2 2m0 5h.1" : alert ? "M86 76v10m0 6h.1" : "M79 84l5 5 9-10"}"/>
        </g>
      </svg>
      <div><strong>${!usable ? "需要重拍" : alert ? "建议咨询兽医" : "继续观察"}</strong><h2>${title}</h2><p>${note}</p></div>
    </div>
    <div class="pm-outcome-tips">${tips.map(([icon,label,copy])=>`<div>${pmIcon(icon,24)}<div><b>${label}</b><p>${copy}</p></div></div>`).join("")}</div>
    ${usable ? '<small>AI 只分析照片中的表情，不能代替兽医诊断。</small>' : '<button class="pm-btn pm-btn--primary" data-go="capture">重新拍摄</button>'}
    <details><summary>查看分析详情</summary>
      ${usable ? `<p>模型分数 ${esc(String(prediction.score))}，提示阈值 ${esc(String(prediction.threshold))}。分数不代表疼痛概率或严重程度。模型未经临床验证。</p>` : ""}
      ${pmTraceFooter(row)}
    </details></section>`;
}

function pmResultPage() {
  if (!result) return "";
  if (result.simulated) {
    const demoItems = ["ear","orbital","muzzle","whisker","head"].map((key,index) => ({key,score:result.units?.[key]?.score ?? result.scores?.[index] ?? null,evidence:result.units?.[key]?.evidence || "演示数据"}));
    const demoFgs = pmUI?.fgsPanel ? pmUI.fgsPanel(demoItems,{disclaimer:false}) : "";
    return pmTop("流程演示结果",pmDate(result.date)) + `<div class="pm-stack pm-stack--lg"><section class="pm-card"><div class="pm-notice pm-notice--amber">当前为本地演示模式，非临床真实识别结果。</div><p>本记录仅验证上传与任务流程，不能作为健康结论。</p>${demoFgs ? `<div class="pm-divider"></div>${demoFgs}` : ""}${pmTraceFooter(result)}</section>${pmFeedbackCard(result)}${pmUI?.disclaimer ? pmUI.disclaimer() : ""}<button class="pm-btn pm-btn--secondary" data-go="history">查看历史记录</button></div>`;
  }
  if (!["succeeded","unable"].includes(result.status)) {
    return pmTop("观察任务",pmDate(result.date)) + `<section class="pm-card"><h2>${esc(recordLabel(result))}</h2><p>${result.status === "failed" ? esc(analysisFailureHints[result.failure] || "任务发生技术错误，本次未生成健康观察结论。") : "任务仍在处理中，可先返回历史记录，稍后再查看。"}</p><div class="pm-row"><button class="pm-btn pm-btn--secondary" data-go="history">查看历史记录</button><button class="pm-btn pm-btn--primary" id="refresh-analysis">刷新状态</button>${result.status==="failed" ? `<button class="pm-btn pm-btn--tonal" id="retry-analysis">重新尝试</button>` : ""}</div></section>`;
  }
  if (isLocalPainModel(result.model)) {
    return pmTop("猫咪观察结果",pmDate(result.date)) + `<div class="pm-stack pm-stack--lg">${pmLocalCard(result)}${pmFeedbackCard(result)}<button class="pm-btn pm-btn--secondary" data-go="history">查看历史记录</button><button class="pm-btn pm-btn--danger-soft" id="delete-record">删除记录</button></div>`;
  }
  const level = pmRisk(result.risk);
  const confidence = result.raw?.confidence == null ? null : Number(result.raw.confidence) * 100;
  const hero = pmUI?.riskHero ? pmUI.riskHero({level,confidence,qualityScore:result.quality === "—" ? null : result.quality,time:pmDate(result.date),catName:state.cat?.name,photo:photo ? `<img src="${esc(photo)}" alt="">` : "",text:result.explanation || undefined}) : `<h2>${esc(recordLabel(result))}</h2>`;
  const unitKeys = ["ear","orbital","muzzle","whisker","head"];
  const items = unitKeys.map((key,index) => ({key,score:result.units?.[key]?.score ?? result.scores?.[index] ?? null,evidence:result.units?.[key]?.evidence || result.units?.[key]?.missing_reason || ""}));
  const fgs = pmUI?.fgsPanel ? pmUI.fgsPanel(items,{disclaimer:false}) : ownerObservation(result);
  return pmTop("分析结果",pmDate(result.date)) + `<div class="pm-stack pm-stack--lg">${hero}<section class="pm-card"><div class="pm-card__head"><div><h2 class="pm-card__title">五项面部观察</h2><p class="pm-card__sub">每个部位的可见表现与依据</p></div></div>${fgs}</section><section class="pm-card"><h2 class="pm-card__title">本次观察说明</h2><p>${esc(result.explanation || "当前照片不足以提供更多解释。")}</p>${pmTraceFooter(result)}</section>${pmFeedbackCard(result)}${pmUI?.disclaimer ? pmUI.disclaimer() : `<div class="pm-disclaimer">本产品提供健康观察辅助信息，不能替代专业兽医检查、诊断或治疗。</div>`}<div class="pm-row"><button class="pm-btn pm-btn--secondary" data-go="history">查看历史记录</button><button class="pm-btn pm-btn--danger-soft" id="delete-record">删除记录</button></div></div>`;
}
function pmSettingsPage() {
  const registered = api.tokens?.user_kind === "registered";
  const weekly = state.eventsSummary?.weekly_valid_health_observations;
  return pmTop("设置与隐私","你的授权、记录和删除请求都由你决定。") +
    `<div class="pm-stack pm-stack--lg"><section class="pm-card pm-account" aria-label="账户状态"><div class="pm-account__who"><span class="pm-account__avatar">${pmIcon("user",22)}</span><div class="pm-account__text"><span class="pm-pill ${registered ? "pm-pill--sage" : "pm-pill--outline"}">${registered ? "邮箱账户" : "游客账户"}</span><h2 class="pm-card__title">${registered ? esc(api.tokens?.email) : "升级为邮箱账户"}</h2><p class="pm-card__sub">${registered ? "已登录，可在其他设备登录查看同一份记录。" : "注册后会保留当前猫咪档案与观察记录，并可在其他设备登录。"}</p></div></div>${registered ? `<button class="pm-btn pm-btn--secondary" id="logout">退出登录</button>` : `<button class="pm-btn pm-btn--primary" id="auth">注册或登录</button>`}</section><section class="pm-card"><div class="pm-row pm-row--between"><div><h2 class="pm-card__title">允许用于改善 AI</h2><p class="pm-card__sub">与单次分析授权完全独立，可随时关闭。</p></div><button class="pm-switch" id="training" role="switch" aria-checked="${state.training}"><span></span></button></div></section><section class="pm-card"><h2 class="pm-card__title">本周有效健康观察</h2><strong class="pm-num" style="font-size:2rem">${weekly ?? "—"}</strong><p class="pm-hint">仅统计真实、成功且质量合格的观察。</p></section><section class="pm-card"><h2 class="pm-card__title">隐私说明</h2><p>照片仅按你的单次授权完成分析；训练授权默认关闭并可撤回。你可以删除单条记录、整只猫咪或全部个人数据。</p><div class="pm-row pm-row--wrap"><button class="pm-btn pm-btn--secondary" data-go="profile">删除猫咪</button><button class="pm-btn pm-btn--danger" id="clear">删除全部个人数据</button></div></section></div>`;
}
function pmLaunch() {
  const art = pmUI?.illustration ? pmUI.illustration("launch") : "";
  return `<main class="pm-launch"><div class="pm-launch__art">${art}</div><h1 class="pm-launch__title">用温柔的观察，<em>多懂它一点</em></h1><p class="pm-launch__lead">PetMind 通过猫咪面部特征提供健康观察辅助信息，不替代兽医诊断。</p><div class="pm-launch__panel"><button class="pm-btn pm-btn--primary pm-btn--hero pm-btn--block" id="guest">游客体验</button><button class="pm-btn pm-btn--secondary pm-btn--block" id="auth">邮箱登录 / 注册</button><p class="pm-promise">你可以随时删除自己的数据。</p></div></main>`;
}

home = function () { return pmUI ? pmHome() : pmLegacyHome(); };
profile = function () { return pmUI ? pmProfile() : pmLegacyProfile(); };
scan = function () { return pmUI ? pmCapture() : pmLegacyScan(); };
table = function (showMore = false) { return pmUI ? pmHistoryList(showMore) : pmLegacyTable(showMore); };
trend = function () { return pmUI ? pmTrendPage() : pmLegacyTrend(); };
resultPage = function () { return pmUI ? pmResultPage() : pmLegacyResultPage(); };
settings = function () { return pmUI ? pmSettingsPage() : pmLegacySettings(); };

function pmRail(active) {
  if (pmUI?.rail) return pmUI.rail({active});
  return `<aside class="pm-rail"><button data-go="home">首页</button><button data-go="profile">猫咪</button><button data-go="capture">观察</button><button data-go="history">历史</button><button data-go="trend">趋势</button><button data-go="me">设置</button></aside>`;
}
function pmTabs(active) {
  return pmUI?.tabBar ? pmUI.tabBar({active}) : `<nav class="pm-tabbar"><button data-go="home">首页</button><button data-go="profile">猫咪</button><button data-go="capture">观察</button><button data-go="history">历史</button><button data-go="me">设置</button></nav>`;
}
render = function () {
  const content = page === "launch" ? pmLaunch() : page === "home" ? home() : page === "scan" ? scan() : page === "quality" ? pmQualityPage() : page === "analyzing" ? pmAnalyzing() : page === "profile" ? profile() : page === "history" ? (pmUI ? pmHistoryPage() : pmTop("历史记录") + table(true)) : page === "trend" ? trend() : page === "result" ? resultPage() : settings();
  const bare = page === "launch" || page === "analyzing";
  const active = page === "scan" || page === "quality" || page === "analyzing" ? "capture" : page === "settings" ? "me" : page;
  const shell = bare ? `<div class="pm-app pm-app--bare">${content}</div>` : `<div class="pm-app">${pmRail(active)}<main class="pm-main"><div class="pm-content">${content}</div></main>${pmTabs(active)}</div>`;
  const app = $("#app");
  if (app) app.innerHTML = shell;
  bind();
};
function pmConfirm(title, body, callback, finalDelete = false) {
  const root = $("#modal-root");
  if (!root) return;
  root.innerHTML = `<div class="pm-modal-backdrop"><section class="pm-modal" role="dialog" aria-modal="true"><div class="pm-modal__grip"></div><h2 class="pm-modal__title">${esc(title)}</h2><p class="pm-modal__body">${esc(body)}</p>${finalDelete ? `<label class="pm-field"><span class="pm-label">输入 DELETE 以继续</span><input class="pm-input" id="delete-confirm-value" autocomplete="off"></label>` : ""}<div class="pm-modal__actions"><button class="pm-btn pm-btn--secondary" id="cancel">取消</button><button class="pm-btn pm-btn--danger" id="confirm">${finalDelete ? "永久删除" : "确认"}</button></div></section></div>`;
  $("#cancel").onclick = () => { root.innerHTML = ""; };
  $("#confirm").onclick = async () => {
    if (finalDelete && $("#delete-confirm-value")?.value !== "DELETE") { toast("请输入 DELETE 以确认"); return; }
    try { await callback(); root.innerHTML = ""; } catch (error) { toast(err(error)); }
  };
}
confirmBox = pmConfirm;

async function pmPreparePhoto(file, source = "upload") {
  if (!file) return;
  if (!/^image\/(jpeg|png|webp)$/.test(file.type || "")) { toast("请选择 JPG、PNG 或 WEBP 图片"); return; }
  if (file.size > 8 * 1024 * 1024) { toast("照片不能超过 8MB"); return; }
  pmAnalysisConsent = true; pmCaptureTraining = true;
  pmStopCamera(); photoFile = file; forceReanalysis = false; pmLandmarks = null; pmFaceBox = null;
  setPhotoUrl(typeof URL !== "undefined" && URL.createObjectURL ? URL.createObjectURL(file) : "");
  pmCaptureChecks = {cat:true,frontal:true,eyes:true,ears:true,muzzle:true,sharp:true,light:true};
  pmSafeTrack("take_photo",{cat_id:state.cat?.id,metadata:{source}});
  await pmRunQuality(file);
}
async function pmRunQuality(file) {
  pmQuality = null; pmQualityLoading = true; page = "quality"; render();
  try {
    pmQuality = await api.qualityCheck(file);
    pmQualityLoading = false;
    const tier = pmQualityTier(pmQuality.quality_score);
    pmSafeTrack(tier === "reject" ? "quality_fail" : "quality_pass", {cat_id:state.cat?.id,metadata:{quality_score:pmQuality.quality_score,tier}});
    render();
  } catch (error) {
    pmQualityLoading = false; page = "scan"; render(); toast(err(error));
  }
}
async function pmOpenCamera() {
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("此浏览器不支持相机访问");
    pmCameraStream = await navigator.mediaDevices.getUserMedia({video:{facingMode:"environment"},audio:false});
    render();
    const video = $("#camera-preview");
    if (video) video.srcObject = pmCameraStream;
  } catch (error) { toast("无法打开相机，可改为上传照片。" + (error.message || "")); }
}
async function pmTakePhoto() {
  const video = $("#camera-preview");
  if (!video?.videoWidth) { toast("相机画面尚未准备好"); return; }
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth; canvas.height = video.videoHeight;
  canvas.getContext("2d").drawImage(video,0,0);
  const blob = await new Promise(resolve => canvas.toBlob(resolve,"image/jpeg",0.92));
  if (!blob) { toast("拍照失败，请重试"); return; }
  const file = new File([blob],"petmind-camera.jpg",{type:"image/jpeg"});
  await pmPreparePhoto(file,"camera");
}
function pmMountFaceBox() {
  const canvas = $("#optional-face-box");
  if (!canvas || !photo || !pmFaceBox || typeof PetMindFaceBox === "undefined") return;
  PetMindFaceBox.mount(canvas,photo,pmFaceBox,pmLandmarks?.points || null,box => { pmFaceBox = box; });
}
async function pmPreviewLandmarks() {
  if (!photoFile || !pmFaceBox) { toast("请先在辅助框中选出猫脸区域"); return; }
  try {
    pmLandmarks = await api.previewLandmarks(photoFile,state.cat.id,pmFaceBox);
    render();
  } catch (error) { toast(err(error)); }
}
async function pmPollVisible(analysisId) {
  let latest = null;
  for (let attempt = 0; attempt < 80; attempt += 1) {
    latest = await api.analysis(analysisId);
    pmAnalysisStep = Math.min(4,1 + Math.floor(attempt / 2));
    if (page === "analyzing") render();
    if (["succeeded","unable","failed","cancelled"].includes(latest.status)) return latest;
    await new Promise(resolve => setTimeout(resolve,attempt < 8 ? 700 : attempt < 28 ? 1200 : 2000));
  }
  return latest;
}
async function pmSubmit() {
  if (!photoFile) { toast("请先选择照片"); return; }
  if (!pmAnalysisConsent) { toast("请确认“仅用于完成此次分析”授权"); return; }
  if (pmQualityTier(pmQuality?.quality_score) === "reject") { toast("照片质量不足，请重新拍摄"); return; }
  const account = api.tokens?.user_id, catId = state.cat?.id, file = photoFile;
  busy = true; pmAnalysisStep = 0; page = "analyzing"; render();
  try {
    if (pmCaptureTraining && !state.training) {
      await api.updateConsent(true); state.training = true;
    }
    const external = Boolean(state.capabilities?.face_analysis?.observation?.external_processing);
    const media = await api.reserveMedia(file,catId,external,pmCaptureTraining);
    pmAnalysisStep = 1; if (page === "analyzing") render();
    await api.uploadReservedMedia(media,file);
    pmAnalysisStep = 2; if (page === "analyzing") render();
    const demo = state.capabilities?.environment === "development" && state.capabilities?.provider === "contract-demo";
    const queued = await api.submitAnalysis({catId,mediaId:media.id,scenario:demo ? scenario : null,forceReanalysis});
    pmCurrentAnalysis = queued.id; pmSafeTrack("analysis_start",{cat_id:catId,analysis_id:queued.id});
    pmAnalysisStep = 3; if (page === "analyzing") render();
    const completed = ["succeeded","unable","failed","cancelled"].includes(queued.status) ? queued : await pmPollVisible(queued.id);
    if (api.tokens?.user_id !== account || state.cat?.id !== catId || photoFile !== file) return;
    result = pmRecord(completed); pmEventForAnalysis(result); busy = false; forceReanalysis = false;
    await refresh();
    if (api.tokens?.user_id === account && state.cat?.id === catId && page === "analyzing") { page = "result"; render(); }
  } catch (error) {
    busy = false;
    if (api.tokens?.user_id === account && state.cat?.id === catId) { page = "quality"; render(); toast(err(error)); }
  }
}
async function pmSaveProfile(event) {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target));
  const body = {
    name:(data.name || "").trim(),
    sex:({男孩子:"male",女孩子:"female",未知:"unknown"})[data.sex] || "unknown",
    birth_date:data.birth || null,
    age_months:data.age_months ? Number(data.age_months) : null,
    breed:data.breed || null, coat_color:data.coat_color || null, coat_length:data.coat_length || "unknown",
    neutered:({已绝育:true,未绝育:false,未知:null})[data.neutered],
    weight_kg:data.weight ? Number(data.weight) : null,
    chronic_conditions:data.condition || null, recent_surgery:data.surgery || null,
  };
  if (!body.birth_date && !body.age_months) { toast("请填写出生日期或年龄"); return; }
  try {
    const saved = profileNew || !state.cat ? await api.createCat(body) : await api.updateCat(state.cat.id,body);
    state.cat = pmCat(saved); profileNew = false; pmSafeTrack("create_cat",{cat_id:saved.id});
    await refresh(); go("home"); toast("档案已保存");
  } catch (error) { toast(err(error)); }
}

function pmAuthModal() {
  const root = $("#modal-root");
  if (!root) return;
  const guest = api.tokens?.user_kind !== "registered";
  root.innerHTML = `<div class="pm-modal-backdrop"><form class="pm-modal" id="pm-auth-form" role="dialog" aria-modal="true"><div class="pm-modal__grip"></div><h2 class="pm-modal__title">登录或注册</h2><label class="pm-field"><span class="pm-label">邮箱</span><input class="pm-input" name="email" type="email" required></label><label class="pm-field"><span class="pm-label">密码</span><input class="pm-input" name="password" type="password" minlength="8" required></label><label class="pm-field"><span class="pm-label">邀请码 <i class=pm-opt>可选</i></span><input class="pm-input" name="invite_code"></label><div class="pm-modal__actions"><button type="button" class="pm-btn pm-btn--secondary" id="close-auth">取消</button><button type="button" class="pm-btn pm-btn--tonal" id="register">${guest ? "注册并保留数据" : "注册"}</button><button class="pm-btn pm-btn--primary">登录</button></div></form></div>`;
  $("#close-auth").onclick = () => { root.innerHTML = ""; };
  $("#pm-auth-form").onsubmit = event => pmAuthAction(event,"login");
  $("#register").onclick = () => pmAuthAction({preventDefault(){},currentTarget:$("#pm-auth-form")},guest ? "upgrade" : "register");
}
async function pmAuthAction(event, mode) {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.currentTarget));
  try {
    await api[mode](data.email,data.password,data.invite_code || undefined);
    clearPrivateDraft(); const root = $("#modal-root"); if (root) root.innerHTML = "";
    await refresh(); go("home"); toast(mode === "login" ? "登录成功" : "账户创建成功");
  } catch (error) { toast(err(error)); }
}
async function pmGuest() {
  try {
    await api.guest();
    await refresh(); go(state.cat ? "home" : "profile");
  } catch (error) { toast(err(error)); }
}
async function pmDeleteResult(row) {
  pmConfirm("删除观察记录？","记录、反馈和关联照片将被删除。",async () => {
    await api.deleteAnalysis(row); result = null; await refresh(); go("history");
  });
}
async function pmSaveFeedback() {
  const agreement = pmFeedbackAgreement || result?.feedback?.agreement || "unsure";
  try {
    const saved = await api.feedback(result.id,{agreement,vet_visit:$("#visit")?.value || "skip",note:$("#feedback-note")?.value || null});
    result.feedback = saved;
    if (agreement === "agree") pmSafeTrack("result_feedback_agree",{cat_id:state.cat?.id,analysis_id:result.id});
    if (agreement === "disagree") pmSafeTrack("result_feedback_disagree",{cat_id:state.cat?.id,analysis_id:result.id});
    await refresh(); toast("反馈已保存");
  } catch (error) { toast(err(error)); }
}
async function pmLoadSettings() {
  if (typeof api.getEventsSummary !== "function") return;
  try { state.eventsSummary = await api.getEventsSummary(); if (page === "settings") render(); } catch (_) {}
}
bind = function () {
  if (typeof bindAutomaticLocalization === "function") bindAutomaticLocalization();
  const on = (selector,event,handler) => { const element = $(selector); if (element) element[event] = handler; };
  document.querySelectorAll("[data-go]").forEach(button => { button.onclick = () => go(button.dataset.go); });
  document.querySelectorAll("[data-cat]").forEach(button => { button.onclick = () => selectCat(button.dataset.cat); });
  document.querySelectorAll("[data-record]").forEach(button => { button.onclick = () => { result = state.records.find(row => row.id === button.dataset.record); pmFeedbackAgreement = result?.feedback?.agreement || null; go("result"); }; });
  document.querySelectorAll("[data-delete-record]").forEach(button => { button.onclick = () => { const row = state.records.find(item => item.id === button.dataset.deleteRecord); if (row) pmDeleteResult(row); }; });
  document.querySelectorAll("[data-export]").forEach(button => { button.onclick = () => { result = state.records.find(item => item.id === button.dataset.export); page = "result"; exportModelObservation(); }; });
  document.querySelectorAll("[data-history-toggle]").forEach(button => { button.onclick = () => { const item = button.closest?.(".pm-history-item"); if (!item) return; const open = !item.classList.contains("is-open"); item.classList.toggle("is-open",open); button.setAttribute("aria-expanded",String(open)); button.setAttribute("aria-label",open ? "收起记录详情" : "展开记录详情"); }; });
  document.querySelectorAll("[data-trend-days]").forEach(button => { button.onclick = () => { pmTrendDays = Number(button.dataset.trendDays); pmTrendData = null; pmLoadTrends(); render(); }; });
  document.querySelectorAll("[data-agreement]").forEach(button => { button.onclick = () => { pmFeedbackAgreement = button.dataset.agreement; document.querySelectorAll("[data-agreement]").forEach(item => { item.classList.toggle("is-selected",item === button); item.setAttribute("aria-pressed",String(item === button)); }); }; });
  on("#guest","onclick",pmGuest);
  on("#auth","onclick",pmAuthModal);
  on("#profile-form","onsubmit",pmSaveProfile);
  on("#load-more","onclick",loadMore);
  on("#history-risk","onchange",event => { pmHistoryRisk = event.target.value; render(); });
  on("#history-status","onchange",event => { pmHistoryStatus = event.target.value; render(); });
  on("#photo","onchange",event => pmPreparePhoto(event.target.files?.[0]));
  on("#consent","onchange",event => {
    pmAnalysisConsent = event.target.checked;
    const analyze = $("#analyze");
    if (analyze) analyze.disabled = !pmAnalysisConsent;
  });
  on("#training-opt-in","onchange",event => { pmCaptureTraining = event.target.checked; });
  on("#start-camera","onclick",pmOpenCamera);
  on("#take-camera-photo","onclick",pmTakePhoto);
  on("#toggle-face-helper","onclick",() => { pmFaceBox = pmFaceBox || [10,10,150,150]; render(); });
  on("#preview-landmarks","onclick",pmPreviewLandmarks);
  on("#quality-retry","onclick",() => { pmQuality = null; pmLandmarks = null; pmFaceBox = null; pmStopCamera(); page = "scan"; render(); });
  on("#analyze","onclick",pmSubmit);
  on("#save-feedback","onclick",pmSaveFeedback);
  on("#refresh-analysis","onclick",async () => { try { result = pmRecord(await api.analysis(result.id)); if (["succeeded","unable"].includes(result.status)) pmEventForAnalysis(result); render(); } catch (error) { toast(err(error)); } });
  on("#retry-analysis","onclick",async () => {
    try {
      const blob = await api.mediaImage(result.media_id);
      pmAnalysisConsent = true; pmCaptureTraining = true;
      photoFile = new File([blob],"retry-photo.jpg",{type:blob.type || "image/jpeg"});
      setPhotoUrl(URL.createObjectURL(photoFile)); forceReanalysis = true; pmQuality = {quality_score:80,quality_checks:{}}; page = "quality"; render();
    } catch (error) { toast("无法读取原图，请重新选择照片。" + err(error)); }
  });
  on("#delete-record","onclick",() => pmDeleteResult(result));
  on("#delete-cat","onclick",() => pmConfirm("删除猫咪档案？","档案和全部关联记录将被删除。",async () => { await api.deleteCat(state.cat.id); await refresh(); go("home"); }));
  on("#training","onclick",async event => {
    const control = event.currentTarget;
    const next = control.getAttribute("aria-checked") !== "true";
    try { await api.updateConsent(next); state.training = next; control.setAttribute("aria-checked",String(next)); toast("训练授权偏好已保存"); } catch (error) { toast(err(error)); }
  });
  on("#logout","onclick",async () => { await api.logout(); clearPrivateDraft(); await refresh({createGuest:false}); });
  on("#clear","onclick",() => pmConfirm("删除全部个人数据？","这会永久删除账户、猫咪档案、照片和观察记录。",async () => { await api.deleteAccount(); clearPrivateDraft(); await refresh({createGuest:false}); },true));
  pmMountFaceBox();
};
render();
refresh({createGuest:false});
