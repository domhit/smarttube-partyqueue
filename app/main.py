import os
import asyncio,csv,html,io,json,logging,random,secrets,time
from xml.sax.saxutils import escape as xml_escape
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional,Any
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import httpx
from fastapi import FastAPI,Header,HTTPException,WebSocket,WebSocketDisconnect,UploadFile,File,Request
from fastapi.responses import FileResponse,HTMLResponse,PlainTextResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak
from .config import settings
from .db import conn,init_db
from .storage import pqms_config,list_tvs,get_tv,save_tv,delete_tv,default_tv,all_settings,set_settings,apply_runtime_settings,set_default_tv,set_tv_enabled
from .youtube import video_id,details,search,playlist,quota
from .smarttube_api import playback_state as rest_state,play_url as rest_play,command as rest_command,queue_state as rest_queue_state,queue_add as rest_queue_add,queue_move as rest_queue_move,queue_remove as rest_queue_remove
clients=set();locks={};pb={};guard={};idle={};play_pending={};sync_hold={};sync_last_state={};sync_seek_after={};sync_mismatch_after={};sync_drift_samples={};queue_prefetch_locks={};end_pending={};natural_end_pending={};bootstrap_locks={};bootstrap_cooldown={};bootstrap_tasks={};rest_unavailable_since={};live_mismatch={};queue_health={};queue_recovery_after={};sync_recovery={};smarttube_event_sequence={};smarttube_event_seen={};tv_health_state={};queue_prefetch_state={};device_monitoring_state={};rest_monitor_task=None
def devices(enabled_only=True):return list_tvs(enabled_only)
log=logging.getLogger('partyqueue.playback');diag=deque(maxlen=500);diag_seq=0
def debug_event(kind,tv=None,**data):
 global diag_seq
 diag_seq+=1
 event={'seq':diag_seq,'time':datetime.now(ZoneInfo(settings.tz)).isoformat(timespec='milliseconds'),'kind':kind,'tv':tv,**data}
 diag.append(event);log.info('[PLAYBACK_DEBUG] %s',json.dumps(event,ensure_ascii=False,default=str));return event
def current_diag():
 now=time.monotonic();out={}
 for d in devices():
  tv=d['id'];x=pb.get(tv,{})
  out[tv]={'name':d['name'],'state':x.get('state'),'position':x.get('media_position'),'app_id':x.get('app_id'),'source':x.get('source'),'age_seconds':round(now-x.get('received',now),3) if x else None,'guard_remaining':round(max(0,guard.get(tv,0)-now),3),'idle_pending':bool(tv in idle and not idle[tv].done())}
 return out
def arm_start_guard(tv,reason):
 guard[tv]=time.monotonic()+settings.prestart_idle_guard
 previous=pb.pop(tv,None)
 task=idle.pop(tv,None)
 cancelled=bool(task and not task.done())
 if cancelled:task.cancel()
 debug_event('START_GUARD_ARMED',tv,reason=reason,seconds=settings.prestart_idle_guard,previous_state=previous.get('state') if previous else None,previous_position=previous.get('media_position') if previous else None,idle_timer_cancelled=cancelled)
class Add(BaseModel):video_id:Optional[str]=None;url:Optional[str]=None;requested_by:str='Gast';guest_id:str='';target_tv:Optional[str]=None
class Auth(BaseModel):password:str
class Tv(BaseModel):target_tv:str
class QueueReorder(BaseModel):target_tv:str;ids:list[int]
class Progress(BaseModel):target_tv:str;state:str;media_position:float=0;app_id:Optional[str]=None;video_id:Optional[str]=None;title:Optional[str]=None;duration_seconds:float=0;is_loading:bool=False
class SmartTubeEvent(BaseModel):
 protocol:int=1;session_id:Optional[str]=None;event:str;event_time_ms:Optional[int]=None;sequence:Optional[int]=None;device:dict[str,Any]={};video:dict[str,Any]={};playback:dict[str,Any]={};reason:Optional[str]=None;category:Optional[str]=None
class Vote(BaseModel):guest_id:str
class PartyPatch(BaseModel):name:Optional[str]=None;playlist_id:Optional[int]=None;allowed_devices:Optional[list[str]]=None;default_tv:Optional[str]=None;request_limit:Optional[int]=None;repeat_window:Optional[int]=None;queue_locked:Optional[bool]=None;upvote_sort:Optional[bool]=None;playlist_enabled:Optional[bool]=None;sync_mode:Optional[bool]=None
class PlaylistCreate(BaseModel):name:str
class PlaylistRename(BaseModel):name:str
class PlaylistClone(BaseModel):name:str
class PlaylistAdd(BaseModel):playlist_id:int;video_id:Optional[str]=None;url:Optional[str]=None;history_id:Optional[int]=None
class PlaylistImport(BaseModel):playlist_id:int;playlist:str
class PlaylistReorder(BaseModel):playlist_id:int;ids:list[int]
class PlaylistBulk(BaseModel):source_playlist_id:int;target_playlist_id:int;item_ids:list[int];mode:str='copy'
class PlaylistItemPatch(BaseModel):enabled:bool
class TvConfig(BaseModel):
 id:str;name:str;host:str='';api_port:int=8090;api_username:str='admin';api_password:str='';enabled:bool=True;is_default:bool=False
class RuntimeSettingsPatch(BaseModel):
 values:dict
class TvEnabledPatch(BaseModel):enabled:bool
class AdbPairRequest(BaseModel):
 host:str;pair_port:int;pair_code:str
class PartyCreate(BaseModel):
 name:str
 clone_current:bool=False
 playlist_id:Optional[int]=None
 allowed_devices:Optional[list[str]]=None
 default_tv:Optional[str]=None
 request_limit:Optional[int]=None
 repeat_window:Optional[int]=None
 upvote_sort:Optional[bool]=None
 playlist_enabled:Optional[bool]=None
 sync_mode:Optional[bool]=None
def au(x):
 if not secrets.compare_digest(x or'',settings.admin_password):raise HTTPException(401,'Nicht autorisiert')
def party():
 with conn() as c:r=c.execute('SELECT * FROM parties WHERE active=1 ORDER BY id DESC LIMIT 1').fetchone();return dict(r) if r else None
def allow(p):return [x for x in p['allowed_devices'].split(',') if x]
def tvok(x,p):
 x=x or p['default_tv']
 if x not in allow(p):raise HTTPException(403,'Abspieler nicht freigegeben')
 return x
def pub(p):return {**p,'allowed_devices':[x for x in devices() if x['id'] in allow(p)]}
def validate_sync_config(sync_mode,device_ids,lead):
 if sync_mode and 'pqms' in device_ids:raise HTTPException(400,'MediaServer uses one virtual player; disable SmartTube sync mode')
 if sync_mode and lead not in device_ids:raise HTTPException(400,'Lead-TV muss freigegeben sein')
async def state():
 p=party()
 with conn() as c:
  pls=[dict(r) for r in c.execute('SELECT p.*,COUNT(i.id) item_count FROM playlists p LEFT JOIN playlist_items i ON i.playlist_id=p.id GROUP BY p.id ORDER BY p.name')]
  if not p:return {'party':None,'devices':[],'all_devices':devices(),'playlists':pls,'queue':[],'current':{},'history':[],'playback':{},'quota':quota()}
  q=[dict(r) for r in c.execute("SELECT queue.*,(SELECT COUNT(*) FROM hype_votes hv WHERE hv.queue_id=queue.id) hypes FROM queue WHERE party_id=? AND status='queued' ORDER BY CASE WHEN source='base' THEN 1 ELSE 0 END,admin_priority DESC,CASE WHEN ?=1 THEN votes END DESC,position,id",(p['id'],p['upvote_sort']))];cu=[dict(r) for r in c.execute("SELECT queue.*,(SELECT COUNT(*) FROM hype_votes hv WHERE hv.queue_id=queue.id) hypes FROM queue WHERE party_id=? AND status='playing'",(p['id'],))];hi=[dict(r) for r in c.execute("SELECT queue.*,(SELECT COUNT(*) FROM hype_votes hv WHERE hv.queue_id=queue.id) hypes FROM queue WHERE party_id=? AND status IN ('played','skipped') ORDER BY finished_at DESC LIMIT 100",(p['id'],))]
 cm={x['target_tv']:x for x in cu};now=time.monotonic();play={}
  # MediaServer status is polled separately; state() stays fast and never blocks on HTTP.
 for tv,x in pb.items():
  pos=x['media_position']+(max(0,now-x['received']) if x['state']=='playing' else 0);du=float(x.get('duration') or cm.get(tv,{}).get('duration_seconds') or 0);play[tv]={**x,'media_position':min(pos,du) if du else pos}
 if pqms_enabled('pqms'):
    media=pqms_snapshot.copy()
    if media:
     current_id=media.get('current');play['pqms']={'state':'playing' if current_id else 'preparing','media_position':media.get('play_position_seconds',0),'duration':media.get('play_duration_seconds',0),'received':now,'source':'mediaserver'}
     for item in q:
      if item['target_tv']=='pqms':item['media_preparation']=media.get('items',{}).get(item['video_id'],{})
 return {'party':pub(p),'devices':pub(p)['allowed_devices'],'all_devices':devices(),'playlists':pls,'queue':q,'current':cm,'history':hi,'playback':play,'quota':quota(),'mediaserver':pqms_snapshot.copy() if pqms_enabled('pqms') else None}
async def cast():
 s=await state();dead=[]
 for w in clients:
  try:await w.send_json(s)
  except:dead.append(w)
 for w in dead:clients.discard(w)
def select_queue_candidates(c,p,queue_tv,count=1,exclude_video_id=''):
 return [dict(r) for r in c.execute("SELECT * FROM queue WHERE party_id=? AND target_tv=? AND status='queued' AND video_id<>? ORDER BY admin_priority DESC,CASE WHEN source='base' THEN 1 ELSE 0 END,CASE WHEN ?=1 THEN votes END DESC,position,id LIMIT ?",(p['id'],queue_tv,exclude_video_id,p['upvote_sort'],count))]
def ensure_queue_candidates(queue_tv,count=2):
 p=party()
 if not p:return []
 with conn() as c:
  playing=c.execute("SELECT video_id FROM queue WHERE party_id=? AND target_tv=? AND status='playing' ORDER BY id LIMIT 1",(p['id'],queue_tv)).fetchone()
  playing_video_id=playing['video_id'] if playing else ''
  rows=select_queue_candidates(c,p,queue_tv,count,playing_video_id)
  # Only unused, distinct base titles may fill the preparation window.
  # A short playlist must never cause an unbounded retry loop.
  if len(rows)<count and p['playlist_enabled'] and p['playlist_id']:
   excluded={playing_video_id}|{r['video_id'] for r in rows}
   available=[dict(r) for r in c.execute("SELECT * FROM playlist_items WHERE playlist_id=? AND enabled=1 ORDER BY position,id",(p['playlist_id'],)) if r['video_id'] not in excluded]
   random.shuffle(available)
   for b in available[:count-len(rows)]:
    k=c.execute("INSERT INTO queue(video_id,title,channel,thumbnail,duration_seconds,requested_by,target_tv,position,source,status,party_id,playlist_id) VALUES(?,?,?,?,?,'Grundplaylist',?,0,'base','queued',?,?)",(b['video_id'],b['title'],b['channel'],b['thumbnail'],b['duration_seconds'],queue_tv,p['id'],p['playlist_id']))
    c.execute('INSERT INTO base_play_history(target_tv,playlist_item_id,party_id) VALUES(?,?,?)',(queue_tv,b['id'],p['id']))
    row=dict(c.execute('SELECT * FROM queue WHERE id=?',(k.lastrowid,)).fetchone());rows.append(row)
    debug_event('BASE_PREFETCH_CANDIDATE_CREATED',queue_tv,queue_id=row['id'],video_id=row['video_id'],title=row['title'])
  return rows

