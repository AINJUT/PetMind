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

test('landmarks stay legible when a large photo is shown small on a phone', async () => {
  const { show } = require('../face-box.js');
  const oldImage = global.Image; const radii = []; const widths = [];
  global.Image = class { constructor() { this.naturalWidth = 1024; this.naturalHeight = 768; } set src(v) { this.onload(); } };
  const ctx = { drawImage() {}, strokeRect() { widths.push(ctx.lineWidth); }, beginPath() {}, arc(x, y, r) { radii.push(r); }, fill() {} };
  const run = clientWidth => { radii.length = 0; widths.length = 0; return show({ isConnected: true, clientWidth, getContext: () => ctx }, 'blob:t', { image_width: 1024, image_height: 768, boxes: [[100, 100, 600, 600]], box: [100, 100, 600, 600], points: [[0.5, 0.5]] }); };
  try {
    await run(300); // phone: ~3.4 image px per CSS px
    assert.ok(radii[0] / (1024 / 300) >= 3.3, `dot renders ${radii[0] / (1024 / 300)} CSS px`);
    assert.ok(widths[0] / (1024 / 300) >= 1.4);
    await run(0); // not laid out yet: falls back to image-relative sizing
    assert.equal(radii[0], Math.max(2, (768 / 320) * 2.6));
  } finally { global.Image = oldImage; }
});
