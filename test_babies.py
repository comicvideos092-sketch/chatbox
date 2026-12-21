import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
import publish as pub
original_read_day=pub.read_day

class PublishingTest(unittest.TestCase):
    def setUp(self):
        self.plan={h:dict(title='test',caption=str(h),sha256='a'*64) for h in [17,19]}
        self.day=datetime.now(pub.ISTANBUL).date()+timedelta(days=1)
        self.posts={}
        for name,value in [('read_day',lambda day:self.plan),('source_url',lambda digest:'test'),('items_at_slot',lambda org,c,d:self.posts.get((c,d),[])),('schedule',self.schedule)]:
            p=patch.object(pub,name,value)
            p.start()
            self.addCleanup(p.stop)
    def schedule(self,c,s,d,e,url):
        post=dict(status='scheduled',dueAt=d,text=e['caption'])
        self.posts[c,d]=[post]
        return post
    def process(self,mode='schedule'):
        pub.process(mode,self.day,None,{s:s for s in pub.TARGETS})
    def test_retries_and_partial_failure(self):
        self.process()
        self.assertEqual(len(self.posts),6)
        key=next(k for k in self.posts if k[0]=='youtube' and k[1][11:16]=='16:00')
        self.posts.pop(key)
        previous=dict(self.posts)
        with patch.object(pub,'schedule',wraps=self.schedule) as create:
            self.process()
            self.process()
            create.assert_called_once_with('youtube','youtube',key[1],self.plan[19],'test')
        for slot,post in previous.items():
            self.assertIs(self.posts[slot],post)
        self.process('verify')
        self.assertEqual(len(self.posts),6)
        for service in ('instagram','tiktok','youtube'):
            self.assertEqual(sorted(d[11:16] for c,d in self.posts if c==service),['14:00','16:00'])
    def test_occupied(self):
        self.process()
        post=next(iter(self.posts.values()))[0]
        post['text']='unrelated'
        with self.assertRaises(RuntimeError):self.process()
        self.assertEqual(post['text'],'unrelated')
    def test_no_late(self):
        self.day-=timedelta(days=2)
        with self.assertRaises(RuntimeError):self.process()
        self.assertFalse(self.posts)
    def test_old_file_ignored(self):
        with self.assertRaises(FileNotFoundError):
            self._old()
    def _old(self):
        with patch.object(pub.Path,'read_text',side_effect=FileNotFoundError()):
            original_read_day(self.day)
    def test_readonly_does_not_post(self):
        with self.assertRaises(RuntimeError):self.process('verify')
        self.assertFalse(self.posts)
