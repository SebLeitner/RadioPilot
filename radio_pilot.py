import ctypes as C
import importlib.util
import json
import os
from pathlib import Path
import struct
from queue import Empty, Queue
import re
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen
import time
import tkinter as tk
from tkinter import ttk, simpledialog


def frequency(s):
    s = s.strip().replace(',', '.')
    if len(s) == 6 and s.isdigit():
        s = s[:3] + '.' + s[3:]
    from decimal import Decimal
    try:
        hz = Decimal(s) * 1000000
        if not hz.is_finite() or hz != int(hz): raise ValueError()
        hz = int(hz)
        if not 118000000 <= hz <= 136990000 or hz % 5000 or hz % 25000 == 20000:
            raise ValueError()
        return hz
    except Exception:
        raise ValueError('VHF-Kanal 118.000–136.990 eingeben, z. B. 132550.') from None


def squawk(s):
    if len(s) != 4 or any(c not in '01234567' for c in s):
        raise ValueError('Squawk: genau vier Ziffern von 0 bis 7.')
    return int(s, 16)


SETTINGS_FILE = Path(os.environ.get('APPDATA') or Path.home()) / 'RadioPilot' / 'settings.json'


# SimConnect SDK receive IDs and facility data type.
RECV_FACILITY_DATA = 29
RECV_FACILITY_DATA_END = 30
FACILITY_FREQUENCY = 3
AIRPORT_DEFINITION = 100
COM_SERVICES = ('', 'ATIS', 'MULTICOM', 'UNICOM', 'CTAF', 'Ground', 'Tower',
                'Clearance', 'Approach', 'Departure', 'Center', 'FSS', 'AWOS',
                'ASOS', 'CPT', 'GCO')
DEPARTURE_ORDER = (1, 12, 13, 7, 14, 5, 6, 9, 10, 8)
ARRIVAL_ORDER = (1, 12, 13, 10, 8, 6, 5, 9, 7, 14)


def fetch_simbrief(account):
    key = 'userid' if account.isascii() and account.isdecimal() else 'username'
    url = 'https://www.simbrief.com/api/xml.fetcher.php?' + urlencode({key: account, 'json': 1})
    with urlopen(url, timeout=12) as response:
        plan = json.load(response)
    airports = []
    for field, role in (('origin', 'Abflug'), ('destination', 'Ziel'), ('alternate', 'Ausweichflughafen')):
        airport = plan.get(field)
        icao = str(airport.get('icao_code', '')).strip().upper() if isinstance(airport, dict) else ''
        if re.fullmatch(r'[A-Z0-9]{3,5}', icao):
            airports.append((role, icao))
    if len(airports) < 2 or airports[0][0] != 'Abflug' or airports[1][0] != 'Ziel':
        raise ValueError('Kein gültiger Flugplan gefunden. SimBrief-Konto und OFP prüfen.')
    return airports


def load_settings():
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    presets = []
    saved = data.get('atis', [])
    if not isinstance(saved, list):
        saved = []
    for index in range(3):
        try:
            label, channel = saved[index]
            label = label.strip()
            presets.append((label, frequency(channel)) if label else ('', None))
        except (IndexError, ValueError, TypeError, AttributeError):
            presets.append(('', None))
    account = data.get('simbrief_account', '')
    return data.get('view') == 'quick', presets, account if isinstance(account, str) else ''


