"""Studio visual shell. Existing uploader builders and callbacks remain authoritative."""
import tkinter as tk
from tkinter import ttk

PALETTES={
 'Crimson':('#101114','#191b20','#24272e','#ff2d40','#f6f3f3','#a6a2ab'),
 'Lime':('#0f1113','#17191c','#22252a','#d1fe17','#f7f7f8','#a5a8ad'),
 'Matte':('#e6e7eb','#f3f4f6','#ffffff','#e3152b','#121216','#666975')}

class StudioLayout:
    def build_gui(self):
        self.root.minsize(820,620)
        self.root.geometry(f"{min(1500,self.root.winfo_screenwidth()-60)}x{min(940,self.root.winfo_screenheight()-80)}")
        self._studio_original=(self.bg,self.card_bg,self.header_bg,self.text,self.text_light,self.accent)
        self.root.option_add('*Font',('Segoe UI',9))
        shell=tk.Frame(self.root);shell.pack(fill='both',expand=True)
        self.studio_sidebar=tk.Frame(shell,width=184);self.studio_sidebar.pack(side='left',fill='y');self.studio_sidebar.pack_propagate(False)
        brand=tk.Frame(self.studio_sidebar);brand.pack(fill='x',padx=18,pady=(26,4))
        tk.Label(brand,text='M',font=('Segoe UI',18,'bold'),width=2, name='brandmark').pack(side='left',padx=(0,9))
        tk.Label(brand,text='MULTI\nUPLOADER',font=('Segoe UI',12,'bold'),justify='left').pack(side='left')
        tk.Label(self.studio_sidebar,text='YOUR PUBLISHING WORKSPACE',font=('Segoe UI',7)).pack(anchor='w',padx=20,pady=(8,30))
        tk.Label(self.studio_sidebar,text='WORKSPACE',font=('Segoe UI',8,'bold')).pack(anchor='w',padx=20,pady=(0,10))
        self.studio_nav={}
        self.studio_body=tk.Frame(shell);self.studio_body.pack(side='left',fill='both',expand=True)
        header=tk.Frame(self.studio_body,height=58);header.pack(fill='x');header.pack_propagate(False)
        self.studio_breadcrumb=tk.Label(header,text='Workspace  /  Overview',font=('Segoe UI',10));self.studio_breadcrumb.pack(side='left',padx=24)
        self.status_label=tk.Label(header,text='● Ready',font=('Segoe UI',9));self.status_label.pack(side='right',padx=12)
        self.studio_theme=tk.StringVar(value='Crimson')
        picker=ttk.Combobox(header,textvariable=self.studio_theme,values=list(PALETTES),state='readonly',width=10)
        picker.pack(side='right',padx=8);picker.bind('<<ComboboxSelected>>',lambda e:self.apply_studio_theme())
        # Native splitter leaves the Activity log visible on every workspace page.
        self.paned=tk.PanedWindow(self.studio_body,orient='vertical',sashwidth=5,bd=0,relief='flat')
        self.paned.pack(fill='both',expand=True)
        workspace=tk.Frame(self.paned);activity=tk.Frame(self.paned,height=200)
        self.paned.add(workspace,minsize=260,stretch='always');self.paned.add(activity,minsize=135,stretch='never')
        self.studio_pages={};self.studio_canvases={};self.studio_section_hosts={}
        for title,subtitle in [('Overview','Manage niche libraries and publish across your channels.'),('Channels','Manage destinations and filter by niche.'),('Libraries','Separate Excel workbooks and media folders for every niche.'),('Analytics Dashboard','Performance across your channels and niches.'),('Settings','Configure credentials, scheduling and connection settings.')]:
            page=tk.Frame(workspace);page.grid(row=0,column=0,sticky='nsew')
            canvas=tk.Canvas(page,highlightthickness=0,bd=0);scroll=ttk.Scrollbar(page,orient='vertical',command=canvas.yview)
            scroll.pack(side='right',fill='y');canvas.pack(fill='both',expand=True);canvas.configure(yscrollcommand=scroll.set)
            content=tk.Frame(canvas,padx=16,pady=12);item=canvas.create_window((0,0),window=content,anchor='nw')
            canvas.bind('<Configure>',lambda e,c=canvas,i=item:c.itemconfigure(i,width=e.width))
            content.bind('<Configure>',lambda e,c=canvas:c.configure(scrollregion=c.bbox('all')))
            if title not in ('Overview', 'Channels'):
                tk.Label(content,text=title.upper(),font=('Segoe UI',8,'bold'),name='eyebrow').pack(anchor='w',pady=(0,6))
                tk.Label(content,text=title,font=('Segoe UI',18,'bold')).pack(anchor='w')
                tk.Label(content,text=subtitle,font=('Segoe UI',10)).pack(anchor='w',pady=(3,10))
            sections=tk.Frame(content);sections.pack(fill='both',expand=True)
            self.studio_section_hosts[title]=sections
            self.studio_pages[title]=(page,content);self.studio_canvases[title]=canvas
            button=tk.Button(self.studio_sidebar,text={'Overview':'◈  Overview','Channels':'▤  Channels','Libraries':'▣  Niche libraries','Analytics Dashboard':'◈  Analytics Dashboard','Settings':'⚙  Settings'}[title],anchor='w',relief='flat',padx=16,pady=12,command=lambda t=title:self.show_studio_page(t))
            button.pack(fill='x',padx=12,pady=4);self.studio_nav[title]=button
            button.configure(cursor='hand2',takefocus=True)
            for event,state in (('<Enter>','hover'),('<Leave>','normal'),('<ButtonPress-1>','pressed'),('<ButtonRelease-1>','hover'),('<FocusIn>','focus'),('<FocusOut>','normal')):
                button.bind(event,lambda e,t=title,s=state:self.studio_nav_state(t,s),add='+')
        workspace.grid_rowconfigure(0,weight=1);workspace.grid_columnconfigure(0,weight=1)
        tk.Label(self.studio_sidebar,text='●  Runs on your computer\n\nSingle video · Multiple channels',justify='left',font=('Segoe UI',8)).pack(side='bottom',anchor='w',padx=20,pady=24)
        self.library_page=self.studio_section_hosts['Libraries']
        overview=self.studio_section_hosts['Overview']
        self.build_stats(overview)
        self.build_analytics_dashboard(self.studio_section_hosts['Analytics Dashboard'])
        toolbar = tk.Frame(overview)
        self.studio_channel_buttons = tk.Frame(toolbar)
        self.studio_channel_buttons.pack(side='right', anchor='n')
        self.studio_actions_parent = tk.Frame(toolbar)
        self.studio_actions_parent.pack(side='left', fill='x', expand=True, anchor='n')
        self.build_controls(self.studio_section_hosts['Settings'])
        self.build_live_monitor(self.studio_section_hosts['Settings'])
        self.studio_utilities_parent=tk.LabelFrame(self.studio_section_hosts['Settings'],text='Maintenance & credentials',padx=10,pady=8)
        self.build_channels(overview)
        for button in self.studio_channel_buttons.winfo_children():
            button.pack_forget()
        for column, button in enumerate(self.studio_channel_buttons.winfo_children()):
            button.grid(row=0, column=column, padx=(4, 0), pady=(8, 3))
        toolbar.pack(fill='x', pady=(2, 4))
        self.tree.configure(height=6)
        self.studio_channel_canvas=self.studio_canvases['Overview']
        self.build_settings(self.studio_section_hosts['Settings'])
        settings_content = self.studio_pages['Settings'][1]
        tk.Button(settings_content, text='Reset Excel Upload Fields',
                  command=self.reset_excel_upload_fields).pack(
                      before=self.studio_section_hosts['Settings'], anchor='w', pady=(0, 10))
        if hasattr(self, 'open_mobile_dashboard'):
            tk.Button(self.studio_utilities_parent, text='Phone dashboard',
                      command=self.open_mobile_dashboard).pack(side='left', padx=5, pady=5)
        self.studio_utilities_parent.pack(fill='x',pady=8)
        # The existing channel management widgets live beside Upload Controls.
        self.build_log(activity)
        self.log_text.configure(height=7)
        self.root.bind('<MouseWheel>',self.studio_wheel,add='+')
        self.root.bind('<Configure>',self.studio_resize,add='+')
        self.layout_studio_columns('Libraries',niche_header=True)
        self.layout_studio_columns('Settings')
        self.compact_studio_controls()
        self.show_studio_page('Overview');self.apply_studio_theme()

    def layout_studio_columns(self,title,niche_header=False):
        host=self.studio_section_hosts[title]
        cards=host.winfo_children()
        header=None
        if niche_header:
            header=next((w for w in cards if w.winfo_class()=='Labelframe' and w.cget('text')=='Niche library settings'),None)
            if header:cards.remove(header)
        for widget in host.winfo_children():widget.pack_forget()
        mode=[None]
        def arrange(event=None):
            columns=2 if host.winfo_width()>=760 else 1
            if mode[0]==columns:return
            mode[0]=columns
            host.grid_columnconfigure(0,weight=1,uniform=title)
            host.grid_columnconfigure(1,weight=1 if columns==2 else 0,uniform=title if columns==2 else '')
            offset=1 if header else 0
            if header:header.grid(row=0,column=0,columnspan=columns,sticky='ew',pady=(0,10))
            for index,card in enumerate(cards):
                card.grid(row=offset+index//columns,column=index%columns,sticky='new',padx=(0,10) if columns==2 and index%2==0 else 0,pady=(0,10))
        host.bind('<Configure>',arrange,add='+');host.after_idle(arrange)

    def compact_studio_controls(self):
        def compact(widget):
            try:
                if widget.winfo_manager()=='pack':
                    options=widget.pack_info()
                    if widget.winfo_class()=='Button':widget.pack_configure(fill='none',expand=False,anchor='w')
                    for axis in ('padx','pady'):
                        raw=options.get(axis,0)
                        values=(raw,) if isinstance(raw,(int,float)) else self.root.tk.splitlist(raw)
                        if values:
                            result=tuple(min(8 if axis=='padx' else 5,int(float(v))) for v in values)
                            widget.pack_configure(**{axis:result if len(result)>1 else result[0]})
            except (tk.TclError,ValueError):pass
            for child in widget.winfo_children():compact(child)
            children=widget.winfo_children()
            if children and all(child.winfo_manager()=='pack' for child in children):
                only_buttons=all(child.winfo_class()=='Button' for child in children)
                horizontal=len(children)>=4 and all(child.pack_info()['side']=='left' for child in children)
                if (only_buttons and len(children)>1) or horizontal:self.wrap_studio_row(widget,children)
        for title in ('Overview','Libraries','Settings'):compact(self.studio_pages[title][1])

    def wrap_studio_row(self,frame,children):
        for child in children:child.pack_forget()
        def arrange(event=None):
            available=max(1,frame.winfo_width()-8)
            x=4;y=3;height=0
            for child in children:
                width=child.winfo_reqwidth();h=child.winfo_reqheight()
                if x>4 and x+width>available:y+=height+5;x=4;height=0
                child.place(x=x,y=y,width=min(width,available),height=h)
                x+=width+6;height=max(height,h)
            requested=y+height+3
            if frame.winfo_reqheight()!=requested:frame.configure(height=requested)
        frame.bind('<Configure>',arrange,add='+');frame.after_idle(arrange)

    def build_stats(self,parent):
        row=tk.Frame(parent);row.pack(anchor='w',pady=(0,10))
        self.stat_labels={}
        for index,(label,value) in enumerate((('Channels','0'),('Videos','0'),('Uploaded','0'),('Tokens','Healthy'))):
            row.grid_columnconfigure(index,minsize=145,weight=0)
            card=tk.Frame(row,padx=10,pady=3);card._studio_surface=True
            card.grid(row=0,column=index,sticky='nsew',padx=(0,8) if index<3 else 0)
            tk.Label(card,text=label.upper(),font=('Segoe UI',8)).pack(side='left', padx=(0,8))
            value_label=tk.Label(card,text=value,font=('Segoe UI',16,'bold'))
            value_label.pack(side='left');self.stat_labels[label]=value_label

    def build_controls(self,parent):
        super().build_controls(parent)
        # Reposition the SAME action widgets: their registered callbacks are unchanged.
        actions=self.btn_start.master
        card=actions.master
        if card is not getattr(self,'studio_actions_parent',None):
            actions.pack_configure(before=card.winfo_children()[1],pady=(4,12))
        tk.Button(actions, text='Sync Videos', command=self.sync_library_only)
        buttons=actions.winfo_children()
        for button in buttons:button.pack_forget()
        for button in buttons:
            button.pack(side='left')
        self.wrap_studio_row(actions, buttons)

    def add_new_channel(self):
        super().add_new_channel();self.apply_studio_theme()

    def edit_channel(self):
        super().edit_channel();self.apply_studio_theme()

    def show_studio_page(self,title):
        self.studio_current=title
        if title == 'Analytics Dashboard':
            self.ensure_analytics_service()
            self.render_analytics_dashboard()
        self.studio_pages['Overview' if title=='Channels' else title][0].tkraise()
        self.studio_breadcrumb.configure(text='Workspace  /  '+title)
        if hasattr(self,'studio_theme'):self.style_studio_navigation()

    def studio_resize(self,event):
        if event.widget==self.root:self.studio_sidebar.configure(width=164 if event.width<1100 else 184)

    def studio_wheel(self,event):
        widget=event.widget
        if widget==self.log_text or str(widget).startswith(str(self.log_text)):return
        page=self.studio_pages['Overview' if self.studio_current=='Channels' else self.studio_current][0]
        while widget is not None:
            if widget==page:
                self.studio_canvases['Overview' if self.studio_current=='Channels' else self.studio_current].yview_scroll(int(-event.delta/120),'units');return 'break'
            widget=getattr(widget,'master',None)

    def studio_nav_state(self,title,state):
        self.studio_nav[title]._nav_state=state
        self.style_studio_navigation()

    def style_studio_navigation(self):
        bg,panel,field,accent,text,muted=PALETTES[self.studio_theme.get()]
        colors={'Overview':'#e52d49','Channels':'#3679db','Libraries':'#8056d9','Analytics Dashboard':'#2860a4','Settings':'#168779'}
        def mix(first,second,amount):
            a=[int(first[i:i+2],16) for i in (1,3,5)]
            b=[int(second[i:i+2],16) for i in (1,3,5)]
            return '#'+''.join(f'{round(x*(1-amount)+y*amount):02x}' for x,y in zip(a,b))
        for title,button in self.studio_nav.items():
            active=title==self.studio_current
            color=colors[title];state=getattr(button,'_nav_state','normal')
            hovered=state in ('hover','focus');pressed=state=='pressed'
            background=mix(color,'#000000',.18) if pressed else color if active else mix(panel,color,.38 if hovered else .22)
            foreground='#ffffff' if active or pressed else text
            button.configure(bg=background,fg=foreground,activebackground=mix(color,'#ffffff',.10),activeforeground='#ffffff',
                relief='flat',bd=0,highlightthickness=1,highlightbackground=color if active or hovered else mix(panel,color,.50),
                highlightcolor=color,overrelief='flat',padx=13,pady=10,anchor='w',font=('Segoe UI',10,'bold'))

    def apply_studio_theme(self):
        bg,panel,field,accent,text,muted=PALETTES[self.studio_theme.get()]
        self.bg=bg;self.card_bg=panel;self.header_bg=panel;self.text=text;self.text_light=muted;self.accent=accent
        self.root.configure(bg=bg)
        def paint(widget):
            kind=widget.winfo_class()
            try:
                if kind in ('Frame','Labelframe','Canvas','Panedwindow'):
                    parent_bg=widget.master.cget('bg') if widget.master and 'bg' in widget.master.keys() else bg
                    if str(parent_bg).startswith('System'):parent_bg=bg
                    if not hasattr(widget,'_studio_field'):
                        widget._studio_field=str(widget.cget('bg')).lower() in ('#e8f4f8','#fff4e6','#f0f8ff','#e8f8f5','#f8f9fa')
                    surface=field if widget._studio_field else panel if kind=='Labelframe' or getattr(widget,'_studio_surface',False) else parent_bg
                    outlined=getattr(widget,'_studio_surface',False)
                    widget.configure(bg=surface)
                    options={'bd':0,'highlightthickness':1 if outlined else 0,'highlightbackground':'#30333b' if self.studio_theme.get()!='Matte' else '#d1d3d9'}
                    widget.configure(**{k:v for k,v in options.items() if k in widget.keys()})
                    if kind=='Labelframe':widget.configure(fg=muted,padx=10,pady=6)
                elif kind=='Label':
                    widget.configure(bg=widget.master.cget('bg'),fg=text,font=('Segoe UI',9) if widget.cget('font') in ('Arial 9','Arial 10') else widget.cget('font'))
                    if widget.winfo_name()=='eyebrow':widget.configure(fg=accent)
                    if widget.winfo_name()=='brandmark':widget.configure(bg=accent,fg='#ffffff' if self.studio_theme.get()!='Lime' else '#111315')
                elif kind=='Button':
                    label=str(widget.cget('text')).casefold()
                    color=field
                    if widget is getattr(self,'btn_start',None) or 'start auto' in label:color=accent
                    elif widget is getattr(self,'btn_stop',None) or 'delete' in label or 'stop auto' in label:color='#b93445'
                    elif 'save' in label or '💾' in label:color='#285fc4'
                    elif 'process selected' in label:color='#7449c7'
                    elif 'add' in label or 'new niche' in label or 'create' in label:color='#187e62'
                    elif 'sync' in label or 'refresh' in label:color='#197386'
                    elif 'authenticate' in label:color='#9a6524'
                    foreground=('#111315' if color==accent and self.studio_theme.get()=='Lime' else '#ffffff') if color!=field else text
                    widget.configure(bg=color,fg=foreground,activebackground=color,activeforeground=foreground,relief='flat',bd=0,highlightthickness=0,padx=9,pady=4,disabledforeground='#898d96',font=('Segoe UI',9,'bold'))
                elif kind in ('Entry','Spinbox'):
                    widget.configure(bg=field,fg=text,insertbackground=text,relief='flat',bd=1,highlightthickness=1,highlightbackground=field,highlightcolor=accent,selectbackground=accent)
                elif kind in ('Radiobutton','Checkbutton'):
                    widget.configure(bg=bg,fg=text,selectcolor=field,activebackground=bg,activeforeground=text,highlightthickness=0)
                elif kind=='Text':widget.configure(bg=field,fg=text,insertbackground=text,relief='flat')
            except tk.TclError:pass
            for child in widget.winfo_children():paint(child)
        for content in self.studio_section_hosts.values():
            for child in content.winfo_children():
                if child.winfo_class() in ('Frame','Labelframe'):child._studio_surface=True
        paint(self.root)
        for value in self.stat_labels.values():value.configure(fg=accent)
        self.studio_sidebar.configure(bg=panel)
        for child in self.studio_sidebar.winfo_children():
            try:child.configure(bg=panel)
            except tk.TclError:pass
        style=ttk.Style(self.root);style.theme_use('clam')
        style.configure('Treeview',background=panel,fieldbackground=panel,foreground=text,rowheight=30,borderwidth=0,font=('Segoe UI',10))
        style.configure('Treeview.Heading',background=field,foreground=muted,relief='flat',font=('Segoe UI',9,'bold'),padding=10)
        style.map('Treeview',background=[('selected',accent)],foreground=[('selected','#111315' if self.studio_theme.get()=='Lime' else '#ffffff')])
        style.configure('TCombobox',fieldbackground=field,background=field,foreground=text,arrowcolor=muted,padding=6)
        style.map('TCombobox',fieldbackground=[('readonly',field)],foreground=[('readonly',text)])
        style.configure('TScrollbar',background=field,troughcolor=bg,borderwidth=0,arrowcolor=muted)
        self.style_studio_navigation()
