{
const $ = (selector) => document.querySelector(selector);
const clamp = (value, low = 0, high = 1) => Math.min(high, Math.max(low, value));
const mix = (from, to, part) => from + (to - from) * part;
const smooth = (value) => { const t = clamp(value); return t * t * (3 - 2 * t); };
const calm = matchMedia('(prefers-reduced-motion: reduce)');

/* The five public reports, with their real number of pages. */
const REPORTS = [['Apple', 65], ['Coca-Cola', 139], ['Microsoft', 101], ['NVIDIA', 85], ['Walmart', 87]];
/* The pages of the first report that the search really kept for this question, counted from the cover. */
const KEPT = [34, 36, 38, 39, 44, 49];
const PROOF = 38; /* printed as page 36 */

/* The same pile each time. */
let seed = 7;
const chance = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };

const pages = REPORTS.flatMap(([, count], report) => Array.from({ length: count }, (_, i) => ({
  report, number: i + 1, look: Math.floor(chance() * 5), wait: chance(), side: (chance() * 2 - 1) * (0.55 + chance() * 0.45), height: chance(), turn: (chance() - 0.5) * 1.5,
})));
const kept = (page) => page.report === 0 && KEPT.includes(page.number);
const proof = pages.find((page) => page.report === 0 && page.number === PROOF);

/* ---------- Five kinds of page, drawn once and copied ---------- */
const PAPER = [100, 132], EDGE = 12, SHARP = 2;
const looks = Array.from({ length: 5 }, (_, look) => {
  const sheet = document.createElement('canvas');
  sheet.width = (PAPER[0] + EDGE * 2) * SHARP; sheet.height = (PAPER[1] + EDGE * 2) * SHARP;
  const pen = sheet.getContext('2d');
  pen.scale(SHARP, SHARP); pen.translate(EDGE, EDGE);
  pen.shadowColor = 'rgb(10 16 90 / 45%)'; pen.shadowBlur = 10; pen.shadowOffsetY = 4;
  pen.fillStyle = ['#fff', '#fafbff', '#f3f5ff', '#fff', '#eceffe'][look];
  pen.fillRect(0, 0, ...PAPER);
  pen.shadowColor = 'transparent';
  const line = (x, y, width, height, colour) => { pen.fillStyle = colour; pen.fillRect(x, y, width, height); };
  const text = '#bcc4ee', strong = '#7f8ad8';
  line(12, 12, look % 2 ? 40 : 56, 5, strong);
  for (let y = 26, row = 0; y < 116; y += 8, row++) {
    if (look === 1 || look === 3) { line(12, y, 34 + (row * 7) % 13, 3, text); line(62, y, 11, 3, strong); line(78, y, 11, 3, text); }
    else if (look === 4 && y > 50 && y < 96) { if (row % 2) for (let bar = 0; bar < 6; bar++) line(14 + bar * 13, 94 - (bar * 17 + 12) % 38, 8, (bar * 17 + 12) % 38, strong); }
    else line(12, y, row % 5 === 4 ? 40 : 76, 3, text);
  }
  return sheet;
});

/* ---------- Where each page lies in each scene ---------- */
const canvas = $('canvas'), pen = canvas.getContext('2d');
const stage = $('.stage'), sheet = $('.sheet'), sum = $('.sum'), answer = $('.answer');
const captions = [...$('.captions').children];
let W = 0, H = 0, wide = true, scenes = [], names = [], home = null, fit = null;

