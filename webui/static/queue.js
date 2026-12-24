/* The server owns order and cancellation. Clients only send revision-checked edits. */
window.bindQueue = function ({$, toast, postJson, pollState, loadRecords}) {
  const mode = $('queue-mode'), panel = $('queue-panel'), box = $('queue-items');
  const input = $('queue-input'), button = $('btn-download');
  let bulk = false;
  try { bulk = localStorage.getItem('jm-queue') === '1'; } catch {}
  let model = {revision:-1, items:[], failures:[]}, drag = null, busy = false;
  let running = false, lastFinished = null;

  function toggle(value) {
    bulk = value;
    try { localStorage.setItem('jm-queue', bulk ? '1':'0'); } catch {}
    mode.setAttribute('aria-checked', String(bulk));
    for (const id of ['album-id','btn-preview','local-find','single-desc','single-label']) {
      if ($(id)) $(id).classList.toggle('hidden',bulk);
    }
    input.classList.toggle('hidden', !bulk);
    panel.classList.toggle('hidden', !bulk);
    button.textContent = bulk ? '加入队列' : '开始下载';
    button.disabled = bulk ? busy || model.cancelling : running;
    $('album-id').disabled = running;
  }
  mode.onclick = () => toggle(!bulk);
  toggle(bulk);

  function draw() {
    box.replaceChildren();
    for (const id of model.items) {
      const chip = document.createElement('button');
      chip.className = 'queue-chip';
      chip.textContent = id;
      chip.type = 'button';
      chip.dataset.id = id;
      chip.onkeydown = async e => {
        const offset = {ArrowLeft:-1, ArrowUp:-1, ArrowRight:1, ArrowDown:1}[e.key];
        if (!offset) return;
        e.preventDefault();
        const order = model.items.slice(), i = order.indexOf(id);
        if (!order[i+offset]) return;
        [order[i],order[i+offset]] = [order[i+offset],order[i]];
        await send('reorder',{items:order,revision:model.revision});
        box.querySelector('[data-id="'+id+'"]')?.focus();
      };
      box.append(chip);
    }
    if (!model.items.length) box.textContent = '暂无等待任务';
  }
  function update(q) {
    if (!q || (q.session===model.session && q.revision < model.revision)) return;
    const changed = q.session !== model.session || q.revision !== model.revision;
    model = q;
    if (!drag && changed) draw();
    $('queue-count').textContent = q.items.length + ' 本';
    $('queue-active').textContent = q.active ? (q.cancelling?'正在取消 ':'正在下载 ') + q.active : '';
    $('queue-cancel').disabled = !q.active || q.cancelling;
    $('queue-restore').disabled = !q.recoverable || q.cancelling;
    $('queue-failures').textContent = q.failures.length ? '下载失败：' + q.failures.join('、') : '';
    if (lastFinished !== null && q.finished !== lastFinished) loadRecords();
    lastFinished = q.finished;
  }
  async function send(action, data={}) {
    try {
      const res = await postJson('/api/queue', {action,...data});
      if (!res.ok) {toast(res.error,true);return false;}
      update(res.queue);
      if (res.added) toast('已加入 ' + res.added + ' 本');
      if (action === 'cancel') toast('已保存本次取消的队列');
      return true;
    } catch {toast('队列操作失败，请检查服务连接',true);return false;}
    finally {pollState();}
  }
  $('queue-cancel').onclick = () => {
    if (confirm('确定取消正在下载和等待中的所有任务吗？\n本次队列将替换上一次取消记录，可稍后恢复。')) send('cancel');
  };
  $('queue-restore').onclick = () => send('restore');

  box.onpointerdown = e => {
    const el = e.target.closest('.queue-chip');
    if (!el || drag || e.button !== 0) return;
    el.setPointerCapture(e.pointerId);
    const d = drag = {el, x:e.clientX, y:e.clientY, revision:model.revision, pointer:e.pointerId};
    d.timer = setTimeout(() => {
      d.active = true;
      el.classList.add('lifted');
      d.positions = [...box.children].map(item => {
        const r = item.getBoundingClientRect();
        return {x:r.left+r.width/2,y:r.top+r.height/2};
      });
    },320);
  };
  box.onpointermove = e => {
    const d = drag;
    if (!d || e.pointerId !== d.pointer) return;
    if (!d.active) {
      if (Math.hypot(e.clientX-d.x,e.clientY-d.y)>9) finish(false);
      return;
    }
    const distance = p => Math.hypot(p.x-e.clientX,p.y-e.clientY);
    const target = d.positions.reduce((i,p,j) => distance(p)<distance(d.positions[i]) ? j : i,0);
    const current = [...box.children].indexOf(d.el);
    if (target !== current) {
      const ref = box.children[target];
      box.insertBefore(d.el,target>current ? ref.nextSibling : ref);
      d.el.setPointerCapture(d.pointer);
    }
    const origin = d.positions[target];
    d.el.style.transform = 'translate('+(e.clientX-origin.x)+'px,'+(e.clientY-origin.y)+'px) scale(1.08)';
  };
  function finish(save) {
    const d = drag;
    if (!d) return;
    clearTimeout(d.timer);
    drag = null;
    d.el.classList.remove('lifted');
    d.el.style.transform = '';
    const order = [...box.children].map(b=>b.dataset.id);
    if (save && d.active && order.join()!==model.items.join()) {
      send('reorder',{items:order,revision:d.revision}).then(ok=>{if(!ok)draw();});
    } else if (d.active || d.revision!==model.revision) draw();
  }
  box.onpointerup = () => finish(true);
  box.onpointercancel = () => finish(false);
  box.oncontextmenu = e => e.preventDefault();
  window.addEventListener('blur',()=>finish(false));
  return {
    bulk:()=>bulk,
    async submit(){
      if (busy) return;
      busy = button.disabled = true;
      const text = input.value;
      if (await send('add',{text}) && input.value===text) input.value='';
      busy=false;
      button.disabled=bulk ? !!model.cancelling : running;
    },
    async online(id){
      const added=await send('add',{text:id});
      if(added) toggle(true);
      return added;
    },
    state(s){
      running=!!s.running;
      update(s.queue);
      button.disabled=bulk ? busy || !!model.cancelling : running;
      $('album-id').disabled=running;
      const p=s.progress || {};
      $('repair-status').textContent = (p.failed || p.repaired)
        ? '失败 '+(p.failed||0)+' 张 · 已补齐 '+(p.repaired||0)+' 张' : '';
    }
  };
};
