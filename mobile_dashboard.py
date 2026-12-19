"""Private companion dashboard for the running desktop uploader."""
import hmac
import json
import pickle
import queue
import secrets
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests
from google.auth.transport.requests import Request
from google.auth.exceptions import RefreshError


class MobileDashboard:
    def __init__(self, data_dir, serve=True, port=8765):
        self.token = None
        self.port = port
        self.commands = queue.Queue(maxsize=8)
        self.state = {'channels': [], 'running': False, 'message': 'Starting'}
        self.analytics = {}
        self.refreshing = set()
        self.lock = threading.Lock()
        self.data_dir = Path(data_dir)
        self.server = None
        if serve:
            self.start_server()

    def start_server(self):
        if self.server:
            return
        token_file = self.data_dir / 'mobile_pairing.key'
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            with token_file.open('x', encoding='ascii') as stream:
                stream.write(secrets.token_urlsafe(32))
        except FileExistsError:
            pass
        self.token = token_file.read_text(encoding='ascii').strip()
        if len(self.token) < 40:
            raise OSError('Phone dashboard pairing file is invalid.')
        dashboard = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send(self, status, body, kind='application/json'):
                self.send_response(status)
                self.send_header('Content-Type', kind + '; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('X-Frame-Options', 'DENY')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def reply(self, data, status=200):
                self.send(status, json.dumps(data).encode())

            def authorized(self):
                return hmac.compare_digest(
                    self.headers.get('Authorization', '').encode(),
                    ('Bearer ' + dashboard.token).encode())

            def do_GET(self):
                if self.path == '/':
                    return self.send(200, Path(__file__).with_name('mobile_dashboard.html').read_bytes(), 'text/html')
                if not self.authorized():
                    return self.reply({'error': 'Open the private link from MultiUploader.'}, 401)
                if self.path == '/api/status':
                    with dashboard.lock:
                        return self.reply(dict(dashboard.state, analytics=dashboard.analytics))
                self.reply({'error': 'Unknown route'}, 404)

            def do_POST(self):
                if not self.authorized():
                    return self.reply({'error': 'Unauthorized'}, 401)
                if self.path not in ('/api/start', '/api/stop'):
                    return self.reply({'error': 'Unknown route'}, 404)
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                    if not 0 < size <= 8192:
                        raise ValueError()
                    body = json.loads(self.rfile.read(size))
                    ids = body.get('channels', []) if isinstance(body, dict) else None
                    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                        raise ValueError()
                    dashboard.commands.put_nowait((self.path.rsplit('/', 1)[-1], ids))
                except (ValueError, queue.Full):
                    return self.reply({'error': 'Invalid request or command queue busy'}, 400)
                self.reply({'accepted': True}, 202)

        self.server = ThreadingHTTPServer(('0.0.0.0', self.port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        server, self.server = self.server, None
        if server:
            server.shutdown()
            server.server_close()

    def poll(self, channels, credentials, running, message=None, niches=None, active_ids=()):
        cards = [{'id': key, 'name': c.get('channel_name', key),
                  'youtube_id': c.get('youtube_channel_id', ''), 'enabled': c.get('enabled', True),
                  'in_queue': key in active_ids,
                  'niche': (niches or {}).get(c.get('niche_id', 'default'), {}).get('name', 'Default')}
                 for key, c in channels.items()]
        with self.lock:
            self.state = dict(self.state, channels=cards, running=running)
            if message is not None:
                self.state['message'] = message
            self.analytics = {key: value for key, value in self.analytics.items() if key in channels}
        if credentials:
            for key, channel in channels.items():
                with self.lock:
                    if key in self.refreshing or time.time() - self.analytics.get(key, {}).get('checked', 0) < 1800:
                        continue
                    self.refreshing.add(key)
                threading.Thread(target=self.collect, args=(key, dict(channel), Path(credentials)), daemon=True).start()

    def collect(self, key, channel, credentials):
        result = {}
        try:
            token_name = channel.get('token_file', f"{channel.get('channel_id', 'default')}_token")
            with (credentials / f'{token_name}.pickle').open('rb') as stream:
                creds = pickle.load(stream)
            if not creds.valid:
                creds.refresh(Request())
            headers = {'Authorization': 'Bearer ' + creds.token}

            def get(url, **params):
                response = requests.get(url, headers=headers, params=params, timeout=15)
                response.raise_for_status()
                return response.json()

            owned = get('https://www.googleapis.com/youtube/v3/channels', part='id,statistics,snippet,contentDetails', mine='true').get('items', [])
            if len(owned) != 1 or owned[0]['id'] != channel.get('youtube_channel_id'):
                raise ValueError('Channel authorization does not match. Re-authenticate on the PC.')
            account = owned[0]
            stats = account['statistics']
            result['subscribers'] = None if stats.get('hiddenSubscriberCount') else stats.get('subscriberCount')
            result.update(self.snapshot(account['id'], int(stats['viewCount'])))
            uploads = account.get('contentDetails', {}).get('relatedPlaylists', {}).get('uploads')
            if uploads:
                recent = get('https://www.googleapis.com/youtube/v3/playlistItems',
                             part='contentDetails', playlistId=uploads, maxResults=8).get('items', [])
                ids = [item['contentDetails']['videoId'] for item in recent]
                if ids:
                    videos = get('https://www.googleapis.com/youtube/v3/videos',
                                 part='snippet,statistics,status', id=','.join(ids)).get('items', [])
                    result['recent'] = [
                        {'id': v['id'], 'title': v['snippet']['title'],
                         'date': v['snippet']['publishedAt'], 'stats': v.get('statistics', {})}
                        for v in videos if v['status']['privacyStatus'] == 'public'
                    ][:5]
            end = date.today()
            start = end - timedelta(days=34)
            endpoint = 'https://youtubeanalytics.googleapis.com/v2/reports'
            rows = get(endpoint, ids='channel==MINE', startDate=start.isoformat(), endDate=end.isoformat(),
                       dimensions='day', metrics='views,estimatedMinutesWatched,subscribersGained,subscribersLost',
                       sort='day').get('rows', [])
            if rows:
                latest = date.fromisoformat(rows[-1][0])
                first = latest - timedelta(days=27)
                daily = [row for row in rows if row[0] >= first.isoformat()]
                result.update(daily=daily, through=latest.isoformat(), from_date=first.isoformat(),
                              views=sum(row[1] for row in daily), hours=round(sum(row[2] for row in daily)/60, 1),
                              subs=sum(row[3]-row[4] for row in daily))
                top = get(endpoint, ids='channel==MINE', startDate=first.isoformat(), endDate=latest.isoformat(),
                          dimensions='video', metrics='views', sort='-views', maxResults=8).get('rows', [])
                if top:
                    names = get('https://www.googleapis.com/youtube/v3/videos', part='snippet',
                                id=','.join(row[0] for row in top)).get('items', [])
                    by_id = {item['id']: item['snippet']['title'] for item in names}
                    result['top'] = [{'id': vid, 'title': by_id.get(vid, vid), 'views': num} for vid, num in top]
            else:
                result['error'] = 'No processed analytics available yet.'
        except FileNotFoundError:
            result['error'] = 'Authorize this channel on the PC.'
        except RefreshError:
            result['error'] = 'Google login expired or revoked. Re-authenticate this channel on the PC.'
        except requests.HTTPError as error:
            response = error.response
            try:
                payload = response.json().get('error', {})
            except ValueError:
                payload = {}
            reasons = {item.get('reason') for item in payload.get('errors', []) + payload.get('details', [])}
            if reasons & {'accessNotConfigured', 'SERVICE_DISABLED'}:
                result['error'] = 'Enable YouTube Analytics API in the Google Cloud project used by this channel.'
            elif response.status_code == 401 or reasons & {'insufficientPermissions', 'ACCESS_TOKEN_SCOPE_INSUFFICIENT'}:
                result['error'] = 'Analytics permission missing. Re-authenticate this channel on the PC.'
            else:
                result['error'] = f'Google API returned HTTP {response.status_code}.'
        except ValueError as error:
            result['error'] = str(error)
        except Exception:
            result['error'] = 'Analytics unavailable. Check the Analytics API and channel authorization on the PC.'
        finally:
            with self.lock:
                self.analytics[key] = dict(result, checked=time.time())
                self.refreshing.discard(key)

    def snapshot(self, channel, views):
        now = time.time()
        cutoff = now - 48 * 3600
        path = self.data_dir / 'mobile_view_snapshots.json'
        with self.lock:
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (FileNotFoundError, ValueError):
                data = {}
            history = [row for row in data.get(channel, []) if row[0] >= now - 72 * 3600]
            baseline = next((value for stamp, value in reversed(history)
                             if cutoff - 3600 <= stamp <= cutoff), None)
            history.append([now, views])
            data[channel] = history
            self.data_dir.mkdir(parents=True, exist_ok=True)
            staged = path.with_suffix('.tmp')
            staged.write_text(json.dumps(data), encoding='utf-8')
            staged.replace(path)
        return {'views48': max(0, views - baseline) if baseline is not None else None}