function place() {
  const ratio = Math.min(devicePixelRatio || 1, 2);
  W = canvas.clientWidth; H = canvas.clientHeight;
  canvas.width = W * ratio; canvas.height = H * ratio;
  pen.setTransform(ratio, 0, 0, ratio, 0, 0);

  /* The style sheet decides on the layout: wide, stacked (an upright phone) or short (a phone on its side). */
  const layout = getComputedStyle(stage).getPropertyValue('--layout').trim(), narrow = layout === 'stacked';
  wide = layout === 'wide';
  stage.style.setProperty('--caption', `${Math.max(...captions.slice(-3).map((caption) => caption.firstElementChild.offsetHeight))}px`);
  const desk = $('.desk'), buttons = $('.captions .actions');
  const area = { x: desk.offsetLeft, y: desk.offsetTop, w: desk.clientWidth, h: desk.clientHeight };
  /* On a phone the pile stays below the buttons. */
  const room = H - (buttons.getBoundingClientRect().bottom - $('.captions').getBoundingClientRect().top);

  const big = narrow ? clamp(W * 0.09, 46, 72) : clamp(W * 0.056, 56, 92);
  const middle = narrow ? W * 0.5 : W * 0.75, half = narrow ? W * 0.5 : W * (wide ? 0.3 : 0.25), tall = narrow ? clamp(room - big * 0.5, 60, H * 0.36) : H * 0.66;
  const pile = pages.map((page) => {
    const slope = Math.cos(page.side * Math.PI / 2) ** 0.8;
    return { x: middle + page.side * half, y: H + big * 0.3 - page.height * tall * slope, w: big, turn: page.turn, light: 1 };
  });

  const gap = narrow ? 31 : 36, shape = PAPER[1] / PAPER[0];
  let columns = 12;
  const lines = (count) => Math.ceil(count / columns);
  while (REPORTS.reduce((all, [, count]) => all + lines(count) * (area.w / columns) * shape * 1.04 + gap, 0) > area.h && columns < 80) columns++;
  let cell = area.w / columns, from = area.y;
  names = [];
  const starts = REPORTS.map(([name, count]) => {
    names.push({ text: name, count, x: area.x, y: from + gap - 9 });
    const start = from + gap; from = start + lines(count) * cell * shape * 1.04;
    return start;
  });
  const sorted = pages.map((page) => {
    const i = page.number - 1;
    return { x: area.x + (i % columns + 0.5) * cell, y: starts[page.report] + (Math.floor(i / columns) + 0.5) * cell * shape * 1.04, w: cell * 0.86, turn: 0, light: 1 };
  });

  let across = 5;
  const count = REPORTS[0][1];
  while (Math.ceil(count / across) * (area.w / across) * shape > area.h && across < 40) across++;
  const step = area.w / across, first = area.y + (area.h - Math.ceil(count / across) * step * shape) / 2;
  const chosen = pages.map((page, i) => {
    if (page.report) return { ...sorted[i], y: sorted[i].y + H * 0.9, turn: page.turn, light: 0 };
    const at = page.number - 1;
    return { x: area.x + (at % across + 0.5) * step, y: first + (Math.floor(at / across) + 0.5) * step * shape, w: step * 0.86, turn: 0, light: 1 };
  });
  const found = pages.map((page, i) => ({ ...chosen[i], w: chosen[i].w * (kept(page) ? 1.16 : 0.92), light: page.report ? 0 : kept(page) ? 1 : 0.2 }));
  const behind = found.map((spot) => ({ ...spot, light: spot.light * 0.16 }));
  scenes = [pile, sorted, chosen, found, behind, behind, behind];

  /* The sheet lies alone first, then above the sum, then above the answer. On a phone all of it has to fit on the desk. */
  const beside = (card, tilt) => {
    const free = area.h - card.offsetHeight - 10 - tilt, size = clamp(free / sheet.offsetHeight, 0.45, 0.86);
    const spare = Math.max(0, free - size * sheet.offsetHeight) / 2;
    return { size, up: (size * sheet.offsetHeight + tilt - area.h) / 2 + spare, lift: spare };
  };
  if (wide) fit = { alone: 1, sum: { size: 1, up: -H * 0.09, lift: 0 }, answer: { size: 1, up: -H * 0.06, lift: H * 0.1 } };
  else {
    for (const less of [0, 1, 2]) {
      stage.dataset.less = less;
      if (beside(sum, 0).size > 0.8) break;
    }
    fit = { alone: Math.min(1, area.h / sheet.offsetHeight), sum: beside(sum, 0), answer: beside(answer, sheet.offsetWidth * 0.04) };
  }

  /* The sheet grows out of its own small page. */
  sheet.style.transform = 'none';
  const box = sheet.getBoundingClientRect(), frame = canvas.getBoundingClientRect();
  const spot = found[pages.indexOf(proof)];
  home = { x: spot.x - (box.left - frame.left + box.width / 2), y: spot.y - (box.top - frame.top + box.height / 2), size: spot.w / box.width };
}

/* ---------- One moment of the story ---------- */
let start = calm.matches ? -9999 : performance.now();

function draw(moment) {
  const scene = Math.min(Math.floor(moment), scenes.length - 2), part = moment - scene;
  const from = scenes[scene], to = scenes[scene + 1];
  const fall = clamp((performance.now() - start) / 1500);
  const ratio = canvas.width / W;
  pen.clearRect(0, 0, W, H);

  const paint = (page, i) => {
    const own = smooth((part - page.wait * 0.3) / 0.7), a = from[i], b = to[i];
    const light = mix(a.light, b.light, own);
    if (light < 0.01) return;
    const width = mix(a.w, b.w, own), size = width / PAPER[0];
    const drop = scene ? 0 : (1 - smooth((fall - page.height * 0.55) / 0.45)) * H * (1 - own);
    pen.globalAlpha = light;
    pen.translate(mix(a.x, b.x, own), mix(a.y, b.y, own) - drop);
    pen.rotate(mix(a.turn, b.turn, own));
    pen.drawImage(looks[page.look], -(PAPER[0] / 2 + EDGE) * size, -(PAPER[1] / 2 + EDGE) * size, (PAPER[0] + EDGE * 2) * size, (PAPER[1] + EDGE * 2) * size);
    pen.setTransform(ratio, 0, 0, ratio, 0, 0);
  };
  const grow = smooth(moment - 3);
  pages.forEach((page, i) => { if (page !== proof) paint(page, i); });
  if (grow < 0.12) paint(proof, pages.indexOf(proof));

  const named = smooth(1 - Math.abs(moment - 1) * 2.4);
  if (named) {
    pen.globalAlpha = named; pen.fillStyle = '#fff'; pen.textBaseline = 'alphabetic';
    for (const { text, count, x, y } of names) {
      pen.font = "600 15px 'Instrument Sans', system-ui, sans-serif"; pen.fillText(text, x, y);
      const after = pen.measureText(text).width + 9;
      pen.font = "400 15px 'Instrument Sans', system-ui, sans-serif"; pen.fillText(`${count} pages`, x + after, y);
    }
  }
  pen.globalAlpha = 1;

  const adding = smooth((moment - 4.25) / 0.6), done = smooth((moment - 5.3) / 0.6);
  sheet.style.opacity = clamp(grow * 9);
  const up = mix(fit.sum.up * adding, fit.answer.up, done), scale = mix(mix(fit.alone, fit.sum.size, adding), fit.answer.size, done);
  sheet.style.transform = `translate(${home.x * (1 - grow)}px, ${home.y * (1 - grow) + up}px) rotate(${-3 * done}deg) scale(${mix(home.size, scale, grow)})`;
  sheet.style.setProperty('--swept', smooth((moment - 3.75) / 0.35));
  sum.style.opacity = adding * (1 - done);
  sum.style.transform = `translateY(${(1 - adding) * 60 - done * 20 - fit.sum.lift}px)`;
  answer.style.opacity = done;
  answer.style.transform = `translate(${wide ? -34 : 0}px, ${(1 - done) * 60 - fit.answer.lift}px)`;
}

