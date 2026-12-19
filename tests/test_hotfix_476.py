import sqlite3
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

def test_legacy_import_once(tmp_path):
 from app import db
 path=tmp_path/'partyqueue.db'
 with sqlite3.connect(path) as c:
  c.execute("CREATE TABLE base_playlist(video_id TEXT,title TEXT,channel TEXT,thumbnail TEXT,duration_seconds INTEGER,enabled INTEGER,position INTEGER,added_from TEXT)")
  c.execute("INSERT INTO base_playlist VALUES('abc','Test','','',42,1,1,'manual')")
 with patch.object(db,'DB',path):
  db.init_db()
  with sqlite3.connect(path) as c:
   assert c.execute("SELECT COUNT(*) FROM playlist_items WHERE video_id='abc'").fetchone()[0]==1
   c.execute("INSERT INTO base_playlist VALUES('new','New','','',42,1,2,'manual')")
  db.init_db()
  with sqlite3.connect(path) as c:
   assert c.execute("SELECT COUNT(*) FROM playlist_items WHERE video_id='new'").fetchone()[0]==0
   assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'

def test_export_rejects_query_password_and_accepts_header(tmp_path):
 from app import db,main
 with patch.object(db,'DB',tmp_path/'partyqueue.db'),patch.object(main.settings,'admin_password','secret'):
  db.init_db()
  with TestClient(main.app) as client:
   assert client.get('/api/party/1/export/html?password=secret').status_code==401
   assert client.get('/api/party/1/export/html',headers={'x-admin-password':'secret'}).status_code==404
