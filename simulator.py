"""Native x64 SimConnect adapter, based on RadioPilot 0.2."""
import ctypes as C
import importlib.util
import os
from pathlib import Path
import re
import struct
import sys
import time

def frequency(s):
    s = s.strip().replace(',', '.')
    if not re.fullmatch(r"[0-9]{3}(?:[0-9]{3}|\.[0-9]{1,6})?", s):
        raise ValueError("Ungültige Frequenz.")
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


UNICOM_HZ = 122800000


class Sim:
    def __init__(self):
        self.handle = C.c_void_p()
        self.dll = None
        self.events = {}
        self.values = {}
        self.last = {}
        self.sequence = {}
        self.errors = []
        self.variables = [(f'COM {kind} FREQUENCY:{i}', 'Hz') for i in range(1,4) for kind in ('ACTIVE','STANDBY')] + [('TRANSPONDER CODE:1','BCO16'),('L:A32NX_TRANSPONDER_MODE','Number'),('TRANSPONDER IDENT','Bool')]
        self.variables += [(f'COM {kind}:{i}', 'Bool') for i in range(1,4) for kind in ('RECEIVE','TRANSMIT')]
        self.variables += [('PLANE LATITUDE','degrees'),('PLANE LONGITUDE','degrees'),
                           ('SIM ON GROUND','Bool'),('GROUND VELOCITY','knots'),
                           ('PLANE ALT ABOVE GROUND','feet'),('VERTICAL SPEED','feet per minute')]
    def mode(self, value):
        data = C.c_double(value)
        self.call('SetDataOnSimObject', self.handle, C.c_uint32(8), C.c_uint32(0),
                  C.c_uint32(0), C.c_uint32(1), C.c_uint32(8), C.byref(data))

    def call(self, name, *args):
        f = getattr(self.dll, 'SimConnect_' + name)
        f.restype = C.c_long
        r = f(*args)
        if r < 0: raise RuntimeError(f'{name}: HRESULT 0x{r & 0xffffffff:08X}')
    def connect(self):
        self.close()
        if os.name != 'nt':
            raise RuntimeError('Live-Betrieb benötigt Windows.')
        spec = None if getattr(sys,'frozen',False) else importlib.util.find_spec('SimConnect')
        paths = [os.environ.get('SIMCONNECT_DLL'), str(Path(__file__).parent / 'SimConnect.dll')]
        if spec and spec.origin:
            paths += [str(p) for p in Path(spec.origin).parent.rglob('SimConnect.dll')]
        paths += [str(Path(sys.executable).parent / 'SimConnect.dll')]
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
        self.handle = C.c_void_p(); self.events.clear(); self.values.clear(); self.last.clear(); self.sequence.clear()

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
            if typ==8 and len(data)>=48:
                req=struct.unpack_from('<I',data,12)[0]
                if 1<=req<=len(self.variables):
                    self.sequence[req] = self.sequence.get(req, 0) + 1
                    self.values[req]=struct.unpack_from('<d',data,40)[0]; self.last[req]=time.monotonic()