class Sim:
    def __init__(self):
        self.handle = C.c_void_p()
        self.airport_definition_added = False
        self.airport_requests = {}
        self.airport_results = {}
        self.next_airport_request = 1000
        self.dll = None
        self.events = {}
        self.values = {}
        self.last = {}
        self.errors = []
        self.variables = [(f'COM {kind} FREQUENCY:{i}', 'Hz') for i in range(1,4) for kind in ('ACTIVE','STANDBY')] + [('TRANSPONDER CODE:1','BCO16'),('TRANSPONDER STATE:1','Enum'),('TRANSPONDER IDENT:1','Bool')]
    def call(self, name, *args):
        f = getattr(self.dll, 'SimConnect_' + name)
        f.restype = C.c_long
        r = f(*args)
        if r < 0: raise RuntimeError(f'{name}: HRESULT 0x{r & 0xffffffff:08X}')
    def connect(self):
        self.close()
        spec = importlib.util.find_spec('SimConnect')
        paths = [os.environ.get('SIMCONNECT_DLL'), str(Path(__file__).parent / 'SimConnect.dll')]
        if spec and spec.origin:
            paths += [str(p) for p in Path(spec.origin).parent.rglob('SimConnect.dll')]
        paths += ['SimConnect.dll']
        for p in paths:
            if not p: continue
            try:
                self.dll = C.WinDLL(p)
                break
            except OSError: continue
        else: raise RuntimeError('SimConnect.dll nicht gefunden. setup.bat ausführen oder SDK-DLL bereitstellen.')
        self.call('Open', C.byref(self.handle), C.c_char_p(b'RadioPilot'), C.c_void_p(), C.c_uint32(0), C.c_void_p(), C.c_uint32(0))
        try:
            for i,(name,unit) in enumerate(self.variables, 1):
                self.call('AddToDataDefinition',self.handle,C.c_uint32(i),C.c_char_p(name.encode()),C.c_char_p(unit.encode()),C.c_uint32(4),C.c_float(0),C.c_uint32(0xffffffff))
                self.call('RequestDataOnSimObject',self.handle,C.c_uint32(i),C.c_uint32(i),C.c_uint32(0),C.c_uint32(4),C.c_uint32(0),C.c_uint32(0),C.c_uint32(0),C.c_uint32(0))
        except Exception:
            self.close(); raise
    def close(self):
        if self.handle.value:
            try: self.call('Close', self.handle)
            except Exception: pass
        self.handle = C.c_void_p(); self.events.clear(); self.values.clear(); self.last.clear()
        self.airport_definition_added = False
        self.airport_requests.clear()
        self.airport_results.clear()

    def request_airport_frequencies(self, icao):
        if not self.handle.value:
            raise RuntimeError('Für COM-Frequenzen zuerst mit MSFS verbinden.')
        definition = C.c_uint32(AIRPORT_DEFINITION)
        if not self.airport_definition_added:
            for field in (b'OPEN AIRPORT', b'N_FREQUENCIES', b'OPEN FREQUENCY',
                          b'TYPE', b'FREQUENCY', b'CLOSE FREQUENCY', b'CLOSE AIRPORT'):
                self.call('AddToFacilityDefinition', self.handle, definition, C.c_char_p(field))
            self.airport_definition_added = True
        request = self.next_airport_request
        self.next_airport_request += 1
        self.call('RequestFacilityData', self.handle, definition, C.c_uint32(request),
                  C.c_char_p(icao.encode('ascii')), C.c_char_p(b''))
        self.airport_requests[request] = []
        return request

    def receive_airport_data(self, kind, data):
        if len(data) < 16:
            return
        request, = struct.unpack_from('<I', data, 12)
        if request not in self.airport_requests:
            return
        if kind == RECV_FACILITY_DATA_END:
            self.airport_results[request] = self.airport_requests.pop(request)
        elif len(data) in (45, 48):
            # The payload follows a C++ bool and two DWORDs. Account for header padding.
            facility_type, = struct.unpack_from('<I', data, 24)
            if facility_type != FACILITY_FREQUENCY:
                return
            service, hz = struct.unpack_from('<II', data, len(data) - 8)
            try:
                frequency(f'{hz // 1000000}.{hz % 1000000:06d}')
            except ValueError:
                return
            self.airport_requests[request].append((service, hz))

    def send(self,name,value=0):
        if not self.handle.value: raise RuntimeError('Nicht verbunden.')
        if name not in self.events:
            eid = len(self.events)+100
            self.call('MapClientEventToSimEvent',self.handle,C.c_uint32(eid),C.c_char_p(name.encode()))
            self.events[name]=eid
        self.call('TransmitClientEvent',self.handle,C.c_uint32(0),C.c_uint32(self.events[name]),C.c_uint32(value),C.c_uint32(1),C.c_uint32(16))
    def poll(self):
        if not self.handle.value: return
        for _ in range(100):
            ptr=C.c_void_p(); size=C.c_uint32()
            f=self.dll.SimConnect_GetNextDispatch; f.restype=C.c_long
            if f(self.handle,C.byref(ptr),C.byref(size))<0 or not ptr.value: break
            data=C.string_at(ptr,size.value)
            if len(data)<12: continue
            typ=struct.unpack_from('<I',data,8)[0]
            if typ==3: self.close(); return
            if typ==1 and len(data)>=24:
                self.errors.append('SimConnect exception: '+str(struct.unpack_from('<III',data,12)))
            if typ in (RECV_FACILITY_DATA, RECV_FACILITY_DATA_END):
                self.receive_airport_data(typ, data)
            if typ==8 and len(data)>=48:
                req=struct.unpack_from('<I',data,12)[0]
                if 1<=req<=len(self.variables):
                    self.values[req]=struct.unpack_from('<d',data,40)[0]; self.last[req]=time.monotonic()


