(function (root) {
  const clamp = (value, max) => Math.max(0, Math.min(max, value));
  function imagePoint(clientX, clientY, rect, width, height) {
    return [clamp((clientX - rect.left) * width / rect.width, width), clamp((clientY - rect.top) * height / rect.height, height)];
  }
  function boxFromDrag(start, end, width, height) {
    const xs = [start[0], end[0]].map(value => clamp(Math.round(value), width)).sort((a, b) => a - b);
    const ys = [start[1], end[1]].map(value => clamp(Math.round(value), height)).sort((a, b) => a - b);
    return xs[1] - xs[0] >= 2 && ys[1] - ys[0] >= 2 ? [xs[0], ys[0], xs[1], ys[1]] : null;
  }
  function mount(canvas, url, initialBox, points, onChange) {
    const image = new Image();
    let box = initialBox, start = null, pointerId = null;
    const draw = () => {
      const ctx = canvas.getContext('2d');
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(image, 0, 0);
      if (!box) return;
      const [x1, y1, x2, y2] = box;
      ctx.fillStyle = 'rgba(56,104,81,.12)';
      ctx.fillRect(x1, y1, x2 - x1, y2 - y1);
      ctx.strokeStyle = '#386851'; ctx.lineWidth = Math.max(2, canvas.width / 300);
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
      ctx.fillStyle = '#ef7e41';
      for (const [x, y] of points || []) {
        ctx.beginPath(); ctx.arc(x1 + x * (x2 - x1), y1 + y * (y2 - y1), Math.max(2, canvas.width / 250), 0, Math.PI * 2); ctx.fill();
      }
    };
    const position = event => imagePoint(event.clientX, event.clientY, canvas.getBoundingClientRect(), canvas.width, canvas.height);
    image.onload = () => {
      if (!canvas.isConnected) return;
      canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
      draw();
      canvas.onpointerdown = event => {
        if (pointerId !== null || (event.pointerType === 'mouse' && event.button !== 0)) return;
        event.preventDefault(); pointerId = event.pointerId; start = position(event);
        points = null; box = null; onChange(null); draw();
        canvas.setPointerCapture(pointerId);
      };
      canvas.onpointermove = event => {
        if (event.pointerId !== pointerId) return;
        box = boxFromDrag(start, position(event), canvas.width, canvas.height); draw();
      };
      canvas.onpointerup = event => {
        if (event.pointerId !== pointerId) return;
        box = boxFromDrag(start, position(event), canvas.width, canvas.height);
        pointerId = null; start = null; draw(); onChange(box);
      };
      canvas.onpointercancel = () => { pointerId = null; start = null; box = null; draw(); onChange(null); };
    };
    image.src = url;
  }
  // Read-only result viewer: no pointer handlers or editable rectangle.
  function show(canvas, url, localization) {
    return new Promise((resolve, reject) => {
      const image=new Image();
      image.onerror=()=>reject(new Error('image unavailable'));
      image.onload=()=>{
        if(!canvas.isConnected){resolve();return;}
        canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;
        const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);
        const sx=canvas.width/localization.image_width,sy=canvas.height/localization.image_height;
        ctx.strokeStyle='#386851';ctx.lineWidth=Math.max(2,canvas.width/300);
        for(const [x1,y1,x2,y2] of localization.boxes||[])ctx.strokeRect(x1*sx,y1*sy,(x2-x1)*sx,(y2-y1)*sy);
        if(localization.box){
          const [x1,y1,x2,y2]=localization.box;ctx.fillStyle='#ef7e41';
          for(const [x,y] of localization.points||[]){ctx.beginPath();ctx.arc((x1+x*(x2-x1))*sx,(y1+y*(y2-y1))*sy,Math.max(2,canvas.width/250),0,Math.PI*2);ctx.fill();}
        }
        resolve();
      };
      image.src=url;
    });
  }
  const api = { boxFromDrag, imagePoint, mount, show };
  if (typeof module !== 'undefined') module.exports = api;
  else root.PetMindFaceBox = api;
})(typeof window !== 'undefined' ? window : this);
