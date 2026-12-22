"""One authoritative console per server, shared by every browser."""
import asyncio
from collections import deque
import ipaddress
import json
import logging
from pathlib import Path
import socket
import time
from functools import lru_cache
from urllib.parse import urlsplit

from aiohttp import web, WSMsgType
import airports
from console import Console
from simulator import frequency, UNICOM_HZ

WEB = Path(__file__).parent / "web"


def atomic(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError,ValueError):
        pass
    return {}


def settings(folder):
    data = read(folder/"server.json")
    legacy = read(folder/"settings.json")
    return dict(port=data.get("port",18766), lan=data.get("lan",False), demo=data.get("demo",False),
                account=data.get("account",legacy.get("simbrief_account","")), autostart=data.get("autostart",False))


@lru_cache(maxsize=1)
def local_names():
    return {"localhost",socket.gethostname().lower(),socket.getfqdn().lower()}


def permitted(req):
    # Only the local machine's own IPv4 addresses and names, never arbitrary Host headers.
    try:
        host = urlsplit("//"+req.host)
        name = host.hostname
        allowed = local_names()
        local = req.transport.get_extra_info("sockname")[0]
        if name not in allowed and name != local:
            return False
        if host.username or host.path or host.query or host.fragment:
            return False
        if name not in allowed and not (ipaddress.ip_address(name).is_private or ipaddress.ip_address(name) in ipaddress.ip_network("100.64.0.0/10")):
            return False
        origin = req.headers.get("Origin")
        return (not origin and req.path!="/ws") or origin=="http://"+req.host or origin=="https://"+req.host
    except (ValueError,TypeError,OSError):
        return False


