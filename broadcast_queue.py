"""Permanent shared library, SQLite authority, retryable Google Sheets mirrors."""
import hashlib
import json
import random
import re
import threading
from datetime import datetime, timedelta
from itertools import zip_longest
from pathlib import Path
from library_store import LibraryStore

EXTENSIONS = {'.mp4','.mov','.avi','.mkv','.flv','.webm','.m4v'}
FMT = '%d-%b-%Y %I:%M %p'
HEADERS = ['video_id','filename','title','description','thumbnail','yt_video_url','youtube_id','upload_time','schedual_time','status','thumbnail_status','error']
MASTER_HEADERS = ['video_id','filename','title','description','thumbnail','source_url','tags']
LIMIT_TAB = 'Upload Limits'
LIMIT_HEADERS = ['channel_id', 'channel', 'retry_after']

def normalize_header(value):
    return str(value).strip().strip('\ufeff\u200b').strip().lower()


def read_rows(ws, rows=None):
    if rows is None:
        rows = ws.get_all_values()
    if not rows:
        return {}
    headers=[normalize_header(h) for h in rows[0]]
    return {str(r[0]).strip(): dict(zip(headers, r)) for r in rows[1:] if r and r[0]}

class BroadcastQueue:
    def __init__(self, backend, state_file, log=print, stop=None, on_upload=None, on_limit=None):
        self.backend, self.path, self.log = backend, Path(state_file), log
        self.stop = stop or threading.Event()
        self.on_upload = on_upload
        self.on_limit = on_limit
        self.store = LibraryStore(self.path.with_name('library.sqlite3'), self.path)
        self.state = self.store.load_state()
        self.book = None
        self.master = {}
        self.sheets = {}
        self.channel_schedules = {}
        self.channel_rows = {}

    def save(self):
        # SQLite commits first. JSON is only a compatibility/recovery export.
        self.store.save_state(self.state)
        try:
            temp = self.path.with_suffix('.tmp')
            temp.write_text(json.dumps(self.state,indent=2),encoding='utf-8')
            temp.replace(self.path)
        except OSError as e:
            self.log(f'JSON export unavailable; SQLite history is saved: {e}')

    def worksheet(self, title, headers):
        if title in self.sheets:
            return self.sheets[title]
        from gspread.exceptions import WorksheetNotFound
        try:
            ws = self.book.worksheet(title)
        except WorksheetNotFound:
            ws = self.book.add_worksheet(title=title, rows=1000, cols=max(12,len(headers)))
        rows = ws.get_all_values()
        if rows:
            actual = [normalize_header(value) for value in rows[0]]
            while actual and not actual[-1]:
                actual.pop()
            expected = [normalize_header(value) for value in headers]
            if actual != expected:
                differences = []
                for index in range(max(len(actual), len(expected))):
                    found = actual[index] if index < len(actual) else ''
                    required = expected[index] if index < len(expected) else ''
                    if found != required:
                        cell = f'{self.column_name(index + 1)}1'
                        original = ascii(rows[0][index]) if index < len(rows[0]) else '(missing)'
                        differences.append(f'{cell}: expected {required or "(blank)"}, found {original}')
                raise ValueError(f'Tab {title} header mismatch: ' + '; '.join(differences))
        if not rows:
            ws.append_row(headers, value_input_option='RAW')
        self.sheets[title] = ws
        return ws

    def master_worksheet(self):
        from gspread.exceptions import WorksheetNotFound
        try:
            ws=self.book.worksheet('Videos')
        except WorksheetNotFound:
            names=self.book.worksheet_titles() if hasattr(self.book,'worksheet_titles') else [s.title for s in self.book.worksheets()]
            candidates=[]
            for name in names:
                candidate=self.book.worksheet(name)
                rows=candidate.get_all_values()
                keys=[str(h).strip().lower() for h in rows[0]] if rows else []
                if all(h in keys for h in ('video_id','title','description')) and 'youtube_id' not in keys:
                    candidates.append(candidate)
            if len(candidates)>1:
                raise ValueError('Multiple metadata tabs found; rename the intended one Videos')
            ws=candidates[0] if candidates else self.book.add_worksheet(title='Videos',rows=1000,cols=12)
        rows=ws.get_all_values()
        if not rows:
            ws.append_row(MASTER_HEADERS,value_input_option='RAW');rows=[MASTER_HEADERS]
        self.master_headers=rows[0]
        keys=[str(h).strip().lower() for h in self.master_headers]
        if len(set(keys))!=len(keys) or not all(h in keys for h in ('video_id','title','description')) or keys[0]!='video_id':
            raise ValueError('Metadata headers need unique video_id (first column), title, description; Tags is optional')
        self.master_ws=ws
        self.log(f'Metadata tab: {ws.title}; per-video tags: {"enabled" if "tags" in keys else "channel defaults"}')
        return ws

    def master_values(self,video,info,old):
        fields=dict(old or {})
        fields.update(video_id=video.stem,filename=video.name,title=info['title'],description=info.get('caption',''),
                      thumbnail=Path(info['thumbnail']).name if info.get('thumbnail') else '',
                      source_url=fields.get('source_url') or info.get('tiktok_url',''),tags=info.get('tags',''))
        return [fields.get(str(h).strip().lower(),'') for h in self.master_headers]

    @staticmethod
    def column_name(number):
        result=''
        while number:
            number,remainder=divmod(number-1,26);result=chr(65+remainder)+result
        return result

    def upsert(self, ws, headers, values):
        rows = ws.get_all_values()
        matches = [n for n,r in enumerate(rows[1:],2) if r and r[0] == values[0]]
        if len(matches)>1:
            raise ValueError(f'Duplicate video ID in {ws.title}: {values[0]}')
        if matches:
            row_number = matches[0]
            current = rows[row_number - 1][:len(headers)]
            current += [''] * (len(headers) - len(current))
            desired = [str(value) if value is not None else '' for value in values]
            if current != desired:
                ws.batch_update([{'range': f'A{row_number}:{self.column_name(len(headers))}{row_number}', 'values':[values]}],value_input_option='RAW')
        else:
            ws.append_row(values,value_input_option='RAW')

    def mirror(self, video, info, identity, channel, result, pending=None):
        if not self.book:
            return
        try:
            tab = self.store.known(identity)[2]
            ws = self.worksheet(tab,HEADERS)
            thumb = 'failed' if result.get('thumbnail_error') else ('done' if result.get('thumbnail_sha256') else '')
            status = 'done' if result.get('youtube_id') else ('uncertain' if pending else '')
            self.upsert(ws,HEADERS,[info['video_id'],video.name,info['title'],info.get('caption',''),Path(info['thumbnail']).name if info.get('thumbnail') else '',result.get('youtube_url',''),result.get('youtube_id',''),result.get('upload_time',''),result.get('scheduled_time') or (pending or {}).get('schedule') or self.channel_rows.get(identity,{}).get(info['video_id'],{}).get('schedual_time',''),status,thumb,result.get('thumbnail_error','') or (pending or {}).get('error','')])
        except Exception as e:
            self.log(f'Sheet sync pending for {channel.get("channel_name",identity)}: {e}. SQLite saved; uploads continue.')

    def reconcile_channel_history(self, files, targets):
        """Read each channel's existing rows BEFORE writing status/results back."""
        self.skip_rows=set()
        self.blank_rows=set()
        if not self.book:return
        for identity,channel in targets.items():
            tab=self.store.known(identity)[2]
            try:
                worksheet = self.worksheet(tab, HEADERS)
                raw_rows = worksheet.get_all_values()
                rows = read_rows(worksheet, raw_rows)
            except Exception as error:
                raise ValueError(f'Cannot read upload history for {channel.get("channel_name",identity)}: {error}. No uploads started.') from error
            self.channel_rows[identity]=rows
            completed_count=0
            self.channel_schedules[identity]=[]
            # Match the parent: scan column I regardless of row order or status.
            for cells in raw_rows[1:]:
                if len(cells) > 8:
                    try:
                        self.channel_schedules[identity].append(datetime.strptime(str(cells[8]).strip(), FMT))
                    except ValueError:
                        pass
            for vid,video in files.items():
                row=rows.get(video.stem)
                if not row:continue
                entry=self.state[vid]
                status=str(row.get('status','')).strip().lower()
                if not any(str(row.get(field, '')).strip()
                           for field in ('schedual_time', 'upload_time', 'status')):
                    self.blank_rows.add((vid, identity))
                    continue
                self.skip_rows.add((vid, identity))
                yt_id=str(row.get('youtube_id','')).strip()
                url=str(row.get('yt_video_url','')).strip()
                if not re.fullmatch(r'[A-Za-z0-9_-]{11}',yt_id):
                    match=re.search(r'(?:[?&]v=|youtu\.be/)([A-Za-z0-9_-]{11})(?:[?&#/]|$)',url)
                    yt_id=match.group(1) if match else ''
                actual_owner=self.store.video_owner(yt_id) if yt_id else None
                if actual_owner and actual_owner!=identity:
                    row['schedual_time']=''
                    existing=entry['success'].get(identity,{})
                    if existing.get('youtube_id') and self.store.video_owner(existing['youtube_id'])==identity:
                        entry['pending'].pop(identity,None)
                    else:
                        entry['success'].pop(identity,None)
                        entry['pending'][identity]={'error':f'Confirmed wrong channel: {yt_id} belongs to {actual_owner}, not {identity}'}
                    self.log(f'Rejected incorrect workbook history for {video.stem}: YouTube owner differs from selected channel')
                    continue
                completed=status in ('uploaded','done','scheduled','success','completed') or status.startswith('done;')
                if yt_id and (completed or row.get('upload_time') or url):
                    result=entry['success'].setdefault(identity,{})
                    result.update(youtube_id=yt_id,youtube_url=url or f'https://www.youtube.com/watch?v={yt_id}',
                                  scheduled_time=row.get('schedual_time','') or result.get('scheduled_time',''),
                                  upload_time=row.get('upload_time','') or result.get('upload_time',''))
                    entry['pending'].pop(identity,None)
                    completed_count+=1
            self.log(f'{channel.get("channel_name",identity)}: {completed_count} completed workbook rows found; existing rows queue only when schedule, upload time and status are blank')
        # Clear only failures which prove that the API rejected the request.
        # Unknown network/interruption outcomes stay pending for safety, without a modal.
        for entry in self.state.values():
            for identity,pending in list(entry['pending'].items()):
                error=pending.get('error','').lower()
                if any(marker in error for marker in ('accessnotconfigured','has not been used in project','could not open youtube service','invalidtitle','invaliddescription','invalidtags','uploadlimitexceeded','quotaexceeded','wrong youtube login','destination is configured','confirmed wrong channel')):
                    entry['pending'].pop(identity,None)
        self.save()

    def schedule(self, identity, requested=''):
        # Original process_local_video/process_old_video reuse a row's existing
        # scheduled_time verbatim. Only blank cells use automatic gap calculation.
        if str(requested or '').strip():
            value=str(requested).strip()
            datetime.strptime(value,FMT)
            self.log(f'Schedule {identity}: using existing row time {value}')
            return value
        # Original rule: latest recorded schedule + random hour gap + minute
        # offset. Use now+the same gap only if that result is already past.
        prior = list(self.channel_schedules.get(identity, []))
        if not self.book:
            for entry in self.state.values():
                value = entry.get('success', {}).get(identity, {}).get('scheduled_time', '')
                try:
                    prior.append(datetime.strptime(value, FMT))
                except ValueError:
                    pass
        now=datetime.now()
        last=max(prior) if prior else now
        min_hours=float(self.backend.schedule_gap_min_hours)
        max_hours=float(self.backend.schedule_gap_max_hours)
        jitter=int(self.backend.schedule_gap_random_minutes)
        hours=random.uniform(min_hours,max_hours)
        minutes=random.randint(-jitter,jitter)
        gap=timedelta(hours=hours,minutes=minutes)
        next_time=last+gap
        if next_time<now:
            next_time=now+gap
        self.log(f'Schedule {identity}: last={last.strftime(FMT)}, gap={hours:.2f}h {minutes:+d}m, next={next_time.strftime(FMT)}')
        return next_time.strftime(FMT)

    def run(self, source, uploaded, channels, delay=0, use_sheets=False, metadata=None, max_videos=None, ingest_only=False, excel_path=None):
        options = dict(delay=delay, use_sheets=use_sheets, metadata=metadata,
                       max_videos=max_videos, ingest_only=ingest_only, excel_path=excel_path)
        if ingest_only and excel_path:
            from local_workbook import LocalWorkbook
            with LocalWorkbook(excel_path, defer_open=True).batch() as workbook:
                self._run(source, uploaded, channels, workbook=workbook, **options)
            if not self.stop.is_set():
                self.log("Library sync finished; upload phase skipped.")
            return
        self._run(source, uploaded, channels, **options)

    def _run(self, source, uploaded, channels, delay, use_sheets, metadata, max_videos,
             ingest_only, excel_path, workbook=None):
        source, uploaded=Path(source).resolve(),Path(uploaded).resolve()
        if not source.is_dir(): raise ValueError('Shared library folder does not exist')
        targets={}
        for key,c in channels.items():
            identity=c.get('youtube_channel_id') or c.get('channel_id') or key
            if identity in targets: raise ValueError('Duplicate destination channel')
            targets[identity]=dict(c,channel_id=c.get('channel_id') or key)
        if not targets: raise ValueError('Select at least one channel')
        # Scan existing archive too, without copying or moving any video/image.
        candidates=list(source.iterdir())
        if uploaded.is_dir() and uploaded!=source: candidates+=list(uploaded.iterdir())
        files={}
        for p in sorted(candidates,key=lambda x:str(x).casefold()):
            if not p.is_file() or p.suffix.lower() not in EXTENSIONS: continue
            digest=hashlib.sha256()
            with p.open('rb') as stream:
                for chunk in iter(lambda:stream.read(4*1024*1024),b''): digest.update(chunk)
            vid=digest.hexdigest()
            if vid in files: continue
            if any(v.stem==p.stem for v in files.values()):
                raise ValueError(f'Two different videos have the same title ID: {p.stem}')
            files[vid]=p
        legacy_metadata={}
        if workbook is not None:
            self.book = workbook
            self.master = read_rows(self.master_worksheet())
            self.log(f'Local Excel tracking: {workbook.path}')
        elif excel_path:
            from local_workbook import LocalWorkbook
            try:
                self.book=LocalWorkbook(excel_path)
                ws=self.master_worksheet()
                self.master=read_rows(ws)
                self.log(f'Local Excel tracking: {Path(excel_path).resolve()}')
            except Exception as e:
                self.book=None
                self.log(f'Excel unavailable; SQLite is safe. Sync again after closing Excel: {e}')
        elif use_sheets and self.backend.sheets_client:
            try:
                self.book=self.backend.sheets_client.open_by_key(self.backend.spreadsheet_id)
                ws=self.master_worksheet()
                self.master=read_rows(ws)
                for tab in {c.get('sheet_tab_name','') for c in channels.values()}:
                    if not tab or tab=='Videos':continue
                    try:
                        rows=self.book.worksheet(tab).get_all_values()
                        for row in rows[1:]:
                            if row and row[0]:legacy_metadata.setdefault(row[0],{'title':row[2] if len(row)>2 else row[0],'caption':row[3] if len(row)>3 else ''})
                    except Exception as e:self.log(f'Legacy metadata tab {tab} unavailable: {e}')
            except Exception as e:
                self.book=None
                self.log(f'Sheets unavailable; local metadata and SQLite tracking active: {e}')
        elif use_sheets:
            self.log('Sheets disconnected; SQLite tracking active. Sync will retry next run.')
        # Windows filenames cannot contain the question mark used in metadata IDs.
        # Only use the fallback when it identifies exactly one master row.
        aliases = {}
        for master_id in self.master:
            aliases.setdefault(master_id.rstrip('?').rstrip(), []).append(master_id)
        if self.master:
            order={video_id:i for i,video_id in enumerate(self.master)}
            files=dict(sorted(files.items(),key=lambda item:order.get(item[1].stem,len(order))))
        infos={}
        for vid,video in files.items():
            info={'video_id':video.stem,'title':video.stem,'caption':''}
            info.update(self.store.metadata(vid))
            info.update(legacy_metadata.get(video.stem,{}));info.update((metadata or {}).get(video.name,{}))
            info['video_id']=video.stem
            master_id = video.stem
            if master_id not in self.master:
                candidates = aliases.get(master_id, [])
                if len(candidates) > 1:
                    raise ValueError(f'Ambiguous metadata ID for {video.name}: {candidates}')
                if candidates:
                    master_id = candidates[0]
            master=self.master.get(master_id)
            if master: info.update(title=master.get('title') or video.stem,caption=master.get('description',''),tags=master.get('tags',''))
            # video_id is the common filename stem for both assets.
            # Sheet filename/thumbnail cells are generated output, never lookup inputs.
            images=[p for p in video.parent.iterdir() if p.is_file() and p.stem.casefold()==video.stem.casefold() and p.suffix.lower() in ('.png','.jpg','.jpeg')]
            info['thumbnail']=str(images[0]) if len(images)==1 else ''
            if len(images)>1: self.log(f'Multiple thumbnails for {video.name}; keep only one image')
            self.store.add_video(vid,video,info);infos[vid]=info
            self.state.setdefault(vid,{'filename':video.name,'success':{},'pending':{}})
            # filename is optional user input: resolve from video_id/file stem,
            # then fill the real detected filename in the master sheet.
            if self.book and (not master or master.get('filename','') != video.name or master.get('thumbnail','') != (Path(info['thumbnail']).name if info['thumbnail'] else '')):
                try:
                    values = self.master_values(video, info, master)
                    values[0] = master_id
                    self.upsert(self.master_ws, self.master_headers, values)
                except Exception as e:self.log(f'Master Videos sync pending: {e}')
        # Register AFTER discovery so 'future' excludes the existing library.
        for identity,c in targets.items():
            preferred = (c.get('sheet_tab_name') or '').strip() or None
            self.store.register(identity,c.get('channel_name',identity),c.get('library_policy','all'),preferred_tab=preferred)
            self.log(f'Tracking tab for {c.get("channel_name",identity)}: {self.store.known(identity)[2]}')
        self.reconcile_channel_history(files,targets)
        if max_videos is not None:
            first_identity = next(iter(targets))
            tracker_order = {key: index for index, key in enumerate(self.channel_rows.get(first_identity, {}))}
            files = dict(sorted(files.items(), key=lambda item: tracker_order.get(item[1].stem, len(tracker_order))))
        self.save()
        if self.book:
            for vid, video in files.items():
                if self.stop.is_set():
                    return
                entry = self.state[vid]
                for identity, channel in targets.items():
                    if (vid, identity) in self.skip_rows or not self.store.eligible(vid, identity):
                        continue
                    if ingest_only or video.stem not in self.channel_rows.get(identity, {}):
                        blank = (vid, identity) in self.blank_rows
                        self.mirror(video, infos[vid], identity, channel,
                                    {} if blank else entry['success'].get(identity, {}),
                                    None if blank else entry['pending'].get(identity))
        if ingest_only:
            if workbook is None:
                self.log("Library sync finished; upload phase skipped.")
            return
        blocked_channels=set()
        limits = {}
        if excel_path and self.book and LIMIT_TAB in self.book.worksheet_titles():
            for identity, row in read_rows(self.book.worksheet(LIMIT_TAB)).items():
                try:
                    limits[identity] = datetime.fromisoformat(row.get('retry_after', ''))
                except ValueError:
                    self.log(f'Invalid upload limit reset time for {identity}')

        def pause_channel(identity, channel, retry_after):
            name = channel.get('channel_name', identity)
            if self.on_limit:
                self.on_limit(identity, retry_after.isoformat())
            self.log(f'Upload cooldown: {name}, retry after {retry_after.strftime(FMT)}; other channels continue')
            if excel_path and self.book and limits.get(identity) != retry_after:
                try:
                    ws = self.worksheet(LIMIT_TAB, LIMIT_HEADERS)
                    self.upsert(ws, LIMIT_HEADERS, [identity, name, retry_after.isoformat()])
                except Exception as error:
                    self.log(f'Could not save Excel cooldown for {name}: {error}')
            limits[identity] = retry_after

        for identity, channel in targets.items():
            retry_after = limits.get(identity)
            if retry_after and retry_after > datetime.now():
                pause_channel(identity, channel, retry_after)
            elif self.backend.is_channel_in_quota_cooldown(channel['channel_id']):
                hours = self.backend.get_quota_cooldown_remaining(channel['channel_id'])
                pause_channel(identity, channel, datetime.now() + timedelta(hours=hours))
        upload_attempted=False
        count=0
        def eligible(vid, identity):
            entry = self.state[vid]
            return (
                self.store.eligible(vid, identity)
                and (vid, identity) not in self.skip_rows
                and ((vid, identity) in self.blank_rows
                     or (identity not in entry['success'] and identity not in entry['pending']))
            )

        if max_videos is None:
            queues = []
            for identity, channel in targets.items():
                order = {key: index for index, key in enumerate(self.channel_rows.get(identity, {}))}
                pending = [
                    (vid, video, {identity: channel})
                    for vid, video in files.items() if eligible(vid, identity)
                ]
                pending.sort(key=lambda job: order.get(job[1].stem, len(order)))
                queues.append(pending)
            jobs = (job for rotation in zip_longest(*queues) for job in rotation if job is not None)
        else:
            # Single-video mode still broadcasts the same video to its eligible channels.
            jobs = ((vid, video, targets) for vid, video in files.items())

        for vid,video,candidates in jobs:
            if self.stop.is_set(): break
            info=infos[vid];entry=self.state[vid]
            active = {
                identity: channel for identity, channel in candidates.items()
                if identity not in blocked_channels
                and limits.get(identity, datetime.min) <= datetime.now()
                and eligible(vid, identity)
            }
            if not active or (max_videos is not None and count >= max_videos):
                continue
            count += 1
            self.log(f'LIBRARY: {video.name} -> {len(active)} eligible channels for this turn')
            data=None
            for identity,c in active.items():
                if self.stop.is_set(): return
                if identity in blocked_channels:continue
                result = {}
                if not result:
                    if self.backend.is_channel_in_quota_cooldown(c['channel_id']):
                        self.log(f'Quota cooldown: {c.get("channel_name",identity)}; other destinations continue')
                        continue
                    # One interval between actual uploads, including video boundaries.
                    # Completed/skipped rows and the final upload add no idle wait.
                    if upload_attempted and delay > 0:
                        self.log(f'Waiting {delay / 60:g} min before next upload...')
                        if self.stop.wait(delay):
                            return
                    if self.stop.is_set():
                        return
                    if data is None:data=video.read_bytes()
                    requested=self.channel_rows.get(identity,{}).get(video.stem,{}).get('schedual_time','')
                    gmail = str(c.get('gmail') or '').strip()
                    account = f' ({gmail})' if gmail else ''
                    self.log(f'CHANNEL: {c.get("channel_name",identity)}{account} | VIDEO: {video.name}')
                    schedule=self.schedule(identity,requested)
                    entry['success'].pop(identity, None)
                    entry['pending'][identity]={'started':datetime.now().isoformat(),'schedule':schedule}
                    self.save()
                    upload_attempted=True
                    result=self.backend.upload_to_youtube(c,data,info,schedule)
                    if not result or not result.get('youtube_id'):
                        if getattr(self.backend, 'last_upload_limit_rejected', False):
                            entry['pending'].pop(identity, None)
                            self.save()
                            hours = self.backend.get_quota_cooldown_remaining(c['channel_id'])
                            pause_channel(identity, c, datetime.now() + timedelta(hours=hours))
                            continue
                        entry['pending'][identity]['error']=getattr(self.backend,'last_upload_error','Upload not confirmed')
                        if 'wrong youtube login' in entry['pending'][identity]['error'].lower():
                            blocked_channels.add(identity)
                            self.log(f'Channel {c.get("channel_name",identity)} blocked for this run: wrong authenticated channel')
                        self.save();self.mirror(video,info,identity,c,{},entry['pending'][identity]);continue
                    result=dict(result,scheduled_time=schedule,upload_time=datetime.now().strftime(FMT))
                    self.store.set_video_owner(result['youtube_id'],identity)
                    entry['success'][identity]=result;entry['pending'].pop(identity,None);self.save()
                    if self.on_upload:
                        self.on_upload(identity, result['youtube_id'])
                    self.channel_schedules.setdefault(identity, []).append(datetime.strptime(schedule, FMT))
                    self.mirror(video,info,identity,c,result)
                    self.log(f'Uploaded to {c.get("channel_name",identity)}: {result["youtube_url"]}')
                else:self.log(f'Already uploaded: {c.get("channel_name",identity)}')
                if info['thumbnail']:
                    image=Path(info['thumbnail']);image_hash=hashlib.sha256(image.read_bytes()).hexdigest()
                    if result.get('thumbnail_sha256')!=image_hash:
                        if self.backend.set_video_thumbnail(c,result['youtube_id'],image,self.stop):
                            result['thumbnail_sha256']=image_hash;result.pop('thumbnail_error',None)
                        else:result['thumbnail_error']='Thumbnail failed; retry separately on next run'
                        self.save();self.mirror(video,info,identity,c,result)
        self.log('Library run complete. Videos remain in their original folders for future channels.')
