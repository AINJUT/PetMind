const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
test('result renders the server marker safely and exposes voluntary understanding feedback',()=>{
 const ctx={document:{querySelector:()=>({innerHTML:''}),querySelectorAll:()=>[]},PetMindAPI:class{ensureSession(){return new Promise(()=>{});}},scrollTo(){},setTimeout(){}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('app.js','utf8')+'\nglobalThis.probe={set:v=>result=recordFrom(v),resultPage};',ctx);
 const units=Object.fromEntries(['ears','eyes','muzzle','whiskers','head'].map(k=>[k,{score:0,evidence:'可见'}]));
 ctx.probe.set({id:'x',status:'succeeded',created_at:'2026-11-02',observation:{image_usable:true,summary:'参考',units,next_steps:[],limitations:[]},observation_summary:{total:0,max_score:10,scorable_count:5,marker_text:'标记<script>',marker_version:'v1'}});
 const html=ctx.probe.resultPage();assert.match(html,/标记&lt;script&gt;/);assert.doesNotMatch(html,/标记<script>/);assert.match(html,/understanding/);
});

test('account changes clear all private upload and retry state',()=>{
 const ctx={document:{querySelector:()=>({innerHTML:''}),querySelectorAll:()=>[]},PetMindAPI:class{ensureSession(){return new Promise(()=>{});}},scrollTo(){},setTimeout(){}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('app.js','utf8')+`
 photo='private-photo';photoFile={name:'A.jpg'};forceReanalysis=true;result={id:'A'};clearPrivateDraft();globalThis.cleared=[photo,photoFile,forceReanalysis,result];`,ctx);
 assert.equal(JSON.stringify(ctx.cleared),JSON.stringify(['',null,false,null]));
 const src=fs.readFileSync('app.js','utf8');for(const action of ['await api.logout();clearPrivateDraft()','await api.deleteAccount();clearPrivateDraft()','d.invite_code||undefined);clearPrivateDraft()'])assert.ok(src.includes(action));
});
