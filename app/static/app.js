const root=document.querySelector('#root'), account=document.querySelector('#account'), modal=document.querySelector('#modal'), body=document.querySelector('#modalBody');
let me=null, csrf='', catalog=[], searches=[], selected=null, page=1, filters=new URLSearchParams(location.search);
const initialSearch=Number(filters.get('search')||0);filters.delete('search');
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function toast(msg){const t=document.querySelector('#toast');t.textContent=msg;t.style.display='block';clearTimeout(t.timer);t.timer=setTimeout(()=>t.style.display='none',4500)}
async function api(path,method='GET',data){
 const r=await fetch(path,{method,headers:{'Content-Type':'application/json','X-Requested-With':'XMLHttpRequest','X-CSRF-Token':csrf},body:data===undefined?undefined:JSON.stringify(data)});
 let j;try{j=await r.json()}catch{throw Error('Ошибка сервера ('+r.status+'). Попробуйте позже или проверьте логи приложения.')}
 if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'Проверьте введённые данные');return j;
}
function guard(fn){return async e=>{try{await fn(e)}catch(err){toast(err.message)}}}
function showModal(html){body.innerHTML=html;modal.showModal();body.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>modal.close())}
function auth(mode='login'){
 me=null;csrf='';account.innerHTML='';
 const reset=mode==='reset', forgot=mode==='forgot', reg=mode==='register';
 root.innerHTML='<section class="panel auth stack"><h1>'+({login:'Вход',register:'Регистрация',forgot:'Восстановление пароля',reset:'Новый пароль'}[mode])+'</h1><p class="muted">Личное пространство поиска заказов.</p><form id="auth" class="stack">'+
 (!reset?'<label>Email<input name="email" type="email" required autocomplete="email"></label>':'')+
 (!forgot?'<label>Пароль<input name="password" type="password" required minlength="8" maxlength="128" autocomplete="'+(reg||reset?'new-password':'current-password')+'"></label>':'')+
 '<button class="primary">'+(forgot?'Отправить ссылку':reset?'Сохранить':reg?'Создать аккаунт':'Войти')+'</button></form><div class="actions">'+
 (mode==='login'?'<button id="reg">Регистрация</button><button id="forgot">Забыли пароль?</button>':'<button id="back">Ко входу</button>')+'</div></section>';
 if(mode==='login'){document.querySelector('#reg').onclick=()=>auth('register');document.querySelector('#forgot').onclick=()=>auth('forgot')}
 else document.querySelector('#back').onclick=()=>{history.replaceState({},'','/');auth()};
 document.querySelector('#auth').onsubmit=guard(async e=>{
  e.preventDefault();const d=Object.fromEntries(new FormData(e.target));
  if(reset)d.token=new URLSearchParams(location.search).get('token');
  await api('/api/'+(reg?'register':mode),'POST',d);
  if(forgot){toast('Если аккаунт существует, письмо отправлено.');auth();return}
  if(reset){history.replaceState({},'','/');toast('Пароль изменён');auth();return}
  await init();
 });
}
async function init(){
 if(location.pathname==='/reset'&&new URLSearchParams(location.search).has('token')){auth('reset');return}
 try{me=await api('/api/me');csrf=me.csrf}catch{auth();return}
 catalog=await api('/api/catalog');await reload();
}
async function reload(){
 searches=await api('/api/searches');
 if(!selected && searches.some(s=>s.id===initialSearch))selected=initialSearch;
 if(!searches.some(s=>s.id===selected))selected=searches[0]?.id??null;
 render();
}
function render(){
 account.innerHTML='<div class="account"><span>'+esc(me.email)+'</span><button id="profile">Профиль</button><button id="logout">Выход</button></div>';
 document.querySelector('#logout').onclick=guard(async()=>{await api('/api/logout','POST');auth()});
 document.querySelector('#profile').onclick=profile;
 root.innerHTML='<div class="workspace"><aside class="panel sidebar"><h2>Мои поиски</h2><button class="primary" id="new">+ Новый поиск</button><div class="spacer"></div>'+
 searches.map(s=>'<button class="searchlink '+(s.id===selected?'active':'')+'" data-search="'+s.id+'">'+esc(s.name)+'</button>').join('')+
 '</aside><section id="content"></section></div>';
 document.querySelector('#new').onclick=()=>editor();
 document.querySelectorAll('[data-search]').forEach(b=>b.onclick=()=>{selected=Number(b.dataset.search);page=1;filters=new URLSearchParams();syncUrl();render()});
 if(!selected){document.querySelector('#content').innerHTML='<div class="panel empty"><h2>Создайте первый поиск</h2><p>Выберите направления и бюджет.</p></div>';return}
 const s=searches.find(x=>x.id===selected);
 document.querySelector('#content').innerHTML='<div class="heading"><div><h1>'+esc(s.name)+'</h1><small>Версия критериев '+s.version+' · Обновлено '+esc(dateText(s.updated_at))+' · Задача '+esc(s.job)+'</small></div><div class="actions"><button id="edit">Изменить</button><button id="refresh">Обновить</button><button id="remove" class="danger">Удалить</button></div></div>'+
 '<div class="notice">FL.ru опрашивается только по кнопке. Для подразделов проверяются карточки первых страниц разделов, до 25 за запрос.</div>'+
 '<details class="panel filters" '+(filters.size?'open':'')+'><summary>Фильтры результатов</summary><form id="filterForm" class="stack"><div class="grid">'+
 field('Текст','q')+field('Заметка','note')+field('Раздел','category','select',catalog.map(c=>[c.id,c.name]))+
 field('Подраздел','subcategory','select',catalog.flatMap(c=>c.subcategories.map(s=>[s.id,c.name+' / '+s.name])))+
 field('Тип бюджета','budget_type','select',[['fixed','Фиксированный'],['up_to','До'],['from','От'],['range','Диапазон'],['unknown','По договорённости']])+
 field('Доступность','availability','select',[['available','Доступен'],['unavailable','Недоступен']])+
 field('Дата от','date_min','date')+field('Дата до','date_max','date')+field('Бюджет от','budget_min','number')+field('Бюджет до','budget_max','number')+
 field('Просмотры от','views_min','number')+field('Просмотры до','views_max','number')+field('Ответы от','responses_min','number')+field('Ответы до','responses_max','number')+
 field('Нет данных','missing','select',[['date','Дата'],['budget','Бюджет'],['views','Просмотры'],['responses','Ответы'],['description','Описание'],['note','Заметка']])+
 field('Интересно','interesting','bool')+field('Просмотрено','viewed','bool')+field('Скрыто','hidden','bool')+
 field('Сортировка','sort','select',[['published_at','Дата публикации'],['title','Название'],['budget_min','Бюджет'],['views','Просмотры'],['responses','Ответы'],['fetched_at','Обновление']])+
 field('Порядок','direction','select',[['desc','По убыванию'],['asc','По возрастанию']])+
 '</div><div class="actions"><button class="primary">Применить</button><button type="button" id="clear">Очистить</button></div></form></details>'+
 '<div class="heading"><span id="count" class="muted"></span><a id="csv">Скачать CSV</a></div><div id="results"></div>';
 document.querySelector('#edit').onclick=()=>editor(s);
 document.querySelector('#remove').onclick=guard(async()=>{if(confirm('Удалить поиск и его результаты?')){await api('/api/searches/'+s.id,'DELETE');selected=null;filters=new URLSearchParams();syncUrl();await reload()}});
 document.querySelector('#refresh').textContent='Найти на FL.ru';
 document.querySelector('#refresh').onclick=guard(async e=>{
  const button=e.currentTarget;button.disabled=true;button.textContent='Поиск…';
  try{
   let offset=0,r;
   do{
    r=await api('/api/searches/'+s.id+'/fetch?offset='+offset,'POST');
    offset=r.next_offset;
    if(offset!==null)button.textContent='Проверено '+offset+'…';
   }while(offset!==null && selected===s.id);
   toast('По фильтрам: '+r.matched+(r.limited?' · Проверено до 25 карточек':''));
   if(selected===s.id){page=1;await loadResults()}
  }
  finally{button.disabled=false;button.textContent='Найти на FL.ru'}
 });
 document.querySelector('#filterForm').onsubmit=guard(async e=>{e.preventDefault();filters=new URLSearchParams();for(const [k,v] of new FormData(e.target))if(v!=='')filters.set(k,v);page=1;syncUrl();await loadResults()});
 document.querySelector('#clear').onclick=()=>{filters=new URLSearchParams();page=1;syncUrl();render()};
 loadResults().catch(e=>toast(e.message));
}
function syncUrl(){const q=new URLSearchParams(filters);if(selected)q.set('search',selected);history.replaceState({},'','/'+(q.size?'?'+q.toString():''))}
function field(label,key,type='text',opts=[]){
 const v=filters.get(key)??'';
 if(type==='select'||type==='bool'){
  if(type==='bool')opts=[['true','Да'],['false','Нет']];
  return '<label>'+label+'<select name="'+key+'"><option value="">Любое</option>'+opts.map(([id,n])=>'<option value="'+esc(id)+'" '+(String(id)===v?'selected':'')+'>'+esc(n)+'</option>').join('')+'</select></label>';
 }
 return '<label>'+label+'<input name="'+key+'" type="'+type+'" '+(type==='number'?'min="0" step="any"':'')+' value="'+esc(v)+'"></label>';
}
function dateText(v){
 if(!v)return 'Неизвестно';
 return new Intl.DateTimeFormat('ru-RU',{dateStyle:'short',timeStyle:'short',timeZone:me.timezone}).format(new Date(v+'Z'));
}
async function loadResults(){
 const sid=selected;if(!sid)return;
 const q=new URLSearchParams(filters);q.set('page',page);
 const data=await api('/api/searches/'+sid+'/results?'+q);
 if(selected!==sid||!document.querySelector('#results'))return;
 document.querySelector('#count').textContent='Найдено: '+data.total;
 document.querySelector('#csv').href='/api/searches/'+sid+'/export?'+filters;
 const target=document.querySelector('#results');
 target.innerHTML=data.items.length?data.items.map(o=>card(o)).join(''):'<div class="panel empty"><h2>Заказов пока нет</h2><p>Измените фильтры или добавьте данные через административную команду.</p></div>';
 if(data.total>50)target.innerHTML+='<div class="foot"><button id="prev" '+(page===1?'disabled':'')+'>Назад</button><span>Страница '+page+'</span><button id="next" '+(page*50>=data.total?'disabled':'')+'>Далее</button></div>';
 if(data.total>50){document.querySelector('#prev').onclick=()=>{page--;loadResults().catch(e=>toast(e.message))};document.querySelector('#next').onclick=()=>{page++;loadResults().catch(e=>toast(e.message))}}
 target.querySelectorAll('[data-flag]').forEach(b=>b.onclick=guard(async()=>{
  const o=data.items.find(x=>x.id===Number(b.dataset.id));o[b.dataset.flag]=!o[b.dataset.flag];await saveFlags(sid,o);await loadResults();
 }));
 target.querySelectorAll('[data-note]').forEach(b=>b.onclick=()=>{
  const o=data.items.find(x=>x.id===Number(b.dataset.note));
  showModal('<form id="noteForm" class="stack"><h2>Личная заметка</h2><textarea name="note" rows="5" maxlength="10000">'+esc(o.note)+'</textarea><div class="actions"><button class="primary">Сохранить</button><button type="button" data-close>Отмена</button></div></form>');
  document.querySelector('#noteForm').onsubmit=guard(async e=>{e.preventDefault();o.note=new FormData(e.target).get('note');await saveFlags(sid,o);modal.close();await loadResults()});
 });
}
async function saveFlags(sid,o){await api('/api/searches/'+sid+'/orders/'+o.id+'/flags','PUT',{interesting:o.interesting,viewed:o.viewed,hidden:o.hidden,note:o.note||''})}
function card(o){
 const url=/^https:\/\/(www\.)?fl\.ru\//i.test(o.url)?o.url:'#';
 return '<article class="card"><div class="cardhead"><div><h3><a href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">'+esc(o.title)+'</a></h3><small>'+esc(dateText(o.published_at))+(o.date_precision==='approximate'?' · приблизительно':'')+'</small></div><span class="price">'+esc(o.budget_text||'Нет данных')+'</span></div>'+
 [...o.categories,...o.subcategories].map(n=>'<span class="tag">'+esc(n)+'</span>').join('')+
 '<details><summary>Описание</summary><p class="description">'+esc(o.description||'Нет данных')+'</p><small>Просмотры '+esc(o.views??'Нет данных')+' · Ответы '+esc(o.responses??'Нет данных')+' · '+esc(o.availability)+' · Обновлено '+esc(dateText(o.fetched_at))+'</small></details>'+
 '<div class="actions">'+[['interesting','Интересно'],['viewed','Просмотрено'],['hidden','Скрыто']].map(([k,n])=>'<button class="flag '+(o[k]?'active':'')+'" data-flag="'+k+'" data-id="'+o.id+'" aria-pressed="'+!!o[k]+'">'+n+'</button>').join('')+
 '<button data-note="'+o.id+'">'+(o.note?'Изменить заметку':'Заметка')+'</button></div></article>';
}
function editor(s=null){
 const cats=new Set(s?.categories||[]),subs=new Set(s?.subcategories||[]);
 showModal('<form id="editor" class="stack"><h2>'+(s?'Изменить поиск':'Новый поиск')+'</h2>'+
 '<label>Название<input name="name" required maxlength="160" value="'+esc(s?.name||'')+'"></label>'+
 '<label>Разделы<select id="cats" multiple>'+catalog.map(c=>'<option value="'+c.id+'" '+(cats.has(c.id)?'selected':'')+'>'+esc(c.name)+'</option>').join('')+'</select><small>Для выбора нескольких удерживайте Ctrl или Command.</small></label>'+
 '<label>Подразделы<select id="subs" multiple></select><small>Без выбора поиск охватывает все подразделы раздела.</small></label>'+
 '<div class="two"><label>Бюджет от, ₽<input name="min" type="number" min="0" step="any" value="'+esc(s?.budget_min??'')+'"></label><label>Бюджет до, ₽<input name="max" type="number" min="0" step="any" value="'+esc(s?.budget_max??'')+'"></label></div>'+
 '<label class="check"><input name="unknown" type="checkbox" '+(s?.include_unknown?'checked':'')+'> Без указанной суммы</label>'+
 '<div class="actions"><button class="primary">Сохранить</button><button type="button" data-close>Отмена</button></div></form>');
 const cs=document.querySelector('#cats'),ss=document.querySelector('#subs');
 const values=el=>Array.from(el.selectedOptions,o=>Number(o.value));
 function update(){
  const chosen=new Set(values(cs));
  ss.innerHTML=catalog.filter(c=>chosen.has(c.id)).flatMap(c=>c.subcategories.map(z=>'<option value="'+z.id+'" '+(subs.has(z.id)?'selected':'')+'>'+esc(c.name+' / '+z.name)+'</option>')).join('');
 }
 update();ss.onchange=()=>{for(const z of ss.options){if(z.selected)subs.add(Number(z.value));else subs.delete(Number(z.value))}};
 cs.onchange=()=>{const chosen=new Set(values(cs));for(const c of catalog)if(!chosen.has(c.id))for(const z of c.subcategories)subs.delete(z.id);update()};
 document.querySelector('#editor').onsubmit=guard(async e=>{
  e.preventDefault();const f=new FormData(e.target);
  const d={name:f.get('name'),categories:values(cs),subcategories:values(ss),budget_min:f.get('min')===''?null:Number(f.get('min')),budget_max:f.get('max')===''?null:Number(f.get('max')),include_unknown:f.has('unknown')};
  const r=await api('/api/searches'+(s?'/'+s.id:''),s?'PUT':'POST',d);selected=r.id;page=1;filters=new URLSearchParams();syncUrl();modal.close();await reload();
 });
}
function profile(){
 showModal('<form id="profileForm" class="stack"><h2>Профиль</h2><label>Часовой пояс<input name="timezone" required value="'+esc(me.timezone)+'"></label><label>Текущий пароль для смены<input name="old" type="password" autocomplete="current-password"></label><label>Новый пароль<input name="new" type="password" minlength="8" maxlength="128" autocomplete="new-password"></label><div class="actions"><button class="primary">Сохранить</button><button type="button" data-close>Отмена</button></div></form>');
 document.querySelector('#profileForm').onsubmit=guard(async e=>{e.preventDefault();const f=new FormData(e.target);await api('/api/profile','PUT',{timezone:f.get('timezone'),old_password:f.get('old')||null,new_password:f.get('new')||null});modal.close();me=await api('/api/me');csrf=me.csrf;render();toast('Профиль сохранён')});
}
init().catch(e=>toast(e.message));