class App:
    def __init__(self,root):
        self.root=root; self.sim=Sim(); self.status=tk.StringVar(value='Nicht verbunden'); self.note=tk.StringVar(value='MSFS starten, Flug laden, dann „MSFS verbinden“ wählen.'); self.pending={}
        quick, self.presets, self.simbrief_account = load_settings()
        self.flight_window = None
        self.flight_buttons = []
        self.flight_inbox = Queue()
        self.flight_loading = False
        self.flight_requests = {}
        self.flight_airports = []
        self.flight_frequencies = None
        self.flight_status = tk.StringVar(value='Letzten Flugplan aus SimBrief laden.')
        self.quick_view = tk.BooleanVar(value=quick)
        self.quick_pending = None
        self.com1_buttons = []
        root.title('RadioPilot 0.1 | FBW A32NX'); root.geometry('780x620'); root.minsize(650,520)
        main=ttk.Frame(root,padding=15); main.pack(fill='both',expand=True)
        top = ttk.Frame(main)
        top.pack(fill='x')
        ttk.Label(top, text='RadioPilot', font=('Segoe UI', 22, 'bold')).pack(side='left')
        ttk.Button(top, text='MSFS verbinden', command=self.connect).pack(side='right')
        ttk.Button(top, text='MSFS trennen', command=self.disconnect).pack(side='right')
        ttk.Label(main, textvariable=self.status).pack(anchor='w', pady=6)
        toolbar = ttk.Frame(main)
        toolbar.pack(fill='x', pady=(0, 6))
        for label, quick in [('Standard', False), ('Schnelleingabe', True)]:
            ttk.Radiobutton(toolbar, text=label, variable=self.quick_view, value=quick,
                            command=self.change_view).pack(side='left', padx=(0, 10))
        ttk.Button(toolbar, text='Flugfrequenzen · SimBrief',
                   command=self.show_flight_frequencies).pack(side='right')
        self.view_area = ttk.Frame(main)
        self.view_area.pack(fill='both', expand=True)
        self.tabs = ttk.Notebook(self.view_area)
        panel=ttk.Frame(self.tabs,padding=12); self.tabs.add(panel,text='Funk & Transponder')
        diag=ttk.Frame(self.tabs,padding=10); self.tabs.add(diag,text='Live-Diagnose')
        self.raw=ttk.Treeview(diag,columns=('value','age'),show='tree headings',height=10); self.raw.heading('#0',text='SimVar'); self.raw.heading('value',text='Rohwert'); self.raw.heading('age',text='Alter'); self.raw.column('#0',width=330); self.raw.column('value',width=130); self.raw.column('age',width=80); self.raw.pack(fill='both',expand=True)
        for i,(n,u) in enumerate(self.sim.variables,1): self.raw.insert('','end',iid=str(i),text=f'{n} [{u}]',values=('—','—'))
        self.log=tk.Text(diag,height=7,wrap='word',state='disabled'); self.log.pack(fill='x',pady=8)
        self.labels={}; self.entries={}; self.buttons=[]
        for i in range(1,4):
            first_button = len(self.buttons)
            f=ttk.LabelFrame(panel,text=f'COM {i}'+('  ·  DATA möglich' if i==3 else ''),padding=9); f.pack(fill='x',pady=5)
            for j,label in enumerate(('ACTIVE','STANDBY')):
                ttk.Label(f,text=label).grid(row=0,column=j*2,sticky='w'); v=tk.StringVar(value='---.---'); self.labels[(i,j)]=v; ttk.Label(f,textvariable=v,font=('Consolas',20,'bold')).grid(row=1,column=j*2,sticky='w',padx=(0,12))
            self.button(f,'⇄',lambda i=i:self.send(f'COM{i}_RADIO_SWAP')).grid(row=1,column=1,padx=5)
            e=ttk.Entry(f,width=12,font=('Consolas',15)); e.grid(row=1,column=3,padx=6); self.entries[i]=e; e.bind('<Return>',lambda ev,i=i:self.tune(i,False))
            self.button(f,'STBY setzen',lambda i=i:self.tune(i,False)).grid(row=1,column=4,padx=3); self.button(f,'ACTIVE setzen',lambda i=i:self.tune(i,True)).grid(row=1,column=5,padx=3)
            if i == 1:
                self.com1_buttons = self.buttons[first_button:]
        self.sq = tk.StringVar(value='----')
        self.squawk_input = tk.StringVar()
        self.build_squawk_panel(panel, show_ident=True)
        self.mode=tk.StringVar(value='Modus: —'); ttk.Label(panel,textvariable=self.mode).pack(anchor='w'); self.topmost=tk.BooleanVar(); ttk.Checkbutton(panel,text='Immer im Vordergrund',variable=self.topmost,command=lambda:root.attributes('-topmost',self.topmost.get())).pack(anchor='w',pady=5)
        self.quick_panel = ttk.Frame(self.view_area, padding=(0, 6))
        self.build_quick_panel()
        self.show_view()
        feedback = ttk.Label(main, textvariable=self.note, wraplength=420)
        feedback.pack(fill='x', pady=5)
        feedback.bind('<Configure>', lambda event: feedback.configure(wraplength=event.width))
        root.protocol('WM_DELETE_WINDOW', self.quit)
        self.tick()

    def build_squawk_panel(self, parent, show_ident=False):
        frame = ttk.LabelFrame(parent, text='Transponder', padding=10)
        frame.pack(fill='x', pady=(10, 0))
        ttk.Label(frame, textvariable=self.sq, font=('Consolas', 24, 'bold')).pack(side='left', padx=8)
        entry = ttk.Entry(frame, textvariable=self.squawk_input, width=6, font=('Consolas', 18))
        entry.pack(side='left', padx=8)
        entry.bind('<Return>', self.setsq)
        entry.bind('<KP_Enter>', self.setsq)
        self.button(frame, 'Squawk setzen', self.setsq).pack(side='left')
        if show_ident:
            self.button(frame, 'IDENT', lambda: self.send('XPNDR_IDENT_ON')).pack(side='left', padx=8)

    def build_quick_panel(self):
        radio = ttk.LabelFrame(self.quick_panel, text='COM 1', padding=10)
        radio.pack(fill='x')
        for column, label in enumerate(('ACTIVE', 'STBY')):
            radio.columnconfigure(column, weight=1)
            ttk.Label(radio, text=label).grid(row=0, column=column, sticky='w')
            ttk.Label(radio, textvariable=self.labels[(1, column)],
                      font=('Consolas', 22, 'bold')).grid(row=1, column=column, sticky='w')
        self.swap_button = ttk.Button(radio, text='↔ ACTIVE / STBY tauschen',
                                      command=self.swap_quick)
        self.swap_button.grid(row=1, column=2, sticky='e', padx=(10, 0))
        ttk.Label(radio, text='6 Ziffern eingeben, z. B. 124325, dann Enter').grid(
            row=2, column=0, columnspan=2, sticky='w', pady=(10, 4))
        validate = self.root.register(lambda value: len(value) <= 6 and
                                      all(c in '0123456789' for c in value))
        self.quick_entry = ttk.Entry(radio, width=9, font=('Consolas', 18),
                                     validate='key', validatecommand=(validate, '%P'))
        self.quick_entry.grid(row=3, column=0, sticky='w')
        self.quick_entry.bind('<Return>', self.enter_active)
        self.quick_entry.bind('<KP_Enter>', self.enter_active)

        self.build_squawk_panel(self.quick_panel)

        atis = ttk.LabelFrame(self.quick_panel, text='ATIS', padding=10)
        atis.pack(fill='x', pady=(10, 0))
        self.preset_buttons = []
        for index in range(3):
            button = ttk.Button(atis, command=lambda index=index: self.select_atis(index))
            button.grid(row=index, column=0, sticky='ew', pady=2)
            ttk.Button(atis, text='Bearbeiten', command=lambda index=index: self.edit_atis(index)
                       ).grid(row=index, column=1, padx=(8, 0))
            self.preset_buttons.append(button)
        atis.columnconfigure(0, weight=1)
        self.refresh_presets()
        ttk.Checkbutton(self.quick_panel, text='Immer im Vordergrund', variable=self.topmost,
                        command=lambda: self.root.attributes('-topmost', self.topmost.get())
                        ).pack(anchor='w', pady=(8, 0))

    def show_view(self):
        if self.quick_view.get():
            self.tabs.pack_forget()
            self.quick_panel.pack(fill='both', expand=True)
            self.root.minsize(450, 510)
            self.root.geometry('510x550')
            self.quick_entry.focus_set()
        else:
            self.quick_panel.pack_forget()
            self.tabs.pack(fill='both', expand=True)
            self.root.minsize(650, 520)
            self.root.geometry('780x620')

    def change_view(self):
        self.show_view()
        self.save_settings(self.presets)

    def save_settings(self, presets):
        data = {'view': 'quick' if self.quick_view.get() else 'standard',
                'simbrief_account': self.simbrief_account,
                'atis': [(label, f'{hz / 1e6:.3f}') if hz is not None else ('', '')
                         for label, hz in presets]}
        try:
            SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = SETTINGS_FILE.with_suffix('.tmp')
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            temporary.replace(SETTINGS_FILE)
        except OSError as error:
            self.note.set(f'Einstellungen konnten nicht gespeichert werden: {error}')
            return False
        return True

    def refresh_presets(self):
        ready = self.com1_ready()
        for button in self.flight_buttons:
            button.configure(state='normal' if ready else 'disabled')
        self.swap_button.configure(state='normal' if ready and self.standby_ready() else 'disabled')
        for index, (button, (label, hz)) in enumerate(zip(self.preset_buttons, self.presets)):
            button.configure(text=f'{label}  {hz / 1e6:.3f}' if hz is not None
                             else f'ATIS {index + 1} · frei',
                             state='normal' if ready and hz is not None else 'disabled')

    def show_flight_frequencies(self):
        if self.flight_window is not None:
            self.flight_window.lift()
            return
        window = tk.Toplevel(self.root)
        self.flight_window = window
        window.title('RadioPilot · Flugfrequenzen')
        window.geometry('480x510')
        controls = ttk.Frame(window, padding=8)
        controls.pack(fill='x')
        self.flight_load_button = ttk.Button(controls, text='Flug aus SimBrief laden',
                                             command=self.load_flight_frequencies)
        self.flight_load_button.pack(side='left')
        ttk.Button(controls, text='Konto ändern', command=self.set_simbrief_account).pack(side='right')
        ttk.Label(window, textvariable=self.flight_status, wraplength=440, padding=8).pack(fill='x')
        canvas = tk.Canvas(window, highlightthickness=0)
        scrollbar = ttk.Scrollbar(window, orient='vertical', command=canvas.yview)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        canvas.configure(yscrollcommand=scrollbar.set)
        self.flight_rows = ttk.Frame(canvas, padding=8)
        frame_id = canvas.create_window((0, 0), window=self.flight_rows, anchor='nw')
        self.flight_rows.bind('<Configure>', lambda event: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda event: canvas.itemconfigure(frame_id, width=event.width))

        def close():
            self.flight_buttons.clear()
            self.flight_window = None
            window.destroy()

        window.protocol('WM_DELETE_WINDOW', close)
        if self.flight_loading:
            self.flight_load_button.configure(state='disabled')
        self.render_flight_frequencies()

    def set_simbrief_account(self):
        account = simpledialog.askstring('SimBrief-Konto', 'SimBrief-Benutzername oder Pilot-ID',
                                         initialvalue=self.simbrief_account, parent=self.flight_window)
        if not account or not account.strip():
            return False
        current = self.simbrief_account
        self.simbrief_account = account.strip()
        if self.save_settings(self.presets):
            return True
        self.simbrief_account = current
        return False

    def load_flight_frequencies(self):
        if self.flight_loading:
            return
        if not self.simbrief_account and not self.set_simbrief_account():
            return
        self.flight_airports = []
        self.reset_flight_lookup()
        self.flight_loading = True
        self.flight_load_button.configure(state='disabled')
        self.flight_status.set('Flugplan wird aus SimBrief geladen …')
        self.render_flight_frequencies()
        account = self.simbrief_account

        def fetch():
            try:
                self.flight_inbox.put((fetch_simbrief(account), None))
            except (OSError, ValueError, TypeError, AttributeError) as error:
                self.flight_inbox.put((None, str(error)))

        Thread(target=fetch, daemon=True).start()

    def check_flight_frequencies(self, now):
        if self.flight_loading:
            try:
                airports, error = self.flight_inbox.get_nowait()
            except Empty:
                return
            self.flight_loading = False
            if self.flight_window is not None:
                self.flight_load_button.configure(state='normal')
            if error is not None:
                self.flight_status.set(f'SimBrief: {error}')
                return
            self.flight_airports = airports
            self.flight_status.set('SimBrief-Flugplan geladen. Für COM-Frequenzen mit MSFS verbinden.')
            self.render_flight_frequencies()

        if not self.flight_airports:
            return
        if not self.sim.handle.value:
            self.reset_flight_lookup()
            return
        if self.flight_frequencies is not None:
            return
        if not self.flight_requests:
            try:
                for icao in dict.fromkeys(icao for _, icao in self.flight_airports):
                    self.flight_requests[icao] = self.sim.request_airport_frequencies(icao)
            except (AttributeError, RuntimeError) as error:
                self.clear_flight_requests()
                self.flight_frequencies = {}
                self.flight_status.set(f'SimBrief-Flugplan geladen. MSFS-Flughafendaten: {error}')
                return
            self.flight_deadline = now + 8
            self.flight_status.set('SimBrief-Flugplan geladen. COM-Frequenzen werden aus MSFS geladen …')

        if (all(request in self.sim.airport_results for request in self.flight_requests.values())
                or now >= self.flight_deadline):
            self.flight_frequencies = {
                icao: (set(self.sim.airport_results.get(request, self.sim.airport_requests.get(request, ()))),
                       request in self.sim.airport_results)
                for icao, request in self.flight_requests.items()
            }
            self.clear_flight_requests()
            self.flight_status.set('Flugplan von SimBrief · COM-Frequenzen aus MSFS')
            self.render_flight_frequencies()

    def render_flight_frequencies(self):
        if self.flight_window is None:
            return
        for row in self.flight_rows.winfo_children():
            row.destroy()
        self.flight_buttons.clear()
        for role, icao in self.flight_airports:
            ttk.Label(self.flight_rows, text=f'{role} · {icao}', font=('Segoe UI', 11, 'bold')
                      ).pack(anchor='w', pady=(7, 2))
            if self.flight_frequencies is None or icao not in self.flight_frequencies:
                continue
            rows, complete = self.flight_frequencies[icao]
            order = DEPARTURE_ORDER if role == 'Abflug' else ARRIVAL_ORDER
            priorities = {service: index for index, service in enumerate(order)}
            if not rows:
                text = 'Keine COM-Frequenzen verfügbar' if complete else 'Keine Antwort von MSFS'
                ttk.Label(self.flight_rows, text=text).pack(anchor='w')
            for service, hz in sorted(rows, key=lambda row: (priorities.get(row[0], len(order) + row[0]), row[1])):
                name = (COM_SERVICES[service] if 0 < service < len(COM_SERVICES)
                        else f'COM {service}' if service else 'COM')
                button = ttk.Button(self.flight_rows, text=f'{icao}  {name}  {hz / 1e6:.3f}',
                                    command=lambda hz=hz: self.quick_tune(hz, atis=True))
                button.pack(fill='x', pady=1)
                self.flight_buttons.append(button)

        self.refresh_presets()

    def clear_flight_requests(self):
        for request in self.flight_requests.values():
            self.sim.airport_results.pop(request, None)
            self.sim.airport_requests.pop(request, None)
        self.flight_requests.clear()

    def reset_flight_lookup(self):
        if self.flight_requests or self.flight_frequencies is not None:
            self.clear_flight_requests()
            self.flight_frequencies = None
            if self.flight_airports:
                self.flight_status.set('SimBrief-Flugplan geladen. Für COM-Frequenzen mit MSFS verbinden.')
                self.render_flight_frequencies()

    def edit_atis(self, index):
        dialog = tk.Toplevel(self.root)
        dialog.title(f'ATIS {index + 1} bearbeiten')
        dialog.transient(self.root)
        dialog.resizable(False, False)
        content = ttk.Frame(dialog, padding=12)
        content.pack(fill='both', expand=True)
        label, hz = self.presets[index]
        fields = []
        for row, (caption, value) in enumerate([
            ('Beschriftung', label), ('Frequenz', f'{hz / 1e6:.3f}' if hz is not None else '')
        ]):
            ttk.Label(content, text=caption).grid(row=row, column=0, sticky='w', pady=3)
            entry = ttk.Entry(content, width=20)
            entry.insert(0, value)
            entry.grid(row=row, column=1, padx=(8, 0))
            fields.append(entry)
        error = tk.StringVar()
        ttk.Label(content, textvariable=error, wraplength=310).grid(
            row=2, column=0, columnspan=2, sticky='w', pady=4)

        def save(preset):
            presets = self.presets.copy()
            presets[index] = preset
            if self.save_settings(presets):
                self.presets = presets
                self.refresh_presets()
                dialog.destroy()
            else:
                error.set(self.note.get())

        def submit(event=None):
            caption = fields[0].get().strip()
            if not caption or len(caption) > 24:
                error.set('Beschriftung mit 1 bis 24 Zeichen eingeben.')
                return
            try:
                hz = frequency(fields[1].get())
            except ValueError as exc:
                error.set(str(exc))
                return
            save((caption, hz))

        ttk.Button(content, text='Entfernen', command=lambda: save(('', None))).grid(
            row=3, column=0, sticky='w')
        ttk.Button(content, text='Speichern', command=submit).grid(row=3, column=1, sticky='e')
        dialog.bind('<Return>', submit)
        dialog.bind('<Escape>', lambda event: dialog.destroy())
        dialog.wait_visibility()
        dialog.grab_set()
        fields[0].focus_set()

    def com1_ready(self):
        active = self.sim.values.get(1, 0)
        return (bool(self.sim.handle.value) and 118000000 <= active <= 136990000
                and time.monotonic() - self.sim.last.get(1, 0) < 4
                and self.quick_pending is None and not ({1, 2} & self.pending.keys()))

    def standby_ready(self):
        standby = self.sim.values.get(2, 0)
        return (118000000 <= standby <= 136990000
                and time.monotonic() - self.sim.last.get(2, 0) < 4)

    def swap_quick(self):
        if not (self.com1_ready() and self.standby_ready()):
            self.note.set('Zum Tauschen braucht COM 1 aktuelle ACTIVE- und STBY-Daten.')
            return
        active = round(self.sim.values[1])
        standby = round(self.sim.values[2])
        if active == standby:
            self.note.set('ACTIVE und STBY sind bereits gleich.')
            return
        started = time.monotonic()
        if self.send('COM_STBY_RADIO_SWAP'):
            self.quick_pending = ({1: standby, 2: active}, started, started + 4)
            self.note.set('COM 1 tauscht ACTIVE und STBY …')
            self.refresh_presets()

    def enter_active(self, event=None):
        value = self.quick_entry.get()
        if len(value) != 6:
            self.note.set('Genau sechs Ziffern eingeben, z. B. 124325.')
            return 'break'
        try:
            hz = frequency(value)
        except ValueError as error:
            self.note.set(str(error))
            return 'break'
        if self.quick_tune(hz):
            self.quick_entry.delete(0, 'end')
        return 'break'

    def select_atis(self, index):
        _, hz = self.presets[index]
        if hz is not None:
            self.quick_tune(hz, atis=True)
        self.quick_entry.focus_set()

    def quick_tune(self, hz, atis=False):
        if not self.com1_ready():
            self.note.set('COM 1 braucht aktuelle Live-Daten und darf keinen Wechsel ausführen.')
            return False
        active = int(round(self.sim.values[1]))
        if active == hz:
            self.note.set('COM 1 ist bereits auf dieser Frequenz.')
            return True

        started = time.monotonic()
        targets = {1: hz}
        if atis:
            if not self.send('COM_STBY_RADIO_SET_HZ', active):
                return False
            targets[2] = active
        if not self.send('COM_RADIO_SET_HZ', hz):
            if atis:
                self.quick_pending = ({2: active}, started, started + 4)
                self.note.set('ACTIVE konnte nicht gesetzt werden. STBY im Cockpit prüfen.')
            return False
        self.quick_pending = (targets, started, started + 4)
        self.note.set('COM 1 wird umgestellt …')
        return True

    def check_quick_tune(self, now):
        if self.quick_pending is None:
            return
        targets, started, deadline = self.quick_pending
        if all(self.sim.last.get(index, 0) >= started
               and abs(self.sim.values[index] - hz) < 1 for index, hz in targets.items()):
            if 1 in targets:
                self.note.set('COM 1 vom Simulator bestätigt.')
            self.quick_pending = None
        elif not self.sim.handle.value or now > deadline:
            self.note.set('COM 1: Keine vollständige Bestätigung. ACTIVE und STBY im Cockpit prüfen.')
            self.quick_pending = None

    def button(self,parent,text,command):
        b=ttk.Button(parent,text=text,command=command,state='disabled'); self.buttons.append(b); return b
    def logging(self,s):
        self.log.configure(state='normal'); self.log.insert('end',time.strftime('%H:%M:%S ')+s+'\n'); self.log.see('end'); self.log.configure(state='disabled')
    def connect(self):
        self.pending.clear()
        self.quick_pending = None
        self.reset_flight_lookup()
        try: self.sim.connect(); self.note.set('Verbindung geöffnet, warte auf Live-Daten.'); self.logging('Verbindung geöffnet.')
        except Exception as e: self.note.set(str(e)); self.logging(str(e))
    def disconnect(self):
        self.sim.close()
        self.pending.clear()
        self.quick_pending = None
        self.reset_flight_lookup()
        self.note.set('Getrennt.')
    def send(self,event,value=0):
        try: self.sim.send(event,value); self.logging(f'Gesendet: {event} {value}'); self.note.set('Befehl gesendet. Live-Anzeige zur Kontrolle beachten.'); return True
        except Exception as e: self.note.set(str(e)); self.logging(str(e)); return False
    def tune(self,i,active):
        if i == 1 and self.quick_pending is not None:
            return
        try: hz=frequency(self.entries[i].get())
        except ValueError as e: self.note.set(str(e)); return
        prefix='COM' if i==1 else f'COM{i}'
        if self.send(prefix+('_RADIO_SET_HZ' if active else '_STBY_RADIO_SET_HZ'),hz):
            self.pending[(i-1)*2+(1 if active else 2)]=(hz,time.monotonic()+4)
    def setsq(self, event=None):
        try:
            code = squawk(self.squawk_input.get())
        except ValueError as error:
            self.note.set(str(error))
        else:
            if self.send('XPNDR_SET', code):
                self.pending[7] = (code, time.monotonic() + 4)
        return 'break'
    def tick(self):
        try:
            self.sim.poll(); now=time.monotonic(); live=bool(self.sim.last) and now-max(self.sim.last.values())<4
            self.status.set('LIVE · SimConnect' if live else ('Verbunden · warte auf Daten' if self.sim.handle.value else 'Nicht verbunden'))
            for b in self.buttons: b.configure(state='normal' if live else 'disabled')
            for i in range(1,10):
                v=self.sim.values.get(i); fresh=v is not None and now-self.sim.last[i]<4
                self.raw.item(str(i),values=(f'{v:g}' if v is not None else '—',f'{now-self.sim.last[i]:.1f} s' if v is not None else '—'))
                if i<=6: self.labels[((i-1)//2+1,(i-1)%2)].set(('DATA / 0' if v==0 else f'{v/1e6:.3f}') if fresh else '---.---')
                if i==7: self.sq.set(f'{int(v):04X}' if fresh else '----')
                if i==8: self.mode.set('Sim-Transponderstatus (Enum): '+(str(int(v)) if fresh else '—'))
            for i,(target,deadline) in list(self.pending.items()):
                if i in self.sim.values and abs(self.sim.values[i]-target)<1:
                    self.logging('Live bestätigt: '+self.sim.variables[i-1][0]); self.note.set('Wert vom Simulator bestätigt.'); del self.pending[i]
                elif now>deadline:
                    self.logging('Keine Bestätigung: '+self.sim.variables[i-1][0]); self.note.set('Keine Live-Bestätigung. Cockpit und Diagnose prüfen.'); del self.pending[i]
            self.check_quick_tune(now)
            if self.quick_pending is not None:
                for button in self.com1_buttons:
                    button.configure(state='disabled')
            self.refresh_presets()
            while self.sim.errors: self.logging(self.sim.errors.pop(0))
        except Exception as e: self.logging(str(e)); self.sim.close()
        try:
            self.check_flight_frequencies(time.monotonic())
        finally:
            self.root.after(200,self.tick)
    def quit(self): self.sim.close(); self.root.destroy()

if __name__=='__main__':
    root=tk.Tk(); App(root); root.mainloop()
