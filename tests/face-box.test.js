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
