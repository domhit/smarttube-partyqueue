import os
from unittest.mock import patch
from app import storage

def test_virtual_player_visible_only_with_credentials():
    with patch.dict(os.environ, {'PQMS_URL':'http://127.0.0.1:8090','PQMS_API_TOKEN':'test'}, clear=False):
        with patch.object(storage, 'conn') as fake:
            fake.return_value.__enter__.return_value.execute.return_value=[]
            rows=storage.list_tvs()
            assert [r['id'] for r in rows]==['pqms']
            assert storage.get_tv('pqms')['backend']=='mediaserver'
    with patch.dict(os.environ, {'PQMS_URL':'','PQMS_API_TOKEN':''}, clear=False):
        with patch.object(storage, 'conn') as fake:
            fake.return_value.__enter__.return_value.execute.return_value=[]
            assert storage.list_tvs()==[]
