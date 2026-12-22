import asyncio
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch, Mock

from aiohttp.test_utils import AioHTTPTestCase
import airports
from console import Console,phase
from simulator import squawk,frequency
from server import Hub,settings
from radio_pilot import bind_socket,free_port


class Logic(unittest.TestCase):
    def test_channels(self):
        for val in ("118.000","136990","123,125","132550"):
            self.assertTrue(frequency(val))
        for val in ("117999","123020","137000","NaN","132.123","1e100000"):
            with self.assertRaises(ValueError):
                frequency(val)

    def test_code(self):
        self.assertEqual(squawk("0421"),0x421)
        for val in ("8091","000","00000"):
            with self.assertRaises(ValueError):
                squawk(val)

    def test_quick(self):
        c=Console(True)
        c.command(dict(op="quick",value="122800",com=2))
        self.assertEqual([c.v[i] for i in [1,3,4]],[121975000,122800000,123125000])
        c.command(dict(op="swap",com=2))
        self.assertEqual(c.v[3],123125000)
        c.command(dict(op="standby",value="118005",com=3))
        self.assertEqual(c.v[6],118005000)
        c.command(dict(op="active",value="119100",com=3))
        self.assertEqual(c.v[6],118005000)

    def test_xpdr_audio(self):
        c=Console(True)
        c.command(dict(op="squawk",value="0123"))
        self.assertEqual(c.state()["code"],"0123")
        c.command(dict(op="mode",value=2))
        self.assertEqual(c.state()["mode"],2)
        c.command(dict(op="ident"))
        self.assertTrue(c.state()["ident"])
        c.command(dict(op="tx",com=2))
        self.assertEqual([c.v[11],c.v[13],c.v[15]],[0,1,0])
        c.command(dict(op="rx",com=2,value=False))
        self.assertFalse(c.v[12])

    def test_live_readback(self):
        c=Console()
        with self.assertRaises(ValueError):
            c.command(dict(op="swap"))
        c.sim=Mock()
        c.sim.errors=[]
        c.sim.sequence={1:1,2:1,3:1,4:1}
        c.sim.values={1:121975000,2:118700000,3:123125000,4:122800000}
        c.sim.last={k:time.monotonic() for k in c.sim.values}
        c.tick()
        c.command(dict(op="quick",com=1,value="122800"))
        self.assertEqual(c.v[1],121975000)
        with self.assertRaises(ValueError):
            c.command(dict(op="swap"))
        c.command(dict(op="swap",com=2))
        c.sim.send.assert_any_call("COM_STBY_RADIO_SET_HZ",121975000)
        c.sim.send.assert_any_call("COM_RADIO_SET_HZ",122800000)
        c.sim.values.update({1:122800000,2:121975000})
        c.tick()
        self.assertIn("COM1",c.pending)
        c.sim.sequence[1]+=1
        c.tick()
        self.assertIn("COM1",c.pending)
        c.sim.sequence[2]+=1
        c.tick()
        self.assertNotIn("COM1",c.pending)
        self.assertIn("COM2",c.pending)
        c.pending["COM2"]=({3:122800000},time.monotonic()-5,{3:1})
        c.tick()
        self.assertIn("Keine Bestätigung",c.last_error)

    def test_route(self):
        with patch("airports.urlopen",return_value=io.BytesIO(b'{"origin":{"icao_code":"EDDM"},"destination":{"icao_code":"EDDB"},"alternate":[{"icao_code":"EDDP"}]}')):
            self.assertEqual(airports.flight("42")[0],["EDDM","EDDB","EDDP"])
        self.assertEqual(airports.nearby(airports.demo(),48.35,11.79)[0]["code"],"EDDM")
        self.assertEqual(phase({18:0,21:-900,20:8000}),"Sinkflug")

    def test_cache(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            (folder/"airport-frequencies.csv").write_text("airport_ident,type,frequency_mhz\nEDDM,TWR,118.700\nEDDM,TWR,118.020\n")
            (folder/"airports.csv").write_text("ident,name,latitude_deg,longitude_deg\nEDDM,Munich,48.35,11.79\n")
            db,info=airports.index(folder)
            self.assertEqual(db["EDDM"]["rows"],[("Tower",118700000,"")])
            self.assertFalse(info)

    def test_port(self):
        cfg={"lan":False}
        with bind_socket(cfg,0) as s:
            cfg["port"]=s.getsockname()[1]
            with self.assertRaises(OSError):
                bind_socket(cfg,cfg["port"])
            self.assertNotEqual(free_port(cfg),cfg["port"])

    def test_migration(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            (path/"settings.json").write_text(json.dumps(dict(atis=[["Test","122.800"]],simbrief_account="42")))
            hub=Hub(path,settings(path))
            self.assertEqual(hub.cfg["account"],"42")
            self.assertEqual(hub.favorites[0][1],122800000)
            self.assertNotIn("42",hub.snapshot().values())


class Http(AioHTTPTestCase):
    async def get_application(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path=Path(folder.name)
        self.hub=Hub(path,dict(settings(path),demo=True))
        return self.hub.app()

    async def test_files(self):
        for name in ["/","/app.js","/manifest.webmanifest","/icon192.png","/panel.css"]:
            res=await self.client.get(name)
            self.assertEqual(res.status,200)
            await res.read()
        self.assertEqual((await self.client.get("/server.json")).status,404)
        self.assertEqual((await self.client.get("/",headers={"Host":"invalid.example"})).status,403)
        self.assertEqual((await self.client.get("/ws",headers={"Origin":"http://invalid.example"})).status,403)

    async def test_sync(self):
        origin=str(self.client.make_url("/")).rstrip("/")
        a=await self.client.ws_connect("/ws",origin=origin)
        b=await self.client.ws_connect("/ws",origin=origin)
        try:
            for c in (a,b):
                self.assertTrue((await c.receive_json(timeout=3))["demo"])
            await a.send_json(dict(op="squawk",value="8800"))
            self.assertIn("notice",await a.receive_json(timeout=3))
            await a.send_json(dict(op="quick",value="122800",com=1))
            for c in (a,b):
                state=await c.receive_json(timeout=3)
                self.assertEqual(state["radios"][0]["active"],122800000)
                self.assertEqual(state["history"][0][1],121975000)
            await b.send_json(dict(op="favorite",value="123125",label="ATIS"))
            self.assertEqual((await a.receive_json(timeout=3))["favorites"][0][0],"ATIS")
        finally:
            await a.close()
            await b.close()
