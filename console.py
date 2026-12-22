"""Radio state machine. Only fresh simulator samples acknowledge live commands."""
import math
import time
from simulator import Sim, frequency, squawk


def phase(v):
    if 18 not in v:
        return "—"
    if v[18]:
        return "Start / Landung" if v.get(19,0)>40 else "Rollen" if v.get(19,0)>1 else "Am Boden"
    if v.get(21,0)>350:
        return "Steigflug"
    if v.get(20,9999)<3500:
        return "Anflug"
    return "Sinkflug" if v.get(21,0)<-350 else "Reiseflug"


class Console:
    def __init__(self, demo=False):
        self.sim = Sim()
        self.demo = demo
        self.v = {}
        self.pending = {}
        self.try_at = self.opened = self.ident_until = 0
        self.status = "Demo" if demo else "Warte auf MSFS"
        self.last_error = ""
        if demo:
            self.v = dict(enumerate([121975000,118700000,123125000,122800000,121500000,124050000,
                0x4621,1,0,1,1,1,0,0,0,48.35,11.79,1,0,0,0],1))

    @property
    def online(self):
        return self.demo or any(self.v.get(i,0)>0 for i in [1,3,5])

    def tick(self):
        now = time.monotonic()
        if self.demo:
            self.v[9] = int(now < self.ident_until)
            return
        if now < self.try_at:
            return
        try:
            if not self.sim.handle.value:
                self.sim.connect()
                self.opened = now
            self.sim.poll()
            if not self.sim.handle.value or now-max(self.sim.last.values(),default=self.opened)>6:
                raise RuntimeError("Verbindung unterbrochen")
            self.v = {k: (round(val) if k<16 else val) for k,val in self.sim.values.items()
                      if now-self.sim.last[k]<4 and math.isfinite(val)}
            self.status = "SimConnect" if self.online else "Warte auf Flugdaten"
            if self.sim.errors:
                self.last_error = self.sim.errors[-1]
                self.sim.errors.clear()
        except Exception as exc:
            self.sim.close()
            self.try_at = now+4
            self.status = "DLL fehlt" if "dll" in str(exc).lower() else "Warte auf MSFS"
            self.last_error = str(exc)
            self.v = {}
        for key,(target,since,previous) in list(self.pending.items()):
            if all(self.sim.sequence.get(k,0)>previous[k] and self.v.get(k)==val for k,val in target.items()):
                del self.pending[key]
            elif not self.online or now-since>4:
                del self.pending[key]
                self.last_error = key + " · Keine Bestätigung. Cockpit prüfen."

    def command(self, msg):
        if not self.online:
            raise ValueError("Keine Verbindung zum Simulator")
        op, val, com = msg.get("op"), msg.get("value"), msg.get("com",1)
        if type(com) is not int or com not in (1,2,3):
            raise ValueError("COM ungültig")
        i, rx = 2*com-1, 8+2*com
        label = f"COM{com}"
        prefix = "COM" if com==1 else label
        events, target = [], {}
        key = label
        if op in ("active","standby","quick","swap"):
            a,b = self.v.get(i,0),self.v.get(i+1,0)
            if not (118000000<=a<=136990000 and 118000000<=b<=136990000):
                raise ValueError("Keine gültigen Funkdaten oder DATA-Modus")
            if op=="swap":
                target = {i:b,i+1:a}
                events.append((label+"_RADIO_SWAP",0))
            else:
                hz = frequency(str(val))
                if op=="quick" and hz==a:
                    return
                if op in ("standby","quick"):
                    target[i+1] = a if op=="quick" else hz
                    events.append((prefix+"_STBY_RADIO_SET_HZ",target[i+1]))
                if op!="standby":
                    target[i] = hz
                    events.append((prefix+"_RADIO_SET_HZ",hz))
        elif op=="squawk":
            key = "XPDR"
            target[7] = squawk(str(val))
            events.append(("XPNDR_SET",target[7]))
        elif op=="mode" and type(val) is int and val in (0,1,2):
            key = "ATC"
            target[8] = val
        elif op=="ident":
            key = "IDENT"
            target[9] = 1
            events.append(("XPNDR_IDENT_ON",0))
        elif op=="rx" and type(val) is bool:
            key = label+" RX"
            target[rx] = int(val)
            events.append((label+"_RECEIVE_SELECT",int(val)))
        elif op=="tx":
            key = "TX"
            target[rx+1] = 1
            events.append(("PILOT_TRANSMITTER_SET",com-1))
        else:
            raise ValueError("Ungültiger Befehl")
        if key in self.pending or not target.keys() <= self.v.keys():
            raise ValueError(key+" · Warte auf Rückmeldung")
        if self.demo:
            if op=="tx":
                self.v.update({11:0,13:0,15:0})
            if op=="ident":
                self.ident_until = time.monotonic()+18
            self.v.update(target)
            return
        started = time.monotonic()
        previous = {k:self.sim.sequence.get(k,0) for k in target}
        if op=="mode":
            self.sim.mode(val)
        for event, data in events:
            self.sim.send(event,data)
        self.pending[key] = (target,started,previous)

    def state(self):
        radios = []
        for n in range(3):
            i = 1+2*n
            radios.append(dict(active=self.v.get(i), standby=self.v.get(i+1),
                               rx=self.v.get(i+9),tx=self.v.get(i+10)))
        return dict(demo=self.demo, online=self.online, status=self.status, error=self.last_error,
                    radios=radios, mode=self.v.get(8), ident=self.v.get(9),
                    code=f"{self.v[7]:04X}" if 7 in self.v else None, pending=list(self.pending),
                    phase=phase(self.v))
