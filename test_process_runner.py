import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from process_runner import QueueProcess


class StopTests(unittest.TestCase):
    def test_cancel_interrupts_blocked_work_and_preserves_committed_history(self):
        with tempfile.TemporaryDirectory() as folder:
            dbpath=str(Path(folder)/'history.sqlite3')
            code="""
import json,sqlite3,sys,time
payload=json.load(sys.stdin)
db=sqlite3.connect(payload['db'])
db.execute('CREATE TABLE history (status TEXT)')
db.executemany('INSERT INTO history VALUES (?)',[('success',),('pending',)])
db.commit()
print('ready',flush=True)
time.sleep(120)
print('unexpected continuation',flush=True)
"""
            stop=threading.Event();ready=threading.Event();logs=[];errors=[]
            runner=QueueProcess(stop,[sys.executable,'-u','-c',code])
            def log(line):
                logs.append(line)
                if line=='ready':ready.set()
            def work():
                try:runner.run({'db':dbpath},log)
                except Exception as error:errors.append(error)
            worker=threading.Thread(target=work)
            worker.start()
            self.assertTrue(ready.wait(10))
            started=time.monotonic()
            runner.cancel();worker.join(8)
            self.assertFalse(worker.is_alive())
            self.assertLess(time.monotonic()-started,8)
            self.assertEqual(errors,[])
            self.assertNotIn('unexpected continuation',logs)
            db=sqlite3.connect(dbpath)
            try:
                self.assertEqual(db.execute('SELECT status FROM history').fetchall(),[('success',),('pending',)])
            finally:
                db.close()
    def test_stop_before_start_does_not_launch(self):
        stop=threading.Event();runner=QueueProcess(stop)
        runner.cancel();runner.run({},lambda text:None)
        self.assertIsNone(runner.process)
    def test_normal_finish_delivers_logs(self):
        runner=QueueProcess(threading.Event(),[sys.executable,'-u','-c',
            "import sys,json;json.load(sys.stdin);print('finished')"])
        logs=[];runner.run({},logs.append)
        self.assertEqual(logs,['finished'])

if __name__=='__main__':unittest.main()
