"""Same channel management as the original tool, with a video-first queue."""
import json
import threading
from pathlib import Path
import sys

import os

import tkinter as tk
from tkinter import filedialog, messagebox
from tiktok_youtube_gui import TikTokYouTubeGUI
from process_runner import QueueProcess
from library_store import LibraryStore
from niche_profiles import NicheMixin
from studio_layout import StudioLayout

BASE = Path(__file__).resolve().parent

class BroadcastGUI(StudioLayout, NicheMixin, TikTokYouTubeGUI):
    def log(self, message, level='info'):
        # Worker stdout carries plain text; restore the original GUI highlights.
        if level == 'info' and any(marker in message for marker in (
                'CHANNEL:', 'Schedule ', 'Local time:', 'UTC time:',
                'Upload started', 'Upload progress:', 'Uploaded successfully!',
                'Uploaded to ', 'Verified destination channel:', 'Thumbnail set:')):
            level = 'green'
        super().log(message, level)

    def build_controls(self, parent):
        # Build exactly the original upload controls and their variables.
        super().build_controls(parent)
        self.broadcast_stop = threading.Event()
        self.monitor_active = False
        self._closing = False
        self._selected_targets = None
        self._one_video = False
        self.session_uploads = {}
        self.session_limits = {}
        settings = BASE / 'broadcast_config.json'
        self.broadcast_config = json.loads(settings.read_text(encoding='utf-8-sig')) if settings.exists() else {}
        initial_source=self.broadcast_config.get('source','')
        if not initial_source:
            initial_source=next((c.get('video_source_folder','') for c in self.channels_config.values() if c.get('enabled',True)), '')
        self.source_var = tk.StringVar(value=initial_source)
        self.uploaded_var = tk.StringVar(value=self.broadcast_config.get('uploaded',''))
        self.tiktok_var = tk.StringVar()
        self.use_sheets_var = tk.BooleanVar(value=True)
        host=getattr(self,'library_page',parent)
        library = tk.LabelFrame(host, text='Videos & thumbnails',padx=12,pady=10)
        library.pack(fill='x',pady=5)
        tk.Label(library,text='Shared media folder for this niche').pack(anchor='w',pady=(0,6))
        row=tk.Frame(library);row.pack(fill='x',pady=(0,8))
        tk.Entry(row,textvariable=self.source_var,width=32).pack(side='left',fill='x',expand=True)
        tk.Button(row,text='Browse',command=lambda:self.browse_folder(self.source_var)).pack(side='right',padx=(6,0))
        actions=tk.Frame(library);actions.pack(anchor='w',pady=3)
        tk.Button(actions,text='Save folder',command=self.save_shared_folder).pack(side='left',padx=(0,6))
        tk.Button(actions,text='Sync Videos',command=self.sync_library_only).pack(side='left')
        tk.Button(library,text='Include existing videos…',command=self.include_existing).pack(anchor='w',pady=(6,0))
        tracking=tk.LabelFrame(host,text='Metadata & upload results',padx=12,pady=10)
        tracking.pack(fill='x',pady=5)
        self.tracking_mode=tk.StringVar(value=self.broadcast_config.get('tracking_mode','google'))
        self.excel_var=tk.StringVar(value=self.broadcast_config.get('excel_path',str(BASE/'VideoLibrary.xlsx')))
        modes=tk.Frame(tracking);modes.pack(anchor='w',pady=(0,8))
        for label,value in [('Google Sheets','google'),('Local Excel','excel')]:
            tk.Radiobutton(modes,text=label,variable=self.tracking_mode,value=value,command=self.save_tracking).pack(side='left',padx=(0,10))
        tk.Label(tracking,text='Excel workbook').pack(anchor='w')
        tk.Entry(tracking,textvariable=self.excel_var,width=32).pack(fill='x',pady=(4,8))
        tk.Button(tracking,text='Choose workbook…',command=self.browse_excel).pack(anchor='w')
        self.install_niche_settings(host)
        self.ingest_requested=False
        if (BASE / 'mobile_dashboard.enabled').is_file():
            self.root.after_idle(self.restore_mobile_dashboard)


    def save_shared_folder(self):
        folder=self.source_var.get().strip()
        if not folder or not Path(folder).is_dir():
            messagebox.showerror('Shared folder','Select the folder containing videos and same-name thumbnails.')
            return
        path=BASE/'broadcast_config.json'
        cfg=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
        cfg['source']=folder
        path.write_text(json.dumps(cfg,indent=2),encoding='utf-8')
        self.save_niche_settings()
        self.log(f'Shared videos + thumbnails folder saved for all channels: {folder}')

    def save_tracking(self):
        path=BASE/'broadcast_config.json'
        cfg=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
        cfg.update(tracking_mode=self.tracking_mode.get(),excel_path=self.excel_var.get().strip())
        path.write_text(json.dumps(cfg,indent=2),encoding='utf-8')
        self.save_niche_settings()
        if self.uploader and self.tracking_mode.get()=='excel':self.uploader.sheets_client=None

    def browse_excel(self):
        result=filedialog.asksaveasfilename(title='Select existing or create local workbook',defaultextension='.xlsx',filetypes=[('Excel workbook','*.xlsx')],initialfile='VideoLibrary.xlsx',confirmoverwrite=False)
        if result:
            self.excel_var.set(result)
            self.tracking_mode.set('excel')
            self.save_tracking()

    def include_existing(self):
        if self.is_running:return
        from tiktok_youtube_gui import ChannelSelectionDialog
        result=ChannelSelectionDialog(self.root,self.visible_channels()).show()
        if not result:return
        store=LibraryStore(BASE/'library.sqlite3',BASE/'broadcast_state.json')
        for key in result['channels']:
            c=self.channels_config[key]
            state=self.niche_state_path(c.get('niche_id','default'))
            store=LibraryStore(state.with_name('library.sqlite3'),state)
            identity=c.get('youtube_channel_id') or c.get('channel_id') or key
            store.register(identity,c.get('channel_name',identity),'all')
            store.sync_policy(identity,'all')
        self.log('Selected channels now include all existing library videos. Successful uploads will still be skipped.')

    def refresh_all_data(self):
        self.ensure_niches()
        visible=self.visible_channels()
        keys={c.get('niche_id','default') for c in visible.values()}
        videos=uploads=0
        for key in keys:
            state=self.niche_state_path(key)
            store=LibraryStore(state.with_name('library.sqlite3'),state)
            with store.connect() as db:
                videos+=db.execute('SELECT COUNT(*) FROM videos').fetchone()[0]
                identities=[c.get('youtube_channel_id') or c.get('channel_id') or k for k,c in visible.items() if c.get('niche_id','default')==key]
                if identities:
                    uploads+=db.execute("SELECT COUNT(*) FROM uploads WHERE status='success' AND channel IN ("+','.join('?' for _ in identities)+")",identities).fetchone()[0]
        self.stat_labels['Videos'].config(text=str(videos))
        self.stat_labels['Uploaded'].config(text=str(uploads))
        self.stat_labels['Channels'].config(text=str(sum(bool(c.get('enabled',True)) for c in self.channels_config.values())))
        self.refresh_channels()
        self.log(f'Library: {videos} unique videos; {uploads} successful channel uploads')

    def sync_library_only(self):
        visible = self.visible_channels()
        selected = self.tree.selection()
        if selected:
            channels = {key: visible[key] for key in selected if key in visible}
        else:
            channels = {key: channel for key, channel in visible.items()
                        if channel.get('enabled', True)}
        self.sync_tracking_channels(channels)

    def reset_excel_upload_fields(self):
        from local_workbook import UPLOAD_RESET_FIELDS, reset_upload_columns

        title = 'Reset Excel Upload Fields'
        if self.is_running or (self.automation_thread and self.automation_thread.is_alive()):
            messagebox.showinfo(title, 'Wait until the active queue finishes.')
            return
        paths = {
            Path(profile['excel_path']).expanduser().resolve()
            for profile in self.niches.values()
            if profile.get('tracking_mode') == 'excel' and profile.get('excel_path')
        }
        if not paths:
            messagebox.showinfo(title, 'No Excel workbooks are configured.')
            return
        if not messagebox.askyesno(
            title,
            f'Clear {", ".join(UPLOAD_RESET_FIELDS)} in channel tabs '
            f'across {len(paths)} configured Excel workbook(s)? Videos may upload again.',
            icon='warning',
        ):
            return
        cleared = 0
        failures = []
        for path in sorted(paths):
            try:
                count = reset_upload_columns(path)
                cleared += count
                self.log(f'Excel upload fields reset: {path.name} ({count} cells cleared)')
            except Exception as error:
                failures.append(f'{path.name}: {error}')
        summary = f'Cleared {cleared} upload cells.'
        if failures:
            messagebox.showerror(title, summary + '\n\n' + '\n'.join(failures))
        else:
            messagebox.showinfo(title, summary)

    def sync_new_channel(self, channel_id):
        self.sync_tracking_channels({channel_id: self.channels_config[channel_id]})

    def sync_tracking_channels(self, channels):
        if self._closing:
            return
        if self.is_running or (self.automation_thread and self.automation_thread.is_alive()):
            messagebox.showinfo('Sync Videos', 'The queue is busy. Use Sync Videos when it finishes.')
            return
        if not channels:
            messagebox.showerror('Sync Videos', 'Select a niche with an enabled channel.')
            return
        try:
            jobs = self.niche_jobs(channels, {'ingest_only': True})
        except ValueError as error:
            messagebox.showerror('Sync Videos', str(error))
            return
        self.launch_queue(jobs)

    def sync_shared_source(self):
        enabled=[c for c in self.channels_config.values() if c.get('enabled',True)]
        if not enabled: raise ValueError('Enable at least one channel')
        shared=enabled[0]
        self.tiktok_var.set(shared.get('tiktok_username','') if shared.get('source_type')=='tiktok' else '')
        self.use_sheets_var.set(not shared.get('sheet_free_mode',False))

    def process_selected_channels(self):
        from tiktok_youtube_gui import ChannelSelectionDialog
        if self.is_running:
            return
        result = ChannelSelectionDialog(self.root, self.visible_channels()).show()
        if result:
            self._selected_targets = set(result['channels'])
            self._one_video = result['mode'] == 'single'
            self.start_automation()

    def refresh_channels(self):
        super().refresh_channels()
        if hasattr(self,'niche_filter') and self.niche_filter.get()!='All niches':
            visible={c.get('channel_name') for c in self.visible_channels().values()}
            for item in self.tree.get_children():
                if self.tree.item(item)['values'][1] not in visible:self.tree.delete(item)
        if hasattr(self,'niches'):
            by_name={c.get('channel_name'):self.niches.get(c.get('niche_id'),{}).get('name','Default') for c in self.channels_config.values()}
            for item in self.tree.get_children():
                values=list(self.tree.item(item)['values'])[:4]
                channel = self.channels_config[item]
                identity = channel.get('youtube_channel_id') or channel.get('channel_id') or item
                values[3] = self.session_upload_text(identity)
                self.tree.item(item,values=values+[by_name.get(values[1],'Default')])
        if not hasattr(self, 'broadcast_choices'):
            return
        previous = {key: var.get() for key, var in self.channel_flags.items()}
        for widget in self.broadcast_choices.winfo_children():
            widget.destroy()
        self.channel_flags = {}
        for key, channel in self.channels_config.items():
            var = tk.BooleanVar(value=previous.get(key, channel.get('enabled', True)))
            self.channel_flags[key] = var
            tk.Label(self.broadcast_choices, text=('Enabled: ' if channel.get('enabled', True) else 'Disabled: ') + channel.get('channel_name', key)).pack(anchor='w')

    def browse_folder(self, variable):
        result = filedialog.askdirectory()
        if result:
            variable.set(result)

    def build_live_monitor(self, parent):
        super().build_live_monitor(parent)

    def toggle_live_monitor(self):
        self.monitor_active = not self.monitor_active
        self.monitor_status_label.config(text='Active' if self.monitor_active else 'Stopped')
        if self.monitor_active:
            self.poll_broadcast()

    def manual_check_selected(self):
        self.process_selected_channels()

    def poll_broadcast(self):
        if not self.monitor_active:
            return
        if not self.is_running and self.uploader:
            self.start_automation()
        self.root.after(max(1, int(self.monitor_interval_var.get())) * 60000, self.poll_broadcast)

    def review_pending(self):
        if self.is_running:
            return
        path = BASE / 'broadcast_state.json'
        store=LibraryStore(BASE / 'library.sqlite3',path)
        state=store.load_state()
        for entry in state.values():
            for identity in list(entry['pending']):
                answer = messagebox.askyesnocancel('Check YouTube first', f"{entry['filename']}\nChannel: {identity}\n\nIs this video already uploaded?\nYes: enter YouTube video ID.\nNo: allow a fresh retry.\nCancel: leave unresolved.")
                if answer is None:
                    continue
                if answer:
                    from tkinter.simpledialog import askstring
                    video_id = askstring('YouTube video ID', 'Enter the actual YouTube video ID:')
                    if not video_id or len(video_id.strip()) != 11:
                        continue
                    video_id = video_id.strip()
                    entry['success'][identity] = {'youtube_id': video_id, 'youtube_url': f'https://www.youtube.com/watch?v={video_id}'}
                del entry['pending'][identity]
        store.save_state(state)
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(state, indent=2), encoding='utf-8')
        temp.replace(path)

    def prepare_tiktok(self, source, uploaded, username):
        import hashlib
        folder = Path(source)
        folder.mkdir(parents=True, exist_ok=True)
        index_path = BASE / 'tiktok_downloads.json'
        index = json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists() else {}
        videos = self.uploader.filter_recent_videos(self.uploader.fetch_tiktok_videos(username), self.uploader.fetch_hours_limit)
        for video in videos:
            if self.broadcast_stop.is_set():
                return
            video_id = str(video.get('video_id') or video.get('id') or '')
            if not video_id or not video_id.isdigit():
                continue
            if video_id in index:
                continue
            destination = folder / f'tiktok_{video_id}.mp4'
            if destination.exists() or (Path(uploaded) / destination.name).exists():
                continue
            data = self.uploader.download_video_binary(video.get('play') or video.get('download_addr') or '', video_id)
            if not data:
                self.log(f'TikTok download failed: {video_id}', 'warning')
                continue
            temporary = destination.with_suffix('.part')
            temporary.write_bytes(data)
            temporary.replace(destination)
            index[video_id] = {'sha256': hashlib.sha256(data).hexdigest(), 'info': {
                'video_id': video_id,
                'title': video.get('title') or video.get('desc') or video_id,
                'caption': video.get('desc') or video.get('title') or '',
                'tiktok_url': f'https://www.tiktok.com/@{username}/video/{video_id}'}}

            temp_index = index_path.with_suffix('.tmp')
            temp_index.write_text(json.dumps(index, indent=2), encoding='utf-8')
            temp_index.replace(index_path)
            self.log(f'Downloaded TikTok: {video_id}')

    def start_automation(self):
        if self._closing:
            return
        if self.is_running or (self.automation_thread and self.automation_thread.is_alive()):
            return
        if not self.uploader:
            messagebox.showerror('Loading', 'Wait for backend initialization.')
            return
        try:
            self.sync_shared_source()
            interval_minutes = self.upload_interval_minutes()
            delay = interval_minutes * 60
            username = self.tiktok_var.get().strip().lstrip('@')
            source, uploaded = self.source_var.get().strip(), self.uploaded_var.get().strip()
            if username:
                import re
                if not re.fullmatch(r'[A-Za-z0-9_.]+', username):
                    raise ValueError('Enter a TikTok username, not a URL')
                source = str(BASE / 'tiktok_queue' / username)
                uploaded = str(BASE / 'tiktok_uploaded' / username)
                Path(source).mkdir(parents=True, exist_ok=True)
            if not source:
                raise ValueError('Choose the shared library folder')
            if not uploaded:uploaded=source
            src, dst = Path(source).resolve(), Path(uploaded).resolve()
            if not src.is_dir():
                raise ValueError('Source folder does not exist')
            channels = {k: dict(v) for k, v in self.visible_channels().items() if v.get('enabled', True) and (self._selected_targets is None or k in self._selected_targets)}
            if not channels:
                raise ValueError('Enable at least one channel in channel settings')
        except ValueError as error:
            messagebox.showerror('Settings', str(error))
            return
        store=LibraryStore(BASE / 'library.sqlite3', BASE / 'broadcast_state.json')
        for key,c in channels.items():
            identity=c.get('youtube_channel_id') or c.get('channel_id') or key
            state=self.niche_state_path(c.get('niche_id','default'));state.parent.mkdir(parents=True,exist_ok=True)
            store=LibraryStore(state.with_name('library.sqlite3'),state)
            if not store.known(identity):
                history=store.load_state()
                if any(identity in e['success'] or identity in e['pending'] for e in history.values()):
                    c['library_policy']='all'
                else:
                    answer=messagebox.askyesnocancel('New channel library', f"{c.get('channel_name',identity)}: upload existing library videos?\nYes: all existing and future videos.\nNo: only files first discovered after this library run.\nCancel: do not start.")
                    if answer is None:return
                    c['library_policy']='all' if answer else 'future'
        # Channel workbook history is reconciled automatically in the worker.
        username = self.tiktok_var.get().strip().lstrip('@')
        excel_path=self.excel_var.get().strip() if self.tracking_mode.get()=='excel' else None
        if self.tracking_mode.get()=='excel' and not excel_path:
            messagebox.showerror('Workbook','Choose a local .xlsx file')
            return
        if excel_path and Path(excel_path).suffix.lower()!='.xlsx':
            messagebox.showerror('Workbook','Choose an .xlsx workbook')
            return
        self.save_tracking()
        use_sheets = self.tracking_mode.get()=='google' and self.use_sheets_var.get()
        cfg = dict(self.config)
        cfg.update({
            'credentials_folder': self.creds_entry.get().strip(),
            'spreadsheet_url': self.sheets_entry.get().strip(),
            'channel_interval_minutes': interval_minutes,
            'schedule_gap_min_hours': float(self.min_hours_var.get()),
            'schedule_gap_max_hours': float(self.max_hours_var.get()),
            'schedule_gap_random_minutes': float(self.random_minutes_var.get()),
            'fetch_hours_limit': 0 if int(self.fetch_hours_var.get()) >= 999999 else int(self.fetch_hours_var.get()),
        })
        (BASE / 'tiktok_uploader_config.json').write_text(json.dumps(cfg, indent=2), encoding='utf-8')
        self.uploader.credentials_folder = Path(cfg['credentials_folder'])
        self.uploader.spreadsheet_url = cfg['spreadsheet_url']
        self.uploader.spreadsheet_id = self.uploader.spreadsheet_url.split('/d/',1)[-1].split('/')[0]
        self.uploader.channel_interval_minutes = cfg['channel_interval_minutes']
        self.uploader.schedule_gap_min_hours = cfg['schedule_gap_min_hours']
        self.uploader.schedule_gap_max_hours = cfg['schedule_gap_max_hours']
        self.uploader.schedule_gap_random_minutes = cfg['schedule_gap_random_minutes']
        self.uploader.fetch_hours_limit = cfg['fetch_hours_limit']
        (BASE / 'broadcast_config.json').write_text(json.dumps({**json.loads((BASE/'broadcast_config.json').read_text(encoding='utf-8-sig')), 'source': self.source_var.get().strip(), 'uploaded': self.uploaded_var.get().strip(), 'tiktok_username': username, 'use_sheets': use_sheets, 'tracking_mode':self.tracking_mode.get(), 'excel_path':self.excel_var.get().strip()}, indent=2), encoding='utf-8')
        phase_mode = self.phase_mode.get()
        ingest_only=self.ingest_requested or phase_mode=='phase1'
        self.ingest_requested=False
        payload = dict(source=source, uploaded=uploaded, channels=channels, delay=delay,
                       use_sheets=use_sheets, username=username,
                       max_videos=1 if self._one_video else None,
                       ingest_only=ingest_only, excel_path=excel_path)
        try:jobs=self.niche_jobs(channels,payload)
        except ValueError as error:
            messagebox.showerror('Niche settings',str(error));return
        self.launch_queue(jobs)

    def build_analytics_dashboard(self, parent):
        from tkinter import ttk
        self.analytics_filter = tk.StringVar(value='All channels')
        selector = ttk.Combobox(parent, textvariable=self.analytics_filter, state='readonly',
                                values=['All channels'])
        selector.pack(anchor='w', pady=(0, 8))
        self.analytics_selector = selector
        selector.bind('<<ComboboxSelected>>', lambda _: self.render_analytics_dashboard())
        columns = ('channel', 'niche', 'views', 'watch', 'subscribers', 'recent', 'status')
        self.analytics_tree = ttk.Treeview(parent, columns=columns, show='headings', height=8)
        for col, label, width in zip(columns,
                ('Channel', 'Niche', 'Views · 28d', 'Watch hrs · 28d', 'Net subs · 28d', 'Est. views · 48h', 'Status'),
                (170, 100, 95, 100, 95, 110, 115)):
            self.analytics_tree.heading(col, text=label)
            self.analytics_tree.column(col, width=width, minwidth=60)
        self.analytics_tree.pack(fill='x')
        self.analytics_tree.bind('<<TreeviewSelect>>', lambda _: self.render_channel_analytics())
        self.analytics_detail = tk.Label(parent, text='Select a channel to view its analytics.',
                                         justify='left', anchor='w', wraplength=690)
        self.analytics_detail.pack(fill='x', pady=12)
        tk.Button(parent, text='Phone dashboard', command=self.open_mobile_dashboard).pack(anchor='w')

    def ensure_analytics_service(self):
        from mobile_dashboard import MobileDashboard
        if not getattr(self, 'mobile_dashboard', None):
            self.mobile_dashboard = MobileDashboard(BASE, serve=False)
            self.poll_mobile_dashboard()
        return self.mobile_dashboard

    def render_analytics_dashboard(self):
        dashboard = getattr(self, 'mobile_dashboard', None)
        if not dashboard:
            return
        with dashboard.lock:
            channels = list(dashboard.state['channels'])
            analytics = dict(dashboard.analytics)
        self.analytics_selector.configure(values=['All channels', *sorted({c['niche'] for c in channels})])
        chosen = self.analytics_filter.get()
        rows = {c['id']: c for c in channels if chosen == 'All channels' or c['niche'] == chosen}
        tree = self.analytics_tree
        for item in tree.get_children():
            if item not in rows:
                tree.delete(item)
        for key, channel in rows.items():
            data = analytics.get(key, {})
            values = (channel['name'], channel['niche'],
                      *(self.analytics_number(data.get(k)) for k in ('views', 'hours', 'subs', 'views48')),
                      'In active queue' if channel.get('in_queue') else
                      'Disabled' if not channel['enabled'] else
                      'Needs attention' if data.get('error') else
                      'Ready' if data.get('through') else 'Loading')
            if tree.exists(key):
                tree.item(key, values=values)
            else:
                tree.insert('', 'end', iid=key, values=values)
        self.render_channel_analytics()

    @staticmethod
    def analytics_number(value):
        return '—' if value is None else f'{float(value):,g}' if isinstance(value, float) else f'{int(value):,}'

    def render_channel_analytics(self):
        selection = self.analytics_tree.selection()
        if not selection:
            self.analytics_detail.configure(text='Select a channel to view its analytics.')
            return
        dashboard = self.mobile_dashboard
        with dashboard.lock:
            data = dict(dashboard.analytics.get(selection[0], {}))
        rows = []
        if data.get('through'):
            rows.extend([f"Processed period  {data['from_date']} to {data['through']}",
                         f"Total subscribers  {self.analytics_number(data.get('subscribers'))}"])
            daily = data.get('daily', [])[-7:]
            rows.extend(['Recent daily views', '  ·  '.join(f'{row[0][5:]}  {row[1]:,}' for row in daily)])
        if data.get('top'):
            rows.append('Top videos by views')
            rows.extend(f"• {video['title']}  ({video['views']:,})" for video in data['top'][:5])
        if data.get('recent'):
            rows.append('Latest published content')
            rows.extend(f"• {video['title']}  ({int(video['stats'].get('viewCount', 0)):,} views)"
                        for video in data['recent'][:5])
        if data.get('error'):
            rows.append(data['error'])
        self.analytics_detail.configure(text='\n'.join(rows) or 'Loading channel analytics…')

    def restore_mobile_dashboard(self):
        try:
            self.ensure_analytics_service().start_server()
        except OSError as error:
            self.log(f'Phone dashboard could not start: {error}', 'error')

    def open_mobile_dashboard(self):
        import subprocess
        import ipaddress

        dashboard = self.ensure_analytics_service()
        try:
            dashboard.start_server()
            (BASE / 'mobile_dashboard.enabled').touch()
        except OSError as error:
            messagebox.showerror('Phone dashboard', str(error))
            return
        try:
            command = (
                "$physical = @(Get-NetAdapter -Physical | Where-Object Status -eq Up | "
                "Select-Object -ExpandProperty ifIndex); "
                "Get-NetIPConfiguration | Where-Object { $_.InterfaceIndex -in $physical "
                "-and $_.IPv4DefaultGateway } | ForEach-Object { $_.IPv4Address.IPAddress }"
            )
            result = subprocess.run(
                ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                capture_output=True, text=True, check=True, timeout=15,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            address = next(str(ip) for line in result.stdout.splitlines() if line.strip()
                           for ip in [ipaddress.IPv4Address(line.strip())] if not ip.is_loopback)
        except (OSError, ValueError, StopIteration, subprocess.SubprocessError):
            messagebox.showerror('Phone dashboard', 'No active Wi-Fi or Ethernet address found. Connect this PC to the same network as your phone.')
            return
        url = f'http://{address}:{dashboard.server.server_port}/#{dashboard.token}'
        window = tk.Toplevel(self.root)
        window.title('Private phone dashboard')
        tk.Label(window, text='Open this private link on the same trusted Wi-Fi.').pack(padx=16, pady=10)
        entry = tk.Entry(window, width=78)
        entry.insert(0, url)
        entry.configure(state='readonly')
        entry.pack(padx=16, pady=5)

        def copy_link():
            self.root.clipboard_clear()
            self.root.clipboard_append(url)

        tk.Button(window, text='Copy link', command=copy_link).pack(side='left', padx=16, pady=12)
        tk.Button(window, text='Turn off dashboard',
                  command=lambda: (self.disable_mobile_dashboard(forget=True), window.destroy())).pack(side='right', padx=16)

    def disable_mobile_dashboard(self, forget=False):
        if forget:
            (BASE / 'mobile_dashboard.enabled').unlink(missing_ok=True)
        dashboard = getattr(self, 'mobile_dashboard', None)
        if dashboard:
            dashboard.close()

    def poll_mobile_dashboard(self):
        import queue

        dashboard = getattr(self, 'mobile_dashboard', None)
        if not dashboard or self._closing:
            return
        message = None
        try:
            action, ids = dashboard.commands.get_nowait()
        except queue.Empty:
            pass
        else:
            try:
                if action == 'stop':
                    self.stop_automation()
                    message = 'Stop requested.'
                else:
                    self.start_mobile_channels(ids)
                    message = 'Upload queue started.'
            except (ValueError, OSError) as error:
                message = str(error)
        credentials = self.uploader.credentials_folder if self.uploader else None
        dashboard.poll(self.channels_config, credentials, self.is_running, message, getattr(self, 'niches', {}),
                       getattr(self, 'analytics_active_ids', ()) if self.is_running else ())
        if getattr(self, 'studio_current', None) == 'Analytics Dashboard':
            self.render_analytics_dashboard()
        self.root.after(1000, self.poll_mobile_dashboard)

    def start_mobile_channels(self, ids):
        if self.is_running or (self.automation_thread and self.automation_thread.is_alive()):
            raise ValueError('The upload queue is already active.')
        if not self.uploader:
            raise ValueError('Wait for MultiUploader to finish loading on the PC.')
        channels = {key: dict(self.channels_config[key]) for key in ids
                    if key in self.channels_config and self.channels_config[key].get('enabled', True)}
        if not channels or set(channels) != set(ids):
            raise ValueError('Select enabled channels.')
        for key, channel in channels.items():
            state = self.niche_state_path(channel.get('niche_id', 'default'))
            identity = channel.get('youtube_channel_id') or channel.get('channel_id') or key
            state.parent.mkdir(parents=True, exist_ok=True)
            if not LibraryStore(state.with_name('library.sqlite3'), state).known(identity):
                raise ValueError(f"Run Sync Videos for {channel.get('channel_name', key)} on the PC first.")
        delay = self.upload_interval_minutes() * 60
        jobs = self.niche_jobs(channels, dict(delay=delay, max_videos=None, ingest_only=False))
        self.launch_queue(jobs)

    def session_upload_text(self, identity):
        from datetime import datetime
        count = len(self.session_uploads.get(identity, ()))
        retry_after = self.session_limits.get(identity)
        if retry_after and retry_after > datetime.now():
            return f'{count} · Limit until {retry_after:%d %b %H:%M}'
        return str(count)

    def update_session_upload_cell(self, identity):
        for key, channel in self.channels_config.items():
            destination = channel.get('youtube_channel_id') or channel.get('channel_id') or key
            if destination == identity and self.tree.exists(key):
                self.tree.set(key, 'Last Upload', self.session_upload_text(identity))

    def record_session_upload(self, identity, video_id):
        self.session_uploads.setdefault(identity, set()).add(video_id)
        self.update_session_upload_cell(identity)

    def record_session_limit(self, identity, timestamp):
        from datetime import datetime
        retry_after = datetime.fromisoformat(timestamp)
        self.session_limits[identity] = retry_after
        self.update_session_upload_cell(identity)
        delay_ms = max(1, int((retry_after - datetime.now()).total_seconds() * 1000) + 1)
        self.root.after(delay_ms, self.update_session_upload_cell, identity)

    def launch_queue(self, jobs):
        self.analytics_active_ids = {key for job in jobs for key in job.get('channels', {})}
        self.broadcast_stop.clear()
        if self.uploader:
            self.uploader.stop_requested = False
        self.is_running = True
        self.btn_start.config(state='disabled')
        self.btn_stop.config(state='normal')
        self.queue_process = QueueProcess(self.broadcast_stop)

        def worker_log(message):
            if message.startswith('UPLOAD_CONFIRMED '):
                identity, video_id = json.loads(message.split(' ', 1)[1])
                self.root.after(0, self.record_session_upload, identity, video_id)
            elif message.startswith('UPLOAD_LIMIT '):
                identity, timestamp = json.loads(message.split(' ', 1)[1])
                self.root.after(0, self.record_session_limit, identity, timestamp)
            else:
                self.log(message)

        def worker():
            try:
                if len(jobs) > 1:
                    self.log('Niche queue order: ' + ' → '.join(job['niche_name'] for job in jobs))
                for job in jobs:
                    if self.broadcast_stop.is_set():break
                    self.log(f"Niche: {job['niche_name']} | Excel: {job.get('excel_path')} | Folder: {job['source']}")
                    try:
                        self.queue_process.run(job, worker_log)
                    except Exception as error:
                        if not self.broadcast_stop.is_set():
                            self.log(f"Niche {job['niche_name']} stopped: {error}", 'error')
            finally:
                self.root.after(0, self.finish_broadcast)
        self.automation_thread = threading.Thread(target=worker, daemon=True)
        self.automation_thread.start()

    def close_window(self):
        if self._closing:
            return
        self._closing = True
        self.disable_mobile_dashboard()
        self.stop_automation()
        self.btn_start.config(state='disabled')
        self.status_label.config(text='Cancelling upload and closing...')
        self._wait_until_closed()

    def _wait_until_closed(self):
        # Poll completion only: never send another Stop or schedule uploads here.
        if self.automation_thread and self.automation_thread.is_alive():
            self.root.after(500, self._wait_until_closed)
        else:
            self.root.destroy()

    def finish_broadcast(self):
        self.is_running = False
        self._selected_targets = None
        self._one_video = False
        self.btn_stop.config(state='disabled')
        if self._closing:
            return
        self.btn_start.config(state='normal')
        self.status_label.config(text='Queue stopped')
        self.refresh_all_data()

    def stop_automation(self):
        self.monitor_active = False
        if self.uploader:
            self.uploader.stop_requested = True
        self.btn_stop.config(state='disabled')
        if self.broadcast_stop.is_set():
            return
        self.broadcast_stop.set()
        runner = getattr(self, 'queue_process', None)
        if runner:
            runner.cancel()
        if self.is_running or (self.automation_thread and self.automation_thread.is_alive()):
            self.status_label.config(text='Cancelling upload...')
            self.log('Stop requested: cancelling active upload/network work now. Unconfirmed uploads remain protected from automatic retry.')

if __name__ == '__main__':
    import msvcrt
    instance_lock = (BASE / 'broadcast.lock').open('a+b')
    instance_lock.write(b'0')
    instance_lock.flush()
    instance_lock.seek(0)
    try:
        msvcrt.locking(instance_lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        raise SystemExit('This uploader is already open. Use the existing window.')
    root = tk.Tk()
    app = BroadcastGUI(root)
    root.title('Single Video Multichannel Uploader')
    root.protocol('WM_DELETE_WINDOW', app.close_window)
    root.mainloop()
