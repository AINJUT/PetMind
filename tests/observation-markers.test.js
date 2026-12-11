const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const UI=require('../ui-kit.js');
const context=()=>({window:{PetMindUI:UI},document:{querySelector:()=>({innerHTML:''}),querySelectorAll:()=>[]},PetMindAPI:class{ensureSession(){return new Promise(()=>{});}},scrollTo(){},setTimeout(){}});
test('result renders the server marker safely and exposes voluntary understanding feedback',()=>{
 const ctx=context();
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('app.js','utf8')+'\nglobalThis.probe={set:v=>result=recordFrom(v),resultPage:pmResultPage};',ctx);
 const units=Object.fromEntries(['ears','eyes','muzzle','whiskers','head'].map(k=>[k,{score:0,evidence:'可见'}]));
 ctx.probe.set({id:'x',status:'succeeded',created_at:'2026-11-02',observation:{image_usable:true,summary:'参考',units,next_steps:[],limitations:[]},observation_summary:{total:0,max_score:10,scorable_count:5,marker_text:'标记<script>',marker_version:'v1'}});
 const html=ctx.probe.resultPage();assert.match(html,/标记&lt;script&gt;/);assert.doesNotMatch(html,/标记<script>/);assert.match(html,/id="understanding"/);
});

test('account changes clear all private upload and retry state',()=>{
 const ctx=context();
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('app.js','utf8')+`
 photo='private-photo';photoFile={name:'A.jpg'};forceReanalysis=true;result={id:'A'};pmQuality={quality_score:90};clearPrivateDraft();globalThis.cleared=[photo,photoFile,forceReanalysis,result,pmQuality];`,ctx);
 assert.equal(JSON.stringify(ctx.cleared),JSON.stringify(['',null,false,null,null]));
 const src=fs.readFileSync('app.js','utf8');
 for(const action of [/await api\.logout\(\);\s*clearPrivateDraft\(\)/,/await api\.deleteAccount\(\);\s*clearPrivateDraft\(\)/,/data\.invite_code \|\| undefined\);\s*clearPrivateDraft\(\)/])assert.match(src,action);
});

test('marker codes get calm, observant headlines; unknown codes fall back to the escaped server text',()=>{
 const ctx=context();
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('app.js','utf8')+'\nglobalThis.probe={set:v=>result=recordFrom(v),resultPage:pmResultPage};',ctx);
 const units=Object.fromEntries(['ears','eyes','muzzle','whiskers','head'].map(k=>[k,{score:0,evidence:'可见'}]));
 const page=(code,text,count=5)=>{ctx.probe.set({id:'m',status:'succeeded',created_at:'2026-11-02',observation:{image_usable:true,summary:'参考',units,next_steps:[],limitations:[]},observation_summary:{total:0,max_score:2*count,scorable_count:count,marker_code:code,marker_text:text,marker_version:'v1'}});return ctx.probe.resultPage();};
 const calm=page('no_visible_signs','可见项目未见明显相关表现');
 assert.match(calm,/这次没看到明显的不适表现/);assert.doesNotMatch(calm,/可见项目未见明显相关表现/);
 const thin=page('information_insufficient','信息不足，无法汇总',0);
 assert.match(thin,/这次能看清的不多，先不下结论/);assert.match(thin,/能看清的项目还不够，这次先不给总分/);assert.match(thin,/看清了 0 \/ 5 项/);
 assert.doesNotMatch(thin,/信息不足，无法汇总|缺失项不计零/);
 assert.match(page('future_code','新标记<b>'),/新标记&lt;b&gt;/);
});
