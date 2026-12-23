import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from broadcast_queue import BroadcastQueue, FMT

class Backend:
    schedule_gap_min_hours=5
    schedule_gap_max_hours=5
    schedule_gap_random_minutes=0
    def __init__(self):
        self.calls=[]
        self.thumbnails=[]
    def is_channel_in_quota_cooldown(self, channel): return False
    def upload_to_youtube(self, channel, data, info, schedule):
        self.calls.append((info['video_id'], channel['channel_id'], schedule))
        video_id=f'{len(self.calls):011d}'
        return {'youtube_id':video_id,'youtube_url':f'https://youtube.com/watch?v={video_id}'}
    def set_video_thumbnail(self, channel, video_id, image, stop):
        self.thumbnails.append((channel['channel_id'],video_id))
        return False

class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.source=self.root/'source';self.source.mkdir()
        self.backend=Backend()
        self.channels={'a':{'channel_id':'a'},'b':{'channel_id':'b'}}
    def queue(self):return BroadcastQueue(self.backend,self.root/'state.json',lambda *a:None)

    def test_daily_limit_is_persisted_and_video_can_retry_after_reset(self):
        from datetime import datetime, timedelta
        from local_workbook import LocalWorkbook

        (self.source / 'one.mp4').write_bytes(b'one')
        path = self.root / 'library.xlsx'
        upload = self.backend.upload_to_youtube
        attempts = []

        def attempt(channel, *args):
            attempts.append(channel['channel_id'])
            if channel['channel_id'] == 'a':
                self.backend.last_upload_limit_rejected = True
                return None
            self.backend.last_upload_limit_rejected = False
            return upload(channel, *args)

        self.backend.get_quota_cooldown_remaining = lambda _: 24
        self.backend.upload_to_youtube = attempt
        for _ in range(2):
            self.queue().run(self.source, self.root / 'archive', self.channels, excel_path=path)
        self.assertEqual(attempts, ['a', 'b'])
        book = LocalWorkbook(path)
        self.assertEqual(book.worksheet('a').get_all_values()[1], ['one', 'one.mp4', 'one'])
        book.worksheet('Upload Limits').batch_update([{
            'range': 'C2', 'values': [[(datetime.now() - timedelta(minutes=1)).isoformat()]]
        }])
        self.backend.upload_to_youtube = upload
        self.queue().run(self.source, self.root / 'archive', self.channels, excel_path=path)
        self.assertEqual([channel for _, channel, _ in self.backend.calls], ['b', 'a'])

    def test_excel_sync_saves_once_and_unchanged_sync_does_not_save(self):
        from local_workbook import LocalWorkbook
        from openpyxl import load_workbook

        for name in ('one', 'two'):
            (self.source / f'{name}.mp4').write_bytes(name.encode())
        path = self.root / 'library.xlsx'
        save = LocalWorkbook._save
        with patch.object(LocalWorkbook, '_save', autospec=True, side_effect=save) as saves:
            for expected_saves in (1, 1):
                self.queue().run(self.source, self.root / 'archive', self.channels,
                                 excel_path=path, ingest_only=True)
                self.assertEqual(saves.call_count, expected_saves)
        workbook = load_workbook(path, read_only=True)
        try:
            self.assertEqual(workbook.sheetnames, ['Videos', 'a', 'b'])
            for sheet in workbook:
                self.assertEqual([row[0] for row in list(sheet.values)[1:]], ['one', 'two'])
        finally:
            workbook.close()
        self.assertEqual(self.backend.calls, [])
    def test_resume_skips_completed_and_failed_thumbnails_new_channel_gets_library(self):
        for name in ('one','two'):
            (self.source/f'{name}.mp4').write_bytes(name.encode())
            (self.source/f'{name}.png').write_bytes(b'image')
        self.queue().run(self.source,self.root/'archive',self.channels)
        self.assertEqual([(v,c) for v,c,_ in self.backend.calls],[('one','a'),('one','b'),('two','a'),('two','b')])
        self.assertEqual(len(self.backend.thumbnails),4)
        self.queue().run(self.source,self.root/'archive',self.channels)
        self.assertEqual(len(self.backend.calls),4)
        self.assertEqual(len(self.backend.thumbnails),4)
        self.queue().run(self.source,self.root/'archive',dict(self.channels,c={'channel_id':'c'}))
        self.assertEqual([(v,c) for v,c,_ in self.backend.calls[4:]],[('one','c'),('two','c')])
        self.assertEqual(len(self.backend.thumbnails),6)
    def test_original_schedule_latest_plus_gap_and_existing_time(self):
        from datetime import datetime,timedelta
        queue=self.queue()
        queue.channel_schedules['a']=[datetime(2099,1,3,12),datetime(2099,1,1,12)]
        self.assertEqual(queue.schedule('a'),'03-Jan-2099 05:00 PM')
        self.assertEqual(queue.schedule('a','02-Jan-2099 01:00 PM'),'02-Jan-2099 01:00 PM')
        with patch('broadcast_queue.datetime') as clock:
            clock.now.return_value=datetime(2026,11,15,13)
            clock.strptime.side_effect=datetime.strptime
            queue.channel_schedules['a']=[datetime(2020,1,1)]
            self.assertEqual(queue.schedule('a'),'15-Nov-2026 06:00 PM')

    def test_rotation_finishes_each_video_across_eligible_channels(self):
        for name in ('one', 'two', 'three'):
            (self.source / f'{name}.mp4').write_bytes(name.encode())
        queue = self.queue()

        def reconcile(files, targets):
            queue.channel_rows = {
                'a': {'three': {}, 'one': {}, 'two': {}},
                'b': {'two': {}, 'one': {}, 'three': {}},
            }
            queue.skip_rows = {
                (vid, identity)
                for vid, file in files.items()
                for identity, name in (('a', 'three'), ('b', 'one'))
                if file.stem == name
            }
            queue.blank_rows = {
                (vid, identity)
                for vid in files for identity in targets
                if (vid, identity) not in queue.skip_rows
            }

        queue.reconcile_channel_history = reconcile
        queue.run(self.source, self.root / 'archive', self.channels)
        self.assertEqual(
            [(video, channel) for video, channel, _ in self.backend.calls],
            [('three', 'b'), ('one', 'a'), ('two', 'a'), ('two', 'b')],
        )
    def test_original_nonempty_status_skipped(self):
        class Sheet:
            def get_all_values(self):
                return [['video_id','status','youtube_id','yt_video_url','schedual_time'],
                        ['one','done','abcdefghijk','https://youtube.com/watch?v=abcdefghijk','03-Jan-2099 12:00 PM'],
                        ['two','failed','','',''],['three','','','','']]
        queue=self.queue();queue.book=object()
        queue.worksheet=lambda *args:Sheet()
        queue.store.register('a','a','all')
        files={name:Path(name+'.mp4') for name in ('one','two','three')}
        queue.state={name:{'filename':p.name,'success':{},'pending':{}} for name,p in files.items()}
        queue.reconcile_channel_history(files,{'a':{'channel_id':'a'}})
        self.assertIn('a',queue.state['one']['success'])
        self.assertIn(('two','a'),queue.skip_rows)
        self.assertNotIn(('three','a'),queue.skip_rows)

