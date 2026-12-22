"""RadioPilot 1.0 entry point. Windows tray with a separate web event loop."""
import argparse
import asyncio
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import queue
import socket
import subprocess
import sys
import threading
import webbrowser

from aiohttp import web
from server import Hub, settings, atomic

HOME = Path(os.getenv("APPDATA") or Path.home()) / "RadioPilot"


def bind_socket(cfg,port):
    s = socket.socket()
    try:
        if os.name=="nt":
            s.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        else:
            s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        s.bind(("0.0.0.0" if cfg["lan"] else "127.0.0.1",port))
        s.listen(64)
        s.setblocking(False)
        return s
    except Exception:
        s.close()
        raise


def free_port(cfg):
    for p in list(range(cfg["port"]+1,min(cfg["port"]+25,65536)))+[0]:
        try:
            with bind_socket(cfg,p) as s:
                return s.getsockname()[1]
        except OSError:
            pass


class Runtime:
    def __init__(self, mail):
        self.mail = mail
        self.thread = None

    def stop(self):
        if self.thread and self.thread.is_alive():
            self.done.set()
            self.thread.join(4)
            if self.thread.is_alive():
                raise RuntimeError("Server wird noch beendet. Bitte erneut versuchen.")

    def start(self,cfg):
        self.stop()
        self.done = threading.Event()
        sock = bind_socket(cfg,cfg["port"])
        def status(label,ok):
            self.mail.put(("state",label,"#28bd7e" if ok and not cfg["demo"] else "#12c6eb" if ok else "#e9ab3e"))
        async def run():
            runner = web.AppRunner(Hub(HOME,cfg,status).app(),access_log=None,shutdown_timeout=1)
            await runner.setup()
            try:
                await web.SockSite(runner,sock).start()
                while not self.done.is_set():
                    await asyncio.sleep(.2)
            finally:
                await runner.cleanup()
        def worker():
            try:
                asyncio.run(run())
            except Exception as exc:
                logging.exception("Server")
                self.mail.put(("error",str(exc)))
            finally:
                sock.close()
        self.thread=threading.Thread(target=worker,daemon=True)
        self.thread.start()


def startup(enabled):
    import winreg
    args = [sys.executable] if getattr(sys,"frozen",False) else [
        str(Path(sys.executable).with_name("pythonw.exe")),str(Path(__file__).resolve())]
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER,r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        if enabled:
            winreg.SetValueEx(key,"RadioPilot",0,winreg.REG_SZ,subprocess.list2cmdline(args))
        else:
            try:
                winreg.DeleteValue(key,"RadioPilot")
            except FileNotFoundError:
                pass


