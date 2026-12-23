const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function appContext(){const c={document:{querySelector:()=>({innerHTML:''}),querySelectorAll:()=>[]},PetMindAPI:class{ensureSession(){return new Promise(()=>{});}},scrollTo(){},setTimeout(){}};vm.createContext(c);vm.runInContext(fs.readFileSync('app.js','utf8')+'\nglobalThis.probe={scan,multimodalObservation,setInput:()=>{state.cat={id:"cat"};photo="blob:test";state.capabilities={provider:"multimodal",face_analysis:{observation:{configured:true,enabled:true}}};}};',c);return c;}
test('upload screen needs no manual face box or separate landmark step',()=>{const c=appContext();c.probe.setInput();const html=c.probe.scan();assert.doesNotMatch(html,/手动标注|拖动|重新框选|id="landmark-preview"/);assert.match(html,/自动定位/);assert.match(html,/id="analyze"/);});
test('result shows persisted automatic localization with no editable controls',()=>{const c=appContext();const html=c.probe.multimodalObservation({observation:{image_usable:true,summary:'可见参考',localization:{status:'landmarks_ready',note:'自动定位48点'},units:Object.fromEntries(['ears','eyes','muzzle','whiskers','head'].map(k=>[k,{score:0,evidence:'可见',unscorable_reason:null}])),next_steps:[],limitations:[]},observationSummary:{total:0,scorable_count:5}});assert.match(html,/auto-face-canvas/);assert.match(html,/自动定位48点/);assert.doesNotMatch(html,/拖动|重新框选/);});

test('automatic overlay is read only and scales original pixel coordinates',async()=>{
 const {show}=require('../face-box.js');const oldImage=global.Image;let draws=[];
 global.Image=class{constructor(){this.naturalWidth=400;this.naturalHeight=200;}set src(v){this.onload();}};
 const canvas={isConnected:true,getContext:()=>({drawImage(){},strokeRect(...a){draws.push(a);},beginPath(){},arc(...a){draws.push(a.slice(0,2));},fill(){}})};
 try{await show(canvas,'blob:test',{image_width:200,image_height:100,boxes:[[20,10,180,90]],box:[20,10,180,90],points:[[.5,.5]]});assert.deepEqual(draws,[[40,20,320,160],[200,100]]);assert.equal(canvas.onpointerdown,undefined);}finally{global.Image=oldImage;}
});

test('V4.1 and V2 history use the local result card, without FGS or provider labels',()=>{
  const c=appContext();
  for(const model of ['petmind-v4.1-recall80','petmind-pain-coco-v2']){
    c.row={model,status:'succeeded',date:'2026-12-23',observation:{local_prediction:{label:'pain'}}};
    const html=vm.runInContext('result=row;state.records=[row];pmResultPage()+table()',c);
    assert.match(html,/猫咪可能有些疼/);
    assert.match(html,/本地模型/);
    assert.doesNotMatch(html,/五项面部观察|外部服务/);
  }
});
