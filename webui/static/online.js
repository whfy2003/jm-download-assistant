window.bindOnline = function ({$,toast,download,preview}) {
  const form=$('online-form'), content=$('online-content'), fields=form.elements;
  const filters=form.querySelector(".online-filter");
  let active=false, observer, currentSearch;
  function el(tag,cls,text) {
    const item=document.createElement(tag);
    item.className=cls;
    if(text!=null) item.textContent=text;
    return item;
  }
  function button(text,fn,cls='btn btn-outline btn-sm') {
    const item=el('button',cls,text);
    item.type='button';
    item.onclick=fn;
    return item;
  }

  /* ---------------- 推荐区卡片的展开（手风琴：同时只允许一个推荐区处于展开状态） ---------------- */
  function createFeedAccordion() {
    let current=null;
    function set(panel,open){
      if(!panel || panel.open===open) return;
      panel.open=open;
      panel.paintOpen(open);
    }
    return {
      toggle(panel){
        if(current===panel){
          set(panel,false);
          current=null;
          return;
        }
        const previous=current;
        current=panel;
        set(panel,true);
        set(previous,false);
      },
      reset(){current=null;},
    };
  }
  const feedAccordion=createFeedAccordion();
  let feedSerial=0;

  let expanded=null;
  function closeBook(){
    if(expanded) expanded.fold(false);
    expanded=null;
  }
  document.addEventListener('click',e=>{
    if(expanded && !expanded.contains(e.target)) closeBook();
  },true);
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape' && expanded){
      expanded.querySelector('.online-name').focus();
      closeBook();
    }
  });
  function reset() {
    closeBook();
    feedAccordion.reset();
    observer?.disconnect();
    content.replaceChildren();
    observer=new IntersectionObserver(entries=>{
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        observer.unobserve(entry.target);
        entry.target.hydrate();
      }
    },{rootMargin:'100px'});
  }
  function related(word,kind) {
    form.reset();
    fields.q.value=word;
    fields.kind.value=kind;
    form.requestSubmit();
    form.scrollIntoView({block:'nearest'});
  }
  function comic(row,suggestions) {
    const item=el('article','online-book');
    const img=el('img','online-cover');
    img.alt=''; img.loading='lazy';
    img.src='/api/online/'+row.id+'/cover';
    const cover=el('div','online-poster');

    cover.append(img);
    const body=el('div','online-info');
    const name=button(row.title,null,'online-name');
    name.setAttribute('aria-expanded','false');
    name.title=row.title;
    const author=el('div','online-byline'), tags=el('div','online-tags');
    function paint(data){
      const detail=button('JM'+row.id,()=>preview(row.id),'online-link online-detail');
      detail.title='查看作品详情';
      author.replaceChildren(detail);
      const who=data.author || row.author;
      if(who) author.append(button(who,()=>related(who.split('、')[0],'author'),'online-link'));
      tags.replaceChildren();
      const terms=[...new Set(data.tags||[])];
      for (const tag of terms.slice(0,3)) {
        tags.append(button(tag,()=>related(tag,'tag'),'online-tag'));
        if (suggestions && suggestions.childElementCount<6 && !suggestions.words.has(tag) && tag!==fields.q.value) {
          suggestions.words.add(tag);
          suggestions.append(button(tag,()=>related(tag,'tag'),'online-tag'));
          suggestions.parentElement.hidden=false;
        }
      }
      if (terms.length>3) tags.append(button('+'+(terms.length-3),()=>preview(row.id),'online-link'));
      if(!terms.length) tags.textContent=data.pending?'加载标签…':'暂无标签';
    }
    paint({...row,pending:true});
    const area=el('div','online-actions');
    const meta=el('div','online-meta');
    meta.append(author,tags);
    body.append(name,area);
    const add=button('下载',async()=>{
      add.disabled=true;
      try {
        if(await download(row.id) && expanded===item) closeBook();
      } finally {add.disabled=false;}
    },'btn btn-primary btn-sm online-get');
    add.inert=true;
    add.setAttribute('aria-hidden','true');
    area.append(meta,add);
    item.append(cover,body);
    item.fold=open=>{
      item.classList.toggle('unfolded',open);
      name.setAttribute('aria-expanded',String(open));
      meta.inert=open;
      meta.setAttribute('aria-hidden',String(open));
      add.setAttribute('aria-hidden',String(!open));
      add.inert=!open;
    };
    item.addEventListener('click',e=>{
      const target=e.target.closest('button');
      if(target && target!==name) return;
      const open=expanded!==item;
      closeBook();
      if(open){expanded=item;item.fold(true);}
    });
    if(!row.tags.length){
      item.hydrate=async()=>{
        try{
          const res=await fetch('/api/online/'+row.id+'/tags');
          if(!res.ok)throw Error();
          if(item.isConnected)paint(await res.json());
        }catch{tags.replaceChildren(button('重试标签',item.hydrate,'online-link'));}
      };
      observer.observe(item);
    }
    return item;
  }
  function panel(title,params,search=false) {
    const card=el('section','card card-pad feed');
    const header=el('div','card-head'), heading=el('h2','',title);
    const titleBox=el('div','feed-title');
    titleBox.append(heading);
    const gridId='online-feed-'+(++feedSerial);
    // 只有首页的三组推荐卡片可以展开；搜索结果保持原来的翻页。
    const feedState=search?null:{open:false};
    let toggle=null;
    if(feedState){
      toggle=button('展开',()=>feedAccordion.toggle(feedState),'btn btn-ghost btn-sm feed-toggle');
      toggle.setAttribute('aria-expanded','false');
      toggle.setAttribute('aria-controls',gridId);
      titleBox.append(toggle);
    }
    header.append(titleBox);
    const links=el('div','online-related'), suggestions=el('div','online-tags');
    suggestions.words=new Set();
    links.hidden=true;
    links.append(el('span','','相关搜索'),suggestions);
    const grid=el('div','online-books'), footer=el('div','online-pages');
    grid.id=gridId;
    grid.setAttribute('aria-live','polite');
    card.append(header,links,grid,footer);
    content.append(card);
    let rows=[],page=1,pages=1,offset=0,seq=0,loading=true;
    // 展开时最多 3 列 × 3 行 = 9 张；折叠时维持原来的一组 3 张。
    const size=()=>search?12:(feedState.open?9:3);
    function paintOpen(open){
      card.classList.toggle('feed-expanded',open);
      if(toggle){
        toggle.textContent=open?'收起':'展开';
        toggle.setAttribute('aria-expanded',String(open));
      }
      if(!loading && rows.length) display();
    }
    if(feedState) feedState.paintOpen=paintOpen;
    function display(){
      if(expanded && grid.contains(expanded)) closeBook();
      const shown=size();
      grid.replaceChildren(...rows.slice(offset,offset+shown).map(r=>comic(r,search?suggestions:null)));
      if (!rows.length) grid.append(el('p','hint','没有找到相关作品，请尝试其他关键词。'));
      footer.replaceChildren();
      if(search){
        const prev=button('上一页',()=>move(-1)), next=button('下一页',()=>move(1));
        prev.disabled=!offset && page===1;
        next.disabled=offset+shown>=rows.length && page>=pages;
        if(rows.length) footer.append(prev,el('span','', '第 '+(offset+1)+'–'+Math.min(rows.length,offset+shown)+' 条'+(pages>1?' · 分组 '+page+'/'+pages:'')),next);
      }
    }
    async function move(step){
      const target=offset+step*size();
      if(target>=0 && target<rows.length){offset=target;display();}
      else if(step<0 && page>1)await load(page-1,true);
      else if(step>0 && page<pages)await load(page+1);
      else if(params.kind==='random')await load(1);
      else{offset=0;display();}
      if(search)card.scrollIntoView({block:'start'});
    }
    const action=search?button('返回推荐',home):button('换一批',()=>move(1),'btn btn-ghost btn-sm');
    header.append(action);
    async function load(n,end=false){
      const serial=++seq;
      loading=true;
      if(!search)action.disabled=true;
      footer.replaceChildren();
      grid.replaceChildren(el('p','hint','正在加载…'));
      try{
        const res=await fetch('/api/online?'+new URLSearchParams({...params,page:n}),{cache:'no-store'});
        const data=await res.json();
        if(serial!==seq || !card.isConnected)return;
        if(!data.ok)throw Error(data.error);
        rows=data.items;page=n;pages=data.pages;
        offset=end?Math.max(0,Math.floor((rows.length-1)/size())*size()):0;
        if(search)heading.textContent='搜索结果 · '+data.total+' 本';
        display();
      }catch(e){
        grid.replaceChildren(el('p','hint',e.message||'加载失败'),button('重新加载',()=>load(n)));
      }finally{loading=false;action.disabled=false;}
    }
    load(1);
  }
  function home(){
    active=true;
    currentSearch=false;
    filters.open=false;
    filters.hidden=true;
    form.reset();
    reset();
    panel('每周精选',{kind:'week'});
    panel('最新更新',{kind:'latest'});
    panel('随机推荐',{kind:'random'});
  }
  form.onsubmit=e=>{
    e.preventDefault();
    if(!fields.q.value.trim()){toast('请输入关键词',true);return;}
    if(fields.month.value && !fields.year.value){toast('请先填写年份',true);return;}
    reset();
    currentSearch=true;
    filters.hidden=false;
    panel('搜索结果',Object.fromEntries(new FormData(form)),true);
  };
  fields.q.addEventListener('search',()=>{if(!fields.q.value && currentSearch)home();});
  return ()=>{if(!active)home();};
};
