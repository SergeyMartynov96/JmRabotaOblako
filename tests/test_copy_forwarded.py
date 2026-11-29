import datetime as dt,unittest
from telegram_reports.copy_forwarded import albums,EXPECTED
from telegram_reports.transport import BotError
class Forwarded(unittest.TestCase):
    def messages(self):
        rows=[];ident=0
        for label,count in EXPECTED.items():
            for n in range(count):
                ident+=1
                rows.append({'message':{'chat':{'id':1,'type':'private'},'from':{'id':1},'photo':[{}],'media_group_id':label,'message_id':ident,'date':1795942800,'caption':label+'\nreport' if n==0 else ''}})
        return rows
    def test_all_five_preserved_in_order(self):
        rows=self.messages();day=dt.datetime.fromtimestamp(rows[0]['message']['date'],dt.timezone.utc).date()
        selected=albums(rows,1,day);self.assertEqual(sum(map(len,selected.values())),32)
    def test_other_sender_or_missing_image_blocks_entire_batch(self):
        rows=self.messages();day=dt.datetime.fromtimestamp(rows[0]['message']['date'],dt.timezone.utc).date()
        for messages,owner in [(rows,2),(rows[:-1],1)]:
            with self.assertRaises(BotError):albums(messages,owner,day)