def tray(cfg):
    import pystray
    import tkinter as tk
    from tkinter import ttk
    from PIL import Image,ImageDraw

    def icon(color):
        im=Image.new("RGBA",(64,64),"#10212e")
        draw=ImageDraw.Draw(im)
        for r in (16,26):
            for start in (-45,135):
                draw.arc((32-r,28-r,32+r,28+r),start,start+90,color,5)
        draw.ellipse((26,22,38,34),color)
        draw.line([(22,56),(32,30),(42,56)],color,5)
        return im

    root=tk.Tk()
    root.withdraw()
    root.title("RadioPilot 1.0  ·  Einstellungen")
    root.resizable(False,False)
    root.protocol("WM_DELETE_WINDOW",root.withdraw)
    mail=queue.Queue()
    runtime=Runtime(mail)
    def action(name):
        return lambda *_: mail.put((name,))
    item=pystray.MenuItem
    agent=pystray.Icon("RadioPilot",icon("#e9ab3e"),"RadioPilot",pystray.Menu(
        item("Weboberfläche öffnen",action("open"),default=True),
        item("Einstellungen …",action("settings")),
        item("Server neu starten",action("restart")),
        item("Datenordner",action("folder")),item("Beenden",action("quit"))))
    frame=ttk.Frame(root,padding=20)
    frame.pack(fill="both")
    label=ttk.Label(frame,text="RadioPilot",font=("Segoe UI",14,"bold"))
    label.pack(anchor="w")
    urls=ttk.Label(frame,justify="left")
    urls.pack(anchor="w",pady=8)
    fields={}
    for key,title in [("port","HTTP-Port"),("account","SimBrief-Pilot-ID oder Benutzername"),
                      ("demo","Demo mit Beispieldaten (ohne MSFS)"),("lan","LAN / VPN zulassen · ohne Anmeldung"),
                      ("autostart","Bei Windows-Anmeldung starten")]:
        if key in ("port","account"):
            fields[key]=tk.StringVar()
            ttk.Label(frame,text=title).pack(anchor="w")
            ttk.Entry(frame,width=50,textvariable=fields[key]).pack(fill="x",pady=(2,10))
        else:
            fields[key]=tk.BooleanVar()
            ttk.Checkbutton(frame,text=title,variable=fields[key]).pack(anchor="w",pady=3)
    ttk.Label(frame,text="Nur im vertrauenswürdigen Netz freigeben. Alle erreichbaren\nClients können das Funkgerät bedienen.",foreground="#845100").pack(anchor="w",pady=6)
    note=ttk.Label(frame,foreground="#b33232",wraplength=390)
    note.pack(anchor="w",pady=5)
    buttons=ttk.Frame(frame)
    buttons.pack(fill="x")
    def show():
        for k,var in fields.items():
            var.set(cfg[k])
        root.deiconify()
        root.lift()
        root.focus_force()
    def url():
        return f"http://127.0.0.1:{cfg['port']}/"
    def change(labeltext,color):
        label.configure(text="●  RadioPilot  ·  "+labeltext,foreground=color)
        agent.icon=icon(color)
        agent.title="RadioPilot · "+labeltext
    def launch(new,save=False):
        note.configure(text="")
        try:
            runtime.start(new)
            cfg.update(new)
            hosts=[url()]
            if cfg["lan"]:
                hosts += [f"http://{ip}:{cfg['port']}/" for ip in socket.gethostbyname_ex(socket.gethostname())[2] if not ip.startswith("127.")]
            urls.configure(text="\n".join(hosts))
            if save:
                startup(cfg["autostart"])
                atomic(HOME/"server.json",cfg)
                root.withdraw()
        except (OSError,RuntimeError) as exc:
            show()
            if isinstance(exc,OSError) and exc.errno in (98,10048,10013,13):
                suggestion=free_port(new)
                if suggestion:
                    fields["port"].set(suggestion)
                note.configure(text=f"Port {new['port']} nicht verfügbar. Freien Port prüfen und speichern.")
                urls.configure(text="Webserver gestoppt")
                change("Portkonflikt","#df4141")
            else:
                change("Fehler","#df4141")
                note.configure(text=str(exc))
    def save():
        new={k:var.get() for k,var in fields.items()}
        if not new["port"].isascii() or not new["port"].isdigit() or len(new["port"])>5 or not 1<=int(new["port"])<=65535:
            note.configure(text="Port von 1 bis 65535 eingeben.")
            return
        new["port"]=int(new["port"])
        new["account"]=new["account"].strip()
        launch(new,True)
    ttk.Button(buttons,text="Speichern & starten",command=save).pack(side="left")
    ttk.Button(buttons,text="Web öffnen",command=lambda:webbrowser.open(url())).pack(side="left",padx=5)
    ttk.Button(buttons,text="Schließen",command=root.withdraw).pack(side="right")
    def process():
        while not mail.empty():
            name,*args=mail.get()
            if name=="state":
                change(*args)
            elif name=="error":
                change("Fehler","#df4141")
                show()
                note.configure(text=args[0])
            elif name=="open":
                if runtime.thread and runtime.thread.is_alive():
                    webbrowser.open(url())
                else:
                    show()
            elif name=="folder":
                os.startfile(str(HOME))
            elif name=="restart":
                launch(cfg.copy())
            elif name=="settings":
                show()
            elif name=="quit":
                agent.stop()
                root.destroy()
                return
        root.after(180,process)
    threading.Thread(target=agent.run,daemon=True).start()
    launch(cfg.copy())
    root.after(180,process)
    root.mainloop()
    runtime.stop()


def main():
    global HOME
    p=argparse.ArgumentParser()
    p.add_argument("--demo",action="store_true")
    p.add_argument("--headless",action="store_true")
    p.add_argument("--lan",action="store_true")
    p.add_argument("--port",type=int)
    p.add_argument("--data-dir",type=Path)
    args=p.parse_args()
    HOME=args.data_dir or HOME
    HOME.mkdir(exist_ok=True,parents=True)
    logging.basicConfig(handlers=[RotatingFileHandler(HOME/"server.log",maxBytes=400000,backupCount=2)],level=logging.WARNING)
    cfg=settings(HOME)
    if args.port is not None:
        cfg["port"]=args.port
    if not 1<=cfg["port"]<=65535:
        p.error("Port von 1 bis 65535")
    cfg["demo"] |= args.demo
    cfg["lan"] |= args.lan
    if os.name=="nt":
        import ctypes as c
        kernel=c.WinDLL("kernel32",use_last_error=True)
        kernel.CreateMutexW.restype=c.c_void_p
        mutex=kernel.CreateMutexW(None,False,r"Local\RadioPilot.Web.1")
        if not mutex or c.get_last_error()==183:
            if not args.headless:
                c.windll.user32.MessageBoxW(None,"RadioPilot läuft bereits. Bitte Tray-Symbol verwenden.","RadioPilot",64)
            return
        if not args.headless:
            tray(cfg)
            return
    try:
        sock=bind_socket(cfg,cfg["port"])
    except OSError:
        p.error(f"Port belegt oder gesperrt. Vorschlag: --port {free_port(cfg)}")
    web.run_app(Hub(HOME,cfg).app(),sock=sock,print=None if sys.stdout is None else print,access_log=None)


if __name__=="__main__":
    main()
