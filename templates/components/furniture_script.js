  // Positions use the same background artwork coordinates in both room views.
  const FURNITURE = {% include "components/furniture_geometry.json" %};
  const furnitureRoom = $('room-furniture'), previewRoom = $('preview-furniture');
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
  let layoutDraft = null, furnitureDrag = null, savingLayout = false, shopPreview = null;
  const furnitureArt = item => `<i class="gp-item-sprite item-${esc(item.id)}" aria-hidden="true"></i>`;

  function cameraBounds() {
    const scene = furnitureRoom.getBoundingClientRect();
    const viewport = $('gp-room').getBoundingClientRect();
    if (!scene.width) return [7, 93];
    return [
      (viewport.left + viewport.width * .04 - scene.left) / scene.width * 100,
      (viewport.right - viewport.width * .04 - scene.left) / scene.width * 100,
    ];
  }

  const roundPosition = (x, floor) => ({x: Math.round(x * 100) / 100, floor: Math.round(floor * 100) / 100});
  const perspective = floor => 1 + (30 - floor) * .024;
  const isProp = id => id === 'lamp' || id === 'plant';

  function supportPoints(layout = currentLayout()) {
    const items = Object.keys(layout).filter(id => FURNITURE[id]?.top);
    return items.flatMap(id => {
      const {x, floor} = layout[id];
      const {size, top} = FURNITURE[id];
      // Two slots sit on the visible tabletop and move with it.
      const raise = perspective(floor) * size * top;
      return [-1, 1].map((side, index) => ({
        item: id, index, base: floor, ...roundPosition(clamp(x + side * size * .09, 7, 93), floor + raise),
      }));
    });
  }

  function placementPoint(x, floor, id, supports = [], fullRoom = false) {
    const [left, right] = fullRoom ? [7, 93] : cameraBounds();
    const item = FURNITURE[id];
    const inset = item.size * .19;
    x = clamp(x, Math.max(7, left + inset), Math.min(93, right - inset));
    if (id === 'art') {
      // Keep picture frames on the wall sections beside the window.
      x = x > 43 && x < 80 ? (x < 61.5 ? Math.min(43, right - inset) : Math.min(80, right - inset)) : x;
      return roundPosition(x, clamp(floor, 50, 78));
    }
    if (isProp(id)) {
      const slot = supports.filter(p => Math.abs(p.x - x) < 5 && Math.abs(p.floor - floor) < 5)
        .sort((a, b) => Math.hypot(a.x - x, a.floor - floor) - Math.hypot(b.x - x, b.floor - floor))[0];
      if (slot) return roundPosition(slot.x, slot.floor);
    }
    const back = Math.min(41, 27 + Math.min(x, 100 - x) * .56);
    const stage = $('gp-room');
    const worldHeight = Math.max(stage.clientHeight, stage.clientWidth * 941 / 1672);
    const front = fullRoom ? 12 : Math.max(12, 50 - 46 * stage.clientHeight / worldHeight);
    return roundPosition(x, clamp(floor, Math.min(front, back), back));
  }

  function surfaceAt(point, supports) {
    return supports.find(p => Math.abs(p.x - point.x) < .02 && Math.abs(p.floor - point.floor) < .02);
  }

  function currentLayout() {
    return Object.fromEntries(gameData.furniture.owned.filter(id => FURNITURE[id]).map(id =>
      [id, layoutDraft?.[id] || gameData.furniture.placements?.[id] || FURNITURE[id]]));
  }

  function intersects(id, point, other, target, supports) {
    if (id === 'rug' || other === 'rug' || id === 'art' || other === 'art') return false;
    const surface = isProp(id) && surfaceAt(point, supports);
    const otherSurface = isProp(other) && surfaceAt(target, supports);
    if (surface || otherSurface) return surface && otherSurface &&
      surface.item === otherSurface.item &&
      Math.abs(point.x - target.x) < (FURNITURE[id].halfWidth + FURNITURE[other].halfWidth) * perspective(surface.base);
    const a = FURNITURE[id], b = FURNITURE[other];
    const scale = perspective(point.floor), otherScale = perspective(target.floor);
    return Math.abs(point.x - target.x) < a.halfWidth * scale + b.halfWidth * otherScale &&
      Math.abs(point.floor - target.floor) < a.halfDepth * scale + b.halfDepth * otherScale;
  }

  function hasCollision(layout, changed) {
    const supports = supportPoints(layout);
    return changed.some(id => Object.entries({...layout, wardrobe: FURNITURE.wardrobe})
      .some(([other, target]) => id !== other && intersects(id, layout[id], other, target, supports)));
  }

  function firstFreePosition(id) {
    const layout = currentLayout(), preset = FURNITURE[id];
    const candidates = [placementPoint(preset.x, preset.floor, id, [], true)];
    for (let floor = 14; floor <= 40; floor += 3) {
      for (let x = 8; x <= 92; x += 3) candidates.push(placementPoint(x, floor, id, [], true));
    }
    candidates.sort((a, b) => Math.hypot(a.x - preset.x, a.floor - preset.floor) -
      Math.hypot(b.x - preset.x, b.floor - preset.floor));
    return candidates.find(point => !hasCollision({...layout, [id]: point}, [id]));
  }

  function spriteStyle(id, point, supports = []) {
    const {x, floor} = point;
    const {size, gap} = FURNITURE[id];
    const top = isProp(id) && surfaceAt(point, supports);
    const base = top ? top.base : floor;
    const scale = id === 'art' ? .9 : perspective(base);
    const stand = id === 'plant' && !top;
    const depth = id === 'art' ? -1 : id === 'rug' ? 0 : Math.round(1000 - base * 10) + (top ? 1 : 0);
    return `--item-x:${x}%;--item-floor:${floor}%;--item-size:${size * scale}cqh;--foot-gap:${gap}%;--plant-raise:${stand ? 22 : 0}%;--stand-display:${stand ? "block" : "none"};z-index:${depth}`;
  }

  function renderInstalled(g) {
    const installed = g.furniture.shop.filter(item => item.owned);
    const placements = g.furniture.placements || {};
    for (const room of [furnitureRoom, previewRoom]) {
      if (furnitureDrag && room.contains(furnitureDrag.item)) continue;
      const home = room === furnitureRoom;
      const supports = supportPoints();
      const objects = home || !shopPreview ? installed : [...installed, shopPreview.item];
      const furniture = objects.map(item => {
        const pending = !home && item === shopPreview?.item;
        const point = pending ? shopPreview.point : layoutDraft?.[item.id] || placements[item.id] || FURNITURE[item.id];
        const style = spriteStyle(item.id, point, supports);
        const cls = `class="gp-installed item-${esc(item.id)}${pending ? ' gp-preview-piece' : ''}"`;
        return home || pending || layoutDraft
          ? `<button type="button" ${cls} style="${style}" data-furniture="${esc(item.id)}" tabindex="${layoutDraft || pending ? 0 : -1}" aria-label="${esc(item.name)}" aria-describedby="${home ? 'arrange-help' : 'preview-help'}">${furnitureArt(item)}<i class="gp-plant-stand" aria-hidden="true"></i><i class="gp-floor-point" aria-hidden="true"></i></button>`
          : `<div ${cls} style="${style}" data-room-item="${esc(item.id)}" role="img" aria-label="${esc(item.name)}">${furnitureArt(item)}<i class="gp-plant-stand" aria-hidden="true"></i></div>`;
      }).join('');
      if (room.dataset.items !== furniture) {
        room.innerHTML = furniture;
        room.dataset.items = furniture;
      }
    }
    $('gp-game').classList.toggle('has-furniture', installed.length > 0);
    $('arrange-start').hidden = installed.length === 0 || Boolean(layoutDraft);
    positionSpeech();
  }

  function updateOrder() {
    const preview = shopPreview?.item;
    $('preview-mode').textContent = layoutDraft ? '배치 편집 중' : preview ? preview.name + ' 미리 배치' : '내 방 미리보기';
    $('shop-preview').classList.toggle('is-editing', Boolean(layoutDraft || preview));
    $('preview-order').hidden = !preview;
    $('preview-arrange').hidden = Boolean(layoutDraft) || !gameData.furniture.owned.length;
    $('preview-arrange-actions').hidden = !layoutDraft;
    $('shop').inert = Boolean(layoutDraft);
    $('preview-help').textContent = preview
      ? preview.id === 'art' ? '액자를 벽에 끌어 놓거나 걸고 싶은 벽을 눌러 보세요.'
        : isProp(preview.id) ? '바닥이나 협탁·선반 위에 놓아 보세요.'
        : '가구를 드래그하거나 바닥을 눌러 놓을 자리를 확인해요.'
      : layoutDraft ? '설치한 가구를 드래그하거나 방향키로 옮긴 뒤 저장하세요.'
        : '가구를 고르면 구입 전에 방에 놓아 볼 수 있어요.';
    if (!preview) return;
    $('preview-name').textContent = preview.name;
    $('preview-price').textContent = `● ${preview.price}코인`;
    const button = $('confirm-furniture');
    const canAfford = gameData.player.coins >= preview.price;
    button.disabled = buying || !canAfford;
    button.textContent = buying ? '설치 중…' : canAfford ? '이 위치에 구매·설치' : '코인 부족';
  }

  function renderFurniture(g) {
    if (shopPreview && g.furniture.owned.includes(shopPreview.item.id)) shopPreview = null;
    renderInstalled(g);
    $('shop').innerHTML = g.furniture.shop.map(item => {
      const selected = item.id === shopPreview?.item.id;
      return `<li class="gp-shop-item${item.owned ? ' owned' : ''}"><div class="gp-item-art">${furnitureArt(item)}</div>
        <strong>${esc(item.name)}</strong><span>● ${item.price}</span>
        <button type="button" data-shop-preview="${esc(item.id)}" aria-pressed="${selected}">${item.owned ? '다시 배치' : '미리 배치'}</button></li>`;
    }).join('');
    updateOrder();
  }

  function positionSpeech() {
    const bubble = $('bubble-text'), stage = $('home-view');
    if (stage.hidden) return;
    const bounds = stage.getBoundingClientRect(), mascot = $('gp-mascot').getBoundingClientRect();
    const {width, height} = bubble.getBoundingClientRect();
    const blockers = Array.from(stage.querySelectorAll('.gp-installed, .gp-brief, .gp-sensor-card, .gp-room-footer > :not([hidden]), #wardrobe-control, #window-control'))
      .map(element => element.getBoundingClientRect()).filter(rect => rect.width && rect.height);
    const left = mascot.left - bounds.left, top = mascot.top - bounds.top;
    const y = top + mascot.height * .35 - height;
    const candidates = [[left + mascot.width * .96, y], [left, top - height - 12],
      [left + mascot.width * .96, top + mascot.height * .66]];  // 말풍선은 늘 눅눅이 옆에 (화면 가운데 후보는 꼬리가 엉뚱한 곳을 가리켜 뺌)
    const footerTop = stage.querySelector('.gp-room-footer').getBoundingClientRect().top;
    const bottom = Math.min(bounds.bottom, footerTop) - bounds.top;
    const visible = candidates.map(([x, y]) => [
      clamp(x, 8, bounds.width - width - 8),
      clamp(y, 8, Math.max(8, bottom - height - 14)),
    ]);
    const overlap = ([x, y]) => blockers.reduce((area, rect) => area +
      Math.max(0, Math.min(x + width + 8, rect.right - bounds.left) - Math.max(x - 8, rect.left - bounds.left)) *
      Math.max(0, Math.min(y + height + 8, rect.bottom - bounds.top) - Math.max(y - 8, rect.top - bounds.top)), 0);
    const [x, bubbleY] = visible.reduce((best, candidate) => overlap(candidate) < overlap(best) ? candidate : best);
    bubble.style.setProperty('--bubble-left', x - left + 'px');
    bubble.style.setProperty('--bubble-top', bubbleY - top + 'px');
    bubble.style.setProperty('--bubble-tail', clamp(mascot.width * .5 + left - x, 16, width - 24) + 'px');
  }

  const speechObserver = new ResizeObserver(positionSpeech);
  speechObserver.observe($('bubble-text'));
  speechObserver.observe(document.querySelector('.gp-room-footer'));
  window.addEventListener('resize', positionSpeech);
  const roomScene = $('gp-room');
  const wardrobe = FURNITURE.wardrobe;
  roomScene.style.setProperty('--wardrobe-world-offset', (wardrobe.x - 50) / 100);
  roomScene.style.setProperty('--wardrobe-width-ratio', wardrobe.width / 100);
  roomScene.style.setProperty('--wardrobe-world-floor', (wardrobe.floor - 50) / 100);
  const shopScene = $('shop-preview');
  shopScene.style.setProperty('--wardrobe-world-x', wardrobe.x + '%');
  shopScene.style.setProperty('--wardrobe-floor', wardrobe.floor + '%');
  shopScene.style.setProperty('--wardrobe-width', wardrobe.width + '%');

  function positionRoomCamera() {
    const {clientWidth: width, clientHeight: height} = roomScene;
    const worldWidth = Math.max(width, height * 1672 / 941);
    const wardrobeRight = width / 2 + worldWidth * (wardrobe.x + wardrobe.width / 2 - 50) / 100;
    const shift = clamp(width - 12 - wardrobeRight, (width - worldWidth) / 2, 0);
    roomScene.style.setProperty('--room-camera-shift', shift + 'px');
    positionSpeech();
  }
  new ResizeObserver(positionRoomCamera).observe(roomScene);
  positionRoomCamera();

  function openFurnitureShop() {
    const preview = $('shop-preview');
    if (!preview.querySelector('.gp-room-window')) {
      const room = $('gp-room');
      const windowLayer = room.querySelector('.gp-room-window').cloneNode(true);
      for (const node of windowLayer.querySelectorAll('[id], [href], [clip-path]')) {
        if (node.id) node.id += '-preview';
        for (const attr of ['href', 'clip-path']) {
          const value = node.getAttribute(attr);
          if (value?.startsWith('#')) node.setAttribute(attr, value + '-preview');
          if (value?.startsWith('url(#')) node.setAttribute(attr, value.slice(0, -1) + '-preview)');
        }
      }
      preview.prepend(room.querySelector('.gp-weather-fx').cloneNode(true), windowLayer);
    }
    $('shop-dialog').showModal();
  }

  function beginArrangement(room = furnitureRoom, id) {
    if (!gameData || savingLayout) return;
    shopPreview = null;
    layoutDraft ||= {};
    showPlacementStatus('');
    $('home-view').classList.add('is-arranging');
    $('arrange-bar').hidden = false;
    renderInstalled(gameData);
    updateOrder();
    (Array.from(room.children).find(item => item.dataset.furniture === id) || room.querySelector('button'))?.focus({preventScroll: true});
  }

  function endArrangement() {
    layoutDraft = null;
    showPlacementStatus('');
    $('home-view').classList.remove('is-arranging');
    $('arrange-bar').hidden = true;
    renderInstalled(gameData);
    updateOrder();
    ($('shop-dialog').open ? $('preview-arrange') : $('arrange-start')).focus({preventScroll: true});
  }

  function showPlacementStatus(message, blocked = false) {
    for (const id of ['arrange-status', 'preview-placement-status']) {
      const status = $(id);
      status.textContent = message;
      status.dataset.blocked = String(blocked);
    }
  }

  function moveFurniture(item, x, floor) {
    const id = item.dataset.furniture;
    const room = item.parentElement;
    const layout = currentLayout();
    const supports = supportPoints(layout);
    const point = placementPoint(x, floor, id, supports, room === previewRoom);
    const pending = item.classList.contains('gp-preview-piece');
    const changes = {[id]: point};
    const updated = supportPoints({...layout, ...changes});
    if (!pending && FURNITURE[id].top) {
      for (const [prop, old] of Object.entries(layout)) {
        const socket = isProp(prop) && surfaceAt(old, supports);
        if (socket?.item !== id) continue;
        const next = updated.find(slot => slot.item === id && slot.index === socket.index);
        changes[prop] = roundPosition(next.x, next.floor);
      }
    }
    if (hasCollision({...layout, ...changes}, Object.keys(changes))) {
      showPlacementStatus('다른 가구와 겹쳐요. 마지막으로 놓을 수 있던 위치를 유지했어요.', true);
      return;
    }
    showPlacementStatus('');
    if (pending) shopPreview.point = point;
    else Object.assign(layoutDraft, changes);
    for (const node of room.querySelectorAll('[data-furniture]')) {
      const moved = changes[node.dataset.furniture];
      if (moved) node.style.cssText = spriteStyle(node.dataset.furniture, moved, updated);
    }
    positionSpeech();
  }

  function itemPosition(item) {
    return {x: parseFloat(item.style.getPropertyValue('--item-x')), floor: parseFloat(item.style.getPropertyValue('--item-floor'))};
  }

  async function saveArrangement() {
    if (!layoutDraft || savingLayout || furnitureDrag) return;
    if (!Object.keys(layoutDraft).length) { endArrangement(); return; }
    savingLayout = true;
    const controls = ['arrange-save', 'arrange-cancel', 'preview-arrange-save', 'preview-arrange-cancel'];
    controls.forEach(id => { $(id).disabled = true; });
    try {
      const response = await fetch('/api/furniture/placements', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(layoutDraft), signal: AbortSignal.timeout(5000),
      });
      const data = await response.json();
      if (!response.ok || !data.ok) { placementMessage(data.message || '가구 배치를 저장하지 못했어요.'); return; }
      gameRevision++;
      gameData.furniture.placements = {...gameData.furniture.placements, ...layoutDraft};
      endArrangement();
      placementMessage('가구 배치를 저장했어요.');
    } catch {
      placementMessage('가구 배치를 저장하지 못했어요. 다시 시도해 주세요.');
    } finally {
      savingLayout = false;
      controls.forEach(id => { $(id).disabled = false; });
    }
  }

  function placementMessage(message) {
    if ($('shop-dialog').open) $('shop-status').textContent = message;
    else toast(message);
  }

  $('arrange-start').addEventListener('click', () => beginArrangement());
  $('preview-arrange').addEventListener('click', () => beginArrangement(previewRoom));
  for (const id of ['arrange', 'preview-arrange']) {
    $(id + '-cancel').addEventListener('click', () => { if (!furnitureDrag) endArrangement(); });
    $(id + '-save').addEventListener('click', saveArrangement);
  }
  furnitureRoom.addEventListener('click', ev => {
    const item = ev.target.closest('[data-furniture]');
    if (item && !layoutDraft) beginArrangement(furnitureRoom, item.dataset.furniture);
  });
  for (const room of [furnitureRoom, previewRoom]) {
    function mayMove(item) {
      return item && !savingLayout && !buying && (layoutDraft || item.classList.contains('gp-preview-piece'));
    }
    room.addEventListener('pointerdown', ev => {
      const item = ev.target.closest('[data-furniture]');
      if (!mayMove(item) || furnitureDrag || ev.button !== 0) return;
      const scene = room.getBoundingClientRect();
      furnitureDrag = { item, pointer: ev.pointerId, clientX: ev.clientX, clientY: ev.clientY, scene, ...itemPosition(item) };
      item.setPointerCapture(ev.pointerId);
      item.classList.add('dragging');
    });
    room.addEventListener('pointermove', ev => {
      const drag = furnitureDrag;
      if (!drag || drag.pointer !== ev.pointerId) return;
      moveFurniture(drag.item, drag.x + (ev.clientX - drag.clientX) * 100 / drag.scene.width,
        drag.floor - (ev.clientY - drag.clientY) * 100 / drag.scene.height);
    });
    room.addEventListener('lostpointercapture', ev => {
      if (furnitureDrag?.pointer !== ev.pointerId) return;
      furnitureDrag.item.classList.remove('dragging');
      furnitureDrag = null;
    });
    room.addEventListener('keydown', ev => {
      const item = ev.target.closest('[data-furniture]');
      if (!mayMove(item) || furnitureDrag) return;
      const delta = {ArrowLeft: [-2, 0], ArrowRight: [2, 0], ArrowUp: [0, 2], ArrowDown: [0, -2]}[ev.key];
      if (!delta) return;
      ev.preventDefault();
      const {x, floor} = itemPosition(item);
      const socket = isProp(item.dataset.furniture) && surfaceAt({x, floor}, supportPoints());
      moveFurniture(item, x + delta[0], (socket?.base ?? floor) + delta[1]);
    });
  }

  $('shop-preview').addEventListener('click', ev => {
    if (!shopPreview || buying || furnitureDrag || ev.target.closest('button, figcaption')) return;
    const bounds = previewRoom.getBoundingClientRect();
    const floor = (bounds.bottom - ev.clientY) / bounds.height * 100;
    if (floor <= 42 || shopPreview.item.id === 'art' || isProp(shopPreview.item.id)) {
      moveFurniture(previewRoom.querySelector('.gp-preview-piece'), (ev.clientX - bounds.left) / bounds.width * 100, floor);
    }
  });
  $('shop').addEventListener('click', ev => {
    const button = ev.target.closest('[data-shop-preview]');
    if (!button || buying || !gameData) return;
    const item = gameData.furniture.shop.find(item => item.id === button.dataset.shopPreview);
    if (!item) return;
    if (item.owned) { beginArrangement(previewRoom, item.id); return; }
    const point = firstFreePosition(item.id);
    if (!point) {
      shopPreview = null;
      renderFurniture(gameData);
      showPlacementStatus('빈자리가 없어요. 설치한 가구를 먼저 옮겨 주세요.', true);
      return;
    }
    showPlacementStatus('');
    shopPreview = {item, point};
    $('shop-status').textContent = '';
    renderFurniture(gameData);
    previewRoom.querySelector('.gp-preview-piece')?.focus();
  });
  $('shop-dialog').addEventListener('close', () => {
    shopPreview = null;
    showPlacementStatus('');
    if (layoutDraft && !savingLayout) endArrangement();
    if (gameData) renderFurniture(gameData);
  });

  $('confirm-furniture').addEventListener('click', async () => {
    if (!shopPreview || buying || furnitureDrag) return;
    const {item, point} = shopPreview;
    if (hasCollision({...currentLayout(), [item.id]: point}, [item.id])) {
      showPlacementStatus('다른 가구와 겹쳐요. 빈자리를 선택해 주세요.', true);
      return;
    }
    buying = true;
    gameRevision++;
    $('shop').setAttribute('aria-busy', 'true');
    $('shop-status').textContent = '';
    updateOrder();
    try {
      const response = await fetch('/api/shop/' + encodeURIComponent(item.id), {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(point), signal: AbortSignal.timeout(5000),
      });
      const data = await response.json();
      if (data.player && Array.isArray(data.owned)) {
        gameData.player = data.player;
        gameData.furniture.owned = data.owned;
        for (const product of gameData.furniture.shop) product.owned = data.owned.includes(product.id);
        renderPlayer(data.player);
      }
      if (!response.ok || !data.ok) {
        $('shop-status').textContent = data.message || '가구를 구매하지 못했어요.';
        return;
      }
      (gameData.furniture.placements ||= {})[item.id] = data.position;
      $('shop-dialog').close();
      if (location.hash) {
        history.replaceState(null, '', location.pathname + location.search);
        showView(false);
      }
      toast(`${item.name} 배치 완료!`);
    } catch {
      $('shop-status').textContent = '연결을 확인하고 다시 시도해 주세요.';
    } finally {
      buying = false;
      $('shop').removeAttribute('aria-busy');
      renderFurniture(gameData);
      loadGame();
    }
  });
