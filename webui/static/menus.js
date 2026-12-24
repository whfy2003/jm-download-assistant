// Native form controls keep their names, reset behavior and change handlers.
document.addEventListener('DOMContentLoaded',()=>{
  function bindMenu(select,index){
    const compact=select.name==='kind';
    const label=select.getAttribute('aria-label') || select.labels[0]?.textContent.trim() || '选择';
    const wrap=document.createElement('div');
    wrap.className=compact?'search-scope':'choice-field';
    const trigger=document.createElement('button');
    trigger.type='button';
    if(select.id && select.labels.length){
      trigger.id=select.id+'-button';
      select.labels[0].htmlFor=trigger.id;
    }
    trigger.className='scope-trigger';
    trigger.onclick=()=>list.hidden ? open() : close();
    const list=document.createElement('div');
    list.className='scope-menu';
    list.id='choice-options-'+index;
    list.hidden=true;
    list.setAttribute('role','listbox');
    list.setAttribute('aria-label',label);
    trigger.setAttribute('aria-controls',list.id);
    trigger.setAttribute('aria-haspopup','listbox');
    trigger.setAttribute('aria-expanded','false');
    const items=Array.from(select.options,(option,index)=>{
      const item=document.createElement('div');
      item.className='scope-choice';
      item.textContent=option.text;
      item.tabIndex=-1;
      item.setAttribute('role','option');
      item.onclick=()=>{
        if(select.selectedIndex===index){close(true);return;}
        select.selectedIndex=index;
        select.dispatchEvent(new Event('change',{bubbles:true}));
        close(true);
      };
      list.append(item);
      return item;
    });
    function sync(){
      trigger.textContent=select.selectedOptions[0]?.text || '';
      trigger.setAttribute('aria-label',label+'，'+trigger.textContent);
      items.forEach((item,i)=>item.setAttribute('aria-selected',String(i===select.selectedIndex)));
    }
    function position(){
      const rect=trigger.getBoundingClientRect();
      const width=Math.min(innerWidth-24,Math.max(144,rect.width));
      const below=innerHeight-rect.bottom-20, above=rect.top-20;
      const flip=below<Math.min(260,list.scrollHeight) && above>below;
      const gap=compact ? 14 : 7;
      Object.assign(list.style,{
        width:width+'px',
        left:Math.max(12,Math.min(innerWidth-width-12,rect.left-(compact?6:0)))+'px',
        maxHeight:Math.max(0,Math.min(260,flip?above:below))+'px',
        top:flip?'auto':(rect.bottom+gap)+'px',
        bottom:flip?(innerHeight-rect.top+gap)+'px':'auto'
      });
    }
    function open(){
      sync();
      list.hidden=false;
      position();
      trigger.setAttribute('aria-expanded','true');
      const selected=items[select.selectedIndex] || items[0];
      list.scrollTop=selected.offsetTop-(list.clientHeight-selected.offsetHeight)/2;
      selected.focus({preventScroll:true});
    }
    function close(restore=false){
      list.hidden=true;
      trigger.setAttribute('aria-expanded','false');
      if(restore) trigger.focus({preventScroll:true});
    }
    wrap.onkeydown=e=>{
      const i=items.indexOf(e.target);
      if(e.key==='Escape' && !list.hidden) close(true);
      else if(e.key==='ArrowDown'||e.key==='ArrowUp'){
        if(list.hidden) open();
        else items[(i+(e.key==='ArrowDown'?1:-1)+items.length)%items.length].focus();
      } else if(i>=0 && (e.key==='Home'||e.key==='End')) items[e.key==='Home'?0:items.length-1].focus();
      else if(i>=0 && (e.key==='Enter'||e.key===' ')) items[i].click();
      else return;
      e.preventDefault();
      e.stopPropagation();
    };
    wrap.addEventListener('focusout',e=>{
      if(e.relatedTarget && !wrap.contains(e.relatedTarget)) close();
    });
    document.addEventListener('pointerdown',e=>{
      if(!list.hidden && !wrap.contains(e.target)) close();
    });
    select.addEventListener('change',sync);
    select.form?.addEventListener('reset',()=>{close();queueMicrotask(sync);});
    select.form?.addEventListener('submit',()=>{close();sync();});
    window.addEventListener('resize',()=>{if(!list.hidden) close();});
    document.addEventListener('scroll',e=>{
      if(!list.hidden && e.target!==list) close();
    },true);
    window.addEventListener('pageshow',sync);
    select.hidden=true;
    select.after(wrap);
    wrap.append(trigger,list);
    sync();
  }
  document.querySelectorAll('select:not([multiple])').forEach(bindMenu);
});
