"""Persistent niche profiles and queue isolation for the YouTube uploader."""
import json
import uuid
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

class NicheMixin:
    def ensure_niches(self):
        if hasattr(self,'niches'):return
        path=Path(__file__).parent/'broadcast_config.json'
        cfg=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
        self.niches=cfg.get('niches') or {'default':dict(name='Default',source=cfg.get('source',''),excel_path=cfg.get('excel_path',''),tracking_mode=cfg.get('tracking_mode','excel'),spreadsheet_url=self.config.get('spreadsheet_url',''))}
        self.active_niche=cfg.get('active_niche','default')
        if self.active_niche not in self.niches:self.active_niche=next(iter(self.niches))
        for channel in self.channels_config.values():channel.setdefault('niche_id','default' if 'default' in self.niches else self.active_niche)

    def persist_niches(self):
        path=Path(__file__).parent/'broadcast_config.json'
        cfg=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
        cfg.update(niches=self.niches,active_niche=self.active_niche)
        temp=path.with_suffix('.tmp');temp.write_text(json.dumps(cfg,indent=2),encoding='utf-8');temp.replace(path)

    def create_niche(self,parent=None):
        self.ensure_niches()
        name=simpledialog.askstring('New niche','Niche name:',parent=parent or self.root)
        if not name or not name.strip():return None
        name=name.strip()
        existing=next((key for key,p in self.niches.items() if p['name'].casefold()==name.casefold()),None)
        if existing:return existing
        key=uuid.uuid4().hex[:12]
        self.niches[key]=dict(name=name,source='',excel_path='',tracking_mode='excel',spreadsheet_url='')
        self.persist_niches()
        self.refresh_niche_choices()
        return key

    def niche_field(self,parent,channel=None):
        self.ensure_niches()
        frame=tk.LabelFrame(parent,text='Channel niche',padx=10,pady=6)
        frame.pack(fill='x',padx=20,pady=8)
        key=(channel or {}).get('niche_id',self.active_niche)
        var=tk.StringVar(value=self.niches.get(key,self.niches[self.active_niche])['name'])
        box=ttk.Combobox(frame,textvariable=var,state='readonly',values=[p['name'] for p in self.niches.values()]);box.pack(side='left',fill='x',expand=True)
        def create():
            new=self.create_niche(parent.winfo_toplevel())
            if new:box.config(values=[p['name'] for p in self.niches.values()]);var.set(self.niches[new]['name'])
        tk.Button(frame,text='Create new niche',command=create).pack(side='right')
        return lambda:next(k for k,p in self.niches.items() if p['name']==var.get())

    def build_channels(self,parent):
        self.ensure_niches()
        bar=tk.Frame(parent);bar.pack(fill='x',pady=4)
        tk.Label(bar,text='Show channels:').pack(side='left')
        self.niche_filter=tk.StringVar(value='All niches')
        self.niche_filter_box=ttk.Combobox(bar,textvariable=self.niche_filter,state='readonly')
        self.niche_filter_box.pack(side='left',fill='x',expand=True)
        self.niche_filter_box.bind('<<ComboboxSelected>>',self.filter_niche)
        tk.Button(bar,text='New niche',command=self.create_niche).pack(side='right')
        self.refresh_niche_choices()
        super().build_channels(parent)
        self.tree.configure(columns=('Status','Channel','Token Age','Last Upload','Niche'))
        for column in ('Status','Channel','Token Age','Last Upload','Niche'):
            self.tree.heading(column,text=column)
        self.tree.heading('Last Upload', text='Uploads This Session')
        self.tree.column('Status',width=65,stretch=False)
        self.tree.column('Channel',width=250)
        self.tree.column('Niche',width=130)

    def filter_niche(self,event=None):
        name=self.niche_filter.get()
        if hasattr(self,'niche_settings_var') and name!='All niches':
            self.niche_settings_var.set(name);self.switch_niche()
        self.refresh_channels()

    def refresh_niche_choices(self):
        names=[p['name'] for p in self.niches.values()]
        if hasattr(self,'niche_filter_box'):self.niche_filter_box.config(values=['All niches']+names)
        if hasattr(self,'niche_settings_box'):self.niche_settings_box.config(values=names)

    def visible_channels(self):
        self.ensure_niches()
        name=self.niche_filter.get() if hasattr(self,'niche_filter') else 'All niches'
        return {k:c for k,c in self.channels_config.items() if name=='All niches' or self.niches.get(c.get('niche_id'),{}).get('name')==name}

    def install_niche_settings(self,parent):
        self.ensure_niches()
        bar=tk.LabelFrame(parent,text='Niche library settings');bar.pack(fill='x',pady=5)
        self.niche_settings_var=tk.StringVar(value=self.niches[self.active_niche]['name'])
        self.niche_settings_box=ttk.Combobox(bar,textvariable=self.niche_settings_var,state='readonly',values=[p['name'] for p in self.niches.values()]);self.niche_settings_box.pack(side='left',fill='x',expand=True,padx=(0,8))
        self.niche_settings_box.bind('<<ComboboxSelected>>',self.switch_niche)
        tk.Button(bar,text='Save niche',command=self.save_niche_settings).pack(side='right')
        tk.Button(bar,text='Create new niche',command=self.create_library_niche).pack(side='right',padx=(0,6))
        self.load_niche_settings()

    def create_library_niche(self):
        thread=getattr(self,'automation_thread',None)
        if self.is_running or (thread and thread.is_alive()):
            messagebox.showwarning('Uploading','Stop the current run before creating or switching a niche.')
            return
        key=self.create_niche()
        if key:
            self.niche_settings_var.set(self.niches[key]['name'])
            self.switch_niche()

    def load_niche_settings(self):
        profile=self.niches[self.active_niche]
        self.source_var.set(profile.get('source',''));self.excel_var.set(profile.get('excel_path',''));self.tracking_mode.set(profile.get('tracking_mode','excel'))
        if hasattr(self,'sheets_entry'):
            self.sheets_entry.delete(0,'end');self.sheets_entry.insert(0,profile.get('spreadsheet_url',''))

    def save_niche_settings(self):
        self.ensure_niches()
        self.niches[self.active_niche].update(source=self.source_var.get().strip(),excel_path=self.excel_var.get().strip(),tracking_mode=self.tracking_mode.get(),spreadsheet_url=self.sheets_entry.get().strip() if hasattr(self,'sheets_entry') else self.config.get('spreadsheet_url',''))
        self.persist_niches()

    def switch_niche(self,event=None):
        if self.is_running:
            self.niche_settings_var.set(self.niches[self.active_niche]['name']);messagebox.showwarning('Uploading','Stop the current run before switching library settings.');return
        self.save_niche_settings()
        self.active_niche=next(k for k,p in self.niches.items() if p['name']==self.niche_settings_var.get())
        self.load_niche_settings();self.persist_niches()

    def niche_state_path(self,key):
        base=Path(__file__).parent
        return base/'broadcast_state.json' if key=='default' else base/'niche_data'/key/'broadcast_state.json'

    def niche_jobs(self,channels,payload):
        self.save_niche_settings()
        groups={}
        for key,channel in channels.items():groups.setdefault(channel.get('niche_id','default'),{})[key]=channel
        jobs=[]
        for key,targets in groups.items():
            if key not in self.niches:raise ValueError('A channel has an unknown niche; edit its niche assignment.')
            profile=self.niches[key]
            folder=Path(profile.get('source') or '')
            if not profile.get('source') or not folder.is_dir():raise ValueError(f"{profile['name']}: select its videos + thumbnails folder")
            excel=profile.get('excel_path','') if profile.get('tracking_mode')=='excel' else None
            if profile.get('tracking_mode')=='excel' and (not excel or Path(excel).suffix.lower()!='.xlsx'):raise ValueError(f"{profile['name']}: select its .xlsx workbook")
            if not excel and not profile.get('spreadsheet_url'):raise ValueError(f"{profile['name']}: set its Google Sheet URL")
            jobs.append(dict(payload,channels=targets,source=str(folder),uploaded=str(folder),excel_path=excel,use_sheets=not bool(excel),username='',state_file=str(self.niche_state_path(key)),spreadsheet_url=profile.get('spreadsheet_url',''),niche_name=profile['name']))
        # Separate libraries must never write into the same workbook or read another niche's source.
        for field in ('source','excel_path'):
            paths=[str(Path(j[field]).resolve()).casefold() for j in jobs if j.get(field)]
            if len(paths)!=len(set(paths)):raise ValueError('Each niche needs a separate videos folder and Excel workbook')
        return jobs
