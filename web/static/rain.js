// Дождь, который разбивается о строки заголовка.
(() => {
  const canvas = document.getElementById("rain");
  const headline = document.getElementById("headline");
  const lit = document.getElementById("lit");
  const ctx = canvas.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let w, h, lines = [], drops = [], splashes = [], visible = true;

  const spawn = (anywhere) => ({
    x: Math.random() * w, y: anywhere ? Math.random() * h : -40,
    speed: 7 + Math.random() * 7, len: 10 + Math.random() * 20,
    front: Math.random() < 0.3, // только ближние капли бьются о буквы
  });

  function resize() {
    const box = canvas.getBoundingClientRect(), ratio = Math.min(devicePixelRatio || 1, 2);
    w = box.width; h = box.height;
    canvas.width = w * ratio; canvas.height = h * ratio;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const range = document.createRange();
    range.selectNodeContents(headline);
    lines = [...range.getClientRects()].map(r => ({
      left: r.left - box.left, right: r.right - box.left, top: r.top - box.top + r.height * 0.14 }));
    // арка окна: капли бьются о её дугу
    const win = lit.getBoundingClientRect();
    if (win.width) {
      const r = win.width / 2, cx = win.left - box.left + r, cy = win.top - box.top + r;
      for (let x = -r; x < r; x += 10)
        lines.push({ left: cx + x, right: cx + x + 10, top: cy - Math.sqrt(r * r - (x + 5) ** 2 || 0) });
    }
    drops = Array.from({ length: Math.min(220, Math.round(w / 6)) }, () => spawn(true));
    splashes = [];
    draw();
  }

  function draw() {
    ctx.clearRect(0, 0, w, h);
    ctx.lineCap = "round";
    for (const d of drops) {
      ctx.strokeStyle = d.front ? "rgba(127,178,255,.65)" : "rgba(127,178,255,.22)";
      ctx.lineWidth = d.front ? 1.6 : 1;
      ctx.beginPath(); ctx.moveTo(d.x, d.y); ctx.lineTo(d.x - d.len * 0.12, d.y + d.len); ctx.stroke();
    }
    ctx.fillStyle = "#b9d4ff";
    for (const s of splashes) {
      ctx.globalAlpha = s.life / 16;
      ctx.fillRect(s.x, s.y, 2, 2);
    }
    ctx.globalAlpha = 1;
  }

  function step() {
    if (visible) {
      for (const d of drops) {
        const before = d.y + d.len;
        d.y += d.speed; d.x -= d.speed * 0.12;
        const hit = d.front && lines.find(l => d.x > l.left && d.x < l.right && before < l.top && d.y + d.len >= l.top);
        if (hit) {
          for (let i = 0; i < 4; i++)
            splashes.push({ x: d.x, y: hit.top, vx: (Math.random() - 0.5) * 3, vy: -1 - Math.random() * 2, life: 16 });
        }
        if (hit || d.y > h) Object.assign(d, spawn(false));
      }
      for (const s of splashes) { s.x += s.vx; s.y += s.vy; s.vy += 0.25; s.life--; }
      splashes = splashes.filter(s => s.life > 0);
      draw();
    }
    requestAnimationFrame(step);
  }

  document.fonts.ready.then(() => {
    resize();
    addEventListener("resize", resize);
    new IntersectionObserver(e => visible = e[0].isIntersecting).observe(canvas);
    if (!still) requestAnimationFrame(step);
  });
})();