/* ---------- The scroll position says which moment it is ---------- */
const ladder = $('.steps'), bar = $('.top');
let waiting = false;

function tell() {
  waiting = false;
  const middle = innerHeight / 2;
  const centres = captions.map((caption) => { const box = caption.getBoundingClientRect(); return box.top + box.height / 2; });
  let moment = 0;
  for (let i = 0; i < centres.length - 1; i++) {
    if (centres[i] <= middle) moment = i + clamp((middle - centres[i]) / (centres[i + 1] - centres[i]));
  }
  /* Each scene rests for a while around its caption. */
  const whole = Math.floor(moment), part = clamp((moment - whole - 0.12) / 0.76);
  const shown = Math.min(whole + (calm.matches ? Math.round(part) : part), captions.length - 1);
  if (captions.at(-1).getBoundingClientRect().bottom > -100) draw(shown);

  const steps = ladder.getBoundingClientRect();
  ladder.style.setProperty('--drawn', calm.matches ? 1 : clamp((innerHeight * 0.7 - steps.top) / steps.height));
  bar.classList.toggle('solid', scrollY > 30);
  if (performance.now() - start < 1600 && moment < 1) ask();
}
const ask = () => { if (!waiting) { waiting = true; requestAnimationFrame(tell); } };

const again = () => { place(); ask(); };
addEventListener('scroll', ask, { passive: true });
const size = new ResizeObserver(again); size.observe(canvas);
document.fonts?.ready.then(again);
again();

/* ---------- Who may read what ---------- */
const SHELF = [
  ['Apple', 'colour1 pattern4'], ['Coca-Cola', 'colour0 pattern0'], ['Microsoft', 'colour5 pattern3'], ['NVIDIA', 'colour2 pattern2'], ['Walmart', 'colour6 pattern5'],
  ['Marketing budget', 'colour3 pattern1', 'Finance'], ['Salary review', 'colour4 pattern2', 'Leadership'],
];
const NO = 'Not found in the reports this person may read.';
const PEOPLE = [
  ['Office staff', [], NO], ['Finance analyst', ['Finance'], NO],
  ['Director', ['Finance', 'Leadership'], '4.5%, against 3.8% in 2026. Salary review 2027, page 1.'],
];
$('.shelf').innerHTML = SHELF.map(([name, cover]) => `<li><i class="cover ${cover}"></i><span>${name}</span></li>`).join('');
$('.people').innerHTML = PEOPLE.map(([type], i) => `<button type="button" id="person${i}">${type}</button>`).join('');
const buttons = [...document.querySelectorAll('.people button')], books = [...document.querySelectorAll('.shelf li')];
function lookAs(who) {
  const [, groups, reply] = PEOPLE[who];
  buttons.forEach((button, i) => button.setAttribute('aria-pressed', i === who));
  books.forEach((book, i) => {
    const group = SHELF[i][2], open = !group || groups.includes(group);
    book.classList.toggle('closed', !open);
    book.lastChild.textContent = open ? SHELF[i][0] : 'Not shown';
  });
  $('#reply').textContent = reply;
}
buttons.forEach((button, i) => button.addEventListener('click', () => lookAs(i)));
lookAs(0);

/* ---------- One sheet for each test question ---------- */
const SCORES = [['Simple questions', 32, 32], ['Harder questions', 45, 50], ['Questions with several steps', 15, 16], ['Finding the right page', 29, 29]];
$('.scores ul').innerHTML = SCORES.map(([name, right, all]) => `<li><span>${name}</span><b>${right} of ${all}</b><span class="dots" aria-hidden="true">${'<i></i>'.repeat(right)}${'<i class="miss"></i>'.repeat(all - right)}</span></li>`).join('');

/* The free server sleeps. This wakes it while the visitor reads, so that the demo is ready. */
fetch('/api/alive').catch(() => {});
}
