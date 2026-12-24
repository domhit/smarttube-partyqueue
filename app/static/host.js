const $=s=>document.querySelector(s);
let msBusy=false;
const HOST_TABS=['party','playlist','archive','tvs','settings','mediaserver','debug'];
function activateTab(name,save=true){
 if(!HOST_TABS.includes(name))name='party';
 document.querySelectorAll('[data-tab]').forEach(button=>{const active=button.dataset.tab===name;button.classList.toggle('active',active);button.setAttribute('aria-selected',active?'true':'false')});
 document.querySelectorAll('[data-tab-page]').forEach(page=>page.classList.toggle('active',page.dataset.tabPage===name));
 if(save)localStorage.setItem('partyqueue_host_tab',name);if(name==='tvs')loadTvs();if(name==='settings')loadSettings();
 if(name==='debug'){loadDebug();debugLoop()}else{clearInterval(debugTimer);debugTimer=null}if(name==='mediaserver')loadMediaStatus()
}
function initTabs(){document.querySelectorAll('[data-tab]').forEach(button=>button.onclick=()=>activateTab(button.dataset.tab));activateTab(localStorage.getItem('partyqueue_host_tab')||'party',false)}

const esc=s=>String(s||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=x=>{x=Math.max(0,Math.floor(+x||0));return `${Math.floor(x/60)}:${String(x%60).padStart(2,'0')}`};
const longFmt=x=>{x=Math.max(0,Math.floor(+x||0));let h=Math.floor(x/3600),m=Math.floor((x%3600)/60);return h?`${h} h ${m} min`:`${m} min`};
let st=null,dirty=false,partyId=null,editorId=null,editorItems=[],progressStamp=Date.now(),dragQueueId=null,dragPlaylistId=null;
$('#pw').value=sessionStorage.pw||'';
const H=()=>({'content-type':'application/json','x-admin-password':$('#pw').value}),J=x=>JSON.stringify(x);
async function api(u,o={}){let r=await fetch(u,{...o,headers:{...H(),...(o.headers||{})}}),j=await r.json().catch(()=>({}));if(!r.ok)throw Error(j.detail||'Fehler');return j}
function toast(t,ok=false){let e=$('#toast');e.textContent=t;e.className=`show ${ok?'ok':'err'}`;clearTimeout(window.toastTimer);window.toastTimer=setTimeout(()=>e.className='',3500)}
function options(a,exclude=null){return a.filter(x=>x.id!=exclude).map(x=>`<option value="${x.id}">${esc(x.name)} (${x.item_count})</option>`).join('')}
function fillParty(s){let p=s.party;$('#partyName').value=p.name;$('#partyPlaylist').innerHTML=options(s.playlists);$('#partyPlaylist').value=p.playlist_id;$('#playlistEnabled').checked=!!p.playlist_enabled;$('#syncMode').checked=!!p.sync_mode;$('#defaultTv').innerHTML=s.all_devices.map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('');$('#defaultTv').value=p.default_tv;$('#limit').value=p.request_limit;$('#repeat').value=p.repeat_window;$('#devices').innerHTML=s.all_devices.map(x=>`<label><input data-dev="${x.id}" type="checkbox" ${p.allowed_devices.some(y=>y.id===x.id)?'checked':''}> ${esc(x.name)}</label>`).join('');$('#partyBannerPreview').innerHTML=p.banner_path?`<img class="party-banner-preview" src="${esc(p.banner_path)}" alt="Aktuelles Partybanner">`:'<span class="muted">Kein Banner hinterlegt</span>';$('#deletePartyBanner').disabled=!p.banner_path;dirty=false;partyId=p.id}
function selectedItemIds(){return [...document.querySelectorAll('[data-item-select]:checked')].map(x=>+x.dataset.itemSelect)}
function renderPlaylistItems(){let term=$('#playlistFilter').value.trim().toLowerCase(),visible=editorItems.filter(x=>!term||`${x.title} ${x.channel}`.toLowerCase().includes(term)),duration=editorItems.reduce((a,x)=>a+(+x.duration_seconds||0),0),active=editorItems.filter(x=>x.enabled).length,pl=st.playlists.find(x=>x.id==editorId);$('#editInfo').textContent=`${pl?.name||''} · ${editorItems.length} Titel · ${active} aktiv · ${longFmt(duration)}`;$('#targetPlaylist').innerHTML=options(st.playlists,editorId);$('#editItems').innerHTML=visible.length?visible.map((x,i)=>`<div class="queue-item playlist-row ${x.enabled?'':'item-disabled'}" draggable="${term?'false':'true'}" data-playlist-id="${x.id}"><span class="drag-handle" title="Ziehen">☰</span><input type="checkbox" data-item-select="${x.id}"><img src="${x.thumbnail}"><div><b>${esc(x.title)}</b><div class="muted">${esc(x.channel)} · ${fmt(x.duration_seconds)}</div></div><label class="enabled-toggle"><input type="checkbox" data-enable="${x.id}" ${x.enabled?'checked':''}> aktiv</label><button class="danger" data-del="${x.id}">Löschen</button></div>`).join(''):'Keine passenden Titel';bindPlaylistRows();$('#selectAllVisible').checked=visible.length>0&&visible.every(x=>document.querySelector(`[data-item-select="${x.id}"]`)?.checked)}
async function loadEditor(){if(!editorId)return;try{editorItems=await api(`/api/admin/playlists/${editorId}/items`);renderPlaylistItems()}catch(e){toast(e.message)}}
function playlistOrder(){return [...document.querySelectorAll('[data-playlist-id]')].map(x=>+x.dataset.playlistId)}
async function savePlaylistOrder(){try{await api('/api/admin/playlists/reorder',{method:'POST',body:J({playlist_id:+editorId,ids:playlistOrder()})});editorItems=await api(`/api/admin/playlists/${editorId}/items`);renderPlaylistItems();toast('Playlist-Reihenfolge gespeichert',true)}catch(e){toast(e.message);loadEditor()}}
function bindPlaylistRows(){document.querySelectorAll('[data-del]').forEach(b=>b.onclick=()=>api('/api/admin/playlists/item/'+b.dataset.del,{method:'DELETE'}).then(loadEditor).catch(e=>toast(e.message)));document.querySelectorAll('[data-enable]').forEach(b=>b.onchange=()=>api('/api/admin/playlists/item/'+b.dataset.enable,{method:'PATCH',body:J({enabled:b.checked})}).then(()=>{let item=editorItems.find(x=>x.id==b.dataset.enable);if(item)item.enabled=b.checked?1:0;renderPlaylistItems()}).catch(e=>toast(e.message)));document.querySelectorAll('[data-playlist-id]').forEach(row=>{row.ondragstart=e=>{if($('#playlistFilter').value)return e.preventDefault();dragPlaylistId=+row.dataset.playlistId;row.classList.add('dragging');e.dataTransfer.effectAllowed='move'};row.ondragend=()=>{dragPlaylistId=null;row.classList.remove('dragging')};row.ondragover=e=>{e.preventDefault();let dragging=document.querySelector(`[data-playlist-id="${dragPlaylistId}"]`);if(!dragging||dragging===row)return;let rect=row.getBoundingClientRect(),after=e.clientY>rect.top+rect.height/2;row.parentNode.insertBefore(dragging,after?row.nextSibling:row)};row.ondrop=e=>{e.preventDefault();savePlaylistOrder()}})}
function progressHtml(c,p){let d=+c.duration_seconds||0,x=+p?.media_position||0,pc=d?Math.min(100,x/d*100):0;return `<div class="progress"><div style="width:${pc}%"></div></div><div class="progress-time"><span id="hostPos">${fmt(x)}</span><span>${fmt(d)}</span></div>`}
function queueIds(){return st.queue.filter(x=>x.target_tv===$('#tv').value).map(x=>x.id)}
async function reorder(ids){try{await api('/api/admin/queue/reorder',{method:'POST',body:J({target_tv:$('#tv').value,ids})})}catch(e){toast(e.message)}}
function moveQueue(index,delta){let ids=queueIds(),other=index+delta;if(other<0||other>=ids.length)return;[ids[index],ids[other]]=[ids[other],ids[index]];reorder(ids)}
function queueDomOrder(){return [...document.querySelectorAll('[data-queue-id]')].map(x=>+x.dataset.queueId)}
function bindQueue(){document.querySelectorAll('[data-up]').forEach(b=>b.onclick=()=>moveQueue(+b.dataset.up,-1));document.querySelectorAll('[data-down]').forEach(b=>b.onclick=()=>moveQueue(+b.dataset.down,1));document.querySelectorAll('[data-next]').forEach(b=>b.onclick=()=>api(`/api/admin/queue/${b.dataset.next}/next`,{method:'POST'}).then(()=>toast('Titel spielt als Nächstes',true)).catch(e=>toast(e.message)));document.querySelectorAll('[data-qdel]').forEach(b=>b.onclick=()=>confirm('Wunsch aus der Queue entfernen?')&&api(`/api/admin/queue/${b.dataset.qdel}`,{method:'DELETE'}).then(()=>toast('Wunsch entfernt',true)).catch(e=>toast(e.message)));document.querySelectorAll('[data-queue-id]').forEach(row=>{row.ondragstart=e=>{dragQueueId=+row.dataset.queueId;row.classList.add('dragging');e.dataTransfer.effectAllowed='move'};row.ondragend=()=>{dragQueueId=null;row.classList.remove('dragging')};row.ondragover=e=>{e.preventDefault();let dragging=document.querySelector(`[data-queue-id="${dragQueueId}"]`);if(!dragging||dragging===row)return;let rect=row.getBoundingClientRect(),after=e.clientY>rect.top+rect.height/2;row.parentNode.insertBefore(dragging,after?row.nextSibling:row)};row.ondrop=e=>{e.preventDefault();reorder(queueDomOrder())}})}
function renderQuota(q){let used=+q.search_api_calls||0,limit=+q.limit||100,pct=Math.min(100,used/limit*100),cls=used>=q.hard_stop_at?'quota-danger':used>=q.warning_at?'quota-warning':'quota-ok';$('#quotaSummary').innerHTML=`<b class="${cls}">${used} / ${limit} Suchanfragen</b> · ${Math.max(0,limit-used)} geschätzt verfügbar`;$('#quotaBar').className=cls;$('#quotaBar').style.width=`${pct}%`;$('#quotaDetails').textContent=`Cache-Treffer: ${q.search_cache_hits||0} · Playlist-Aufrufe: ${q.playlist_api_calls||0} · Fehler: ${q.search_failures||0} · Reset: ${new Date(q.reset_at).toLocaleString('de-DE')}`}
function localDate(v){if(!v)return '–';return new Date(String(v).replace(' ','T')+'Z').toLocaleString('de-DE',{dateStyle:'medium',timeStyle:'short'})}
function archiveDuration(p){if(!p.started_at||!p.ended_at)return p.active?'läuft':'–';return longFmt((new Date(String(p.ended_at).replace(' ','T')+'Z')-new Date(String(p.started_at).replace(' ','T')+'Z'))/1000)}
async function openExport(id,fmt){
 try{
  const response=await fetch(`/api/party/${encodeURIComponent(id)}/export/${encodeURIComponent(fmt)}`,{headers:{'x-admin-password':$('#pw').value}});
  if(!response.ok)throw Error(`Export HTTP ${response.status}`);
  const blob=await response.blob(),url=URL.createObjectURL(blob);
  if(fmt==='html'){
   const tab=window.open(url,'_blank','noopener');
   if(!tab)toast('Popup blockiert: Bitte Popups erlauben');
  }else{
   const a=document.createElement('a');a.href=url;a.download=`party-recap-${id}.${fmt}`;document.body.append(a);a.click();a.remove();
  }
  setTimeout(()=>URL.revokeObjectURL(url),60000);
 }catch(e){toast(e.message)}
}
let archiveItems=[];
async function loadArchive(){try{archiveItems=await api('/api/admin/parties');renderArchive()}catch(e){toast(e.message)}}
function archiveSearchText(p){return [p.name,p.started_at,p.ended_at,p.top_requester,p.top_artist,p.top_voted_title,p.top_hype_title].join(' ').toLowerCase()}
function renderArchive(){
 const term=$('#archiveFilter').value.trim().toLowerCase(),items=archiveItems.filter(p=>!term||archiveSearchText(p).includes(term));
 $('#archiveSummary').textContent=`${items.length} von ${archiveItems.length} Partys`;
 $('#partyArchive').innerHTML=items.length?items.map(p=>`<article class="archive-item"><div class="archive-main"><b>${p.active?'🟢 ':''}${esc(p.name)}</b><div class="muted">${localDate(p.started_at)} · ${archiveDuration(p)} · ${p.played_total||0} Titel · ${p.request_total||0} Wünsche · ${p.votes_total||0} Votes</div><div class="archive-highlights"><span>🏆 ${esc(p.top_requester||'–')}${p.top_requester_count?` (${p.top_requester_count})`:''}</span><span>🎸 ${esc(p.top_artist||'–')}${p.top_artist_count?` (${p.top_artist_count})`:''}</span><span>👍 ${esc(p.top_voted_title||'–')}${p.top_voted_votes?` (${p.top_voted_votes})`:''}</span><span>🔥 ${esc(p.top_hype_title||'–')}${p.top_hype_votes?` (${p.top_hype_votes})`:''}</span></div></div><div class="actions"><button data-pexport="${p.id}:html">✨ Recap</button><button data-pexport="${p.id}:pdf">PDF</button><button class="secondary" data-pexport="${p.id}:csv">CSV</button><button class="secondary" data-pexport="${p.id}:json">JSON</button><button class="secondary" data-pexport="${p.id}:m3u">M3U</button>${p.active?'':`<button class="danger" data-pdelete="${p.id}" data-pname="${esc(p.name)}">Löschen</button>`}</div></article>`).join(''):'Keine passende Party gefunden';
 document.querySelectorAll('[data-pexport]').forEach(b=>b.onclick=()=>{let [id,fmt]=b.dataset.pexport.split(':');openExport(id,fmt)});
 document.querySelectorAll('[data-pdelete]').forEach(b=>b.onclick=()=>deleteArchivedParty(+b.dataset.pdelete,b.dataset.pname));
}
async function deleteArchivedParty(id,name){
 const typed=prompt(`Party endgültig löschen? Queue, Verlauf, Votes und Recap werden entfernt.\n\nZum Bestätigen exakt eingeben:\n${name}`);
 if(typed!==name)return typed===null?undefined:toast('Name stimmt nicht. Party wurde nicht gelöscht.');
 try{await api(`/api/admin/parties/${id}`,{method:'DELETE'});toast('Archivierte Party gelöscht',true);await loadArchive()}catch(e){toast(e.message)}
}
function renderInactive(s){partyId=null;$('#noParty').textContent='Derzeit läuft keine Party.';$('#noParty').className='banner open';$('#partyForm').className='hidden';$('#cloneParty').disabled=true;$('#closeParty').disabled=true;$('#current').textContent='Noch nichts';$('#queue').textContent='Queue leer';$('#history').textContent='Kein aktiver Verlauf'}
function updatePlaylistEditor(s){let prev=editorId;$('#editPlaylist').innerHTML=options(s.playlists);editorId=s.playlists.some(x=>x.id==prev)?prev:(s.party?.playlist_id||s.playlists[0]?.id||null);$('#editPlaylist').value=editorId||'';$('#targetPlaylist').innerHTML=options(s.playlists,editorId);if(editorId&&(prev!==editorId||s.playlists.find(x=>x.id==editorId)?.item_count!==editorItems.length))loadEditor();else if(!editorId){editorItems=[];renderPlaylistItems()}}
function draw(s){st=s;progressStamp=Date.now();renderQuota(s.quota||{});updatePlaylistEditor(s);if(!s.party){renderInactive(s);return}$('#noParty').className='hidden';$('#partyForm').className='';$('#cloneParty').disabled=false;$('#closeParty').disabled=false;if(partyId!==s.party.id||!dirty)fillParty(s);$('#lock').textContent=s.party.queue_locked?'🔒 Wünsche gesperrt':'🔓 Wünsche erlaubt';$('#lock').className='banner '+(s.party.queue_locked?'locked':'open');$('#toggleLock').textContent=s.party.queue_locked?'Entsperren':'Sperren';let old=$('#tv').value||s.party.default_tv;$('#tv').innerHTML=s.devices.map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('');$('#tv').value=s.devices.some(x=>x.id===old)?old:s.party.default_tv;let tv=$('#tv').value,c=s.current[tv],p=s.playback[tv];$('#current').innerHTML=c?`<div class="queue-item"><img src="${c.thumbnail}"><div><b>${esc(c.title)}</b><div class="muted">${esc(c.channel)}</div></div></div>${progressHtml(c,p)}`:'Noch nichts';let q=s.queue.filter(x=>x.target_tv===tv);$('#queue').innerHTML=q.length?q.map((x,i)=>`<div class="queue-item queue-sort-row" draggable="true" data-queue-id="${x.id}"><span class="drag-handle" title="Ziehen">☰</span><img src="${x.thumbnail}"><div><b>${i+1}. ${esc(x.title)}</b><div class="muted">${esc(x.requested_by)} · ▲${x.votes}</div></div><div class="queue-actions"><button class="secondary" data-up="${i}">↑</button><button class="secondary" data-down="${i}">↓</button><button data-next="${x.id}">▶ Als Nächstes</button><button class="danger" data-qdel="${x.id}">✕</button></div></div>`).join(''):'Queue leer';bindQueue();$('#history').innerHTML=s.history.map(x=>`<div class="queue-item"><img src="${x.thumbnail}"><div><b>${esc(x.title)}</b><div class="muted">${esc(x.requested_by)}</div></div><button data-hist="${x.id}">⭐ In bearbeitete Playlist</button></div>`).join('');document.querySelectorAll('[data-hist]').forEach(b=>b.onclick=()=>api('/api/admin/playlists/item',{method:'POST',body:J({playlist_id:+editorId,history_id:+b.dataset.hist})}).then(loadEditor).catch(e=>toast(e.message)))}
async function createParty(clone){
 if(!clone){
  const dlg=$('#createPartyDialog'),sel=$('#createPartyPlaylist');
  sel.innerHTML=options(st?.playlists||[]);
  sel.value=String(st?.party?.playlist_id||st?.playlists?.[0]?.id||'');
  $('#createPartyName').value='';
  if(!sel.value){toast('Bitte zuerst eine Grundplaylist erstellen');return}
  dlg.showModal();$('#createPartyName').focus();return;
 }
 let name=prompt('Name der geklonten Party');if(!name)return;
 if(st?.party&&!confirm(`Die laufende Party „${st.party.name}“ wird beendet. Fortfahren?`))return;
 try{await api('/api/admin/parties',{method:'POST',body:J({name,clone_current:true})});partyId=null;dirty=false;toast('Party geklont und gestartet',true);loadArchive()}catch(e){toast(e.message)}
}
$('#createPartyCancel').onclick=()=>$('#createPartyDialog').close();
$('#createPartyForm').addEventListener('submit',async e=>{
 e.preventDefault();const name=$('#createPartyName').value.trim(),playlist_id=Number($('#createPartyPlaylist').value);
 if(!name||!Number.isInteger(playlist_id)||!st.playlists.some(x=>x.id===playlist_id)){toast('Name und Grundplaylist erforderlich');return}
 if(st?.party&&!confirm(`Die laufende Party „${st.party.name}“ wird beendet. Fortfahren?`))return;
 const btn=$('#createPartyConfirm');btn.disabled=true;
 try{await api('/api/admin/parties',{method:'POST',body:J({name,playlist_id})});$('#createPartyDialog').close();partyId=null;dirty=false;toast('Neue Party gestartet',true);loadArchive()}
 catch(err){toast(err.message)}finally{btn.disabled=false}
});
$('#newParty').onclick=()=>createParty(false);$('#cloneParty').onclick=()=>createParty(true);$('#closeParty').onclick=async()=>{if(!st?.party)return;if(!confirm(`Party „${st.party.name}“ wirklich abschließen? Offene Wünsche werden als cancelled archiviert.`))return;try{await api('/api/admin/party/close',{method:'POST'});partyId=null;toast('Party abgeschlossen',true);loadArchive()}catch(e){toast(e.message)}};
$('#login').onclick=()=>api('/api/admin/login',{method:'POST',body:J({password:$('#pw').value})}).then(()=>{sessionStorage.pw=$('#pw').value;$('#panel').className='';loadArchive();async function bannerApi(method,file=null){let headers={'x-admin-password':$('#pw').value},body;if(file){body=new FormData();body.append('banner',file)}let r=await fetch('/api/admin/party/banner',{method,headers,body}),j=await r.json().catch(()=>({}));if(!r.ok)throw Error(j.detail||'Fehler');return j}
$('#uploadPartyBanner').onclick=async()=>{let file=$('#partyBanner').files[0];if(!file)return toast('Bitte zuerst ein Banner auswählen');try{await bannerApi('POST',file);$('#partyBanner').value='';toast('Partybanner gespeichert',true)}catch(e){toast(e.message)}};$('#deletePartyBanner').onclick=async()=>{if(!confirm('Partybanner löschen?'))return;try{await bannerApi('DELETE');toast('Partybanner gelöscht',true)}catch(e){toast(e.message)}};
initTabs();toast('Angemeldet',true)}).catch(e=>toast(e.message));
['partyName','partyPlaylist','playlistEnabled','syncMode','defaultTv','limit','repeat'].forEach(id=>$('#'+id).oninput=()=>dirty=true);$('#devices').onchange=()=>dirty=true;
$('#saveParty').onclick=()=>api('/api/admin/party',{method:'PATCH',body:J({name:$('#partyName').value,playlist_id:+$('#partyPlaylist').value,playlist_enabled:$('#playlistEnabled').checked,sync_mode:$('#syncMode').checked,default_tv:$('#defaultTv').value,allowed_devices:[...document.querySelectorAll('[data-dev]:checked')].map(x=>x.dataset.dev),request_limit:+$('#limit').value,repeat_window:+$('#repeat').value})}).then(()=>{dirty=false;toast('Party gespeichert',true)}).catch(e=>toast(e.message));
$('#toggleLock').onclick=()=>api('/api/admin/party',{method:'PATCH',body:J({queue_locked:!st.party.queue_locked})});$('#tv').onchange=()=>draw(st);$('#start').onclick=()=>api('/api/admin/start',{method:'POST',body:J({target_tv:$('#tv').value})}).catch(e=>toast(e.message));$('#skip').onclick=()=>api('/api/admin/skip',{method:'POST',body:J({target_tv:$('#tv').value})});
$('#editPlaylist').onchange=()=>{editorId=+$('#editPlaylist').value;$('#playlistFilter').value='';loadEditor()};$('#playlistFilter').oninput=renderPlaylistItems;$('#selectAllVisible').onchange=()=>{let term=$('#playlistFilter').value.trim().toLowerCase();document.querySelectorAll('[data-item-select]').forEach(box=>{let item=editorItems.find(x=>x.id==box.dataset.itemSelect);if(item&&(!term||`${item.title} ${item.channel}`.toLowerCase().includes(term)))box.checked=$('#selectAllVisible').checked})};
async function bulk(mode){let ids=selectedItemIds(),target=+$('#targetPlaylist').value;if(!ids.length)return toast('Keine Titel ausgewählt');if(!target)return toast('Keine Zielplaylist verfügbar');try{let r=await api('/api/admin/playlists/bulk',{method:'POST',body:J({source_playlist_id:+editorId,target_playlist_id:target,item_ids:ids,mode})});toast(`${r.copied} Titel ${mode==='copy'?'kopiert':'verschoben'}${r.skipped?`, ${r.skipped} bereits vorhanden`:''}`,true);await loadEditor()}catch(e){toast(e.message)}}
$('#copySelected').onclick=()=>bulk('copy');$('#moveSelected').onclick=()=>bulk('move');
$('#newPlaylist').onclick=()=>{let n=prompt('Name der neuen Playlist');if(n)api('/api/admin/playlists',{method:'POST',body:J({name:n})}).then(x=>{editorId=x.id;toast('Playlist erstellt',true)}).catch(e=>toast(e.message))};$('#clonePlaylist').onclick=()=>{let n=prompt('Name der Kopie');if(n)api(`/api/admin/playlists/${editorId}/clone`,{method:'POST',body:J({name:n})}).then(x=>{editorId=x.id;toast('Playlist dupliziert',true)}).catch(e=>toast(e.message))};$('#renamePlaylist').onclick=()=>{let n=prompt('Neuer Name',st.playlists.find(x=>x.id==editorId)?.name);if(n)api('/api/admin/playlists/'+editorId,{method:'PATCH',body:J({name:n})}).then(()=>toast('Umbenannt',true)).catch(e=>toast(e.message))};$('#deletePlaylist').onclick=()=>confirm('Playlist wirklich löschen?')&&api('/api/admin/playlists/'+editorId,{method:'DELETE'}).then(()=>{editorId=null;toast('Gelöscht',true)}).catch(e=>toast(e.message));$('#addVideo').onclick=()=>api('/api/admin/playlists/item',{method:'POST',body:J({playlist_id:+editorId,url:$('#videoUrl').value})}).then(()=>{toast('Titel hinzugefügt',true);loadEditor()}).catch(e=>toast(e.message));$('#importPlaylist').onclick=()=>api('/api/admin/playlists/import',{method:'POST',body:J({playlist_id:+editorId,playlist:$('#importUrl').value})}).then(x=>{toast(`${x.added} Titel importiert`,true);loadEditor()}).catch(e=>toast(e.message));
$('#archiveFilter').oninput=renderArchive;
document.querySelectorAll('[data-export]').forEach(b=>b.onclick=()=>st?.party?openExport(st.party.id,b.dataset.export):toast('Keine aktive Party'));
setInterval(()=>{if(!st)return;let tv=$('#tv').value,p=st.playback[tv],c=st.current[tv];if(!p||!c||p.state!=='playing')return;let x=Math.min(c.duration_seconds,p.media_position+(Date.now()-progressStamp)/1000),bar=$('#current .progress>div'),label=$('#hostPos');if(bar)bar.style.width=`${Math.min(100,x/c.duration_seconds*100)}%`;if(label)label.textContent=fmt(x)},250);
let debugData=null,debugTimer=null;
function debugDetails(e){let skip=new Set(['seq','time','kind','tv']);return Object.entries(e).filter(([k])=>!skip.has(k)).map(([k,v])=>`${esc(k)}=${esc(typeof v==='object'?JSON.stringify(v):v)}`).join(' · ')}
function renderSmartTubeQueues(data){

   const root =
      document.getElementById(
         'smarttubeQueues'
      );

   if(!root){
      return;
   }

   const queues =
      data.smarttube_queues || {};

   root.innerHTML =
      Object.entries(queues)
      .map(([id,q])=>{

         if(q.error){

            return `
               <div class="debug-device">
                  <b>${esc(id)}</b>
                  <small>${esc(q.error)}</small>
               </div>
            `;
         }

         return `
            <div class="debug-device">

               <b>${esc(q.name)}</b>

               <small>
                  Video:
                  ${esc(q.currentVideoId || '-')}
               </small>

               <small>
                  Index:
                  ${q.currentIndex}
               </small>

               <pre style="white-space:pre-wrap;font-size:11px">
${esc(JSON.stringify(
   q.raw_queue_response,
   null,
   2
))}
               </pre>

            </div>
         `;
      })
      .join('');
}
function renderDebug(data){debugData=data;$('#debugStatus').textContent=`${data.events.length} Ereignisse · ${new Date(data.generated_at).toLocaleTimeString('de-DE')}`;let selected=$('#debugTv').value,options=Object.entries(data.devices);if($('#debugTv').options.length===1){$('#debugTv').innerHTML='<option value="">Alle TVs</option>'+options.map(([id,d])=>`<option value="${id}">${esc(d.name)}</option>`).join('');$('#debugTv').value=selected}$('#debugDevices').innerHTML=options.map(([id,d])=>`<div class="debug-device"><b>${esc(d.name)}</b><span>${esc(d.state||'–')} · ${fmt(d.position||0)}</span><small>App: ${esc(d.app_id||'–')} · Guard: ${d.guard_remaining}s · Idle: ${d.idle_pending?'ja':'nein'} · Alter: ${d.age_seconds??'–'}s</small></div>`).join('');renderSmartTubeQueues(data);let events=selected?data.events.filter(e=>e.tv===selected):data.events;$('#debugEvents').innerHTML=[...events].reverse().map(e=>`<tr class="debug-${e.kind}"><td>${esc(e.time?.slice(11,23)||'')}</td><td>${esc(e.tv||'–')}</td><td><b>${esc(e.kind)}</b></td><td>${debugDetails(e)}</td></tr>`).join('')||'<tr><td colspan="4">Noch keine Diagnoseereignisse</td></tr>'}
async function loadDebug(){try{let tv=$('#debugTv').value,full=$('#debugFull')?.checked,q=`?limit=500${tv?`&tv=${encodeURIComponent(tv)}`:''}${full?'&full=true':''}`;renderDebug(await api('/api/admin/playback-debug'+q))}catch(e){$('#debugStatus').textContent='Fehler';toast(e.message)}}
function debugLoop(){clearInterval(debugTimer);if($('#debugAuto').checked)debugTimer=setInterval(loadDebug,1500)}
$('#debugRefresh').onclick=loadDebug;$('#debugAuto').onchange=debugLoop;if($('#debugFull'))$('#debugFull').onchange=loadDebug;$('#debugTv').onchange=loadDebug;$('#debugClear').onclick=async()=>{if(!confirm('Diagnoseereignisse wirklich leeren?'))return;await api('/api/admin/playback-debug',{method:'DELETE'});loadDebug()};$('#debugCopy').onclick=async()=>{if(!debugData)return;try{await navigator.clipboard.writeText(JSON.stringify(debugData,null,2));toast('Diagnose-JSON kopiert',true)}catch(e){toast('Kopieren nicht möglich')}};

const SETTING_FIELDS=[['youtube_api_key','YouTube API Key','password'],['max_video_minutes','Max. Videolänge (Min.)','number'],['max_requests_per_guest','Max. offene Wünsche','number'],['search_cache_hours','Suchcache (Stunden)','number'],['search_min_length','Min. Suchlänge','number'],['search_results','Suchergebnisse','number'],['youtube_search_daily_limit','YouTube Tageslimit','number'],['youtube_search_warning_at','YouTube Warnschwelle','number'],['youtube_search_hard_stop_at','YouTube Stoppschwelle','number'],['base_playlist_recent_exclude','Wiederholungsschutz','number'],['prestart_seconds','Vorlauf Titelende (Sek.)','number'],['idle_fallback_delay','Idle-Fallback (Sek.)','number'],['prestart_idle_guard','Start-Guard (Sek.)','number'],['external_skip_min_previous','Skip: alte Mindestposition','number'],['external_skip_max_new','Skip: neue Maximalposition','number'],['play_confirm_timeout','Startbestätigung (Sek.)','number'],['play_retry_timeout','Retry-Timeout (Sek.)','number'],['play_confirm_max_position','Max. Bestätigungsposition','number'],['rest_poll_interval','REST-Abfrageintervall (Sek.)','number'],['queue_prefetch_interval','Queue-Vorladeintervall (Sek.)','number'],['adb_bootstrap_enabled','ADB-Bootstrap aktiv (1/0)','number'],['adb_bootstrap_port','ADB-Port','number'],['adb_bootstrap_grace','REST-Ausfall vor ADB-Start (Sek.)','number'],['adb_bootstrap_ready_timeout','REST-Wartezeit nach ADB-Start (Sek.)','number'],['adb_bootstrap_cooldown','ADB-Start-Cooldown (Sek.)','number'],['smarttube_package','SmartTube Paket','text'],['smarttube_event_token','SmartTube Event Token','password'],['sync_drift_tolerance','Sync: Drift-Toleranz (Sek.)','number'],['sync_resume_margin','Sync: Resume-Marge (Sek.)','number'],['tz','Zeitzone','text']];
let tvItems=[],tvEditOriginalId=null,tvStatus={},tvHealth={},tvHealthTimer=null;
async function loadTvs(){try{tvItems=await api('/api/admin/tvs');await loadTvHealth(false);renderTvs();startTvHealthLoop()}catch(e){toast(e.message)}}
async function loadTvHealth(render=true){try{tvHealth=await api('/api/admin/tvs/health');if(render)renderTvs()}catch(e){if(render)toast('TV-Health: '+e.message)}}
function startTvHealthLoop(){clearInterval(tvHealthTimer);tvHealthTimer=setInterval(()=>loadTvHealth(true),10000)}
function statusText(value,type){if(!value)return `${type}: noch nicht geprüft`;if(value.ok){if(type==='REST')return value.title?`REST: ✅ ${value.title}`:'REST: ✅ erreichbar';return value.model?`ADB: ✅ ${value.model}`:'ADB: ✅ autorisiert'}let labels={unauthorized:'⚠ nicht autorisiert',offline:'⚠ offline',timeout:'❌ Timeout',unreachable:'❌ nicht erreichbar',error:'❌ Fehler'};return `${type}: ${labels[value.status]||'❌ Fehler'}`}
function healthText(h){if(!h)return 'Status wird geprüft';return `${h.label}${h.detail?' · '+h.detail:''}`}
function renderTvs(){$('#tvList').innerHTML=tvItems.map(t=>{let status=tvStatus[t.id]||{},health=tvHealth[t.id]||{level:'checking',label:'Prüfe',detail:''};return `<div class="tv-admin-row"><div class="tv-default"><input type="radio" name="tvDefault" data-tvdefault="${esc(t.id)}" ${t.is_default?'checked':''}><span>Standard</span></div><div class="tv-admin-main"><div class="tv-health"><span class="health-dot health-${esc(health.level)}" title="${esc(healthText(health))}"></span><b>${esc(t.name)}</b><span class="health-label">${esc(health.label)}</span></div><div class="muted">${esc(t.ip_address||'–')}:${t.api_port||8090}</div><small>${esc(health.detail||'Status wird geprüft')}</small><small>${esc(statusText(status.rest,'REST'))} · ${esc(statusText(status.adb,'ADB'))}</small></div><label class="enabled-toggle"><input type="checkbox" data-tvenabled="${esc(t.id)}" ${t.enabled?'checked':''}> Aktiv</label><div class="actions"><button data-healthrefresh="${esc(t.id)}">Status</button><button data-resttest="${esc(t.id)}">REST testen</button><button data-adbtest="${esc(t.id)}">ADB testen</button><button data-tvedit="${esc(t.id)}">Bearbeiten</button><button class="danger" data-tvdel="${esc(t.id)}">Löschen</button></div></div>`}).join('')||'Keine TVs';document.querySelectorAll('[data-healthrefresh]').forEach(b=>b.onclick=()=>loadTvHealth(true));document.querySelectorAll('[data-resttest]').forEach(b=>b.onclick=()=>testRest(b.dataset.resttest,b));document.querySelectorAll('[data-adbtest]').forEach(b=>b.onclick=()=>testAdb(b.dataset.adbtest,b));document.querySelectorAll('[data-tvedit]').forEach(b=>b.onclick=()=>openTvEditor(b.dataset.tvedit));document.querySelectorAll('[data-tvdel]').forEach(b=>b.onclick=()=>removeTv(b.dataset.tvdel));document.querySelectorAll('[data-tvdefault]').forEach(b=>b.onchange=async()=>{if(!b.checked)return;try{await api('/api/admin/tvs/'+encodeURIComponent(b.dataset.tvdefault)+'/default',{method:'POST'});await loadTvs()}catch(e){toast(e.message);await loadTvs()}});document.querySelectorAll('[data-tvenabled]').forEach(b=>b.onchange=async()=>{try{await api('/api/admin/tvs/'+encodeURIComponent(b.dataset.tvenabled)+'/enabled',{method:'PATCH',body:J({enabled:b.checked})});await loadTvs()}catch(e){toast(e.message);await loadTvs()}})}
async function testRest(id,button){let original=button.textContent;button.disabled=true;button.textContent='Prüfe …';try{let result=await api('/api/admin/tvs/'+encodeURIComponent(id)+'/rest-test',{method:'POST'});tvStatus[id]=tvStatus[id]||{};tvStatus[id].rest={ok:true,status:result.status,title:result.title};toast(result.title?'REST erreichbar: '+result.title:'REST API erreichbar',true)}catch(e){tvStatus[id]=tvStatus[id]||{};tvStatus[id].rest={ok:false,status:'error',detail:e.message};toast('REST-Test: '+e.message)}finally{button.disabled=false;button.textContent=original;await loadTvHealth(false);renderTvs()}}
async function testAdb(id,button){let original=button.textContent;button.disabled=true;button.textContent='Prüfe …';try{let result=await api('/api/admin/tvs/'+encodeURIComponent(id)+'/adb-test',{method:'POST'});tvStatus[id]=tvStatus[id]||{};tvStatus[id].adb=result;if(result.ok)toast(result.model?'ADB bereit: '+result.model:'ADB-Verbindung autorisiert',true);else toast('ADB-Test: '+result.detail)}catch(e){tvStatus[id]=tvStatus[id]||{};tvStatus[id].adb={ok:false,status:'error',detail:e.message};toast('ADB-Test: '+e.message)}finally{button.disabled=false;button.textContent=original;renderTvs()}}
function setTvEditorVisible(show){$('#tvEditor').classList.toggle('hidden',!show)}
function openTvEditor(id=null){let o=tvItems.find(x=>x.id===id)||{id:'',name:'',ip_address:'',api_port:8090,api_username:'admin',api_password:'',enabled:1,is_default:!tvItems.length};tvEditOriginalId=id;$('#tvEditId').value=o.id;$('#tvEditId').disabled=!!id;$('#tvEditName').value=o.name;$('#tvEditHost').value=o.ip_address||'';$('#tvEditPort').value=o.api_port||8090;$('#tvEditUser').value=o.api_username||'admin';$('#tvEditPassword').value=o.api_password||'';$('#tvEditEnabled').checked=!!o.enabled;$('#tvEditDefault').checked=!!o.is_default;setTvEditorVisible(true)}
async function saveTvEditor(e){e.preventDefault();let body={id:$('#tvEditId').value.trim(),name:$('#tvEditName').value.trim(),host:$('#tvEditHost').value.trim(),api_port:+$('#tvEditPort').value,api_username:$('#tvEditUser').value.trim(),api_password:$('#tvEditPassword').value,is_default:$('#tvEditDefault').checked,enabled:$('#tvEditEnabled').checked};try{await api(tvEditOriginalId?'/api/admin/tvs/'+encodeURIComponent(tvEditOriginalId):'/api/admin/tvs',{method:tvEditOriginalId?'PATCH':'POST',body:J(body)});setTvEditorVisible(false);await loadTvs()}catch(e){toast(e.message)}}
async function removeTv(id){if(!confirm('TV wirklich löschen?'))return;try{await api('/api/admin/tvs/'+encodeURIComponent(id),{method:'DELETE'});toast('TV gelöscht',true);await loadTvs()}catch(e){toast(e.message)}}
$('#newTv').onclick=()=>openTvEditor();$('#tvEditorForm').onsubmit=saveTvEditor;$('#tvEditorClose').onclick=$('#tvEditorCancel').onclick=()=>setTvEditorVisible(false);
async function loadSettings(){try{let values=await api('/api/admin/settings');$('#settingsForm').innerHTML=SETTING_FIELDS.map(([key,label,type])=>`<label>${esc(label)}<input data-setting="${key}" type="${type}" step="any" value="${esc(values[key]??'')}"></label>`).join('')}catch(e){toast(e.message)}}
$('#saveSettings').onclick=async()=>{let values={};document.querySelectorAll('[data-setting]').forEach(x=>values[x.dataset.setting]=x.type==='number'?Number(x.value):x.value);try{await api('/api/admin/settings',{method:'PATCH',body:J({values})});toast('Einstellungen gespeichert',true)}catch(e){toast(e.message)}};

initTabs();
let ws=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/ws`);ws.onmessage=e=>draw(JSON.parse(e.data));ws.onopen=()=>ws.send('hi');

// MediaServer configuration and read-only telemetry. Token is never returned by API.
(async function(){
 const url=document.getElementById('pqmsUrl'),token=document.getElementById('pqmsToken'),save=document.getElementById('pqmsSave'),info=document.getElementById('pqmsInfo'),telemetry=document.getElementById('pqmsTelemetry');
 if(!url)return;
 const password=()=>document.getElementById('pw').value||sessionStorage.pw||'';
 async function request(method,body){const r=await fetch('/api/admin/mediaserver',{method,headers:{'Content-Type':'application/json','x-admin-password':password()},body:body?JSON.stringify(body):undefined});if(!r.ok)throw Error('HTTP '+r.status);return r.json()}
 try{const cfg=await request('GET');url.value=cfg.url||'';info.textContent=cfg.token_set?'API-Schlüssel gespeichert':''}catch(e){info.textContent='Konfiguration: '+e.message}
 save.addEventListener('click',async()=>{try{const cfg=await request('PUT',{url:url.value,token:token.value||null});token.value='';info.textContent='Gespeichert. Stream: '+cfg.stream_url}catch(e){info.textContent='Speichern fehlgeschlagen: '+e.message}});
 async function refresh(){try{if(document.getElementById('panel').classList.contains('hidden'))return;const r=await fetch('/api/state');if(!r.ok)return;const state=await r.json(),m=state.mediaserver;if(!m){telemetry.textContent='MediaServer nicht verbunden';return}const pos=Number(m.play_position_seconds||0),dur=Number(m.play_duration_seconds||0),items=Object.values(m.items||{});telemetry.textContent='Wiedergabe: '+Math.floor(pos/60)+':'+String(Math.floor(pos%60)).padStart(2,'0')+' / '+Math.floor(dur/60)+':'+String(Math.floor(dur%60)).padStart(2,'0')+' | Vorbereitet: '+items.filter(x=>['READY_PARTIAL','READY_FULL'].includes(x.state)).length+' | '+items.map(x=>x.state).filter(Boolean).slice(0,8).join(', ')}catch(e){}}setInterval(refresh,3000);refresh();
})();

// Authenticated, read-only MediaServer dashboard.
async function loadMediaStatus(){
 const rows=$('#msRows'),summary=$('#msSummary');if(!rows||msBusy)return;
 msBusy=true;
 try{
  const m=await api('/api/admin/mediaserver/status');
  const items=Object.entries(m.items||{});
  const current=m.current||'';
  const priority={PLAYING:0,READY_PARTIAL:1,READY_FULL:2,PREPARING:3,DOWNLOADING:4,RESOLVING:5,PENDING:6,QUEUED:7,FAILED:8,AUTH_REQUIRED:9,UNAVAILABLE:10,PLAYED:11,SKIPPED:12,EVICTED:13};
  items.sort((a,b)=>(priority[a[1].state]??20)-(priority[b[1].state]??20)||a[0].localeCompare(b[0]));
  const fmtSec=n=>{const v=Number(n);return Number.isFinite(v)&&v>0?fmt(v):'–'};
  rows.innerHTML=items.map(([id,x])=>`<tr class="${id===current?'ms-current':''}"><td><b>${esc(x.title||id)}</b><small>${esc(id)}</small></td><td>${esc(x.state||'–')}<small>${esc(({ANONYMOUS:'Anonym',COOKIE_FALLBACK:'Cookie-Fallback',PENDING:''})[x.auth_method]||'')}</small></td><td>${fmtSec(x.prepared_seconds)}</td><td>${fmtSec(x.duration_seconds)}</td><td>${Number(x.segments)||0}</td><td title="${esc(x.error||'')}">${esc((x.error||'').slice(0,180))}</td></tr>`).join('')||'<tr><td colspan="6">Keine Einträge</td></tr>';
  const used=Number(m.cache?.used_bytes)||0,limit=Number(m.cache?.limit_bytes)||0;
  summary.textContent=`${m.version||'–'} · Aktuell: ${current||'kein Titel'} · ${items.length} Einträge · Cache ${(used/1048576).toFixed(0)} / ${(limit/1048576).toFixed(0)} MiB · Wiedergabe ${fmtSec(m.play_position_seconds)} / ${fmtSec(m.play_duration_seconds)}`;
 }catch(e){summary.textContent='Status nicht verfügbar: '+e.message}
 finally{msBusy=false}
}
$('#msRefresh')?.addEventListener('click',loadMediaStatus);
setInterval(()=>{if(document.querySelector('[data-tab-page="mediaserver"]')?.classList.contains('active'))loadMediaStatus()},3000);

// Cookie management: refresh at most every 30 seconds; warn even outside MediaServer tab.
let lastCookiePoll=0;
async function loadCookieStatus(force=false){
 if(!force && Date.now()-lastCookiePoll<30000)return;
 lastCookiePoll=Date.now();
 const label=$('#msCookieStatus');
 try{
  const c=await api('api/admin/mediaserver/cookies/status');
  if(label)label.textContent=`Cookie-Status: ${c.state} · ${c.message} · letzte Prüfung: ${c.checked_at?new Date(c.checked_at*1000).toLocaleString():'–'}`;
  let banner=$('#msCookieWarning');
  if(!banner){banner=document.createElement('div');banner.id='msCookieWarning';banner.setAttribute('role','alert');banner.style.cssText='background:#7f2525;color:white;padding:10px;border-radius:8px;margin:8px';document.body.prepend(banner)}
  banner.hidden=!['INVALID','MISSING'].includes(c.state);
  if(!banner.hidden)banner.textContent='MediaServer: YouTube-Cookies prüfen! '+c.message;
 }catch(e){if(label)label.textContent='Cookie-Status nicht verfügbar: '+e.message}
}
$('#msCookieCheck')?.addEventListener('click',async()=>{
 try{await api('api/admin/mediaserver/cookies/check',{method:'POST'});lastCookiePoll=0;await loadCookieStatus(true)}catch(e){alert(e.message)}
});
$('#msCookieUpload')?.addEventListener('click',async()=>{
 const f=$('#msCookieFile')?.files?.[0];if(!f)return alert('Bitte cookies.txt auswählen');
 if(f.size>1048576)return alert('Datei zu groß (maximal 1 MiB)');
 try{
  const body=await f.arrayBuffer();
  await api('api/admin/mediaserver/cookies/upload',{method:'POST',body:new Uint8Array(body),headers:{'Content-Type':'text/plain'}});
  lastCookiePoll=0;await loadCookieStatus(true);
 }catch(e){alert(e.message)}
});
setInterval(()=>loadCookieStatus(),30000);
setTimeout(()=>loadCookieStatus(true),2000);

// Always display the backend version; ignore stale HTTP cache entries.
(async function syncFrontendVersion(){
 try{
  const r=await fetch('/api/health',{cache:'no-store'});
  if(!r.ok)return;
  const info=await r.json();
  const heading=document.querySelector('h1');
  if(heading && info.version)heading.textContent=heading.textContent.replace(/V(?:\d+\.\d+\.\d+|…)/i,'V'+info.version);
 }catch(e){console.warn('Version konnte nicht geladen werden')}
})();
