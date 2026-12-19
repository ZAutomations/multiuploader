"""Private child entry point; results are committed by BroadcastQueue to SQLite."""
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace


def main():
    payload = json.load(sys.stdin)
    from tiktok_youtube_uploader import TikTokYouTubeUploader
    from broadcast_queue import BroadcastQueue
    base = Path(__file__).resolve().parent
    # Local Excel runs must not get stuck in an unrelated Sheets OAuth prompt.
    if payload['excel_path'] or not payload['use_sheets']:
        original = TikTokYouTubeUploader.init_sheets_client
        TikTokYouTubeUploader.init_sheets_client = lambda self: None
        try:
            backend = TikTokYouTubeUploader()
        finally:
            TikTokYouTubeUploader.init_sheets_client = original
    else:
        backend = TikTokYouTubeUploader()
    state_file=Path(payload.pop('state_file',str(base/'broadcast_state.json')))
    state_file.parent.mkdir(parents=True,exist_ok=True)
    sheet_url=payload.pop('spreadsheet_url','')
    payload.pop('niche_name',None)
    if sheet_url:
        backend.spreadsheet_url=sheet_url
        backend.spreadsheet_id=sheet_url.split('/d/',1)[-1].split('/')[0]
    stop = threading.Event()
    username = payload.pop('username', '')
    metadata = {}
    if username:
        from youtube_uploader_gui import BroadcastGUI
        context = SimpleNamespace(uploader=backend, broadcast_stop=stop,
                                  log=lambda text, *args: print(text, flush=True))
        BroadcastGUI.prepare_tiktok(context, payload['source'], payload['uploaded'], username)
        index_path = base / 'tiktok_downloads.json'
        if index_path.exists():
            index = json.loads(index_path.read_text(encoding='utf-8'))
            metadata = {f'tiktok_{key}.mp4': value.get('info', {})
                        for key, value in index.items() if isinstance(value, dict)}
    def report_upload(identity, video_id):
        print('UPLOAD_CONFIRMED ' + json.dumps([identity, video_id]), flush=True)

    def report_limit(identity, retry_after):
        print('UPLOAD_LIMIT ' + json.dumps([identity, retry_after]), flush=True)

    BroadcastQueue(backend, state_file, print, stop, on_upload=report_upload,
                   on_limit=report_limit).run(metadata=metadata, **payload)


if __name__ == '__main__':
    main()