async def adb_exec(*args,timeout=10):
 proc=await asyncio.create_subprocess_exec('adb',*args,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
 try:out,err=await asyncio.wait_for(proc.communicate(),timeout=timeout)
 except asyncio.TimeoutError:
  proc.kill();await proc.communicate();raise RuntimeError('ADB timeout')
 text=(err or out).decode(errors='replace').strip()
 if proc.returncode!=0:raise RuntimeError(text or f'ADB exit {proc.returncode}')
 return out.decode(errors='replace').strip()
def playing_item(tv_id):
 p=party()
 if not p:return None
 queue_tv=p['default_tv'] if p.get('sync_mode') and tv_id in allow(p) else tv_id
 with conn() as c:r=c.execute("SELECT * FROM queue WHERE party_id=? AND target_tv=? AND status='playing' ORDER BY id LIMIT 1",(p['id'],queue_tv)).fetchone()
 return dict(r) if r else None
async def adb_connect_device(serial):
 try:
  state=await adb_exec('-s',serial,'get-state',timeout=3)
  if state.strip()=='device':return 'already_device'
 except Exception:pass
 try:await adb_exec('disconnect',serial,timeout=3)
 except Exception:pass
 await asyncio.sleep(.2)
 result=await adb_exec('connect',serial,timeout=6)
 deadline=time.monotonic()+8
 while time.monotonic()<deadline:
  try:
   state=await adb_exec('-s',serial,'get-state',timeout=2)
   if state.strip()=='device':return result
  except Exception:pass
  await asyncio.sleep(.5)
 raise RuntimeError(f'ADB transport nicht bereit: {serial}')

async def bootstrap_smarttube_with_video(tv,item,trigger='monitor'):
 tv_id=tv['id'];lock=bootstrap_locks.setdefault(tv_id,asyncio.Lock())
 async with lock:
  if not settings.adb_bootstrap_enabled:return False
  now=time.monotonic()
  if now<bootstrap_cooldown.get(tv_id,0):return False
  bootstrap_cooldown[tv_id]=now+settings.adb_bootstrap_cooldown
  host=(tv.get('ip_address') or '').split('://')[-1].split('/')[0].split(':')[0];serial=f"{host}:{int(settings.adb_bootstrap_port)}";package=settings.smarttube_package;video_id=item['video_id'];url=f"https://www.youtube.com/watch?v={video_id}"
  debug_event('SMARTTUBE_ADB_BOOTSTRAP',tv_id,serial=serial,package=package,video_id=video_id,queue_id=item.get('id'),trigger=trigger)
  try:
    try:
      await adb_exec('disconnect',serial,timeout=5)
    except:
      pass
    await adb_exec('connect',serial,timeout=8);await adb_exec('-s',serial,'wait-for-device',timeout=15);await adb_exec('-s',serial,'shell','am','start','-a','android.intent.action.VIEW','-d',url,package,timeout=10);debug_event('SMARTTUBE_ADB_VIDEO_START_OK',tv_id,serial=serial,package=package,video_id=video_id,queue_id=item.get('id'))
  except Exception as e:debug_event('SMARTTUBE_ADB_START_ERROR',tv_id,serial=serial,package=package,video_id=video_id,error=repr(e));return False
  deadline=time.monotonic()+settings.adb_bootstrap_ready_timeout;ready=None
  while time.monotonic()<deadline:
   await asyncio.sleep(.5)
   try:
    ready=await rest_state(tv)
    if (ready.get('videoId') or '')==video_id:rest_unavailable_since.pop(tv_id,None);debug_event('SMARTTUBE_REST_READY',tv_id);debug_event('BOOTSTRAP_VIDEO_CONFIRMED',tv_id,video_id=video_id,queue_id=item.get('id'));asyncio.create_task(prefetch_party_queue());return True
   except Exception:pass
  debug_event('SMARTTUBE_REST_TIMEOUT',tv_id,video_id=video_id);return False
async def ensure_smarttube_ready(tv,item=None):
 try:return await rest_state(tv)
 except Exception:pass
 item=item or playing_item(tv['id'])
 if not item or not await bootstrap_smarttube_with_video(tv,item,'play'):raise RuntimeError('SmartTube-Bootstrap fehlgeschlagen')
 return await rest_state(tv)
async def monitor_bootstrap(tv):
 tv_id=tv['id'];item=playing_item(tv_id)
 if not item:return
 task=bootstrap_tasks.get(tv_id)
 if task and not task.done():return
 async def run():
  try:await bootstrap_smarttube_with_video(tv,item,'monitor')
  finally:bootstrap_tasks.pop(tv_id,None)
 bootstrap_tasks[tv_id]=asyncio.create_task(run())
async def prefetch_next(device_tv,queue_tv=None):
 queue_tv=queue_tv or device_tv;now=time.monotonic()
 if device_tv in rest_unavailable_since or device_tv in natural_end_pending:return False
 if device_tv in play_pending or device_tv in sync_recovery or now<guard.get(device_tv,0) or now<queue_recovery_after.get(device_tv,0):return False
 candidates=ensure_queue_candidates(queue_tv,2);tv=get_tv(device_tv)
 if not candidates or not tv or not tv.get('enabled',1):return False
 p=party()
 if not p or device_tv not in allow(p):return False
 lock=queue_prefetch_locks.setdefault(device_tv,asyncio.Lock())
 if lock.locked():return False
 async with lock:
  try:
   q=await rest_queue_state(tv);items=q.get('items') or [];current_index=int(q.get('currentIndex',-1));current_video=q.get('currentVideoId') or '';desired_ids=[x['video_id'] for x in candidates];transition_active=sync_mismatch_after.get(device_tv,0)>time.monotonic();changed=False
   if current_index<0 or not current_video:return False
   unwanted=[]
   if not transition_active:
    for i,item in enumerate(items):
     vid=item.get('videoId') or ''
     if i>current_index and vid and vid not in desired_ids:unwanted.append(vid)
   for vid in dict.fromkeys(unwanted):
    try:await rest_queue_remove(tv,vid);changed=True;debug_event('QUEUE_ITEM_REMOVED',device_tv,video_id=vid,reason='queue_window')
    except Exception as e:debug_event('QUEUE_ITEM_REMOVE_ERROR',device_tv,video_id=vid,error=repr(e))
   for offset,candidate in enumerate(candidates,1):
    q=await rest_queue_state(tv);items=q.get('items') or [];current_index=int(q.get('currentIndex',-1));desired=current_index+offset
    target=next((i for i,item in enumerate(items) if item.get('videoId')==candidate['video_id'] and i>current_index),None);added=False
    if target is None:
     await rest_queue_add(tv,candidate['video_id']);added=True;changed=True
     for _ in range(6):
      await asyncio.sleep(.25);q=await rest_queue_state(tv);items=q.get('items') or [];current_index=int(q.get('currentIndex',-1));desired=current_index+offset
      target=next((i for i,item in enumerate(items) if item.get('videoId')==candidate['video_id'] and i>current_index),None)
      if target is not None:break
    if target is None:raise RuntimeError(f"Titel {candidate['video_id']} wurde nach Queue-Add nicht sichtbar")
    moved=target!=desired
    if moved:await rest_queue_move(tv,target,desired);changed=True
    slot_key=(candidate['id'],candidate['video_id'],offset)
    previous=queue_prefetch_state.get((device_tv,offset))
    if added or moved or previous!=slot_key:
     debug_event('QUEUE_PREFETCHED',device_tv,queue_tv=queue_tv,queue_id=candidate['id'],video_id=candidate['video_id'],slot=offset,from_index=target,to_index=desired,added=added,moved=moved)
     queue_prefetch_state[(device_tv,offset)]=slot_key;changed=True
   q=await rest_queue_state(tv);queue_health[device_tv]={'count':len(q.get('items') or []),'updated':time.monotonic(),'error':''}
   if changed:debug_event('QUEUE_WINDOW_READY',device_tv,current_index=q.get('currentIndex'),item_count=len(q.get('items') or []),future_video_ids=desired_ids)
   return True
  except Exception as e:
   queue_health.setdefault(device_tv,{})['error']=repr(e);queue_health[device_tv]['error_at']=time.monotonic();debug_event('QUEUE_PREFETCH_ERROR',device_tv,queue_tv=queue_tv,error=repr(e));return False

async def prefetch_party_queue():
 if party_transitioning:return
 p=party()
 if not p:return
 queue_tv=p['default_tv']
 if pqms_enabled(queue_tv):
  rows=ensure_queue_candidates(queue_tv,20)
  known=pqms_snapshot.get('items',{})
  for row in rows:
   if known.get(row['video_id'],{}).get('state') not in (None,'PLAYED','SKIPPED','EVICTED'):continue
   try:await pqms_request('/api/queue',{'url':'https://www.youtube.com/watch?v='+row['video_id']})
   except Exception as exc:debug_event('PQMS_PREFETCH_FAILED',queue_tv,video_id=row['video_id'],error=repr(exc))
  try:
   status=await pqms_request('/api/status',method='GET')
   pending=status.get('pending_order',[])
   items=status.get('items',{})
   ready_base=sum(1 for r in rows if r['source']=='base' and items.get(r['video_id'],{}).get('state') in ('READY_FULL','READY_PARTIAL'))
   base_rescue=[r['video_id'] for r in rows if r['source']=='base' and items.get(r['video_id'],{}).get('state') not in ('READY_FULL','READY_PARTIAL','UNAVAILABLE','FAILED','AUTH_REQUIRED')][:max(0,2-ready_base)]
   wanted=base_rescue+[r['video_id'] for r in rows]
   order=list(dict.fromkeys([x for x in wanted if x in pending]+pending))
   if order!=pending:await pqms_request('/api/queue/order',{'ids':order},method='PUT')
  except httpx.HTTPStatusError as exc:
     if exc.response.status_code!=400:debug_event('PQMS_ORDER_SYNC_FAILED',queue_tv,error=repr(exc))
  except Exception as exc:debug_event('PQMS_ORDER_SYNC_FAILED',queue_tv,error=repr(exc))
  return
 targets=[d['id'] for d in pub(p)['allowed_devices']] if p.get('sync_mode') else [queue_tv]
 await asyncio.gather(*(prefetch_next(device_tv,queue_tv) for device_tv in targets),return_exceptions=True)
async def finish_and_adopt(tv,new_video_id,result_status,reason):
 p=party();tv=tvok(tv,p);task=end_pending.pop(tv,None);natural_end_pending.pop(tv,None)
 if task and not task.done():task.cancel()
 with conn() as c:
  current=c.execute("SELECT * FROM queue WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],tv)).fetchone();adopted=c.execute("SELECT * FROM queue WHERE party_id=? AND target_tv=? AND status='queued' AND video_id=? ORDER BY admin_priority DESC,position,id LIMIT 1",(p['id'],tv,new_video_id)).fetchone();updated=c.execute("UPDATE queue SET status=?,finished_at=CURRENT_TIMESTAMP WHERE party_id=? AND target_tv=? AND status='playing'",(result_status,p['id'],tv)).rowcount
  if adopted:c.execute("UPDATE queue SET status='playing',started_at=CURRENT_TIMESTAMP WHERE id=?",(adopted['id'],))
 debug_event('DONE',tv,reason=reason,result_status=result_status,updated=updated,queue_id=current['id'] if current else None,video_id=current['video_id'] if current else None,title=current['title'] if current else None,duration=current['duration_seconds'] if current else None)
 if adopted:
  pending=play_pending.pop(tv,None)
  if pending and pending.get('task') and not pending['task'].done():pending['task'].cancel()
  debug_event('NEXT_QUEUE_ADOPTED',tv,queue_id=adopted['id'],video_id=adopted['video_id'],title=adopted['title'],reason=reason);await cast();asyncio.create_task(prefetch_party_queue());return True
 arm_start_guard(tv,'transition_'+reason);await cast();await nxt(tv);return False
async def send_play_command_to_tv(x,tv_id,attempt):
 tv=get_tv(tv_id)
 if not tv:return False
 try:
  state=await ensure_smarttube_ready(tv,x)
  if (state.get('videoId') or '')==x['video_id']:debug_event('PLAY_ALREADY_CORRECT',tv_id,queue_id=x.get('id'),video_id=x['video_id']);return True
  r=await rest_play(tv,x['video_id']);debug_event('PLAY_REST_OK',tv_id,queue_id=x.get('id'),response=r);return True
 except Exception as e:debug_event('PLAY_REST_ERROR',tv_id,error=repr(e));return False
async def send_play_command(x,attempt):
 p=party();targets=[d['id'] for d in pub(p)['allowed_devices']] if p and p.get('sync_mode') else [x['target_tv']]
 return any(r is True for r in await asyncio.gather(*(send_play_command_to_tv(x,t,attempt) for t in targets),return_exceptions=True))
async def rest_media_command(tv_id,name,reason,**params):
 try:await rest_command(get_tv(tv_id),name,**params);debug_event('SYNC_REST_COMMAND',tv_id,command=name,reason=reason);return True
 except Exception as e:debug_event('SYNC_REST_COMMAND_ERROR',tv_id,error=repr(e));return False
async def sync_followers():
 p=party()
 if not p or not p.get('sync_mode'):return
 lead=p['default_tv'];ls=pb.get(lead);now=time.monotonic()
 if not ls or now-float(ls.get('received') or 0)>3:return
 state=ls.get('state');lead_video=ls.get('video_id') or '';lp=float(ls.get('media_position') or 0)
 for t in [d['id'] for d in pub(p)['allowed_devices'] if d['id']!=lead]:
  fs=pb.get(t)
  if not fs or now-float(fs.get('received') or 0)>3:continue
  follower_video=fs.get('video_id') or '';recovery=sync_recovery.get(t)
  if recovery:
   if lead_video!=recovery.get('video_id'):
    sync_recovery.pop(t,None);recovery=None
   elif follower_video==lead_video:
    recovery['confirmed']=int(recovery.get('confirmed',0))+1
    if recovery['confirmed']>=2:
     await rest_media_command(t,'seek','video_match_initial_seek',positionMs=int(lp*1000));debug_event('SYNC_RECOVERY_CONFIRMED',t,lead=lead,video_id=lead_video,position=round(lp,3));sync_recovery.pop(t,None);sync_seek_after[t]=now+4;queue_recovery_after[t]=now+3;asyncio.create_task(prefetch_next(t,lead));continue
    continue
   else:
    recovery['confirmed']=0
    if now>=float(recovery.get('retry_after',0)):
     try:await rest_play(get_tv(t),lead_video);debug_event('SYNC_VIDEO_SWITCH',t,lead=lead,video_id=lead_video,reason='recovery_retry');recovery['retry_after']=now+8
     except Exception as e:debug_event('SYNC_VIDEO_SWITCH_ERROR',t,error=repr(e))
    continue
  if lead_video and follower_video!=lead_video:
   debug_event('SYNC_VIDEO_MISMATCH',t,lead=lead,lead_video_id=lead_video,follower_video_id=follower_video);sync_drift_samples.pop(t,None);sync_recovery[t]={'video_id':lead_video,'confirmed':0,'retry_after':now+8};queue_recovery_after[t]=now+8
   try:await rest_play(get_tv(t),lead_video);debug_event('SYNC_VIDEO_SWITCH',t,lead=lead,video_id=lead_video,reason='recovery_start')
   except Exception as e:debug_event('SYNC_VIDEO_SWITCH_ERROR',t,error=repr(e))
   continue
  if not lead_video or not follower_video:continue
  follower_state=fs.get('state')
  if state=='playing' and follower_state=='paused':await rest_media_command(t,'play','lead_playing_follower_paused')
  elif state=='paused' and follower_state in ('playing','buffering'):await rest_media_command(t,'pause','lead_paused_follower_active')
  if state!='playing' or follower_state not in ('playing','buffering'):continue
  drift=float(fs.get('media_position') or 0)-lp;debug_event('SYNC_FOLLOWER_PROGRESS',t,lead=lead,state=follower_state,position=round(float(fs.get('media_position') or 0),3),video_id=follower_video,drift=round(drift,3));samples=sync_drift_samples.setdefault(t,[]);samples.append(drift);del samples[:-2]
  if now>=sync_seek_after.get(t,0) and len(samples)==2 and all(abs(x)>=settings.sync_seek_threshold for x in samples) and samples[0]*samples[1]>0:await rest_media_command(t,'seek','confirmed_drift_seek',positionMs=int(lp*1000));debug_event('SYNC_DRIFT_SEEK',t,drift=drift);sync_seek_after[t]=now+5;samples.clear()
 sync_last_state[lead]=state

async def stop_device_monitoring(tv_id,reason):
 rest_unavailable_since.pop(tv_id,None);pb.pop(tv_id,None);queue_health.pop(tv_id,None);sync_recovery.pop(tv_id,None);queue_recovery_after.pop(tv_id,None);natural_end_pending.pop(tv_id,None)
 for key in [k for k in queue_prefetch_state if k[0]==tv_id]:queue_prefetch_state.pop(key,None)
 task=bootstrap_tasks.pop(tv_id,None)
 if task and not task.done():task.cancel()
 if device_monitoring_state.get(tv_id)!=reason:debug_event('DEVICE_MONITORING_STOPPED',tv_id,reason=reason);device_monitoring_state[tv_id]=reason
async def poll_rest_tv(tv):
 tv_id=tv['id'];p=party()
 if not tv.get('enabled',1):await stop_device_monitoring(tv_id,'disabled');return
 if not p or tv_id not in allow(p):await stop_device_monitoring(tv_id,'not_allowed');return
 if tv_id in device_monitoring_state:debug_event('DEVICE_MONITORING_RESUMED',tv_id,previous_reason=device_monitoring_state.pop(tv_id))
 try:
  d=await rest_state(tv);since=rest_unavailable_since.pop(tv_id,None)
  if since is not None:debug_event('REST_OUTAGE_RECOVERED',tv_id,outage_seconds=round(time.monotonic()-since,2))
  vid=d.get('videoId') or '';state='buffering' if d.get('isLoading') else ('playing' if d.get('isPlaying') else ('paused' if vid else 'idle'))
  await process_progress(Progress(target_tv=tv_id,state=state,media_position=float(d.get('positionMs') or 0)/1000,app_id='smarttube_rest',video_id=vid,title=d.get('title') or '',duration_seconds=float(d.get('durationMs') or 0)/1000,is_loading=bool(d.get('isLoading'))),'smarttube_rest')
 except HTTPException as e:
  if e.status_code==403:await stop_device_monitoring(tv_id,'not_allowed');return
  raise
 except Exception as e:
  now=time.monotonic();since=rest_unavailable_since.setdefault(tv_id,now);elapsed=now-since
  if elapsed<settings.rest_poll_interval+.5:debug_event('REST_OUTAGE_STARTED',tv_id,error=repr(e));debug_event('REST_POLL_ERROR',tv_id,error=repr(e),outage_seconds=round(elapsed,2))
  elif int(elapsed)%5==0:debug_event('REST_POLL_ERROR',tv_id,error=repr(e),outage_seconds=round(elapsed,2))
  if elapsed>=settings.adb_bootstrap_grace:await monitor_bootstrap(tv)
async def rest_monitor_loop():
 last_prefetch=0.0
 try:
  while True:
   p=party();allowed=set(allow(p)) if p else set()
   active=[t for t in list_tvs(False) if t.get('enabled',1) and t['id'] in allowed and not pqms_enabled(t['id'])]
   inactive=[t for t in list_tvs(False) if not pqms_enabled(t['id']) and t['id'] not in {x['id'] for x in active}]
   for t in inactive:await stop_device_monitoring(t['id'],'disabled' if not t.get('enabled',1) else 'not_allowed')
   if active:await asyncio.gather(*(poll_rest_tv(t) for t in active))
   await sync_followers();now=time.monotonic()
   if now-last_prefetch>=max(1,settings.queue_prefetch_interval):await prefetch_party_queue();last_prefetch=now
   await asyncio.sleep(max(.25,settings.rest_poll_interval))
 except asyncio.CancelledError:pass

async def natural_end_wait(tv,queue_id,video_id):
 try:
  wait_seconds=20;debug_event('END_TRANSITION_WAIT',tv,queue_id=queue_id,video_id=video_id,timeout=wait_seconds);await asyncio.sleep(wait_seconds);p=party()
  if not p:return
  with conn() as c:
   r=c.execute("SELECT id,video_id FROM queue WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],tv)).fetchone()
   selected=select_queue_candidates(c,p,tv,1)
  live=(pb.get(tv,{}) or {}).get('video_id') or ''
  if r and r['id']==queue_id and live==video_id:
   next_item=selected[0] if selected else None
   debug_event('END_TRANSITION_REST_RECOVERY',tv,queue_id=queue_id,old_video_id=video_id,live_video_id=live,waited_seconds=wait_seconds,next_queue_id=next_item.get('id') if next_item else None,next_video_id=next_item.get('video_id') if next_item else None)
   natural_end_pending.pop(tv,None)
   with conn() as c:
    current=c.execute("SELECT id,video_id,title,duration_seconds FROM queue WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],tv)).fetchone()
    c.execute("UPDATE queue SET status='played',finished_at=CURRENT_TIMESTAMP WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],tv))
    if next_item:c.execute("UPDATE queue SET status='playing',started_at=CURRENT_TIMESTAMP WHERE id=?",(next_item['id'],))
   debug_event('DONE',tv,reason='natural_end_rest_recovery',result_status='played',updated=1,queue_id=current['id'] if current else queue_id,video_id=current['video_id'] if current else video_id,title=current['title'] if current else None,duration=current['duration_seconds'] if current else None)
   if next_item:
    debug_event('NEXT_QUEUE_SELECTED',tv,queue_id=next_item['id'],video_id=next_item['video_id'],title=next_item['title'],votes=next_item.get('votes'),position=next_item.get('position'),source=next_item.get('source'),reason='natural_end_rest_recovery')
    await play(next_item);await cast()
   else:
    arm_start_guard(tv,'done_natural_end_rest_recovery');await cast();await nxt(tv)
  else:natural_end_pending.pop(tv,None)
 except asyncio.CancelledError:pass
 finally:
  if end_pending.get(tv) is asyncio.current_task():end_pending.pop(tv,None)

async def play_watchdog(tv,queue_id,x):
 try:
  debug_event('PLAY_CONFIRM_WAIT',tv,queue_id=queue_id,timeout=settings.play_confirm_timeout);await asyncio.sleep(settings.play_confirm_timeout);pending=play_pending.get(tv)
  if not pending or pending['queue_id']!=queue_id:return
  arm_start_guard(tv,'play_retry');debug_event('PLAY_RETRY',tv,queue_id=queue_id,video_id=x.get('video_id'),title=x.get('title'));await send_play_command(x,2);await asyncio.sleep(settings.play_retry_timeout);pending=play_pending.get(tv)
  if not pending or pending['queue_id']!=queue_id:return
  tv_config=get_tv(tv);state=None
  try:state=await rest_state(tv_config)
  except Exception as e:debug_event('PLAY_RECOVERY_STATE_ERROR',tv,queue_id=queue_id,error=repr(e))
  live_video=(state or {}).get('videoId') or '';inactive=not live_video and not bool((state or {}).get('isPlaying')) and not bool((state or {}).get('isLoading'))
  if inactive:
   debug_event('FOREGROUND_RECOVERY_REQUIRED',tv,queue_id=queue_id,video_id=x.get('video_id'),reason='rest_alive_player_idle');arm_start_guard(tv,'foreground_recovery');recovered=await bootstrap_smarttube_with_video(tv_config,x,'foreground_recovery')
   if recovered:
    debug_event('FOREGROUND_RECOVERY_STARTED',tv,queue_id=queue_id,video_id=x.get('video_id'));await asyncio.sleep(settings.play_confirm_timeout);pending=play_pending.get(tv)
    if not pending or pending['queue_id']!=queue_id:return
    try:
     state=await rest_state(tv_config);live_video=state.get('videoId') or ''
     if live_video==x.get('video_id') and (state.get('isPlaying') or state.get('isLoading')):play_pending.pop(tv,None);debug_event('PLAY_CONFIRMED_AFTER_FOREGROUND_RECOVERY',tv,queue_id=queue_id,video_id=x.get('video_id'),live_video_id=live_video);asyncio.create_task(prefetch_party_queue());await cast();return
    except Exception as e:debug_event('FOREGROUND_RECOVERY_VERIFY_ERROR',tv,queue_id=queue_id,error=repr(e))
   debug_event('FOREGROUND_RECOVERY_FAILED',tv,queue_id=queue_id,video_id=x.get('video_id'));await cast();return
  debug_event('PLAY_CONFIRM_FAILED',tv,queue_id=queue_id,video_id=x.get('video_id'),title=x.get('title'),live_video_id=live_video);await cast()
 except asyncio.CancelledError:pass
PQMS_TARGET_TV='pqms'
party_transition_lock=asyncio.Lock()
party_transitioning=False
def pqms_url():return pqms_config()['url'].rstrip('/')
def pqms_token():return pqms_config()['token']
async def pqms_status():
 url=pqms_url()
 if not url:return {}
 async with httpx.AsyncClient(timeout=4.0) as client:
  r=await client.get(url+'/api/status');r.raise_for_status();return r.json()


def pqms_enabled(tv):
 return bool(pqms_url() and pqms_token() and tv=='pqms')

async def pqms_flush():
 if not pqms_enabled('pqms'):return
 try:
  result=await pqms_request('/api/flush',{},timeout=40.0)
  if not result.get('ok') or result.get('current') is not None or result.get('pending_order'):
   raise RuntimeError('MediaServer hat den Flush nicht bestaetigt')
  pqms_snapshot.clear();pqms_missing_since.clear();pqms_recovery_cooldown.clear()
  debug_event('PQMS_FLUSH_OK','pqms')
 except Exception as exc:
  debug_event('PQMS_FLUSH_FAILED','pqms',error=repr(exc))
  raise HTTPException(502,'MediaServer-Flush fehlgeschlagen. Party bleibt unveraendert.') from exc

async def pqms_request(path, payload=None, method="POST", timeout=8.0):
 import httpx
 async with httpx.AsyncClient(timeout=timeout) as client:
  r=await client.request(method,pqms_url()+path,json=payload,headers={'X-API-Key':pqms_token()})
  r.raise_for_status()
  return r.json()

async def pqms_play(x):
 vid=x['video_id']
 await pqms_request('/api/queue',{'url':'https://www.youtube.com/watch?v='+vid})
 await pqms_request('/api/play',{'id':vid})

pqms_snapshot={}
pqms_missing_since={}
pqms_recovery_cooldown={}
async def pqms_monitor():
 import httpx
 while True:
  if party_transitioning:
   await asyncio.sleep(.2);continue
  try:
   if pqms_enabled('pqms'):
    async with httpx.AsyncClient(timeout=5.0) as client:
     r=await client.get(pqms_url()+'/api/status');r.raise_for_status();state=r.json()
    pqms_snapshot.clear();pqms_snapshot.update(state)
    await cast()
    p=party()
    if p:
     with conn() as c:
      row=c.execute("SELECT id,video_id,started_at FROM queue WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],PQMS_TARGET_TV)).fetchone()
     blocked=[vid for vid,item in state.get('items',{}).items() if item.get('state') in ('UNAVAILABLE','AUTH_REQUIRED')]
     if blocked:
      with conn() as c:
       for vid in blocked:
        c.execute("UPDATE queue SET status='skipped',finished_at=CURRENT_TIMESTAMP WHERE party_id=? AND target_tv='pqms' AND status='queued' AND video_id=?",(p['id'],vid))
     if not row:
      pqms_missing_since.clear()
      if state.get('current') is None and state.get('requested') is None:
       await nxt(PQMS_TARGET_TV)
     else:
      vid=row['video_id'];item=state.get('items',{}).get(vid);item_state=(item or {}).get('state')
      if item_state in ('PLAYED','FAILED','UNAVAILABLE','AUTH_REQUIRED','SKIPPED'):
       pqms_missing_since.pop(vid,None)
       await done(PQMS_TARGET_TV,'played' if item_state=='PLAYED' else 'skipped' if item_state=='SKIPPED' else 'failed','pqms_monitor')
      elif state.get('current')==vid or state.get('requested')==vid or state.get('selected')==vid:
       pqms_missing_since.pop(vid,None)
      else:
       now=time.monotonic();since=pqms_missing_since.setdefault(vid,now)
       # Allow normal transitions, preparation and delayed status snapshots to settle.
       if now-since>=15 and now>=pqms_recovery_cooldown.get(vid,0):
        pqms_recovery_cooldown[vid]=now+30
        debug_event('PQMS_ORPHAN_RECOVERY',PQMS_TARGET_TV,video_id=vid,media_current=state.get('current'),media_requested=state.get('requested'),media_state=item_state,missing_seconds=round(now-since,1))
        # A ready title may have lost its request. Retry only if MediaServer is idle.
        if state.get('current') is None and state.get('requested') is None and item_state in ('READY_FULL','READY_PARTIAL','PENDING','DOWNLOADING','RESOLVING','PREPARING'):
         try:
          await pqms_request('/api/play',{'id':vid})
          debug_event('PQMS_ORPHAN_REREQUESTED',PQMS_TARGET_TV,video_id=vid)
          pqms_missing_since.pop(vid,None)
         except Exception as exc:
          debug_event('PQMS_ORPHAN_RETRY_FAILED',PQMS_TARGET_TV,video_id=vid,error=repr(exc))
        elif state.get('current') is None and state.get('requested') is None:
         await done(PQMS_TARGET_TV,'failed','pqms_monitor')
  except asyncio.CancelledError:raise
  except Exception as exc:
   log.warning('PQMS monitor: %s',exc)
  await asyncio.sleep(2)

async def play(x):
 if pqms_enabled(x['target_tv']):
  try:await pqms_play(x);debug_event('PQMS_PLAY_REQUESTED',x['target_tv'],video_id=x['video_id'])
  except Exception as exc:debug_event('PQMS_PLAY_FAILED',x['target_tv'],error=repr(exc));raise
  return
 tv=x['target_tv'];old=play_pending.pop(tv,None)
 if old and old.get('task') and not old['task'].done():old['task'].cancel()
 arm_start_guard(tv,'play_request')
 pending={'queue_id':x['id'],'video_id':x.get('video_id'),'task':None,'requested':time.monotonic()};play_pending[tv]=pending
 pending['task']=asyncio.create_task(play_watchdog(tv,x['id'],dict(x)))
 asyncio.create_task(send_play_command(dict(x),1));debug_event('PLAY_DISPATCHED',tv,queue_id=x['id'],attempt=1)

def base(c,p,tv):
 if not p['playlist_enabled'] or not p['playlist_id']:return None
 a=[dict(r) for r in c.execute('SELECT * FROM playlist_items WHERE playlist_id=? AND enabled=1',(p['playlist_id'],))]
 if not a:return None
 used=[r['playlist_item_id'] for r in c.execute('SELECT playlist_item_id FROM base_play_history WHERE party_id=? AND target_tv=? ORDER BY id DESC LIMIT ?',(p['id'],tv,settings.base_playlist_recent_exclude))];x=random.choice([z for z in a if z['id'] not in used]or a);c.execute('INSERT INTO base_play_history(target_tv,playlist_item_id,party_id) VALUES(?,?,?)',(tv,x['id'],p['id']));return x
async def nxt(tv):
 if party_transitioning:return False
 p=party();tv=tvok(tv,p);debug_event('NEXT_ENTER',tv,party_id=p['id']);l=locks.setdefault(tv,asyncio.Lock())
 async with l:
  with conn() as c:
   if c.execute("SELECT 1 FROM queue WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],tv)).fetchone():debug_event('NEXT_BLOCKED_PLAYING',tv,party_id=p['id']);return False
   selected=select_queue_candidates(c,p,tv,1)
   if pqms_enabled(tv):
    candidates=select_queue_candidates(c,p,tv,200)
    states=pqms_snapshot.get('items',{})
    selected=[r for r in candidates if states.get(r['video_id'],{}).get('state') in ('READY_PARTIAL','READY_FULL')][:1]
    if not selected:
     debug_event('PQMS_WAIT_FOR_READY',tv,candidates=len(candidates))
     return False
   if selected:x=selected[0];c.execute("UPDATE queue SET status='playing',started_at=CURRENT_TIMESTAMP WHERE id=?",(x['id'],));debug_event('NEXT_QUEUE_SELECTED',tv,queue_id=x['id'],video_id=x['video_id'],title=x['title'],votes=x.get('votes'),position=x.get('position'),source=x.get('source'))
   else:
    b=base(c,p,tv)
    if not b:debug_event('NEXT_NO_ITEM',tv,party_id=p['id']);return False
    k=c.execute("INSERT INTO queue(video_id,title,channel,thumbnail,duration_seconds,requested_by,target_tv,position,source,status,party_id,playlist_id,started_at) VALUES(?,?,?,?,?,'Grundplaylist',?,0,'base','playing',?,?,CURRENT_TIMESTAMP)",(b['video_id'],b['title'],b['channel'],b['thumbnail'],b['duration_seconds'],tv,p['id'],p['playlist_id']));x={**b,'id':k.lastrowid,'target_tv':tv,'source':'base'};debug_event('NEXT_BASE_SELECTED',tv,queue_id=x['id'],video_id=x['video_id'],title=x['title'],duration=x.get('duration_seconds'))
  try:await play(x)
  except Exception:
   # A rejected /api/play must not leave a phantom 'playing' row.
   with conn() as c:c.execute("UPDATE queue SET status='queued',started_at=NULL WHERE id=? AND status='playing'",(x['id'],))
   await cast()
   return False
  await cast();return True
async def done(tv,st='played',reason='unspecified'):
 if pqms_enabled(tv) and reason!='pqms_monitor' and reason!='host_button_pqms':
  debug_event('PQMS_IGNORED_EXTERNAL_DONE',tv,reason=reason);return
 p=party();tv=tvok(tv,p)
 with conn() as c:
  current=c.execute("SELECT id,video_id,title,duration_seconds,started_at FROM queue WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],tv)).fetchone()
  n=c.execute("UPDATE queue SET status=?,finished_at=CURRENT_TIMESTAMP WHERE party_id=? AND target_tv=? AND status='playing'",(st,p['id'],tv)).rowcount
 debug_event('DONE',tv,reason=reason,result_status=st,updated=n,queue_id=current['id'] if current else None,video_id=current['video_id'] if current else None,title=current['title'] if current else None,duration=current['duration_seconds'] if current else None)
 if n:
  arm_start_guard(tv,'done_'+reason)
  await cast();await nxt(tv)
async def metadata(v=None,u=None):
 v=v or video_id(u or'');a=await details([v]) if v else[]
 if not a:raise HTTPException(400,'Video nicht verfügbar')
 return a[0]
@asynccontextmanager
async def life(app):
 global rest_monitor_task
 init_db();apply_runtime_settings(settings);rest_monitor_task=asyncio.create_task(rest_monitor_loop());pqms_task=asyncio.create_task(pqms_monitor())
 try:yield
 finally:
  pqms_task.cancel();rest_monitor_task.cancel()
  try:await rest_monitor_task
  except asyncio.CancelledError:pass
app=FastAPI(version='4.7.11',lifespan=life);B=Path(__file__).parent;BANNERS = Path(settings.data_dir) / 'banners'
BANNERS.mkdir(parents=True,exist_ok=True);app.mount("/banners",StaticFiles(directory=BANNERS),name="banners");app.mount('/static',StaticFiles(directory=B/'static'),name='static')
@app.get('/')
async def g():return FileResponse(B/'static/guest.html')
@app.get('/host')
async def h():return FileResponse(B/'static/host.html')
@app.get('/api/health')
async def health():return {'ok':True,'version':'4.7.11'}

def validate_smarttube_event(x_token,device_id):
 token=str(settings.smarttube_event_token or '')
 if not token or token=='change-me-events':raise HTTPException(503,'SmartTube Event Token ist noch nicht konfiguriert')
 if not secrets.compare_digest(x_token or '',token):raise HTTPException(401,'Ungültiger SmartTube Event Token')
 tv=get_tv(device_id)
 if not tv or not tv.get('enabled',1):raise HTTPException(404,'Unbekannte oder deaktivierte Device ID')
 return tv

async def process_smarttube_event(b,device_id):
 if pqms_enabled(device_id):raise HTTPException(400,'MediaServer does not accept SmartTube events')
 event=(b.event or '').strip().lower();video_id=str(b.video.get('video_id') or '');title=str(b.video.get('title') or '');pos=max(0,float(b.playback.get('position_ms') or 0)/1000);duration=max(0,float(b.playback.get('duration_ms') or 0)/1000);seq=int(b.sequence or 0);now=time.monotonic()
 if b.protocol!=1:raise HTTPException(400,'Nicht unterstützte SmartTube Event-Protokollversion')
 session=(b.session_id or 'legacy').strip() or 'legacy';record=smarttube_event_sequence.get(device_id,{})
 if isinstance(record,int):record={'session_id':'legacy','sequence':record}
 if record.get('session_id')!=session:
  debug_event('SMARTTUBE_EVENT_SESSION_STARTED',device_id,session_id=session,previous_session_id=record.get('session_id'));record={'session_id':session,'sequence':0};smarttube_event_sequence[device_id]=record
 last=int(record.get('sequence') or 0)
 if seq and seq<=last:debug_event('SMARTTUBE_EVENT_IGNORED',device_id,event=event,session_id=session,sequence=seq,last_sequence=last,reason='old_or_duplicate');return {'ok':True,'ignored':True,'reason':'old_or_duplicate'}
 if seq:
  if last and seq>last+1:debug_event('SMARTTUBE_EVENT_GAP',device_id,event=event,session_id=session,sequence=seq,last_sequence=last,missing=seq-last-1)
  record['sequence']=seq;smarttube_event_sequence[device_id]=record
 smarttube_event_seen[device_id]={'received':now,'event':event,'session_id':session,'sequence':seq,'video_id':video_id}
 debug_event('SMARTTUBE_EVENT',device_id,event=event,session_id=session,sequence=seq,video_id=video_id,position=round(pos,3),duration=round(duration,3),reason=b.reason,category=b.category)
 p=party()
 if not p:return {'ok':True,'accepted':True,'party':False}
 if device_id not in allow(p):return {'ok':True,'accepted':True,'party':True,'ignored':True,'reason':'device_not_in_party'}
 lead=p['default_tv'] if p.get('sync_mode') else device_id
 # followers provide telemetry only; queue/history decisions remain lead-only
 if p.get('sync_mode') and device_id!=lead:
  if event=='video_started':pb[device_id]={'state':'playing','media_position':pos,'app_id':'smarttube_event','received':now,'source':'smarttube_event','video_id':video_id,'title':title,'duration':duration,'is_loading':False}
  elif event in ('paused','resumed'):debug_event('SMARTTUBE_EVENT_TELEMETRY_ONLY',device_id,event=event,video_id=video_id,position=round(pos,3))
  await cast();return {'ok':True,'accepted':True,'follower':True}
 if event=='video_ended':
  current=playing_item(lead)
  if current and (not video_id or current.get('video_id')==video_id):await done(lead,'played','smarttube_video_ended')
 elif event=='user_skip':
  current=playing_item(lead)
  if current and (not video_id or current.get('video_id')==video_id):await done(lead,'skipped','smarttube_user_skip')
 elif event=='sponsorblock_skip':
  debug_event('SPONSORBLOCK_SKIP',lead,video_id=video_id,from_ms=b.playback.get('from_ms'),to_ms=b.playback.get('to_ms'),category=b.category)
 elif event in ('video_started','resumed','paused'):
  if event in ('paused','resumed'):
   debug_event('SMARTTUBE_EVENT_TELEMETRY_ONLY',lead,event=event,video_id=video_id,position=round(pos,3));return {'ok':True,'accepted':True,'event':event,'device_id':device_id}
  pb[lead]={'state':'playing','media_position':pos,'app_id':'smarttube_event','received':now,'source':'smarttube_event','video_id':video_id,'title':title,'duration':duration,'is_loading':False}
  if event=='video_started' and video_id:
   current=playing_item(lead)
   if current and current.get('video_id')!=video_id:
    with conn() as c:q=c.execute("SELECT 1 FROM queue WHERE party_id=? AND target_tv=? AND status='queued' AND video_id=? LIMIT 1",(p['id'],lead,video_id)).fetchone()
    if q:await finish_and_adopt(lead,video_id,'played','smarttube_video_started_after_end')
    else:await enforce_partyqueue_video(lead,p,video_id,'smarttube_event_foreign_video')
  await cast()
 else:raise HTTPException(400,'Unbekanntes SmartTube Event')
 return {'ok':True,'accepted':True,'event':event,'device_id':device_id}

@app.get('/api/smarttube/event/health')
async def smarttube_event_health(x_partyqueue_token:str=Header(default=''),x_partyqueue_device:str=Header(default='')):
 validate_smarttube_event(x_partyqueue_token,x_partyqueue_device);return {'ok':True,'protocol':1,'device_id':x_partyqueue_device,'version':'4.7.11'}
@app.post('/api/smarttube/event')
async def smarttube_event(b:SmartTubeEvent,x_partyqueue_token:str=Header(default=''),x_partyqueue_device:str=Header(default='')):
 device_id=(x_partyqueue_device or str(b.device.get('id') or '')).strip();validate_smarttube_event(x_partyqueue_token,device_id);body_device=str(b.device.get('id') or '').strip()
 if body_device and body_device!=device_id:raise HTTPException(400,'Device ID in Header und Payload stimmen nicht überein')
 return await process_smarttube_event(b,device_id)

@app.get('/api/state')
async def st():return await state()
@app.get('/api/party/public')
async def pp():
 p=party()
 if not p:raise HTTPException(404,'Derzeit läuft keine Party')
 return pub(p)
@app.get('/api/search')
async def sr(q:str):return await search(q)
@app.post('/api/queue')
async def add(b:Add):
 b.requested_by=b.requested_by.strip()
 if not b.requested_by or b.requested_by.lower()=='gast':raise HTTPException(400,'Bitte zuerst einen Namen angeben')
 p=party()
 if p['queue_locked']:raise HTTPException(423,'Musikwünsche sind gesperrt')
 tv=p['default_tv'] if p.get('sync_mode') else tvok(b.target_tv,p);d=await metadata(b.video_id,b.url)
 with conn() as c:
  if c.execute("SELECT 1 FROM queue WHERE party_id=? AND target_tv=? AND video_id=? AND status IN ('queued','playing')",(p['id'],tv,d['video_id'])).fetchone():raise HTTPException(409,'Titel bereits eingeplant')
  if p['repeat_window'] and c.execute("SELECT 1 FROM (SELECT video_id FROM queue WHERE party_id=? AND target_tv=? AND status IN ('played','skipped') ORDER BY finished_at DESC LIMIT ?) WHERE video_id=?",(p['id'],tv,p['repeat_window'],d['video_id'])).fetchone():raise HTTPException(409,'Titel lief vor Kurzem bereits')
  if p['request_limit'] and c.execute("SELECT COUNT(*) n FROM queue WHERE party_id=? AND guest_id=? AND status='queued'",(p['id'],b.guest_id)).fetchone()['n']>=p['request_limit']:raise HTTPException(429,f'Maximal {p["request_limit"]} offene Wünsche')
  pos=c.execute("SELECT COALESCE(MAX(position),0)+1 n FROM queue WHERE party_id=? AND target_tv=? AND status='queued'",(p['id'],tv)).fetchone()['n'];r=c.execute('INSERT INTO queue(video_id,title,channel,thumbnail,duration_seconds,requested_by,guest_id,target_tv,position,party_id) VALUES(?,?,?,?,?,?,?,?,?,?)',(d['video_id'],d['title'],d['channel'],d['thumbnail'],d['duration_seconds'],b.requested_by,b.guest_id,tv,pos,p['id']))
 await cast();await nxt(tv);asyncio.create_task(prefetch_party_queue());return {'id':r.lastrowid,'position':pos}
@app.post('/api/queue/{qid}/vote')
async def vote(qid:int,b:Vote):
 with conn() as c:
  old=c.execute('SELECT 1 FROM votes WHERE queue_id=? AND guest_id=?',(qid,b.guest_id)).fetchone();c.execute('DELETE FROM votes WHERE queue_id=? AND guest_id=?',(qid,b.guest_id)) if old else c.execute('INSERT INTO votes VALUES(?,?,CURRENT_TIMESTAMP)',(qid,b.guest_id));c.execute('UPDATE queue SET votes=votes+? WHERE id=?',(-1 if old else 1,qid))
 await cast();asyncio.create_task(prefetch_party_queue());return {'voted':not bool(old)}
@app.post('/api/queue/{qid}/hype')
async def hype(qid:int,b:Vote):
 if not b.guest_id.strip():raise HTTPException(400,'Gast-ID fehlt')
 with conn() as c:
  row=c.execute("SELECT id,status FROM queue WHERE id=?",(qid,)).fetchone()
  if not row or row['status']!='playing':raise HTTPException(409,'Titel läuft nicht mehr')
  old=c.execute('SELECT 1 FROM hype_votes WHERE queue_id=? AND guest_id=?',(qid,b.guest_id)).fetchone()
  c.execute('DELETE FROM hype_votes WHERE queue_id=? AND guest_id=?',(qid,b.guest_id)) if old else c.execute('INSERT INTO hype_votes VALUES(?,?,CURRENT_TIMESTAMP)',(qid,b.guest_id))
  total=c.execute('SELECT COUNT(*) n FROM hype_votes WHERE queue_id=?',(qid,)).fetchone()['n']
 await cast();return {'hyped':not bool(old),'hype_total':total}

@app.post('/api/admin/login')
async def login(b:Auth):au(b.password);return {'ok':True}
def classify_tv_health(enabled,outage_seconds,age_seconds,expected_video,live_video,state,queue_count):
 if not enabled:return {'level':'off','label':'Deaktiviert','detail':'TV ist in PartyQueue deaktiviert'}
 if outage_seconds is not None:
  if outage_seconds<15:return {'level':'yellow','label':'Verbindung instabil','detail':f'REST seit {outage_seconds:.0f} s nicht erreichbar'}
  return {'level':'red','label':'Offline','detail':f'REST seit {outage_seconds:.0f} s nicht erreichbar'}
 if age_seconds is None:return {'level':'yellow','label':'Noch keine Daten','detail':'Warte auf den ersten REST-Status'}
 if age_seconds>10:return {'level':'yellow','label':'Status veraltet','detail':f'Letzter Status vor {age_seconds:.0f} s'}
 if expected_video and not live_video:return {'level':'yellow','label':'Player idle','detail':'Kein aktiver SmartTube-Titel'}
 if expected_video and live_video!=expected_video:return {'level':'yellow','label':'Titel abweichend','detail':'Live-Titel wird mit PartyQueue abgeglichen'}
 if expected_video and queue_count is not None and queue_count<2:return {'level':'yellow','label':'Queue unvollständig','detail':f'Nur {queue_count} SmartTube-Queue-Einträge'}
 return {'level':'green','label':'Healthy' if expected_video else 'Bereit','detail':f'{state or "erreichbar"}' + (f', Queue {queue_count} Einträge' if queue_count is not None else '')}

@app.get('/api/admin/tvs/health')
async def admin_tvs_health(x_admin_password:str=Header(default='')):
 au(x_admin_password);now=time.monotonic();p=party();result={}
 for tv in list_tvs(False):
  tv_id=tv['id'];live=pb.get(tv_id,{});expected=playing_item(tv_id) if p else None;outage=now-rest_unavailable_since[tv_id] if tv_id in rest_unavailable_since else None;age=now-float(live.get('received') or 0) if live else None;qh=queue_health.get(tv_id,{});queue_count=qh.get('count') if now-float(qh.get('updated') or 0)<30 else None;health=classify_tv_health(bool(tv.get('enabled',1)),outage,age,(expected or {}).get('video_id') or '',live.get('video_id') or '',live.get('state'),queue_count);result[tv_id]={'id':tv_id,**health,'playback_state':live.get('state'),'live_video_id':live.get('video_id') or '','expected_video_id':(expected or {}).get('video_id') or '','queue_count':queue_count,'age_seconds':round(age,1) if age is not None else None,'outage_seconds':round(outage,1) if outage is not None else None}
 return result

@app.get('/api/admin/tvs')
async def admin_tvs(x_admin_password:str=Header(default='')):au(x_admin_password);return list_tvs(False)
@app.post('/api/admin/tvs')
async def admin_tv_create(b:TvConfig,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 try:r=save_tv(b.model_dump())
 except ValueError as e:raise HTTPException(400,str(e))
 await cast();return r
@app.patch('/api/admin/tvs/{tv_id}')
async def admin_tv_patch(tv_id:str,b:TvConfig,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 try:r=save_tv(b.model_dump(),tv_id)
 except ValueError as e:raise HTTPException(400,str(e))
 await cast();return r
@app.delete('/api/admin/tvs/{tv_id}')
async def admin_tv_delete(tv_id:str,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 try:delete_tv(tv_id)
 except ValueError as e:raise HTTPException(409,str(e))
 await cast();return {'ok':True}
@app.post('/api/admin/tvs/{tv_id}/default')
async def admin_tv_default(tv_id:str,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 try:r=set_default_tv(tv_id)
 except ValueError as e:raise HTTPException(409,str(e))
 await cast();return r
@app.patch('/api/admin/tvs/{tv_id}/enabled')
async def admin_tv_enabled(tv_id:str,b:TvEnabledPatch,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 try:r=set_tv_enabled(tv_id,b.enabled)
 except ValueError as e:raise HTTPException(409,str(e))
 await cast();return r
@app.post('/api/admin/tvs/{tv_id}/rest-test')
async def rest_test(
    tv_id:str,
    x_admin_password:str=Header(default='')
):
    au(x_admin_password)
    tv=get_tv(tv_id)

    if not tv:
        raise HTTPException(404,'TV nicht gefunden')

    try:
        state=await rest_state(tv)

        return {
            'ok':True,
            'status':'ready',
            'video_id':state.get('videoId') or '',
            'title':state.get('title') or '',
            'is_playing':bool(state.get('isPlaying')),
            'is_loading':bool(state.get('isLoading'))
        }

    except Exception as e:
        raise HTTPException(502,str(e))


@app.post('/api/admin/tvs/{tv_id}/adb-test')
async def adb_test(
    tv_id:str,
    x_admin_password:str=Header(default='')
):
    au(x_admin_password)
    tv=get_tv(tv_id)

    if not tv:
        raise HTTPException(404,'TV nicht gefunden')

    host=(
        tv.get('ip_address') or ''
    ).strip()

    host=(
        host
        .split('://')[-1]
        .split('/')[0]
        .split(':')[0]
    )

    if not host:
        raise HTTPException(
            400,
            'Keine IP-Adresse oder kein Hostname eingetragen'
        )

    serial=(
        f'{host}:'
        f'{int(settings.adb_bootstrap_port)}'
    )

    try:
        try:
            await adb_exec(
                'disconnect',
                serial,
                timeout=5
            )
        except Exception:
            pass

        connect_result=await adb_exec(
            'connect',
            serial,
            timeout=10
        )

        await asyncio.sleep(.5)

        state=await adb_exec(
            '-s',
            serial,
            'get-state',
            timeout=8
        )

        if state.strip()!='device':
            raise RuntimeError(
                f'Unbekannter ADB-Status: {state}'
            )

        model=''

        try:
            model=await adb_exec(
                '-s',
                serial,
                'shell',
                'getprop',
                'ro.product.model',
                timeout=5
            )
        except Exception:
            pass

        return {
            'ok':True,
            'status':'device',
            'serial':serial,
            'model':model.strip(),
            'connect_result':connect_result
        }

    except Exception as e:
        message=str(e).strip()
        lower=message.lower()

        if 'unauthorized' in lower:
            status='unauthorized'
            detail=(
                'ADB nicht autorisiert. Bitte die '
                'Debugging-Abfrage am TV bestätigen.'
            )

        elif 'offline' in lower:
            status='offline'
            detail=(
                'ADB-Gerät ist offline. ADB am TV '
                'prüfen und erneut verbinden.'
            )

        elif 'timeout' in lower:
            status='timeout'
            detail=(
                'ADB-Verbindung hat das Zeitlimit '
                'überschritten.'
            )

        else:
            status='unreachable'
            detail=message or 'ADB nicht erreichbar'

        return {
            'ok':False,
            'status':status,
            'serial':serial,
            'detail':detail,
            'error':message
        }
@app.post('/api/admin/party/banner')
async def party_banner_upload(banner:UploadFile=File(...),x_admin_password:str=Header(default='')):
 au(x_admin_password);p=party()
 if not p:raise HTTPException(409,'Es läuft keine Party')
 ext={'.jpg':'.jpg','.jpeg':'.jpg','.png':'.png','.webp':'.webp'}.get(Path(banner.filename or '').suffix.lower())
 if not ext or banner.content_type not in {'image/jpeg','image/png','image/webp'}:raise HTTPException(400,'Erlaubt sind JPG, PNG und WebP')
 data=await banner.read(5*1024*1024+1)
 if len(data)>5*1024*1024:raise HTTPException(413,'Banner darf maximal 5 MB groß sein')
 if not data:raise HTTPException(400,'Bannerdatei ist leer')
 name=f'party_{p["id"]}{ext}';target=BANNERS/name
 for candidate in BANNERS.glob(f'party_{p["id"]}.*'):
  if candidate!=target:candidate.unlink(missing_ok=True)
 target.write_bytes(data)
 with conn() as c:c.execute('UPDATE parties SET banner_path=? WHERE id=?',(f'/banners/{name}',p['id']))
 await cast();return {'ok':True,'banner_path':f'/banners/{name}'}
@app.delete('/api/admin/party/banner')
async def party_banner_delete(x_admin_password:str=Header(default='')):
 au(x_admin_password);p=party()
 if not p:raise HTTPException(409,'Es läuft keine Party')
 for candidate in BANNERS.glob(f'party_{p["id"]}.*'):candidate.unlink(missing_ok=True)
 with conn() as c:c.execute("UPDATE parties SET banner_path='' WHERE id=?",(p['id'],))
 await cast();return {'ok':True}
class MediaServerConfig(BaseModel):
 url:str
 token:Optional[str]=None

@app.get('/api/admin/mediaserver')
async def media_config(x_admin_password:str=Header(default='')):
 au(x_admin_password);cfg=pqms_config()
 return {'url':cfg['url'],'token_set':bool(cfg['token']),'stream_url':cfg['url'].rstrip('/')+'/live.m3u8' if cfg['url'] else ''}

@app.get('/api/admin/mediaserver/status')
async def media_status(x_admin_password:str=Header(default='')):
 au(x_admin_password)
 if not pqms_enabled('pqms'):raise HTTPException(503,'MediaServer nicht konfiguriert')
 try:return await pqms_status()
 except Exception as exc:raise HTTPException(502,'MediaServer nicht erreichbar: '+str(exc))
@app.get('/api/admin/mediaserver/cookies/status')
async def media_cookies_status(x_admin_password:str=Header(default='')):
 au(x_admin_password)
 return await _media_cookie_proxy('GET','/api/cookies/status')

@app.post('/api/admin/mediaserver/cookies/check')
async def media_cookies_check(x_admin_password:str=Header(default='')):
 au(x_admin_password)
 return await _media_cookie_proxy('POST','/api/cookies/check')

@app.post('/api/admin/mediaserver/cookies/upload')
async def media_cookies_upload(request:Request,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 length=request.headers.get('content-length','')
 if not length.isdigit() or not 0<int(length)<=1024*1024:raise HTTPException(413,'Cookie-Datei zu groß oder leer')
 data=await request.body()
 if not data or len(data)>1024*1024:raise HTTPException(413,'Cookie-Datei zu groß oder leer')
 return await _media_cookie_proxy('POST','/api/cookies/upload',data)

async def _media_cookie_proxy(method,path,data=None):
 if not pqms_enabled('pqms'):raise HTTPException(503,'MediaServer nicht konfiguriert')
 try:
  async with httpx.AsyncClient(timeout=100) as client:
   response=await client.request(method,pqms_url()+path,headers={'X-API-Key':pqms_token(),**({'Content-Type':'text/plain'} if data is not None else {})},content=data)
  if response.status_code>=400:raise HTTPException(response.status_code,response.json().get('error','MediaServer-Fehler'))
  return response.json()
 except HTTPException:raise
 except Exception:raise HTTPException(502,'MediaServer nicht erreichbar')

@app.put('/api/admin/mediaserver')
async def media_config_update(b:MediaServerConfig,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 from urllib.parse import urlsplit
 url=b.url.strip().rstrip('/');parsed=urlsplit(url)
 if parsed.scheme!='http' or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
  raise HTTPException(400,'LAN MediaServer URL must be http://host:port')
 with conn() as c:
  c.execute("INSERT INTO settings_store(key,value) VALUES('pqms_url',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(url,))
  if b.token:c.execute("INSERT INTO settings_store(key,value) VALUES('pqms_token',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(b.token,))
 await cast()
 return await media_config(x_admin_password)

@app.get('/api/admin/settings')
async def admin_settings(x_admin_password:str=Header(default='')):au(x_admin_password);return all_settings()
@app.patch('/api/admin/settings')
async def admin_settings_patch(b:RuntimeSettingsPatch,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 try:r=set_settings(b.values);apply_runtime_settings(settings)
 except (ValueError,TypeError) as e:raise HTTPException(400,str(e))
 await cast();return r
@app.post('/api/admin/start')
async def start(b:Tv,x_admin_password:str=Header(default='')):au(x_admin_password);return {'started':await nxt(b.target_tv)}
@app.post('/api/admin/skip')
async def skip(b:Tv,x_admin_password:str=Header(default='')):
 au(x_admin_password);p=party()
 if not p:raise HTTPException(409,'Es läuft keine Party')
 lead=p['default_tv'] if p.get('sync_mode') else tvok(b.target_tv,p)
 targets=[d['id'] for d in pub(p)['allowed_devices']] if p.get('sync_mode') else [lead]
 debug_event('MANUAL_SKIP_BUTTON',lead,sync_mode=bool(p.get('sync_mode')),targets=targets)
 if pqms_enabled(lead):
  with conn() as c:
   row=c.execute("SELECT video_id FROM queue WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],lead)).fetchone()
  if not row:return {'ok':False,'reason':'nothing_playing'}
  try:await pqms_request('/api/skip',{'id':row['video_id']})
  except httpx.HTTPStatusError as exc:
   # If the MediaServer has already lost this playback, a host skip must still work.
   try:status=await pqms_status()
   except Exception:raise HTTPException(502,'MediaServer skip failed: '+str(exc))
   if status.get('current') is not None or status.get('requested') is not None:
    raise HTTPException(502,'MediaServer skip failed: '+str(exc))
   debug_event('PQMS_SKIP_IDLE_RECOVERY',lead,video_id=row['video_id'])
   await done(lead,'skipped','host_button_pqms')
   return {'ok':True,'method':'pqms_idle_recovery','lead':lead}
  except Exception as exc:raise HTTPException(502,'MediaServer skip failed: '+str(exc))
  # Wait until the stream loop acknowledges skip before dispatching next.
  import httpx
  for _ in range(40):
   async with httpx.AsyncClient(timeout=3.0) as client:
    state=(await client.get(pqms_url()+'/api/status')).json()
   if state.get('current')!=row['video_id']:break
   await asyncio.sleep(.1)
  else:raise HTTPException(504,'MediaServer did not acknowledge skip')
  await done(lead,'skipped','host_button_pqms')
  return {'ok':True,'method':'pqms_authoritative','lead':lead}

 async def skip_tv(tv_id):
  try:
   await rest_command(get_tv(tv_id),'next');debug_event('MANUAL_SKIP_REST_OK',tv_id,lead=lead);return {'tv':tv_id,'ok':True}
  except Exception as e:
   debug_event('MANUAL_SKIP_REST_ERROR',tv_id,lead=lead,error=repr(e));return {'tv':tv_id,'ok':False,'error':repr(e)}
 results=await asyncio.gather(*(skip_tv(tv_id) for tv_id in targets))
 lead_result=next((r for r in results if r['tv']==lead),None)
 if not lead_result or not lead_result['ok']:
  await done(lead,'skipped','host_button_fallback')
  return {'ok':True,'method':'fallback','lead':lead,'results':results}
 return {'ok':True,'method':'smarttube_queue_next','lead':lead,'results':results}
@app.post('/api/admin/queue/reorder')
async def queue_reorder(b:QueueReorder,x_admin_password:str=Header(default='')):
 au(x_admin_password);p=party();tv=tvok(b.target_tv,p)
 with conn() as c:
  valid={r['id'] for r in c.execute("SELECT id FROM queue WHERE party_id=? AND target_tv=? AND status='queued'",(p['id'],tv))}
  if set(b.ids)!=valid:raise HTTPException(409,'Queue hat sich geändert. Bitte Ansicht neu laden.')
  total=len(b.ids)
  for index,qid in enumerate(b.ids):c.execute("UPDATE queue SET admin_priority=? WHERE id=?",(total-index,qid))
 await cast();asyncio.create_task(prefetch_party_queue());return {'ok':True}
@app.post('/api/admin/queue/{qid}/next')
async def queue_next(qid:int,x_admin_password:str=Header(default='')):
 au(x_admin_password);p=party()
 with conn() as c:
  row=c.execute("SELECT target_tv FROM queue WHERE id=? AND party_id=? AND status='queued'",(qid,p['id'])).fetchone()
  if not row:raise HTTPException(404,'Queue-Eintrag nicht gefunden')
  top=c.execute("SELECT COALESCE(MAX(admin_priority),0)+1 n FROM queue WHERE party_id=? AND target_tv=? AND status='queued'",(p['id'],row['target_tv'])).fetchone()['n']
  c.execute('UPDATE queue SET admin_priority=? WHERE id=?',(top,qid))
 await cast();asyncio.create_task(prefetch_party_queue());return {'ok':True}
@app.delete('/api/admin/queue/{qid}')
async def queue_delete(qid:int,x_admin_password:str=Header(default='')):
 au(x_admin_password);p=party()
 with conn() as c:
  n=c.execute("DELETE FROM queue WHERE id=? AND party_id=? AND status='queued'",(qid,p['id'])).rowcount
 if not n:raise HTTPException(404,'Queue-Eintrag nicht gefunden oder bereits gestartet')
 await cast();return {'ok':True}
@app.patch('/api/admin/party')
async def patch(b:PartyPatch,x_admin_password:str=Header(default='')):
 au(x_admin_password);p=party();d=b.model_dump(exclude_none=True)
 ids=d.get('allowed_devices',allow(p));lead=d.get('default_tv',p['default_tv']);sync=d.get('sync_mode',bool(p.get('sync_mode')));validate_sync_config(sync,ids,lead)
 if 'allowed_devices'in d:d['allowed_devices']=','.join(d['allowed_devices'])
 with conn() as c:
  for k,v in d.items():c.execute(f'UPDATE parties SET {k}=? WHERE id=?',(int(v) if isinstance(v,bool) else v,p['id']))
 await cast();return {'ok':True}

def close_party(c,p):
 if not p:return
 c.execute("UPDATE queue SET status='played',finished_at=COALESCE(finished_at,CURRENT_TIMESTAMP) WHERE party_id=? AND status='playing'",(p['id'],))
 c.execute("UPDATE queue SET status='cancelled',finished_at=COALESCE(finished_at,CURRENT_TIMESTAMP) WHERE party_id=? AND status='queued'",(p['id'],))
 c.execute("UPDATE parties SET active=0,queue_locked=1,ended_at=COALESCE(ended_at,CURRENT_TIMESTAMP) WHERE id=?",(p['id'],))

@app.get('/api/admin/parties')
async def party_archive(x_admin_password:str=Header(default='')):
 au(x_admin_password)
 with conn() as c:return [dict(r) for r in c.execute("""
 SELECT p.id,p.name,p.active,p.started_at,p.ended_at,
  COUNT(CASE WHEN q.status IN ('played','skipped') THEN 1 END) played_total,
  COALESCE(SUM(CASE WHEN q.source='request' AND q.status IN ('played','skipped') THEN 1 ELSE 0 END),0) request_total,
  COALESCE(SUM(CASE WHEN q.status IN ('played','skipped') THEN q.votes ELSE 0 END),0) votes_total,
  (SELECT requested_by FROM queue qr WHERE qr.party_id=p.id AND qr.source='request' AND qr.status IN ('played','skipped') GROUP BY requested_by ORDER BY COUNT(*) DESC,requested_by LIMIT 1) top_requester,
  (SELECT COUNT(*) FROM queue qr WHERE qr.party_id=p.id AND qr.source='request' AND qr.status IN ('played','skipped') AND qr.requested_by=(SELECT requested_by FROM queue qrr WHERE qrr.party_id=p.id AND qrr.source='request' AND qrr.status IN ('played','skipped') GROUP BY requested_by ORDER BY COUNT(*) DESC,requested_by LIMIT 1)) top_requester_count,
  (SELECT channel FROM queue qa WHERE qa.party_id=p.id AND qa.status IN ('played','skipped') AND COALESCE(qa.channel,'')<>'' GROUP BY channel ORDER BY COUNT(*) DESC,channel LIMIT 1) top_artist,
  (SELECT COUNT(*) FROM queue qa WHERE qa.party_id=p.id AND qa.status IN ('played','skipped') AND qa.channel=(SELECT channel FROM queue qaa WHERE qaa.party_id=p.id AND qaa.status IN ('played','skipped') AND COALESCE(qaa.channel,'')<>'' GROUP BY channel ORDER BY COUNT(*) DESC,channel LIMIT 1)) top_artist_count,
  (SELECT title FROM queue qv WHERE qv.party_id=p.id AND qv.status IN ('played','skipped') ORDER BY votes DESC,title LIMIT 1) top_voted_title,
  COALESCE((SELECT votes FROM queue qv WHERE qv.party_id=p.id AND qv.status IN ('played','skipped') ORDER BY votes DESC,title LIMIT 1),0) top_voted_votes,
  (SELECT title FROM queue qh WHERE qh.party_id=p.id AND qh.status IN ('played','skipped') ORDER BY (SELECT COUNT(*) FROM hype_votes hv WHERE hv.queue_id=qh.id) DESC,title LIMIT 1) top_hype_title,
  COALESCE((SELECT COUNT(*) FROM hype_votes hv WHERE hv.queue_id=(SELECT id FROM queue qh WHERE qh.party_id=p.id AND qh.status IN ('played','skipped') ORDER BY (SELECT COUNT(*) FROM hype_votes hv2 WHERE hv2.queue_id=qh.id) DESC,title LIMIT 1)),0) top_hype_votes
 FROM parties p LEFT JOIN queue q ON q.party_id=p.id
 GROUP BY p.id ORDER BY p.started_at DESC,p.id DESC
 """)]

@app.delete('/api/admin/parties/{pid}')
async def party_delete(pid:int,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 with conn() as c:
  p=c.execute('SELECT id,name,active FROM parties WHERE id=?',(pid,)).fetchone()
  if not p:raise HTTPException(404,'Party nicht gefunden')
  if p['active']:raise HTTPException(409,'Die aktive Party kann nicht gelöscht werden')
  qids=[r['id'] for r in c.execute('SELECT id FROM queue WHERE party_id=?',(pid,))]
  if qids:
   ph=','.join('?' for _ in qids);c.execute(f'DELETE FROM votes WHERE queue_id IN ({ph})',qids);c.execute(f'DELETE FROM hype_votes WHERE queue_id IN ({ph})',qids)
  c.execute('DELETE FROM base_play_history WHERE party_id=?',(pid,))
  c.execute('DELETE FROM queue WHERE party_id=?',(pid,))
  c.execute('DELETE FROM parties WHERE id=?',(pid,))
 return {'ok':True,'id':pid,'name':p['name']}

@app.post('/api/admin/party/close')
async def party_close(x_admin_password:str=Header(default='')):
 global party_transitioning
 async with party_transition_lock:
  party_transitioning=True
  try:
    au(x_admin_password);p=party()
    if not p:raise HTTPException(409,'Es läuft keine Party')
    await pqms_flush()
    with conn() as c:close_party(c,p)
    pb.clear();guard.clear();rest_unavailable_since.clear();sync_recovery.clear();queue_recovery_after.clear();natural_end_pending.clear()
    for item in play_pending.values():
     if item.get('task') and not item['task'].done():item['task'].cancel()
    play_pending.clear()
    for task in idle.values():
     if not task.done():task.cancel()
    idle.clear();await cast();return {'ok':True,'party_id':p['id']}
  finally:
   party_transitioning=False

@app.post('/api/admin/parties')
async def party_create(b:PartyCreate,x_admin_password:str=Header(default='')):
 global party_transitioning
 async with party_transition_lock:
  party_transitioning=True
  try:
    au(x_admin_password);name=b.name.strip()
    if not name:raise HTTPException(400,'Partyname fehlt')
    current=party()
    available_devices=devices()
    selected_default_tv=default_tv()
    if b.clone_current and not current:raise HTTPException(409,'Keine aktive Party zum Klonen vorhanden')
    if not b.clone_current:
     if b.playlist_id is None:raise HTTPException(400,'Bitte vor dem Start eine Grundplaylist waehlen')
     with conn() as c:
      if not c.execute('SELECT 1 FROM playlists WHERE id=?',(b.playlist_id,)).fetchone():
       raise HTTPException(404,'Grundplaylist nicht gefunden')
    await pqms_flush()
    with conn() as c:
     if current:close_party(c,current)
     if b.clone_current:
      values={k:current[k] for k in ('playlist_id','allowed_devices','default_tv','request_limit','repeat_window','upvote_sort','playlist_enabled','sync_mode')};values['detect_external_skip']=1
     else:
      available=available_devices
      if not available:raise HTTPException(409,'Bitte zuerst mindestens einen aktiven TV anlegen')
      allowed=b.allowed_devices or [x['id'] for x in available]
      selected_default=b.default_tv if b.default_tv in allowed else (selected_default_tv if selected_default_tv in allowed else allowed[0])
      values={'playlist_id':b.playlist_id,'allowed_devices':','.join(allowed),'default_tv':selected_default,'request_limit':settings.max_requests_per_guest if b.request_limit is None else b.request_limit,'repeat_window':settings.base_playlist_recent_exclude if b.repeat_window is None else b.repeat_window,'upvote_sort':1 if b.upvote_sort is None else int(b.upvote_sort),'detect_external_skip':1,'playlist_enabled':1 if b.playlist_enabled is None else int(b.playlist_enabled),'sync_mode':0 if b.sync_mode is None else int(b.sync_mode)}
     validate_sync_config(bool(values['sync_mode']),values['allowed_devices'].split(','),values['default_tv'])
     r=c.execute("INSERT INTO parties(name,playlist_id,allowed_devices,default_tv,request_limit,repeat_window,queue_locked,upvote_sort,detect_external_skip,playlist_enabled,sync_mode,active,started_at,ended_at) VALUES(?,?,?,?,?,?,0,?,?,?,?,?,CURRENT_TIMESTAMP,NULL)",(name,values['playlist_id'],values['allowed_devices'],values['default_tv'],values['request_limit'],values['repeat_window'],values['upvote_sort'],values['detect_external_skip'],values['playlist_enabled'],values['sync_mode'],1))
    pb.clear();guard.clear();rest_unavailable_since.clear();sync_recovery.clear();queue_recovery_after.clear();natural_end_pending.clear()
    for item in play_pending.values():
     if item.get('task') and not item['task'].done():item['task'].cancel()
    play_pending.clear()
    for task in idle.values():
     if not task.done():task.cancel()
    idle.clear();await cast();return {'ok':True,'id':r.lastrowid}
  finally:
   party_transitioning=False

async def enforce_partyqueue_video(tv,p,live_video,reason='foreign_live_video'):
 expected=playing_item(tv)
 if not expected:return False
 pending=play_pending.pop(tv,None)
 if pending and pending.get('task') and not pending['task'].done():pending['task'].cancel()
 debug_event('LIVE_VIDEO_REJECTED',tv,live_video_id=live_video,expected_video_id=expected['video_id'],reason=reason);arm_start_guard(tv,'partyqueue_enforce');ok=await send_play_command_to_tv(expected,tv,1)
 if ok:debug_event('PARTYQUEUE_ENFORCED',tv,queue_id=expected['id'],video_id=expected['video_id']);queue_recovery_after[tv]=time.monotonic()+6;asyncio.create_task(prefetch_party_queue());await cast();return True
 debug_event('PARTYQUEUE_ENFORCE_FAILED',tv,queue_id=expected['id'],video_id=expected['video_id']);return False

async def reconcile_live_state(tv,p,live_video,title,duration):
 key=(tv,live_video);count=live_mismatch.get(key,0)+1
 for old_key in [k for k in live_mismatch if k[0]==tv and k!=key]:live_mismatch.pop(old_key,None)
 live_mismatch[key]=count
 if count<2:return False
 with conn() as c:
  current=c.execute("SELECT * FROM queue WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],tv)).fetchone();queued=c.execute("SELECT * FROM queue WHERE party_id=? AND target_tv=? AND status='queued' AND video_id=? ORDER BY admin_priority DESC,position,id LIMIT 1",(p['id'],tv,live_video)).fetchone()
 if queued:
  old_pos=float((pb.get(tv) or {}).get('media_position') or 0);total=float(current['duration_seconds'] or 0) if current else 0;end_marker=natural_end_pending.get(tv);known_end=bool(current and end_marker and end_marker.get('queue_id')==current['id'] and end_marker.get('video_id')==current['video_id']);near_end=bool(total and old_pos>=max(0,total-settings.prestart_seconds));result='played' if known_end or near_end else 'skipped';reason='natural_end_transition' if known_end else ('video_changed_after_end' if near_end else 'video_changed');debug_event('PLANNED_VIDEO_ADOPTED',tv,old_queue_id=current['id'] if current else None,new_queue_id=queued['id'],video_id=live_video,result_status=result,natural_end_pending=known_end);live_mismatch.pop(key,None);await finish_and_adopt(tv,live_video,result,reason);queue_recovery_after.pop(tv,None);return True
 live_mismatch.pop(key,None);await enforce_partyqueue_video(tv,p,live_video);return True


async def process_progress(b:Progress,source='home_assistant'):
 p=party();tv=tvok(b.target_tv,p);now=time.monotonic();old=pb.get(tv,{});old_state=old.get('state');old_pos=float(old.get('media_position',0) or 0);old_video_id=old.get('video_id') or '';new_video_id=(b.video_id or '').strip();new_pos=max(0,b.media_position);guard_remaining=max(0,guard.get(tv,0)-now)
 pb[tv]={'state':b.state,'media_position':new_pos,'app_id':b.app_id,'received':now,'source':source,'video_id':new_video_id,'title':b.title or '','duration':max(0,float(b.duration_seconds or 0)),'is_loading':bool(b.is_loading)}
 if p.get('sync_mode') and tv!=p['default_tv']:debug_event('SYNC_FOLLOWER_PROGRESS',tv,lead=p['default_tv'],state=b.state,position=round(new_pos,3),video_id=new_video_id,drift=round(new_pos-float(pb.get(p['default_tv'],{}).get('media_position',new_pos) or new_pos),3));await cast();return {'ok':True,'follower':True}
 pending=play_pending.get(tv)
 if pending and b.state in ('playing','buffering') and b.app_id=='smarttube_rest':
  expected=pending.get('video_id') or '';matching=not expected or expected==new_video_id
  if matching and new_pos<=settings.play_confirm_max_position:
   play_pending.pop(tv,None)
   if pending.get('task') and not pending['task'].done():pending['task'].cancel()
   debug_event('PLAY_CONFIRMED',tv,queue_id=pending['queue_id'],video_id=expected,live_video_id=new_video_id,position=round(new_pos,3),latency=round(now-pending['requested'],3),state=b.state);asyncio.create_task(prefetch_party_queue())
  elif not matching:debug_event('PLAY_CONFIRM_REJECTED',tv,queue_id=pending['queue_id'],reason='video_id_mismatch',expected_video_id=expected,live_video_id=new_video_id,state=b.state)
 with conn() as c:r=c.execute("SELECT * FROM queue WHERE party_id=? AND target_tv=? AND status='playing'",(p['id'],tv)).fetchone()
 if pending and b.state=='idle':
  pending_age=now-float(pending.get('requested') or now)
  if pending_age>=max(15.0,settings.play_confirm_timeout+settings.play_retry_timeout):
   stale=play_pending.pop(tv,None)
   if stale and stale.get('task') and stale['task'] is not asyncio.current_task() and not stale['task'].done():stale['task'].cancel()
   debug_event('PLAY_PENDING_EXPIRED',tv,queue_id=pending.get('queue_id'),expected_video_id=pending.get('video_id'),age_seconds=round(pending_age,2));arm_start_guard(tv,'pending_expired');await cast();return {'ok':True,'play_pending_expired':True}
  task=idle.pop(tv,None)
  if task and not task.done():task.cancel()
  debug_event('PLAY_PENDING_IDLE',tv,queue_id=pending.get('queue_id'),expected_video_id=pending.get('video_id'),reason='wait_for_watchdog_recovery');await cast();return {'ok':True,'play_pending':True}
 duration=float(r['duration_seconds'] or 0) if r else 0;end_threshold=max(0,duration-settings.prestart_seconds) if duration else None;valid_app=b.app_id=='smarttube_rest';active_state=b.state in ('playing','buffering');guard_ok=now>=guard.get(tv,0)
 changed=bool(r and guard_ok and old_video_id and new_video_id and old_video_id!=new_video_id);expected_change=bool(changed and old_video_id==r['video_id']);near_end=bool(expected_change and end_threshold is not None and old_pos>=end_threshold)
 end_match=bool(r and valid_app and active_state and duration and (duration-new_pos)<=max(.25,settings.prestart_seconds));reset_match=bool(r and valid_app and active_state and guard_ok and old_pos>=settings.external_skip_min_previous and new_pos<=settings.external_skip_max_new and new_pos+1<old_pos);idle_end=bool(r and b.state=='idle' and end_threshold is not None and old_pos>=end_threshold);idle_skip=bool(r and b.state=='idle' and guard_ok and old_pos>=settings.external_skip_min_previous and not idle_end)
 debug_event('PROGRESS',tv,source=source,state=b.state,old_state=old_state,position=round(new_pos,3),old_position=round(old_pos,3),app_id=b.app_id,expected_app='smarttube_rest',live_video_id=new_video_id,old_live_video_id=old_video_id,skip_enabled=True,guard_remaining=round(guard_remaining,3),queue_id=r['id'] if r else None,video_id=r['video_id'] if r else None,title=r['title'] if r else None,duration=r['duration_seconds'] if r else None)
 if r and new_video_id and new_video_id!=r['video_id'] and active_state:
  reconciled=await reconcile_live_state(tv,p,new_video_id,b.title,b.duration_seconds)
  if reconciled:return {'ok':True,'reconciled':True}
  debug_event('VIDEO_CHANGE_PENDING',tv,live_video_id=new_video_id,expected_video_id=r['video_id'],samples=live_mismatch.get((tv,new_video_id),0));await cast();return {'ok':True,'reconcile_pending':True}
 for mismatch_key in [k for k in live_mismatch if k[0]==tv]:live_mismatch.pop(mismatch_key,None)
 if r and valid_app and active_state:
  if end_match:
   if tv not in end_pending or end_pending[tv].done():natural_end_pending[tv]={'queue_id':r['id'],'video_id':r['video_id'],'detected_at':now};debug_event('END_DETECTED',tv,position=round(new_pos,3),duration=r['duration_seconds'],state=b.state,method='wait_for_smarttube_queue');end_pending[tv]=asyncio.create_task(natural_end_wait(tv,r['id'],r['video_id']))
   return {'ok':True,'waiting_for_queue_transition':True}
  if reset_match:debug_event('EXTERNAL_SKIP_DETECTED',tv,old_position=round(old_pos,3),new_position=round(new_pos,3),method='position_reset');await done(tv,'skipped','position_reset');return {'ok':True}
 elif r and b.state=='idle' and idle_end:await done(tv,'played','idle_after_end');return {'ok':True}
 elif r and b.state=='idle' and idle_skip:await done(tv,'skipped','idle_before_end');return {'ok':True}
 if b.state=='idle' and guard_ok:
  async def f():
   await asyncio.sleep(settings.idle_fallback_delay)
   if tv in play_pending:return
   if pb.get(tv,{}).get('state')=='idle' and time.monotonic()>=guard.get(tv,0):await done(tv,'played','idle_fallback')
  if tv in idle and not idle[tv].done():idle[tv].cancel()
  idle[tv]=asyncio.create_task(f())
 await cast();return {'ok':True}

@app.post('/api/playback/progress')
async def progress(b:Progress,x_admin_password:str=Header(default='')):raise HTTPException(410,'V4 ist REST-only')
async def collect_smarttube_queues():
  queues = {} 
  for tv in devices():
    if tv['id']=='pqms':continue
    try:q=await rest_queue_state(tv);queues[tv['id']]={'name': tv['name'],'raw_queue_response': q,'currentVideoId': q.get('currentVideoId'),'currentTitle': q.get('currentTitle'),'currentIndex': q.get('currentIndex'),'items': q.get('items', [])}
    except Exception as e:queues[tv['id']]={'name': tv['name'],'error':repr(e)}
  return queues
@app.get('/api/admin/playback-debug')
async def playback_debug(limit:int=200,tv:Optional[str]=None,full:bool=False,x_admin_password:str=Header(default='')):
 au(x_admin_password);limit=max(1,min(limit,500));events=list(diag)
 if tv:events=[x for x in events if x.get('tv')==tv]
 if not full:events=[x for x in events if x.get('kind') not in {'PROGRESS','QUEUE_WINDOW_READY','SYNC_FOLLOWER_PROGRESS'}]
 return {'version':'4.7.11','generated_at':datetime.now(ZoneInfo(settings.tz)).isoformat(timespec='seconds'),'devices':current_diag(),'smarttube_queues':await collect_smarttube_queues(),'events':events[-limit:]}

@app.delete('/api/admin/playback-debug')
async def playback_debug_clear(x_admin_password:str=Header(default='')):
 au(x_admin_password);diag.clear();debug_event('DEBUG_CLEARED');return {'ok':True}
def pname(c,name,exclude=None):
 q='SELECT 1 FROM playlists WHERE lower(name)=lower(?)'+(' AND id<>?' if exclude else'');return c.execute(q,(name,exclude) if exclude else(name,)).fetchone()
@app.post('/api/admin/playlists')
async def plnew(b:PlaylistCreate,x_admin_password:str=Header(default='')):
 au(x_admin_password);n=b.name.strip()
 with conn() as c:
  if not n:raise HTTPException(400,'Playlistname fehlt')
  if pname(c,n):raise HTTPException(409,'Playlistname existiert bereits')
  r=c.execute('INSERT INTO playlists(name) VALUES(?)',(n,))
 await cast();return {'id':r.lastrowid}
@app.get('/api/admin/playlists/{pid}/items')
async def plitems(pid:int,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 with conn() as c:return [dict(r) for r in c.execute('SELECT * FROM playlist_items WHERE playlist_id=? ORDER BY position,id',(pid,))]
@app.patch('/api/admin/playlists/{pid}')
async def plrename(pid:int,b:PlaylistRename,x_admin_password:str=Header(default='')):
 au(x_admin_password);n=b.name.strip()
 with conn() as c:
  if pname(c,n,pid):raise HTTPException(409,'Playlistname existiert bereits')
  c.execute('UPDATE playlists SET name=? WHERE id=?',(n,pid))
 await cast();return {'ok':True}
@app.post('/api/admin/playlists/{pid}/clone')
async def plclone(pid:int,b:PlaylistClone,x_admin_password:str=Header(default='')):
 au(x_admin_password);n=b.name.strip()
 with conn() as c:
  if pname(c,n):raise HTTPException(409,'Playlistname existiert bereits')
  r=c.execute('INSERT INTO playlists(name) VALUES(?)',(n,));nid=r.lastrowid;c.execute("INSERT INTO playlist_items(playlist_id,video_id,title,channel,thumbnail,duration_seconds,enabled,position,added_from) SELECT ?,video_id,title,channel,thumbnail,duration_seconds,enabled,position,'clone' FROM playlist_items WHERE playlist_id=?",(nid,pid))
 await cast();return {'id':nid}
@app.delete('/api/admin/playlists/{pid}')
async def pldel(pid:int,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 with conn() as c:
  if c.execute('SELECT 1 FROM parties WHERE playlist_id=?',(pid,)).fetchone():raise HTTPException(409,'Playlist ist noch einer Party zugeordnet')
  c.execute('DELETE FROM playlists WHERE id=?',(pid,))
 await cast();return {'ok':True}
@app.post('/api/admin/playlists/item')
async def pladd(b:PlaylistAdd,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 if b.history_id:
  with conn() as c:r=c.execute('SELECT * FROM queue WHERE id=?',(b.history_id,)).fetchone()
  d=dict(r);src='history'
 else:d=await metadata(b.video_id,b.url);src='manual'
 with conn() as c:pos=c.execute('SELECT COALESCE(MAX(position),0)+1 n FROM playlist_items WHERE playlist_id=?',(b.playlist_id,)).fetchone()['n'];c.execute('INSERT OR IGNORE INTO playlist_items(playlist_id,video_id,title,channel,thumbnail,duration_seconds,position,added_from) VALUES(?,?,?,?,?,?,?,?)',(b.playlist_id,d['video_id'],d['title'],d['channel'],d['thumbnail'],d['duration_seconds'],pos,src))
 await cast();return {'ok':True}
@app.post('/api/admin/playlists/import')
async def plimport(b:PlaylistImport,x_admin_password:str=Header(default='')):
 au(x_admin_password);a=await playlist(b.playlist);n=0
 with conn() as c:
  pos=c.execute('SELECT COALESCE(MAX(position),0) n FROM playlist_items WHERE playlist_id=?',(b.playlist_id,)).fetchone()['n']
  for d in a:
   pos+=1;n+=c.execute("INSERT OR IGNORE INTO playlist_items(playlist_id,video_id,title,channel,thumbnail,duration_seconds,position,added_from) VALUES(?,?,?,?,?,?,?,'youtube_playlist')",(b.playlist_id,d['video_id'],d['title'],d['channel'],d['thumbnail'],d['duration_seconds'],pos)).rowcount
 await cast();return {'found':len(a),'added':n}
@app.delete('/api/admin/playlists/item/{iid}')
async def pldelitem(iid:int,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 with conn() as c:c.execute('DELETE FROM playlist_items WHERE id=?',(iid,))
 await cast();return {'ok':True}
@app.post('/api/admin/playlists/reorder')
async def playlist_reorder(b:PlaylistReorder,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 with conn() as c:
  valid={r['id'] for r in c.execute('SELECT id FROM playlist_items WHERE playlist_id=?',(b.playlist_id,))}
  if set(b.ids)!=valid or len(b.ids)!=len(valid):raise HTTPException(409,'Playlist hat sich geändert. Bitte Ansicht neu laden.')
  for position,item_id in enumerate(b.ids,1):c.execute('UPDATE playlist_items SET position=? WHERE id=? AND playlist_id=?',(position,item_id,b.playlist_id))
 await cast();return {'ok':True}
@app.post('/api/admin/playlists/bulk')
async def playlist_bulk(b:PlaylistBulk,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 if b.mode not in ('copy','move'):raise HTTPException(400,'Modus muss copy oder move sein')
 if b.source_playlist_id==b.target_playlist_id:raise HTTPException(400,'Quell- und Zielplaylist müssen unterschiedlich sein')
 if not b.item_ids:raise HTTPException(400,'Keine Titel ausgewählt')
 copied=0;skipped=0
 with conn() as c:
  if not c.execute('SELECT 1 FROM playlists WHERE id=?',(b.target_playlist_id,)).fetchone():raise HTTPException(404,'Zielplaylist nicht gefunden')
  ph=','.join('?' for _ in b.item_ids)
  rows=[dict(r) for r in c.execute(f'SELECT * FROM playlist_items WHERE playlist_id=? AND id IN ({ph})',(b.source_playlist_id,*b.item_ids))]
  if len(rows)!=len(set(b.item_ids)):raise HTTPException(409,'Mindestens ein ausgewählter Titel wurde zwischenzeitlich geändert')
  pos=c.execute('SELECT COALESCE(MAX(position),0) n FROM playlist_items WHERE playlist_id=?',(b.target_playlist_id,)).fetchone()['n']
  for row in sorted(rows,key=lambda x:(x['position'],x['id'])):
   pos+=1
   inserted=c.execute("INSERT OR IGNORE INTO playlist_items(playlist_id,video_id,title,channel,thumbnail,duration_seconds,enabled,position,added_from) VALUES(?,?,?,?,?,?,?,?,?)",(b.target_playlist_id,row['video_id'],row['title'],row['channel'],row['thumbnail'],row['duration_seconds'],row['enabled'],pos,'copy' if b.mode=='copy' else 'move')).rowcount
   copied+=inserted;skipped+=0 if inserted else 1
  if b.mode=='move':c.execute(f'DELETE FROM playlist_items WHERE playlist_id=? AND id IN ({ph})',(b.source_playlist_id,*b.item_ids))
  for playlist_id in {b.source_playlist_id,b.target_playlist_id}:
   ids=[r['id'] for r in c.execute('SELECT id FROM playlist_items WHERE playlist_id=? ORDER BY position,id',(playlist_id,))]
   for position,item_id in enumerate(ids,1):c.execute('UPDATE playlist_items SET position=? WHERE id=?',(position,item_id))
 await cast();return {'ok':True,'copied':copied,'skipped':skipped,'mode':b.mode}
@app.patch('/api/admin/playlists/item/{iid}')
async def playlist_item_patch(iid:int,b:PlaylistItemPatch,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 with conn() as c:
  if not c.execute('UPDATE playlist_items SET enabled=? WHERE id=?',(int(b.enabled),iid)).rowcount:raise HTTPException(404,'Playlist-Titel nicht gefunden')
 await cast();return {'ok':True}
@app.websocket('/ws')
async def ws(w:WebSocket):
 await w.accept();clients.add(w);await w.send_json(await state())
 try:
  while True:await w.receive_text()
 except WebSocketDisconnect:clients.discard(w)

@app.get('/api/admin/stats')
async def stats(x_admin_password:str=Header(default='')):
 au(x_admin_password)
 with conn() as c:return [dict(r) for r in c.execute("SELECT video_id,title,COUNT(*) played_total,SUM(CASE WHEN source='request' THEN 1 ELSE 0 END) requested_total,SUM(CASE WHEN status='skipped' THEN 1 ELSE 0 END) skipped_total,SUM(votes) votes_total FROM queue WHERE status IN ('played','skipped') GROUP BY video_id,title ORDER BY played_total DESC LIMIT 100")]
def local_time(value):
 if not value:return None
 try:
  d=datetime.fromisoformat(str(value).replace(' ','T'))
  if d.tzinfo is None:d=d.replace(tzinfo=timezone.utc)
  return d.astimezone(ZoneInfo(settings.tz))
 except:return None

def duration_text(seconds):
 seconds=max(0,int(seconds or 0));h,rest=divmod(seconds,3600);m=rest//60
 return f'{h} Stunden {m} Minuten' if h else f'{m} Minuten'

def recap_html(p,rows):
 safe=lambda x:html.escape(str(x or''))
 start=next((local_time(r.get('started_at') or r.get('created_at')) for r in rows if local_time(r.get('started_at') or r.get('created_at'))),local_time(p.get('started_at')))
 end=local_time(p.get('ended_at')) or next((local_time(r.get('finished_at')) for r in reversed(rows) if r.get('finished_at')),None) or datetime.now(ZoneInfo(settings.tz))
 seconds=max(0,(end-start).total_seconds()) if start else 0
 played=[r for r in rows if r['status']=='played'];skipped=[r for r in rows if r['status']=='skipped'];requests=[r for r in rows if r['source']=='request'];bases=[r for r in rows if r['source']=='base']
 requesters={};artists={}
 for r in requests:
  n=(r.get('requested_by') or 'Gast').strip() or 'Gast';requesters[n]=requesters.get(n,0)+1
 for r in rows:
  n=(r.get('channel') or 'Unbekannt').strip() or 'Unbekannt';artists[n]=artists.get(n,0)+1
 top_req=max(requesters.items(),key=lambda x:(x[1],x[0])) if requesters else ('–',0);top_artist=max(artists.items(),key=lambda x:(x[1],x[0])) if artists else ('–',0);top_vote=max(rows,key=lambda r:(r.get('votes') or 0,r.get('title') or''),default=None);votes=sum(int(r.get('votes') or 0) for r in rows);hypes=sum(int(r.get('hypes') or 0) for r in rows);top_hype=max(rows,key=lambda r:(r.get('hypes') or 0,r.get('title') or''),default=None)
 date=(start or local_time(p.get('started_at')));date_text=date.strftime('%d.%m.%Y') if date else 'ohne Datum';start_text=start.strftime('%H:%M Uhr') if start else 'unbekannter Uhrzeit'
 cards=[('🎵','Titel gespielt',len(played)),('🎤','Wünsche',len(requests)),('👍','Upvotes',votes),('👥','Wunschgeber',len(requesters)),('⏱️','Partydauer',duration_text(seconds)),('⏭️','Übersprungen',len(skipped)),('🔥','Hypes',hypes)]
 cards_html=''.join(f'<div class="stat"><span>{i}</span><strong>{safe(v)}</strong><small>{safe(n)}</small></div>' for i,n,v in cards)
 records=f'<div class="records"><div><span>🏆 Meiste Wünsche</span><strong>{safe(top_req[0])}</strong><small>{top_req[1]} Wünsche</small></div><div><span>🔥 Meiste Upvotes</span><strong>{safe(top_vote["title"]) if top_vote else "–"}</strong><small>{int(top_vote.get("votes") or 0) if top_vote else 0} Votes</small></div><div><span>🎸 Top-Künstler/Kanal</span><strong>{safe(top_artist[0])}</strong><small>{top_artist[1]} Titel</small></div><div><span>🔥 Hype des Abends</span><strong>{safe(top_hype['title']) if top_hype else '–'}</strong><small>{int(top_hype.get('hypes') or 0) if top_hype else 0} Hypes</small></div><div><span>📻 Musikmix</span><strong>{len(requests)} Wünsche / {len(bases)} Basis</strong><small>{len(rows)} Titel insgesamt</small></div></div>'
 tracks=[]
 for i,r in enumerate(rows,1):
  d=local_time(r.get('started_at') or r.get('created_at'));clock=d.strftime('%H:%M') if d else '–';source='Wunsch' if r['source']=='request' else 'Grundplaylist';status='übersprungen' if r['status']=='skipped' else 'gespielt';who=r.get('requested_by') if r['source']=='request' else 'Grundplaylist'
  tracks.append(f'<article class="track"><div class="number">{i}</div><div class="time">{clock}</div><img src="{safe(r.get("thumbnail"))}" alt=""><div><h3>{safe(r["title"])}</h3><p>{safe(r.get("channel"))}</p><div class="meta"><span>👤 {safe(who)}</span><span>👍 {int(r.get("votes") or 0)}</span><span>🎶 {source}</span><span>🔥 {int(r.get('hypes') or 0)}</span><span>{status}</span></div></div><a href="https://www.youtube.com/watch?v={safe(r["video_id"])}" target="_blank" rel="noopener">YouTube ↗</a></article>')
 ranking=''.join(f'<li><span>{safe(n)}</span><strong>{v}</strong></li>' for n,v in sorted(requesters.items(),key=lambda x:(-x[1],x[0]))[:10]) or '<li><span>Keine Wünsche</span><strong>0</strong></li>'
 return f"""<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{safe(p['name'])} – Party Recap</title><style>:root{{--card:#141b2d;--line:#283653;--text:#f8fafc;--muted:#9ca9bf;--blue:#38bdf8}}*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(circle at top,#18264a,#090d18 38%);color:var(--text);font-family:system-ui}}main{{max-width:980px;margin:auto;padding:32px 18px 70px}}.hero{{text-align:center;padding:42px 22px;background:linear-gradient(135deg,#172554dd,#3b0764cc);border:1px solid #4c5c88;border-radius:28px}}h1{{font-size:clamp(38px,7vw,72px);margin:8px 0}}.hero p{{line-height:1.65;font-size:19px}}.stats{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:20px 0}}.stat,.records>div,.panel{{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:18px}}.stat strong,.stat small,.records span,.records strong,.records small{{display:block}}.stat strong{{font-size:25px;margin:7px 0}}small,p{{color:var(--muted)}}.records{{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}}.panel{{margin-top:20px}}.track{{display:grid;grid-template-columns:34px 48px 72px 1fr auto;gap:10px;align-items:center;padding:13px 0;border-top:1px solid var(--line)}}.track img{{width:72px;aspect-ratio:16/9;object-fit:cover;border-radius:9px}}.track h3,.track p{{margin:0}}.number,.time,a{{color:var(--blue);font-weight:700}}.meta{{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;font-size:12px}}.meta span{{background:#1f2937;padding:4px 8px;border-radius:99px}}.ranking{{list-style:none;padding:0}}.ranking li{{display:flex;justify-content:space-between;padding:10px;border-top:1px solid var(--line)}}footer{{text-align:center;color:var(--muted);margin-top:34px}}@media(max-width:700px){{.stats{{grid-template-columns:repeat(2,1fr)}}.records{{grid-template-columns:1fr}}.track{{grid-template-columns:30px 42px 1fr}}.track img{{display:none}}.track>a{{grid-column:3}}}}@media print{{body{{background:white;color:#111}}.hero,.stat,.records>div,.panel{{background:white;color:#111}}}}</style></head><body><main><header class="hero"><div style="font-size:52px">🎉</div><h1>{safe(p['name'])}</h1><p>Hier ist die Playlist unserer <strong>{safe(p['name'])}</strong> vom <strong>{date_text}</strong>.<br>Losgelegt haben wir um <strong>{start_text}</strong> und <strong>{duration_text(seconds)}</strong> durchgehalten.<br>Danke für den schönen Abend! 🍻🎵</p></header><div class="stats">{cards_html}</div>{records}<section class="panel"><h2>🏅 Wunschgeber-Ranking</h2><ol class="ranking">{ranking}</ol></section><section class="panel"><h2>🎶 Unsere Playlist</h2>{''.join(tracks) if tracks else '<p>Keine gespielten Titel vorhanden.</p>'}</section><footer>Erstellt mit SmartTube PartyQueue · Party Recap V4.7.0</footer></main></body></html>"""

def recap_pdf(p,rows):
 out=io.BytesIO();doc=SimpleDocTemplate(out,pagesize=A4,rightMargin=16*mm,leftMargin=16*mm,topMargin=15*mm,bottomMargin=15*mm,title=f"{p['name']} - Party Recap",author='SmartTube PartyQueue')
 styles=getSampleStyleSheet();styles.add(ParagraphStyle(name='RecapTitle',parent=styles['Title'],fontName='Helvetica-Bold',fontSize=24,leading=29,textColor=colors.HexColor('#172554'),alignment=TA_CENTER,spaceAfter=8));styles.add(ParagraphStyle(name='Intro',parent=styles['BodyText'],fontSize=11,leading=16,alignment=TA_CENTER,spaceAfter=12));styles.add(ParagraphStyle(name='Small',parent=styles['BodyText'],fontSize=8,leading=10));styles.add(ParagraphStyle(name='Song',parent=styles['BodyText'],fontSize=9,leading=11));styles.add(ParagraphStyle(name='Section',parent=styles['Heading2'],fontSize=15,leading=18,textColor=colors.HexColor('#172554'),spaceBefore=10,spaceAfter=7))
 start=next((local_time(r.get('started_at') or r.get('created_at')) for r in rows if local_time(r.get('started_at') or r.get('created_at'))),local_time(p.get('started_at')));end=local_time(p.get('ended_at')) or next((local_time(r.get('finished_at')) for r in reversed(rows) if r.get('finished_at')),None) or datetime.now(ZoneInfo(settings.tz));seconds=max(0,(end-start).total_seconds()) if start else 0
 requests=[r for r in rows if r['source']=='request'];played=[r for r in rows if r['status']=='played'];skipped=[r for r in rows if r['status']=='skipped'];requesters={};artists={}
 for r in requests:
  n=(r.get('requested_by') or 'Gast').strip() or 'Gast';requesters[n]=requesters.get(n,0)+1
 for r in rows:
  n=(r.get('channel') or 'Unbekannt').strip() or 'Unbekannt';artists[n]=artists.get(n,0)+1
 top_req=max(requesters.items(),key=lambda x:(x[1],x[0])) if requesters else ('-',0);top_artist=max(artists.items(),key=lambda x:(x[1],x[0])) if artists else ('-',0);top_vote=max(rows,key=lambda r:(r.get('votes') or 0,r.get('title') or''),default=None);votes=sum(int(r.get('votes') or 0) for r in rows);hypes=sum(int(r.get('hypes') or 0) for r in rows);top_hype=max(rows,key=lambda r:(r.get('hypes') or 0,r.get('title') or''),default=None);date_text=start.strftime('%d.%m.%Y') if start else 'ohne Datum';start_text=start.strftime('%H:%M Uhr') if start else 'unbekannter Uhrzeit'
 story=[Paragraph(xml_escape(p['name']),styles['RecapTitle']),Paragraph(f"Hier ist die Playlist unserer <b>{xml_escape(p['name'])}</b> vom <b>{date_text}</b>.<br/>Losgelegt haben wir um <b>{start_text}</b> und <b>{duration_text(seconds)}</b> durchgehalten.<br/>Danke fuer den schoenen Abend!",styles['Intro'])]
 stats=[['Titel gespielt',str(len(played)),'Wuensche',str(len(requests))],['Upvotes',str(votes),'Wunschgeber',str(len(requesters))],['Partydauer',duration_text(seconds),'Hypes',str(hypes)]];t=Table(stats,colWidths=[36*mm,25*mm,36*mm,35*mm],hAlign='CENTER');t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#eef2ff')),('TEXTCOLOR',(0,0),(-1,-1),colors.HexColor('#172554')),('FONTNAME',(0,0),(-1,-1),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),9),('GRID',(0,0),(-1,-1),0.4,colors.HexColor('#cbd5e1')),('BOX',(0,0),(-1,-1),0.8,colors.HexColor('#64748b')),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('ALIGN',(1,0),(1,-1),'CENTER'),('ALIGN',(3,0),(3,-1),'CENTER'),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]));story.extend([t,Spacer(1,5*mm),Paragraph('Rekorde',styles['Section'])])
 record_data=[['Meiste Wuensche',f'{top_req[0]} ({top_req[1]})'],['Meiste Upvotes',f"{top_vote['title']} ({int(top_vote.get('votes') or 0)})" if top_vote else '-'],['Top-Kuenstler/Kanal',f'{top_artist[0]} ({top_artist[1]})'],['Hype des Abends',f"{top_hype['title']} ({int(top_hype.get('hypes') or 0)})" if top_hype else '-']];rt=Table(record_data,colWidths=[48*mm,112*mm]);rt.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),colors.HexColor('#172554')),('TEXTCOLOR',(0,0),(0,-1),colors.white),('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),0.4,colors.HexColor('#cbd5e1')),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]));story.extend([rt,Spacer(1,4*mm),Paragraph('Wunschgeber-Ranking',styles['Section'])])
 rank=[['#','Name','Wuensche']]+[[str(i),xml_escape(n),str(v)] for i,(n,v) in enumerate(sorted(requesters.items(),key=lambda x:(-x[1],x[0]))[:10],1)];rankt=Table(rank,colWidths=[12*mm,120*mm,28*mm],repeatRows=1);rankt.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#2563eb')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),0.35,colors.HexColor('#cbd5e1')),('ALIGN',(0,0),(0,-1),'CENTER'),('ALIGN',(2,0),(2,-1),'CENTER'),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]));story.extend([rankt,PageBreak(),Paragraph('Unsere Playlist',styles['Section'])])
 tracks=[['#','Zeit','Titel / Kanal','Wunschgeber','Votes']]
 for i,r in enumerate(rows,1):
  d=local_time(r.get('started_at') or r.get('created_at'));clock=d.strftime('%H:%M') if d else '-';who=r.get('requested_by') if r['source']=='request' else 'Grundplaylist';status='uebersprungen' if r['status']=='skipped' else 'gespielt';tracks.append([str(i),clock,Paragraph(f"<b>{xml_escape(r['title'])}</b><br/><font color='#64748b'>{xml_escape(r.get('channel') or '')} - {status} - Hype {int(r.get('hypes') or 0)}</font>",styles['Song']),Paragraph(xml_escape(who or ''),styles['Small']),str(int(r.get('votes') or 0))])
 tt=Table(tracks,colWidths=[10*mm,16*mm,81*mm,37*mm,16*mm],repeatRows=1);tt.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#172554')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,0),8),('GRID',(0,0),(-1,-1),0.3,colors.HexColor('#cbd5e1')),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('ALIGN',(0,0),(1,-1),'CENTER'),('ALIGN',(4,0),(4,-1),'CENTER'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f8fafc')]),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]));story.append(tt)
 def footer(canvas,doc):canvas.saveState();canvas.setFont('Helvetica',8);canvas.setFillColor(colors.HexColor('#64748b'));canvas.drawString(16*mm,8*mm,'Erstellt mit SmartTube PartyQueue V4.7.0');canvas.drawRightString(A4[0]-16*mm,8*mm,f'Seite {doc.page}');canvas.restoreState()
 doc.build(story,onFirstPage=footer,onLaterPages=footer);out.seek(0);return out

@app.get('/api/party/{pid}/export/{fmt}')
async def export(pid:int,fmt:str,x_admin_password:str=Header(default='')):
 au(x_admin_password)
 with conn() as c:
  pr=c.execute('SELECT * FROM parties WHERE id=?',(pid,)).fetchone()
  if not pr:raise HTTPException(404,'Party nicht gefunden')
  p=dict(pr);rows=[dict(r) for r in c.execute("SELECT queue.created_at,queue.started_at,queue.finished_at,queue.title,queue.channel,queue.thumbnail,queue.duration_seconds,queue.video_id,queue.source,queue.requested_by,queue.votes,queue.target_tv,queue.status,(SELECT COUNT(*) FROM hype_votes hv WHERE hv.queue_id=queue.id) hypes FROM queue WHERE party_id=? AND status IN ('played','skipped') ORDER BY COALESCE(started_at,created_at),id",(pid,))]
 if fmt=='json':return StreamingResponse(io.BytesIO(json.dumps({'party':p,'tracks':rows},ensure_ascii=False,indent=2).encode()),media_type='application/json')
 if fmt=='csv':
  o=io.StringIO();w=csv.DictWriter(o,fieldnames=rows[0].keys() if rows else ['title']);w.writeheader();w.writerows(rows);return StreamingResponse(io.BytesIO(o.getvalue().encode('utf-8-sig')),media_type='text/csv')
 if fmt=='m3u':return PlainTextResponse('#EXTM3U\n'+''.join(f"#EXTINF:-1,{r['title']}\nhttps://www.youtube.com/watch?v={r['video_id']}\n" for r in rows))
 if fmt=='html':return HTMLResponse(recap_html(p,rows))
 if fmt=='pdf':return StreamingResponse(recap_pdf(p,rows),media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename=party-recap-{pid}.pdf'})
 raise HTTPException(400,'Format unbekannt')