class Hub:
    def __init__(self, folder, cfg, status=lambda *_:None):
        self.folder, self.cfg, self.status = folder, cfg, status
        self.radio = Console(cfg["demo"])
        self.route, self.reg = ["","",""], ""
        self.db, self.near, self.history = {}, [], deque(maxlen=18)
        self.last_pos, self.last_near = None, 0
        self.last_status = None
        self.clients = set()
        self.flight_info, self.db_info = "", ""
        self.loading = False
        self.next_load = 0
        self.tasks = set()
        if self.radio.demo:
            self.db, self.route, self.reg = airports.demo(), ["EDDM","EDDB","EDDP"], "D-ASTI"
        self.favfile = folder/("demo-favorites.json" if self.radio.demo else "favorites.json")
        self.favorites = read(self.favfile).get("items",[])
        if not self.favfile.exists() and not self.radio.demo:
            for pair in read(folder/"settings.json").get("atis",[]) or []:
                try:
                    label, channel = pair
                    if label:
                        self.favorites.append([str(label)[:32],frequency(channel),""])
                except (TypeError,AttributeError,ValueError):
                    continue

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def load_db(self):
        self.db_info = "Lade OurAirports …"
        try:
            self.db,self.db_info = await asyncio.to_thread(airports.index,self.folder)
            self.last_pos = None
        except Exception:
            self.db_info = "OurAirports nicht erreichbar"
            logging.exception("Frequenzdaten")

    async def load_plan(self):
        self.loading = True
        self.flight_info = "Lade SimBrief …"
        try:
            self.route,self.reg = await asyncio.to_thread(airports.flight,self.cfg["account"])
            self.flight_info = ""
        except Exception:
            self.flight_info = "SimBrief fehlgeschlagen · Konto und OFP prüfen"
        finally:
            self.loading = False

    def snapshot(self):
        s = self.radio.state()
        v = self.radio.v
        now = time.monotonic()
        if 16 in v and 17 in v:
            if now-self.last_near>5 or self.last_pos is None:
                pos = (round(v[16],3),round(v[17],3))
                if pos!=self.last_pos:
                    self.near = airports.nearby(self.db,*pos)
                    self.last_pos = pos
                self.last_near = now
        else:
            self.near, self.last_pos = [],None
        route = [self.db.get(k,dict(code=k,name="",rows=[])) for k in self.route]
        choice = 1 if s["phase"] in ("Anflug","Sinkflug") else 0
        if self.near and self.near[0]["code"]==self.route[1] and s["phase"] in ("Am Boden","Rollen","Start / Landung"):
            choice = 1
        return dict(**s,route=route,reg=self.reg,near=self.near,suggest=choice,history=list(self.history),
                    favorites=self.favorites,unicom=UNICOM_HZ,account=bool(self.cfg["account"]),
                    info=" · ".join(filter(None,[self.flight_info,self.db_info])),loading=self.loading)

    def act(self, msg):
        if not isinstance(msg,dict):
            raise ValueError("Format")
        if msg.get("op")=="favorite":
            hz = frequency(str(msg.get("value")))
            label = str(msg.get("label","")).strip()[:32]
            updated = [row for row in self.favorites if row[1]!=hz]
            if label:
                updated.insert(0,[label,hz,""])
            atomic(self.favfile,dict(items=updated[:60]))
            self.favorites = updated[:60]
        elif msg.get("op")=="refresh":
            now = time.monotonic()
            if self.radio.demo or not self.cfg["account"]:
                raise ValueError("SimBrief im Live-Modus über das Tray konfigurieren")
            if self.loading or now<self.next_load:
                raise ValueError("Bitte kurz warten")
            self.next_load = now+15
            self.spawn(self.load_plan())
        else:
            self.radio.command(msg)

    async def websocket(self, request):
        ws = web.WebSocketResponse(heartbeat=18,max_msg_size=2048)
        await ws.prepare(request)
        self.clients.add(ws)
        try:
            await ws.send_json(self.snapshot())
            async for event in ws:
                if event.type != WSMsgType.TEXT:
                    continue
                try:
                    self.act(event.json())
                except (ValueError,TypeError,RuntimeError,RecursionError,OSError) as exc:
                    await ws.send_json({"notice":str(exc) if isinstance(exc,(ValueError,RuntimeError)) else "Befehl fehlgeschlagen"})
        finally:
            self.clients.discard(ws)
        return ws

    async def loop(self):
        last, prev = "", {}
        if not self.radio.demo:
            self.spawn(self.load_db())
            if self.cfg["account"]:
                self.spawn(self.load_plan())
        while True:
            self.radio.tick()
            for i in [1,3,5]:
                val = self.radio.v.get(i,0)
                if 118000000<=val<=136990000:
                    if i in prev and val!=prev[i]:
                        self.history.appendleft([f"COM{i//2+1}",prev[i],""])
                    prev[i]=val
                else:
                    prev.pop(i,None)
            data = json.dumps(self.snapshot(),allow_nan=False)
            if data!=last:
                last=data
                status = (self.radio.status,self.radio.online)
                if status != self.last_status:
                    self.last_status = status
                    self.status(*status)
                if self.clients:
                    await asyncio.gather(*(self.send(c,data) for c in tuple(self.clients)))
            await asyncio.sleep(.1)

    async def send(self,c,data):
        try:
            await asyncio.wait_for(c.send_str(data),.6)
        except (ConnectionError,RuntimeError,asyncio.TimeoutError):
            self.clients.discard(c)

    async def lifetime(self,app):
        self.spawn(self.loop())
        try:
            yield
        finally:
            tasks = list(self.tasks)
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            self.radio.sim.close()

    def app(self):
        @web.middleware
        async def guard(req,handler):
            if not permitted(req):
                raise web.HTTPForbidden()
            res = await handler(req)
            if not res.prepared:
                res.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
                    "Content-Security-Policy":"default-src 'self'; connect-src 'self' ws: wss:; style-src 'self' 'unsafe-inline'; frame-ancestors 'self'; object-src 'none'; base-uri 'none'"})
            return res
        async def static(req):
            name = req.match_info.get("file","") or "index.html"
            if name not in {"index.html","app.js","panel.css","manifest.webmanifest","icon.svg","sw.js","icon192.png","icon512.png"}:
                raise web.HTTPNotFound()
            return web.FileResponse(WEB/name)
        async def shutdown(app):
            await asyncio.gather(*(ws.close(code=1001) for ws in list(self.clients)),return_exceptions=True)
        app=web.Application(middlewares=[guard])
        app.cleanup_ctx.append(self.lifetime)
        app.on_shutdown.append(shutdown)
        app.router.add_get("/ws",self.websocket)
        app.router.add_get("/{file:.*}",static)
        return app
