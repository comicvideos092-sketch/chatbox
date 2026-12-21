import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
import publish as pub
import youtube_direct as yt

class DirectTest(unittest.TestCase):
    def setUp(self):
        self.when = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)
        self.e = dict(title='Title', caption='Caption', sha256='a'*64)
        self.video = dict(id='example', snippet=dict(channelId='mine', title='Title',description='Caption'),
                          status=dict(privacyStatus='private', publishAt=self.when.isoformat(),
                                      containsSyntheticMedia=True, uploadStatus='processed'))
        self.ch = yt.Channel.__new__(yt.Channel)
        self.ch.channel = 'mine'
        self.ch.headers = {}
        self.ch.recent = []
        self.media = Mock(return_value=b'mp4')

    def test_wrong_channel(self):
        token = Mock()
        token.json.return_value = {'access_token':'test'}
        with patch.object(yt, '_request',return_value=token), patch.object(yt.Channel,'get',
                return_value={'items':[{'id':'other'}]}):
            with self.assertRaisesRegex(RuntimeError,'channel mismatch'):
                yt.Channel(dict(client_id='test', client_secret='test', refresh_token='test', channel_id='mine'))

    def test_upload_and_retry(self):
        start = Mock(headers={'Location':'https://www.googleapis.com/upload/session'})
        done = Mock()
        done.json.return_value={'id':'example','status':{'containsSyntheticMedia':True}}
        self.video['status'].pop('containsSyntheticMedia')
        with patch.object(yt,'_request',side_effect=[start,done]) as req, patch.object(
                self.ch,'videos',return_value=[self.video]):
            for _ in range(2):
                self.assertEqual(self.ch.ensure(self.e,self.when,self.media)['status'],'scheduled')
            self.assertEqual(req.call_count,2)
            status=req.call_args_list[0].kwargs['json']['status']
            self.assertEqual(yt.stamp(status['publishAt']),self.when)
            self.assertTrue(status['containsSyntheticMedia'])
            self.assertEqual(status['privacyStatus'],'private')
            self.media.assert_called_once_with(self.e['sha256'])

    def test_disclosure_checked_in_write_response(self):
        start = Mock(headers={'Location':'https://www.googleapis.com/upload/session'})
        done = Mock()
        done.json.return_value={'id':'example','status':{}}
        with patch.object(yt,'_request',side_effect=[start,done]) as req, patch.object(
                self.ch,'videos',return_value=[self.video]):
            with self.assertRaisesRegex(RuntimeError,'unconfirmed on insert'):
                self.ch.ensure(self.e,self.when,self.media)
            self.assertEqual(req.call_count,2)
            self.assertEqual(len(self.ch.recent),1)

    def test_list_omits_disclosure_but_still_checks_time_and_visibility(self):
        self.ch.recent=[self.video]
        status=self.video['status']
        status.pop('containsSyntheticMedia')
        self.assertEqual(self.ch.ensure(self.e,self.when,self.media)['status'],'scheduled')
        status['publishAt']=(self.when+timedelta(hours=1)).isoformat()
        with self.assertRaises(RuntimeError):
            self.ch.ensure(self.e,self.when,self.media)
        status['publishAt']=self.when.isoformat()
        status['containsSyntheticMedia']=False
        with self.assertRaises(RuntimeError):
            self.ch.ensure(self.e,self.when,self.media)
        self.media.assert_not_called()

    def test_private_without_schedule(self):
        self.ch.recent=[self.video]
        self.video['status'].pop('publishAt')
        with self.assertRaises(RuntimeError):
            self.ch.ensure(self.e,self.when,self.media)
        self.media.assert_not_called()

    def test_collision(self):
        self.ch.recent=[self.video]
        self.video['snippet'].update(title='Other',description='Other')
        with self.assertRaises(RuntimeError):
            self.ch.ensure(self.e,self.when,self.media)
        self.media.assert_not_called()

    def test_verify_and_late(self):
        self.assertIsNone(self.ch.ensure(self.e,self.when))
        with self.assertRaises(RuntimeError):
            self.ch.ensure(self.e,yt.now()+timedelta(minutes=2),self.media)
        self.media.assert_not_called()

    def test_public(self):
        self.ch.recent=[self.video]
        self.video['status'].pop('containsSyntheticMedia')
        self.video['status']['privacyStatus']='public'
        self.video['snippet']['publishedAt']=self.when.isoformat()
        with patch.object(yt,'now',return_value=self.when+timedelta(minutes=12)):
            self.assertEqual(self.ch.lookup(self.e,self.when)['status'],'sent')

    def test_transition(self):
        day=self.when.astimezone(pub.ISTANBUL).date()
        first=dict(status='scheduled',dueAt='17',text=self.e['caption'])
        def previous(org,c,due):
            if c=='youtube' and due[11:16]=='16:00':
                return []
            return [first]
        with patch.dict(os.environ, YOUTUBE_DIRECT_FROM='2000-01-01T19:00:00+03:00'), \
             patch.object(pub,'read_day',return_value={17:self.e,19:self.e}), \
             patch.object(pub,'items_at_slot',side_effect=previous), \
             patch.object(pub,'schedule') as buffer,patch.object(yt,'Channel') as direct:
            direct.return_value.ensure.return_value=dict(status='scheduled',dueAt='19')
            pub.process('schedule',day,1,{x:x for x in pub.TARGETS})
            buffer.assert_not_called()
            direct.return_value.ensure.assert_called_once()
            self.assertEqual(direct.return_value.ensure.call_args.args[1].hour,19)
            direct.return_value.ensure.side_effect=RuntimeError('token unavailable')
            with self.assertRaises(RuntimeError):
                pub.process('schedule',day,1,{x:x for x in pub.TARGETS})
            buffer.assert_not_called()
