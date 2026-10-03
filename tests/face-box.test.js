const test = require('node:test');
const assert = require('node:assert/strict');
const { boxFromDrag, imagePoint } = require('../face-box.js');
test('reverse dragging produces an ordered box and clips outside the image', () => {
  assert.deepEqual(boxFromDrag([900, 700], [-10, -20], 800, 600), [0, 0, 800, 600]);
  assert.deepEqual(boxFromDrag([600, 500], [200, 100], 800, 600), [200, 100, 600, 500]);
});
test('a click or line does not become a valid face box', () => {
  assert.equal(boxFromDrag([100, 100], [100, 200], 800, 600), null);
});
test('pointer coordinates scale from displayed size to original pixels', () => {
  assert.deepEqual(imagePoint(250, 180, {left: 50, top: 30, width: 400, height: 300}, 800, 600), [400, 300]);
});

test('changing the image discards a landmark request that returns later', async () => {
  const fs = require('node:fs');
  const vm = require('node:vm');
  const app = { innerHTML: '' };
  let resolve;
  const pending = new Promise(r => { resolve = r; });
  const context = {
    document: { querySelector(s) { return s === '#app' ? app : s === '#consent' ? { checked: true } : null; }, querySelectorAll() { return []; } },
    PetMindAPI: class { ensureSession() { return new Promise(() => {}); } previewLandmarks() { return pending; } },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync('app.js', 'utf8') + '\nglobalThis.probe={runLandmarkPreview,resetLandmarks,setInput:()=>{state.cat={id:"cat-1"};photoFile={name:"old.jpg"};faceBox=[1,1,10,10]},getResult:()=>landmarkResult};', context);
  context.probe.setInput();
  const operation = context.probe.runLandmarkPreview();
  context.probe.resetLandmarks();
  resolve({ points: Array(48).fill([0.5, 0.5]) });
  await operation;
  assert.equal(context.probe.getResult(), null);
});
