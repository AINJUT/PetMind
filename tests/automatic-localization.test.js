const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const UI=require('../ui-kit.js');
function appContext(){
 const c={window:{PetMindUI:UI},document:{querySelector:()=>({innerHTML:''}),querySelectorAll:()=>[]},PetMindAPI:class{ensureSession(){return new Promise(()=>{});}},scrollTo(){},setTimeout(){}};
 vm.createContext(c);
 vm.runInContext(fs.readFileSync('app.js','utf8')+`
globalThis.probe={capture:pmCapture,today:pmTodayPage,resultPage:pmResultPage,recordFrom,
 setInput:(score=92)=>{state.cat={id:"cat",name:"豆包"};state.cats=[state.cat];photo="blob:test";photoFile={name:"a.jpg"};pmQuality={quality_score:score,quality_checks:{}};state.capabilities={provider:"multimodal",face_analysis:{observation:{configured:true,enabled:true}}};},
 setResult:v=>{result=recordFrom(v);page="result";}};`,c);
 return c;
}
const units=Object.fromEntries(['ears','eyes','muzzle','whiskers','head'].map(k=>[k,{score:0,evidence:'可见',unscorable_reason:null}]));
const localization={status:'landmarks_ready',note:'自动定位48点',image_width:200,image_height:100,box:[20,10,180,90],boxes:[[20,10,180,90]],points:Array(48).fill([.5,.5])};

test('upload screen needs no manual face box or separate landmark step',()=>{
 const c=appContext();c.probe.setInput();const html=c.probe.capture();
 assert.doesNotMatch(html,/手动标注|拖动|重新框选|id="landmark-preview"|id="preview-landmarks"|toggle-face-helper|optional-face-box|预览 48 点定位/);
 assert.match(html,/自动定位/);assert.match(html,/id="analyze"/);
});

test('a passing photo shows a compact pass bar instead of the full diagnostic wall',()=>{
 const c=appContext();c.probe.setInput(92);const pass=c.probe.capture();
 assert.match(pass,/pm-quality-pass/);assert.doesNotMatch(pass,/pm-quality-grid/);assert.match(pass,/开始 AI 分析/);
 c.probe.setInput(70);const caution=c.probe.capture();
 assert.match(caution,/pm-quality-grid/);assert.match(caution,/仍然开始 AI 分析/);
 c.probe.setInput(20);const reject=c.probe.capture();
 assert.match(reject,/pm-quality-grid/);assert.match(reject,/重新拍摄/);assert.doesNotMatch(reject,/id="analyze"/);
});

test('result shows persisted automatic localization with no editable controls',()=>{
 const c=appContext();
 c.probe.setResult({id:'r',media_id:'m',status:'succeeded',created_at:'2026-11-02',observation:{image_usable:true,summary:'可见参考',localization,units,next_steps:[],limitations:[]},observation_summary:{total:0,max_score:10,scorable_count:5}});
 const html=c.probe.resultPage();
 assert.match(html,/id="auto-face-canvas"/);assert.match(html,/自动定位48点/);assert.match(html,/48 点/);assert.doesNotMatch(html,/拖动|重新框选/);
});

test('local vision results surface the 48-point overlay, calibrated risk and honest cue labels',()=>{
 const c=appContext();
 c.probe.setResult({id:'lv',media_id:'m',status:'succeeded',created_at:'2026-12-11',risk_level:'medium',confidence:.83,pain_score:.42,quality_score:91,
  model_version:'catflw-crop-v4',simulated:false,automatic_localization:localization,
  fgs:{ear_score:1,orbital_score:1,muzzle_score:0,whisker_score:1,head_score:0,ear:{evidence:'双耳轻度外展'}},
  fgs_summary:{total:3,max_score:10,action:'observe',interpretation:'继续观察'},
  visual_cues:[{unit:'ear',score:1,evidence:'双耳间距较基线增大'}]});
 const html=c.probe.resultPage();
 assert.match(html,/id="auto-face-canvas"/);
 assert.match(html,/pm-risk-hero/);assert.match(html,/AI 可信度 <b>83%/);assert.match(html,/风险分 <b>0\.42<\/b>/);
 assert.match(html,/双耳轻度外展/);assert.match(html,/关键点几何线索/);assert.match(html,/不是兽医临床判断/);
 assert.match(html,/医疗免责声明/);assert.doesNotMatch(html,/流程演示|演示记录|演示数据/);
});

test('automatic overlay is read only and scales original pixel coordinates',async()=>{
 const {show}=require('../face-box.js');const oldImage=global.Image;let draws=[];
 global.Image=class{constructor(){this.naturalWidth=400;this.naturalHeight=200;}set src(v){this.onload();}};
 const canvas={isConnected:true,getContext:()=>({drawImage(){},strokeRect(...a){draws.push(a);},beginPath(){},arc(...a){draws.push(a.slice(0,2));},fill(){}})};
 try{await show(canvas,'blob:test',{image_width:200,image_height:100,boxes:[[20,10,180,90]],box:[20,10,180,90],points:[[.5,.5]]});assert.deepEqual(draws,[[40,20,320,160],[200,100]]);assert.equal(canvas.onpointerdown,undefined);}finally{global.Image=oldImage;}
});
