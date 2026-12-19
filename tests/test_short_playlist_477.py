import sqlite3
from unittest.mock import patch
import pytest
from app import main
from app.db import init_db,conn

@pytest.mark.parametrize('size',[1,2,6,20])
def test_short_base_playlist_is_bounded(tmp_path,monkeypatch,size):
 from app import db
 monkeypatch.setattr(db,'DB',tmp_path/'partyqueue.db')
 init_db()
 with conn() as c:
  c.execute("INSERT INTO parties(id,name,playlist_id,allowed_devices,default_tv,active) VALUES(1,'Test',1,'pqms','pqms',1)")
  for i in range(size):
   c.execute("INSERT INTO playlist_items(playlist_id,video_id,title,position) VALUES(1,?,?,?)",(f'v{i}',f'Video {i}',i))
 with patch.object(main,'party',return_value={'id':1,'playlist_id':1,'playlist_enabled':1,'upvote_sort':1}):
  first=main.ensure_queue_candidates('pqms',20)
  assert len(first)==size
  second=main.ensure_queue_candidates('pqms',20)
  assert len(second)==size
 with conn() as c:
  assert c.execute('SELECT count(*) FROM base_play_history').fetchone()[0]==size
  assert c.execute('SELECT count(*) FROM queue').fetchone()[0]==size
