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
  // CatFLW 48-point anatomical regions (same indices as backend local_vision.py) so each region reads as one family.
  const EYES = new Set([1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 36, 37, 38, 39, 40, 41]);
  const groupColor = index => index >= 22 && index <= 31 ? '#E9B872' /* ears: champagne gold */ : EYES.has(index) ? '#F4CDA5' /* eyes: apricot */ : '#E08A62' /* muzzle & whiskers: terracotta */;
  const call = (ctx, name, ...args) => { if (typeof ctx[name] === 'function') return ctx[name](...args); };
  /** Short L-shaped corner brackets (gallery reticles) around the face frame. */
  function corners(ctx, x1, y1, x2, y2, len) {
    if (typeof ctx.moveTo !== 'function') return;
    ctx.beginPath();
    for (const [x, y, dx, dy] of [[x1, y1, 1, 1], [x2, y1, -1, 1], [x1, y2, 1, -1], [x2, y2, -1, -1]]) {
      ctx.moveTo(x, y + dy * len); ctx.lineTo(x, y); ctx.lineTo(x + dx * len, y);
    }
    call(ctx, 'stroke');
  }
  // Read-only result viewer: no pointer handlers or editable rectangle.
  // Dual-stroke frame (soft ivory halo + emerald/gold ink) and haloed landmarks stay legible on
  // both black and white cats.
  function show(canvas, url, localization) {
    return new Promise((resolve, reject) => {
      const image=new Image();
      image.onerror=()=>reject(new Error('image unavailable'));
      image.onload=()=>{
        if(!canvas.isConnected){resolve();return;}
        canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;
        const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);
        const sx=canvas.width/localization.image_width,sy=canvas.height/localization.image_height;
        const unit=Math.max(1,Math.min(canvas.width,canvas.height)/320);
        // Image pixels per on-screen CSS pixel: a 1024px photo shown 300px wide on a phone must
        // not shrink its landmarks below a legible ~3.5px dot, so marks scale with the display too.
        const shown=Number(canvas.clientWidth)||0, px=shown>0?Math.max(1,canvas.width/shown):1;
        call(ctx,'save');
        for(const [x1,y1,x2,y2] of localization.boxes||[]){
          const bx=x1*sx,by=y1*sy,bw=(x2-x1)*sx,bh=(y2-y1)*sy;
          // soft vignette outside the face so the frame reads on any coat
          ctx.fillStyle='rgba(20,28,24,.16)';
          if(typeof ctx.fillRect==='function'){ctx.fillRect(0,0,canvas.width,by);ctx.fillRect(0,by+bh,canvas.width,canvas.height-by-bh);ctx.fillRect(0,by,bx,bh);ctx.fillRect(bx+bw,by,canvas.width-bx-bw,bh);}
          // ivory halo stroke (path based) under the crisp ink stroke
          ctx.strokeStyle='rgba(255,250,240,.92)';ctx.lineWidth=Math.max(unit*5,px*3.5);
          if(typeof ctx.rect==='function'){ctx.beginPath();ctx.rect(bx,by,bw,bh);call(ctx,'stroke');}
          ctx.strokeStyle='#2F6B57';ctx.lineWidth=Math.max(2,unit*2,px*1.5);
          ctx.strokeRect(bx,by,bw,bh);
          ctx.strokeStyle='#C8A26A';ctx.lineWidth=Math.max(2,unit*3,px*2.2);ctx.lineCap='round';
          corners(ctx,bx,by,bx+bw,by+bh,Math.min(bw,bh)*0.16);
        }
        if(localization.box){
          const [x1,y1,x2,y2]=localization.box;
          const r=Math.max(2,unit*2.6,px*3.4);
          (localization.points||[]).forEach(([x,y],index)=>{
            ctx.beginPath();ctx.arc((x1+x*(x2-x1))*sx,(y1+y*(y2-y1))*sy,r,0,Math.PI*2);
            ctx.shadowColor='rgba(20,28,24,.55)';ctx.shadowBlur=Math.max(unit*3,px*2.5);
            ctx.fillStyle=groupColor(index);ctx.fill();
            ctx.shadowBlur=0;ctx.strokeStyle='rgba(255,252,246,.95)';ctx.lineWidth=Math.max(1,unit*1.1,px*1.2);call(ctx,'stroke');
          });
        }
        call(ctx,'restore');
        resolve();
      };
      image.src=url;
    });
  }
  const api = { boxFromDrag, imagePoint, mount, show };
  if (typeof module !== 'undefined') module.exports = api;
  else root.PetMindFaceBox = api;
})(typeof window !== 'undefined' ? window : this);
