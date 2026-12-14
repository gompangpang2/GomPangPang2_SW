  let wardrobeRange = '24h', wardrobeRequest = 0, rankingRequest = 0;
  const rangeTime = new Intl.DateTimeFormat('ko-KR', {hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  const rangeDay = new Intl.DateTimeFormat('ko-KR', {month: 'numeric', day: 'numeric'});
  const percent = n => `${Number(n).toLocaleString('ko-KR', {maximumFractionDigits: 1})}%`;
  const fmtWardrobe = ts => (wardrobeRange === '7d' ? rangeDay : rangeTime).format(ts * 1000);

  async function openWardrobe(walkToWardrobe = false) {
    const dialog = $('sensor-dialog');
    if (!walkToWardrobe) {
      dialog.showModal();
      loadWardrobe(true);
      return;
    }
    if (moving) return;
    const control = $('wardrobe-control');
    control.setAttribute('aria-busy', 'true');
    try {
      await moveMascot(MISSION_TARGET.brief, undefined, 0);
      if (!$('home-view').hidden && !document.querySelector('dialog[open]')) {
        dialog.showModal();
        loadWardrobe(true);
        await new Promise(resolve => dialog.addEventListener('close', resolve, {once: true}));
      }
    } finally {
      await returnMascot();
      control.removeAttribute('aria-busy');
    }
  }

  function renderWardrobe(data) {
    const reading = data.reading;
    const current = reading?.hum;
    const stale = reading && Date.now() / 1000 - reading.ts > STALE_SEC;
    const dataLabel = data.source === 'demo' ? '미리보기 예시값'
      : !reading ? '아직 받은 옷장 센서값이 없어요.'
      : (stale ? `마지막 측정 · ${sensorTime(reading.ts)}` : '실시간 측정 중');
    $('wardrobe-reading-status').textContent = dataLabel;
    $('wardrobe-current-temp').textContent = Number.isFinite(reading?.temp) ? `${reading.temp}°C` : '–';
    $('wardrobe-current-hum').textContent = Number.isFinite(current) ? percent(current) : '–';
    $('wardrobe-tip').textContent = !Number.isFinite(current) ? '센서값이 들어오면 관리 방법을 알려 줄게요.'
      : stale && data.source !== 'demo' ? '마지막 측정값이에요. 현재 상태는 새 센서값이 들어오면 알려 줄게요.'
      : current >= MOLD ? '습도가 높아요. 제습제를 확인하고, 바깥이 더 건조할 때 환기해 보세요.'
      : current >= DAMP ? '옷장 습도가 조금 높아요. 젖은 옷을 따로 말리고 제습제 상태를 확인해 보세요.'
      : '옷장이 쾌적해요. 옷은 충분히 말린 뒤 보관해 주세요.';

    const values = data.series[0]?.hum || [];
    const points = values.flatMap((value, i) => Number.isFinite(value) && i < data.times.length ? [{i, value}] : []);
    const chart = $('wardrobe-chart');
    chart.toggleAttribute('hidden', !points.length);
    $('wardrobe-table').hidden = !points.length;
    $('wardrobe-chart-status').textContent = points.length ? '' : '선택한 기간에 받은 옷장 습도 기록이 없어요.';
    for (const [id, sign] of [['wardrobe-high', 1], ['wardrobe-low', -1]]) {
      const point = points.reduce((best, p) => !best || (p.value - best.value) * sign > 0 ? p : best, null);
      $(id).textContent = point ? `${percent(point.value)} · ${fmtWardrobe(data.times[point.i])}` : '–';
    }
    if (!points.length) return;

    const x = i => 46 + i * 550 / Math.max(1, data.times.length - 1);
    const y = value => 198 - Math.max(0, Math.min(100, value)) * 1.8;
    const grid = [0, 25, 50, DAMP, MOLD, 100].map(v =>
      `<path class="gp-chart-grid" d="M46 ${y(v)}H596"/><text x="40" y="${y(v) + 4}" text-anchor="end">${v}%</text>`).join('');
    const tickIndices = [...new Set(Array.from({length: 5}, (_, k) => Math.round(k * (data.times.length - 1) / 4)))];
    const ticks = tickIndices.map(i =>
      `<text x="${x(i)}" y="220" text-anchor="middle">${esc(fmtWardrobe(data.times[i]))}</text>`).join('');
    const trace = points.map((p, k) => `${points[k - 1]?.i === p.i - 1 ? 'L' : 'M'}${x(p.i).toFixed(2)} ${y(p.value).toFixed(2)}`).join(' ');
    const dots = points.filter((p, k) => points.length <= 26 || (points[k - 1]?.i !== p.i - 1 && points[k + 1]?.i !== p.i + 1))
      .map(p => `<circle class="gp-chart-dot" cx="${x(p.i)}" cy="${y(p.value)}" r="3"><title>${esc(fmtWardrobe(data.times[p.i]))} · ${percent(p.value)}</title></circle>`).join('');
    chart.innerHTML = `<rect x="46" y="${y(DAMP)}" width="550" height="${y(0) - y(DAMP)}" fill="#e4f3e5"/>
      <rect x="46" y="${y(MOLD)}" width="550" height="${y(DAMP) - y(MOLD)}" fill="#ffedc5"/>
      <rect x="46" y="${y(100)}" width="550" height="${y(MOLD) - y(100)}" fill="#f9d6e2"/>
      ${grid}${ticks}<path class="gp-chart-trace" d="${trace}"/>${dots}`;
    $('wardrobe-table-rows').innerHTML = points.slice().reverse().map(p =>
      `<tr><td>${esc(fmtWardrobe(data.times[p.i]))}</td><td>${percent(p.value)}</td></tr>`).join('');
  }

  async function loadWardrobe(showLoading = false) {
    const request = ++wardrobeRequest;
    if (showLoading) {
      $('wardrobe-chart-status').textContent = '습도 기록을 불러오고 있어요.';
      $('wardrobe-chart').setAttribute('hidden', '');
      $('wardrobe-table').hidden = true;
      $('wardrobe-high').textContent = $('wardrobe-low').textContent = '–';
    }
    try {
      const data = await getJSON('/api/wardrobe?range=' + wardrobeRange, 4500);
      if (request === wardrobeRequest && data) renderWardrobe(data);
    } catch (e) {
      if (request !== wardrobeRequest) return;
      $('wardrobe-chart-status').textContent = e.message || '습도 기록을 불러오지 못했어요.';
      if (showLoading) $('wardrobe-reading-status').textContent = '센서 연결을 확인해 주세요.';
    }
  }

  document.querySelectorAll('[data-wardrobe-range]').forEach(button => button.addEventListener('click', () => {
    if (wardrobeRange === button.dataset.wardrobeRange) return;
    wardrobeRange = button.dataset.wardrobeRange;
    document.querySelectorAll('[data-wardrobe-range]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
    loadWardrobe(true);
  }));
  setInterval(() => { if ($('sensor-dialog').open) loadWardrobe(); }, 15000);

  async function loadRanking() {
    const request = ++rankingRequest;
    $('ranking-table').hidden = true;
    $('ranking-status').textContent = '랭킹을 불러오고 있어요.';
    try {
      const data = await getJSON('/api/ranking', 4500);
      if (request !== rankingRequest || !data) return;
      $('ranking-status').textContent = data.preview ? '로컬 미리보기예요. 실제 서버에서 로그인하면 계정별 랭킹을 볼 수 있어요.'
        : data.entries.length ? '' : '아직 랭킹에 참여한 집사가 없어요.';
      $('ranking-rows').innerHTML = data.entries.map(row => {
        const place = row.rank;
        const badge = ['🥇', '🥈', '🥉'][place - 1] || '';
        return `<tr${row.me ? ' class="is-me"' : ''}><td><span aria-hidden="true">${badge}</span> ${esc(place)}위</td>
          <th scope="row">${esc(row.name)}${row.me ? ' <small>나</small>' : ''}</th>
          <td>${Number(row.xp).toLocaleString('ko-KR')} XP</td></tr>`;
      }).join('');
      $('ranking-table').hidden = !data.entries.length;
    } catch (e) {
      if (request === rankingRequest) $('ranking-status').textContent = e.message || '랭킹을 불러오지 못했어요.';
    }
  }