class IntervalTests(ResumeTests):
    def run_interval(self, channels, delay=60, cancel=False):
        import threading
        backend=self.backend
        class Stop(threading.Event):
            def __init__(self):
                super().__init__()
                self.waits=[]
                self.upload_counts_at_wait=[]
            def wait(self, timeout=None):
                self.waits.append(timeout)
                self.upload_counts_at_wait.append(len(backend.calls))
                if cancel:self.set()
                return self.is_set()
        for name in ('one','two'):
            (self.source/f'{name}.mp4').write_bytes(name.encode())
        stop=Stop()
        queue=BroadcastQueue(self.backend,self.root/'state.json',lambda *a:None,stop)
        queue.run(self.source,self.root/'archive',channels,delay=delay)
        return stop
    def test_waits_across_channels_and_video_boundaries(self):
        stop=self.run_interval(self.channels)
        self.assertEqual(len(self.backend.calls),4)
        self.assertEqual(stop.waits,[60,60,60])
    def test_first_upload_starts_without_wait_even_after_restart(self):
        stop=self.run_interval(self.channels)
        self.assertEqual(stop.upload_counts_at_wait,[1,2,3])
        self.backend.calls.clear()
        stop=self.run_interval({'new':{'channel_id':'new'}})
        self.assertEqual(stop.upload_counts_at_wait,[1])
    def test_single_channel_also_waits_between_videos(self):
        stop=self.run_interval({'a':self.channels['a']})
        self.assertEqual(len(self.backend.calls),2)
        self.assertEqual(stop.waits,[60])
    def test_zero_interval_does_not_wait(self):
        stop=self.run_interval(self.channels,delay=0)
        self.assertEqual(stop.waits,[])
    def test_stop_during_wait_prevents_next_upload(self):
        stop=self.run_interval(self.channels,cancel=True)
        self.assertEqual(len(self.backend.calls),1)
        self.assertEqual(stop.waits,[60])

if __name__=='__main__':unittest.main()
