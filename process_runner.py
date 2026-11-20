"""Run queue work outside Tk so Stop can cancel blocked network operations."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path


class QueueProcess:
    def __init__(self, stop, command=None):
        self.stop = stop
        self.command = command or [sys.executable, '-u', str(Path(__file__).with_name('upload_worker.py'))]
        self.process = None
        self.lock = threading.Lock()

    def cancel(self):
        self.stop.set()
        # Never block the Tk thread while Windows tears down the process tree.
        threading.Thread(target=self._terminate, daemon=True).start()

    def _terminate(self):
        with self.lock:
            process = self.process
        if process is None or process.poll() is not None:
            return
        if os.name == 'nt':
            try:
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    def run(self, payload, log):
        with self.lock:
            if self.stop.is_set():
                return
            env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
            self.process = subprocess.Popen(self.command, cwd=Path(__file__).parent,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', errors='replace', env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            process = self.process
        try:
            process.stdin.write(json.dumps(payload))
            process.stdin.close()
            for line in process.stdout:
                if line.strip() and not self.stop.is_set():
                    log(line.rstrip())
            code = process.wait()
            if code and not self.stop.is_set():
                raise RuntimeError(f'Upload worker exited with code {code}')
        except (BrokenPipeError, OSError):
            if not self.stop.is_set():
                raise
        finally:
            if process.poll() is None:
                self._terminate()
                process.wait()
            process.stdout.close()
