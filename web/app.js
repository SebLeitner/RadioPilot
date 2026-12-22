'use strict';
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[<>"'&]/g,c=>({'<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;','&':'&amp;'}[c]));
const mhz=n=>n?(n/1e6).toFixed(3):'---.---';
const paths={
 settings:'M4 6h6m4 0h6M4 12h10m4 0h2M4 18h2m4 0h10M10 4v4m8 2v4M7 16v4',
 swap:'M3 7h17l-4-4M21 17H4l4 4',close:'M5 5l14 14M19 5L5 19',
 radio:'M9 10a4 4 0 0 1 0-5m6 0a4 4 0 0 1 0 5M6 13a8 8 0 0 1 0-11m12 0a8 8 0 0 1 0 11M7 22l5-14 5 14M9 18h6',
 audio:'M3 13v-2m4 7V6m5 16V2m5 16V6m4 8v-4',
 star:'M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z',
 nearby:'M3 11l18-8-8 18-2-8z',history:'M4 11a8 8 0 1 1 2 7M4 4v7h6m2-4v5l3 2',
 refresh:'M20 10a8 8 0 1 0-1 7M20 4v6h-6',
 keypad:[5,12,19].flatMap(x=>[5,12,19].map(y=>`M${x} ${y}h.5v.5h-.5z`)).join(' ')
};
function icon(k){return `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${k==='keypad'?3:1.9}" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[k]}"/></svg>`}
const segments=['abcdef','bc','abged','abgcd','fgbc','afgcd','afgecd','abc','abcdefg','abcdfg'];
const bars={
 a:'4,0 26,0 29,3 25,6 5,6 1,3',g:'5,24 25,24 29,27 25,30 5,30 1,27',d:'5,48 25,48 29,51 26,54 4,54 1,51',
 f:'0,4 6,9 6,22 1,26 0,24',b:'30,4 30,24 29,26 24,22 24,9',
 e:'0,30 1,28 6,32 6,45 0,50',c:'30,30 30,50 24,45 24,32 29,28'
};
function digits(s){
 let x=0,out='';
 for(const ch of s){
  if(ch==='.'){out+=`<circle cx="${x+1}" cy="51" r="3.1"/>`;x+=9;continue}
  const lit=segments[ch]||'g';
  out+=`<g transform="translate(${x} 0)">`+Object.entries(bars).map(([k,p])=>`<polygon points="${p}" opacity="${lit.includes(k)?1:.045}"/>`).join('')+'</g>';
  x+=37;
 }
 return `<svg role="img" aria-label="${esc(s)}" viewBox="-1 -1 ${x-5} 56" fill="currentColor">${out}</svg>`;
}
const button=(cmd,label,cls='',off=false,aria='')=>`<button data-cmd="${esc(cmd)}" class="${cls}" ${off?'disabled':''} ${aria?`aria-label="${esc(aria)}"`:''}>${label}</button>`;
let state,ws,tab=0,auto=true,nearCode='',page='radio',timer,dialog='',target='1-active',entry='',savedHz=0,priorError='';
$('settings').innerHTML=icon('settings');
function toast(s){$('toast').textContent=s;clearTimeout(timer);timer=setTimeout(()=>$('toast').textContent='',3800)}
function send(op,data={}){
 if(ws?.readyState!==1){toast('Verbindung getrennt');return}
 ws.send(JSON.stringify({op,...data}));
}
function connect(){
 const sock=ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws');
 sock.onmessage=e=>{
  const data=JSON.parse(e.data);
  if(data.notice){toast(data.notice);return}
  state=data;
  if(data.error && priorError!==data.error)toast(data.error);
  priorError=data.error;
  render();
 };
 sock.onclose=()=>{
  if(state){state.online=false;state.status='Getrennt';state.demo=false;state.radios=[{},{},{}];state.code=null;state.mode=null;state.ident=null;state.pending=[];state.phase='—';render()}
  $('modal').close();
  $('status').innerHTML='<i></i>Verbinde …';$('status').className='wait';
  setTimeout(connect,1800);
 };
}
function audio(r,n){
 return ['rx','tx'].map(k=>button(k+':'+n,'<i></i>'+k.toUpperCase(),r[k]?'lit':'',!state.online||r[k]==null,'COM'+n+' '+k.toUpperCase())).join('');
}
function ready(n){
 const r=state.radios[n-1];
 return state.online&&r.active>=118000000&&r.standby>=118000000&&!state.pending.includes('COM'+n);
}
function display(n,k,hz){
 const cap=k==='active'?'ACTIVE':'STBY',val=mhz(hz);
 return button(`pad:${n}-${k}`,`<span class="cap">${cap}</span><span class="display">${digits(val)}</span>`,'read',!ready(n),`COM${n} ${cap} ${val}`);
}
function row([name,hz,desc]){
 const saved=state.favorites.some(f=>f[1]===hz);
 return `<div class="freq">${button('save:'+hz,`<span class="clip">${saved?'★ ':''}${esc(name)}</span>${desc?`<small class="clip">${esc(desc)}</small>`:''}`,'plain station',false,`${name} · Favorit bearbeiten`)}<span class="mhz">${mhz(hz)}</span>${[1,2].map(n=>button(`quick:${n}:${hz}`,'COM'+n,state.radios[n-1].active===hz?'live':'',!ready(n),`${name} ${mhz(hz)} COM${n}`)).join('')}</div>`;
}
function put(k,v){const el=$(k);if(el._html!==v){el.innerHTML=v;el._html=v}}
function showList(){
 const s=state;
 if(auto)tab=s.suggest;
 const fav=page==='star',history=page==='history',normal=!fav&&!history;
 const airport=tab===3?s.near.find(a=>a.code===nearCode)||s.near[0]:s.route[tab];
 const rows=fav?s.favorites:history?s.history:airport?.rows||[];
 put('tabs',normal?['Abflug','Ankunft','Alternate'].map((l,i)=>button('tab:'+i,l,i===tab?'on':'')).join('')+button('near',icon('nearby'),tab===3?'on':'',false,'Flughäfen in der Nähe'):'');
 const name=fav?'Favoriten':history?'Verlauf':airport?.code||'—';
 const sub=normal?airport?.name||'':'';
 const actions=normal?button('history',icon('history'),'plain',false,'Verlauf')+button('refresh',icon('refresh'),'plain',s.demo||!s.account||s.loading,'SimBrief neu laden'):button('radio',icon('close'),'plain',false,'Zurück');
 put('airport',`<strong>${esc(name)}</strong><span class="clip">${esc(sub)}</span><span class="space"></span>${actions}`);
 let hint=fav?'Tippe auf einen Stationsnamen, um ihn als Favoriten zu speichern.':history?'Hier erscheinen die zuletzt verwendeten Frequenzen.':!s.account&&!s.demo&&tab!==3?'SimBrief-Pilot-ID im Tray eintragen oder die Umgebung öffnen.':'Keine Frequenzen verfügbar.';
 put('rows',rows.length?rows.map(row).join(''):`<p class="minor">${hint}</p>`);
 put('unicom',row(['UNICOM',s.unicom,'']));
 $('source').textContent=s.demo?'DEMO  ·  Beispieldaten':s.info||('OurAirports  ·  '+(auto?'Automatische Auswahl':'Manuelle Auswahl'));
}
function render(){
 const s=state;
 $('reg').textContent=s.reg;
 $('route').textContent=s.route[0].code?s.route[0].code+'  →  '+s.route[1].code:'';
 $('phase').textContent=s.phase;
 $('status').className=s.demo?'demo':s.online?'lit':'wait';
 $('status').innerHTML='<i></i>'+esc(s.pending.length?'Sende …':s.status);
 const cards=s.radios.map((r,j)=>{
  const n=j+1;
  return `<div class="case radio"><div class="audio"><b>COM${n}</b>${audio(r,n)}</div>${display(n,'active',r.active)}${button('swap:'+n,icon('swap'),'swap',!ready(n),'COM'+n+' tauschen')}${display(n,'standby',r.standby)}</div>`;
 }).join('');
 const mode=['STBY','AUTO','ON'].map((k,i)=>button('mode:'+i,k,s.mode===i?'on':'',!s.online||s.mode==null)).join('');
 put('stack',cards+`<div class="case xpdr"><b>XPDR</b>${button('pad:squawk',`<span class="display">${digits(s.code||'----')}</span>`,'read',!s.online||!s.code,'Squawk '+s.code)}<div class="controls">${mode}</div>${button('ident','IDENT',s.ident?'live':'',!s.online||s.ident==null)}</div>`);
 showList();
 put('nav',[['radio','Funk'],['keypad','Ziffernblock'],['audio','Audio'],['star','Favoriten']].map(([k,l])=>button(k,icon(k)+l,page===k?'selected':'')).join('')+`<small>${s.demo?'DEMO':s.online?'LIVE':'OFFLINE'}</small>`);
 if(dialog==='audio'&&$('modal').open)audioDialog();
}
function modal(kind,title,html){
 dialog=kind;
 $('content').innerHTML=`<div class="title">${esc(title)}${button('close',icon('close'),'plain',false,'Schließen')}</div>${html}`;
 if(!$('modal').open)$('modal').showModal();
}
$('modal').onclose=()=>{dialog=''};
function audioDialog(){
 modal('audio','Audio Control Panel',state.radios.map((r,i)=>`<div class="line"><b>COM${i+1}</b>${audio(r,i+1)}</div>`).join('')+'<p>RX zum Mithören, TX zur Wahl des Sendekanals. Die Sprechtaste bleibt im Simulator.</p>');
}
function settings(){
 modal('settings','Einstellungen',`<div class="line">${button('day','Tag')+button('night','Nacht')}</div><label>Helligkeit<input type="range" id="brightness" min="35" max="110" value="${Number(localStorage.brightness)||100}"></label>
 <div class="line">${button('auto','Flugphase automatisch',auto?'on':'')}</div>
 <p>${state.demo?'Demo aktiv. Für den Live-Betrieb im Windows-Tray den Demo-Modus ausschalten.':state.account?'SimBrief eingerichtet.':'SimBrief-Pilot-ID im Windows-Tray eintragen.'}</p>
 <p>${esc(state.status)} · ${esc(state.phase)}<br>${esc(state.info)}<br>${esc(state.error)}</p><small>RadioPilot 1.0 · Nur Flugsimulation</small>`);
 $('brightness').oninput=e=>{localStorage.brightness=e.target.value;theme()};
}
function theme(){
 document.body.classList.toggle('day',localStorage.theme==='day');
 document.documentElement.style.filter='brightness('+(Number(localStorage.brightness)||100)+'%)';
}
function pad(t){
 target=t;entry='';
 const opts=['1-active','1-standby','2-active','2-standby','3-active','3-standby','squawk'];
 modal('pad','Ziffernblock',`<select id="target" aria-label="Eingabeziel">${opts.map(v=>`<option value="${v}" ${v===t?'selected':''}>${v==='squawk'?'Squawk':'COM'+v.replace('-',' · ').toUpperCase()}</option>`).join('')}</select><div id="typed" class="display"></div><div class="grid">${[1,2,3,4,5,6,7,8,9,'CLR',0,'⌫'].map(k=>button('key:'+k,k,'',target==='squawk'&&[8,9].includes(k))).join('')}</div><div class="line">${button('enter','Übernehmen','on')}</div><small id="hint"></small>`);
 $('target').onchange=e=>pad(e.target.value);key('');
 document.querySelector('[data-cmd="key:1"]').focus({preventScroll:true});
}
function key(k){
 const sq=target==='squawk',len=sq?4:6;
 if(k==='CLR')entry='';
 else if(k==='⌫')entry=entry.slice(0,-1);
 else if(entry.length<len&&/^[0-9]$/.test(k)&&(!sq||+k<8))entry+=k;
 const v=entry.padEnd(len,'-');
 $('typed').innerHTML=digits(sq?v:v.slice(0,3)+'.'+v.slice(3));
 const valid=entry.length===len&&(sq||(+entry>=118000&&+entry<=136990&&+entry%5===0&&+entry%25!==20));
 $('hint').textContent=valid?'Mit Enter oder Übernehmen bestätigen':sq?'Vier Ziffern von 0 bis 7':'Gültigen COM-Kanal eingeben, z. B. 124325';
 document.querySelector('[data-cmd="enter"]').disabled=!valid;
}
document.addEventListener('keydown',e=>{
 if(!$('modal').open||dialog!=='pad'||e.target.tagName==='SELECT')return;
 if(/^[0-9]$/.test(e.key)||['Enter','Backspace','Delete'].includes(e.key)){
  e.preventDefault();
  if(e.key==='Enter')document.querySelector('[data-cmd="enter"]').click();
  else key(({Backspace:'⌫',Delete:'CLR'})[e.key]||e.key);
 }
});
function favorite(hz,name){
 savedHz=hz;
 const old=state.favorites.find(x=>x[1]===hz);
 modal('save','Favorit · '+mhz(hz),`<input id="label" aria-label="Name" maxlength="32" value="${esc(old?.[0]||name.replace('★ ','').trim())}"><div class="line">${old?button('remove','Löschen'):''}${button('store','Speichern','on')}</div>`);
}
document.addEventListener('click',e=>{
 const b=e.target.closest('button[data-cmd]');if(!b||!state)return;
 const [cmd,arg,extra]=b.dataset.cmd.split(':'),com=Number(arg),close=()=>$('modal').close();
 if(cmd==='close')close();
 else if(cmd==='settings')settings();
 else if(cmd==='keypad'||cmd==='pad')pad(arg||'1-active');
 else if(cmd==='key')key(arg);
 else if(cmd==='enter'){
  if(target==='squawk')send('squawk',{value:entry});
  else send(target.split('-')[1],{com:+target[0],value:entry});
  close();
 }
 else if(cmd==='audio')audioDialog();
 else if(cmd==='save')favorite(com,b.firstElementChild.textContent);
 else if(cmd==='remove'||cmd==='store'){
  const label=cmd==='remove'?'':$('label').value.trim();
  if(!label&&cmd==='store')return $('label').focus();
  send('favorite',{label,value:mhz(savedHz)});close();
 }
 else if(cmd==='near'){
  modal('near','Flughäfen in der Nähe',state.near.map((a,i)=>button('choose:'+i,`<span class="clip">${esc(a.code+' · '+a.name)}</span><small>${a.nm} NM</small>`,'full')).join('')||'<p>Keine Positions- oder Flughafendaten.</p>');
  document.querySelectorAll('[data-cmd^="choose"]').forEach((el,i)=>el.dataset.code=state.near[i].code);
 }
 else if(cmd==='choose'){nearCode=b.dataset.code;tab=3;auto=false;page='radio';close();render()}
 else if(cmd==='auto'){auto=!auto;close();render()}
 else if(cmd==='day'||cmd==='night'){localStorage.theme=cmd;theme();close()}
 else if(cmd==='tab'){page='radio';tab=com;auto=false;render();$('rows').scrollTop=0}
 else if(['star','history','radio'].includes(cmd)){
  page=cmd;render();$('rows').scrollTop=0;
  if(matchMedia('(max-width:760px),(max-aspect-ratio:10/11)').matches)$(page==='radio'?'stack':'panel').scrollIntoView({block:'center'});
 }
 else if(cmd==='quick')send(cmd,{com,value:mhz(+extra)});
 else if(cmd==='mode')send(cmd,{value:com});
 else if(cmd==='rx')send(cmd,{com,value:!state.radios[com-1].rx});
 else if(['tx','swap'].includes(cmd))send(cmd,{com});
 else if(['ident','refresh'].includes(cmd))send(cmd);
});
theme();connect();
if('serviceWorker' in navigator&&isSecureContext)navigator.serviceWorker.register('/sw.js').catch(()=>{});
