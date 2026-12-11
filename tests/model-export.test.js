const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const UI=require('../ui-kit.js');
function setup(){
 const nodes=Object.fromEntries(['#app','#modal-root','#model-export-json','#close-export','#download-export'].map(k=>[k,{innerHTML:'',value:''}]));
 let resolveExport,downloads=0;
 const response=new Promise(resolve=>resolveExport=resolve);
 const context={window:{PetMindUI:UI},document:{querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],createElement:()=>({click(){downloads++;}})},
 PetMindAPI:class{constructor(){this.tokens={user_id:'A'};}ensureSession(){return new Promise(()=>{});}exportObservation(){return response;}},
 URL:{createObjectURL:()=>'',revokeObjectURL(){}},Blob:class{},scrollTo(){},setTimeout(){}};
 vm.createContext(context);vm.runInContext(fs.readFileSync('app.js','utf8')+'\nglobalThis.probe={api,exportModelObservation,setup:()=>{result={id:"record-A"};state.cat={id:"cat-A"};page="result";}};',context);
 context.probe.setup();return{nodes,probe:context.probe,resolveExport,getDownloads:()=>downloads};
}
test('late model export never opens after switching accounts',async()=>{
 const t=setup(),pending=t.probe.exportModelObservation();t.probe.api.tokens={user_id:'B'};
 t.resolveExport({image:{sha256:'old-private-image'}});await pending;
 assert.equal(t.nodes['#modal-root'].innerHTML,'');
});
test('an already opened export cannot download after account changes',async()=>{
 const t=setup(),pending=t.probe.exportModelObservation();t.resolveExport({image:{sha256:'A'}});await pending;
 assert.match(t.nodes['#modal-root'].innerHTML,/导出模型观察/);
 t.probe.api.tokens={user_id:'B'};t.nodes['#download-export'].onclick();
 assert.equal(t.getDownloads(),0);assert.equal(t.nodes['#modal-root'].innerHTML,'');
});
