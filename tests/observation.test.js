const test = require('node:test');
const assert = require('node:assert/strict');
const { normalizeDragBox, validateBox, buildAssessment, createRevisionGate, makeRecord, validateImageFile, makeExport } = require('../observation.js');

test('drag coordinates reorder and clamp to original image bounds', () => {
  assert.deepEqual(normalizeDragBox([110, 90], [-5, 20], 100, 80), [0, 20, 100, 80]);
});

test('manual bbox rejects reversed, empty and out of image coordinates', () => {
  for (const box of [[50, 10, 20, 70], [0, 0, 0, 0], [0, 0, 101, 80], ['', 0, 80, 60]]) {
    assert.throws(() => validateBox(box, 100, 80));
  }
  assert.deepEqual(validateBox(['0', '1', '100', '79'], 100, 80), [0, 1, 100, 79]);
});

const valid = { ear: '0', eye: '1', muzzle: '2', whisker: 'unscorable', head: '0' };
test('manual assessment preserves missing observations as null and trims provenance', () => {
  assert.deepEqual(buildAssessment(valid, { whisker: ' 遮挡 ' }, ' cat-01 ', ' reviewer-01 '), {
    scores: { ear: 0, eye: 1, muzzle: 2, whisker: null, head: 0 },
    reasons: { whisker: '遮挡' }, cat_id: 'cat-01', rater_id: 'reviewer-01'
  });
});

test('manual assessment never turns blank or invalid values into a score', () => {
  for (const value of ['', undefined, '3', '0.5']) {
    assert.throws(() => buildAssessment({ ...valid, ear: value }, { whisker: '遮挡' }, 'cat', 'rater'));
  }
  assert.throws(() => buildAssessment(valid, { whisker: ' ' }, 'cat', 'rater'));
  assert.throws(() => buildAssessment(valid, { whisker: '遮挡' }, ' ', 'rater'));
});

test('new image or changed form invalidates an earlier asynchronous result', () => {
  const gate = createRevisionGate();
  const pending = gate.current();
  assert.equal(gate.isCurrent(pending), true);
  gate.advance();
  assert.equal(gate.isCurrent(pending), false);
  assert.equal(gate.isCurrent(gate.current()), true);
});

test('saved record snapshots model and human observations separately', () => {
  const assessment = { source: 'manual', status: 'scored', scores: { ear: 0 }, ratio: 0.1 };
  const record = makeRecord({ file: { name: 'cat.png', size: 42, type: 'image/png' }, width: 100, height: 80,
    bbox: [0, 0, 100, 80], landmarks: { status: 'ok', model_version: 'v1', landmarks: [[1, 2]] },
    input: { cat_id: 'cat-a', rater_id: 'rater-a', reasons: {} }, assessment, createdAt: '2026-10-04T00:00:00.000Z' });
  assessment.scores.ear = 2;
  assert.equal(record.manual_assessment.scores.ear, 0);
  assert.equal(record.landmark_prediction.model_version, 'v1');
  assert.equal(record.cat_id, 'cat-a');
  assert.equal(record.image.name, 'cat.png');
  assert.equal(record.image.data, undefined);
  assert.equal(record.automatic_pain_assessment.status, 'awaiting_labels');
});

test('image validation rejects oversized and unsupported files before upload', () => {
  assert.throws(() => validateImageFile({ size: 8 * 1024 * 1024 + 1, type: 'image/jpeg' }));
  assert.throws(() => validateImageFile({ size: 1, type: 'image/svg+xml' }));
  assert.doesNotThrow(() => validateImageFile({ size: 8 * 1024 * 1024, type: 'image/png' }));
});

test('training export includes human labels with stable image identity and model provenance', () => {
  const record = { cat_id:'cat1',rater_id:'rater1',image:{sha256:'abc'},bbox:[0,0,100,80],
    landmark_prediction:{model_version:'v1',landmarks:Array.from({length:48},()=>[10,20])},
    manual_assessment:{scores:{ear:0,eye:1,muzzle:2,whisker:null,head:1},reasons:{whisker:'遮挡'}} };
  const exported = makeExport(record);
  assert.equal(exported.annotations.length,1);
  assert.equal(exported.annotations[0].image_id,'abc');
  assert.equal(exported.annotations[0].action_units.whisker.score,null);
  assert.equal(exported.annotations[0].action_units.whisker.reason,'遮挡');
  assert.equal(exported.annotations[0].model_version,'v1');
  assert.equal(exported.annotations[0].keypoint_source,'model');
  assert.equal(exported.annotations[0].action_units.ear.score,0);
});

test('manual-only export remains useful but never fabricates training points', () => {
  const record = {cat_id:'cat1',rater_id:'rater1',image:{sha256:'abc'},landmark_prediction:null};
  assert.deepEqual(makeExport(record).annotations,[]);
  assert.equal(makeExport(record).observations[0].cat_id,'cat1');
});

test('landmark display regions cover the original 48 indices without renumbering', () => {
  const {landmarkRegion}=require('../observation.js');
  assert.equal(landmarkRegion(22),'ear');
  assert.equal(landmarkRegion(31),'ear');
  assert.equal(landmarkRegion(36),'eye');
  assert.equal(landmarkRegion(0),'muzzle');
  const counts={}; for(let i=0;i<48;i++){const key=landmarkRegion(i);counts[key]=(counts[key]||0)+1;}
  assert.deepEqual(counts,{muzzle:22,eye:16,ear:10});
});

test('API analysis export retains provenance and rejects another image',()=>{
  const {makeVisionExport}=require('../observation.js');
  const result={source:'deepseek_api',image_sha256:'abc',analysis:'原文',model:'test',request_id:'r1',clinical_validation:false};
  const exported=makeVisionExport(result,'abc','cat.jpg');
  assert.equal(exported.result.analysis,'原文');
  assert.equal(exported.image_sha256,'abc');
  assert.throws(()=>makeVisionExport(result,'other','cat.jpg'));
  assert.throws(()=>makeVisionExport({...result,analysis:''},'abc','cat.jpg'));
});

test('dragging a preset box moves and resizes within image bounds',()=>{
 const {editFaceBox,hitFaceBox}=require('../observation.js');
 assert.equal(hitFaceBox([20,20,80,80],[20,20],5),'nw');
 assert.equal(hitFaceBox([20,20,80,80],[50,50],5),'move');
 assert.deepEqual(editFaceBox([20,20,80,80],'move',[50,50],[200,200],100,100),[40,40,100,100]);
 assert.deepEqual(editFaceBox([20,20,80,80],'se',[80,80],[0,0],100,100),[20,20,28,28]);
 assert.deepEqual(editFaceBox([20,20,80,80],'w',[20,50],[-20,50],100,100),[0,20,80,80]);
});

test('model pain records keep model provenance and never create human training annotations',()=>{
 const {makePainRecord}=require('../observation.js');
 const result={schema_version:'petmind.pain.v1',source:'deepseek_api',image_sha256:'abc',analysis:'原文',clinical_validation:false,
  pain_estimate:{source:'model_unvalidated',status:'unable',total:null,ratio:null}};
 const record=makePainRecord(result,{name:'cat.jpg'},'abc');
 assert.equal(record.result.pain_estimate.source,'model_unvalidated');
 assert.equal(record.annotations,undefined);
 assert.throws(()=>makePainRecord(result,{name:'cat.jpg'},'other'));
});
