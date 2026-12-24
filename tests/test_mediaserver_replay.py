from pathlib import Path
from fastapi.testclient import TestClient
from unittest.mock import patch,AsyncMock
from app.main import app

def test_mediaserver_status_requires_admin():
 with TestClient(app) as c:
  r=c.get('/api/admin/mediaserver/status')
  assert r.status_code==401

def test_prefetch_replays_played(monkeypatch):
 import asyncio,app.main as m
 rows=[{'video_id':'jRGrNDV2mKc','source':'base'}]
 p={'default_tv':'pqms'}
 m.pqms_snapshot.clear();m.pqms_snapshot.update({'items':{'jRGrNDV2mKc':{'state':'PLAYED'}}})
 calls=[]
 async def request(path,payload=None,method='POST'):
  calls.append((path,payload,method))
  if path=='/api/status':return {'pending_order':['jRGrNDV2mKc'],'items':{'jRGrNDV2mKc':{'state':'PENDING'}}}
  return {}
 with patch.object(m,'party',return_value=p),patch.object(m,'pqms_enabled',return_value=True),patch.object(m,'ensure_queue_candidates',return_value=rows),patch.object(m,'pqms_request',new=request):
  asyncio.run(m.prefetch_party_queue())
 assert any(path=='/api/queue' for path,_,_ in calls)
