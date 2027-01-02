from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import date
import unittest
from unittest.mock import Mock,patch
import json
import bindly
from records import decode_records, due_count, Vault
from security import PrivateClipboard

def blank():
    return dict(version=3,accounts=[],categories=[],bindings=[])

class Checks(unittest.TestCase):
    def test_family(self):
        base=dict(id='main',name='Example',user='A',c=0,date='2030-01-03',remind=7,
                  star=False,avatar='',url='',created=123,links=[])
        child=dict(base,id='sub',name='Sub',date='',relation='shared',parentId='main')
        login=dict(child,id='third',name='App',relation='login',parentId='sub')
        file=dict(blank(),accounts=[login,child,base])
        raw=json.dumps(file)
        with TemporaryDirectory() as folder:
            vault=Vault(Path(folder))
            vault.save(raw)
            self.assertEqual(Vault(Path(folder)).read(),raw)
            self.assertEqual(due_count(vault.records,date(2030,1,1)),1)
            for invalid in [dict(child,relation='bad'),dict(child,parentId='missing'),
                            dict(child,parentId='third'),dict(child,parentId='sub')]:
                with self.assertRaises(ValueError):
                    vault.save(json.dumps(dict(file,accounts=[login,invalid,base])))
                self.assertEqual(vault.read(),raw)

    def test_local_deleted(self):
        item=dict(id='a1',name='demo',user='private-sample',c=0,date='2027-01-01',
                  remind=7,star=False,avatar='',url='',created=123,links=[])
        raw=json.dumps(dict(blank(),recent=[dict(account=item,when=9000,position=0)]))
        with self.assertRaises(ValueError):
            decode_records(raw)
        with TemporaryDirectory() as folder:
            vault=Vault(Path(folder))
            vault.save(raw)
            self.assertNotIn(b'private-sample',vault.path.read_bytes())
            self.assertEqual(Vault(Path(folder)).read(),raw)
            self.assertEqual(due_count(vault.records,date(2027,1,1)),0)
            item['password']='invalid'
            with self.assertRaises(ValueError):
                vault.save(json.dumps(dict(blank(),recent=[dict(account=item,when=9000,position=0)])))
            self.assertEqual(vault.read(),raw)

    def test_calendar(self):
        entries=[dict(date="2027-01-01",remind=1),dict(date="2026-12-31",remind=0),
                 dict(date="2026-12-30",remind=-1),dict(date="",remind=7)]
        self.assertEqual([due_count(dict(accounts=entries),date.fromisoformat(d)) for d in
            ["2026-12-30","2026-12-31","2027-01-01","2027-01-02"]],[0,2,1,0])

    def test_storage(self):
        with TemporaryDirectory() as folder:
            target=Path(folder)
            store=Vault(target)
            raw=json.dumps(dict(blank(),categories=[dict(name="Test-Secret",avatar="")]))
            store.save(raw)
            self.assertNotIn(b"Test-Secret",store.path.read_bytes())
            self.assertEqual(raw,Vault(target).read())
            with patch("records.os.replace",side_effect=PermissionError):
                with self.assertRaises(PermissionError):store.save(json.dumps(blank()))
            self.assertEqual(store.read(),raw)
            self.assertEqual(len(list(target.iterdir())),1)
            with self.assertRaises(ValueError):
                decode_records(json.dumps(dict(blank(),password="not-accepted")))

    def test_clipboard_ownership(self):
        with patch("security.user") as user,patch("security.time.monotonic",return_value=25):
            clip=PrivateClipboard()
            clip.sequence=88
            clip.expiry=30
            clip.clear_if_due()
            user.OpenClipboard.assert_not_called()
            clip.expiry=25
            user.GetClipboardSequenceNumber.return_value=89
            clip.clear_if_due()
            user.EmptyClipboard.assert_not_called()
            clip.sequence=88
            user.GetClipboardSequenceNumber.side_effect=[88,89]
            clip.clear_if_due()
            user.EmptyClipboard.assert_not_called()
            user.GetClipboardSequenceNumber.side_effect=[88,88]
            clip.sequence=88
            clip.clear_if_due()
            user.EmptyClipboard.assert_called_once()

    def test_failed_authentication(self):
        host=object.__new__(bindly.Desktop)
        host.hello=Mock()
        host.reply=Mock()
        success=Mock()
        host.waiting=(1,success)
        host.hello.result.return_value=False
        host.finish_verification()
        success.assert_not_called()
        host.hello.close.assert_called_once()

if __name__=="__main__":
    unittest.main()

