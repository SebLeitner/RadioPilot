# RadioPilot 0.1
Windows-Prototyp für MSFS 2020 und FBW A32NX. Nur Simulation.

## Start
1. Python 3 (64 Bit) installieren, falls noch nicht vorhanden.
2. ZIP vollständig entpacken, setup.bat ausführen.
3. MSFS starten und einen Flug laden. start.bat öffnen, Verbinden wählen.
4. Live-Diagnose prüfen. COM-Kanal als 132550 oder 132.550 eingeben. Enter setzt Standby. ACTIVE setzt direkt aktiv; Pfeil tauscht. Squawk vierstellig (0–7), Enter setzt. IDENT nur auf Anforderung.
5. BeyondATC Auto Tune kann aktive Frequenzen überschreiben. Bei manueller Steuerung ggf. deaktivieren.

## Build
build.bat erstellt eine Windows-Anwendung im Ordner dist/RadioPilot. Den gesamten Ordner behalten. Kein SDK nötig, wenn die Python-SimConnect-Distribution die DLL enthält. Alternativ eine passende x64-SimConnect.dll aus dem MSFS-SDK neben das Skript legen oder SIMCONNECT_DLL als Umgebungsvariable setzen.

## Grenzen
- Nicht live auf Windows/MSFS getestet. Die native Schnittstelle ist anhand der SDK-Dokumentation implementiert. Insbesondere COM3, Squawk-Rücklesung (BCO16) und FBW-interne Anzeige können abweichen. Live-Diagnose zeigt Rohwerte, Alter und SimConnect-Exceptions. Kein simuliertes Erfolgssignal.
- COM3 kann DATA anzeigen; bei Datenkommunikation nicht umstellen. RadioPilot ändert keine Audio-/Sendekanalwahl und sendet keinen Sprechfunk.
- Transpondermodus wird nur als SimConnect-Enum angezeigt. Das FBW-spezifische STBY/AUTO/ON sowie TCAS bleiben im Cockpit; keine ungeprüften Schreibzugriffe auf Custom-LVARs.
- Kein NAV, QNH, Tablet-Server oder Favoriten in dieser Version.
- Kanalprüfung berücksichtigt 8.33/25-kHz-Kanalbezeichnungen; tatsächlicher Empfang hängt vom Sim-Radio-Modus ab.

## Referenzen
- https://docs.flightsimulator.com/html/Programming_Tools/Event_IDs/Aircraft_Radio_Navigation_Events.htm
- https://docs.flightsimulator.com/html/Programming_Tools/SimVars/Aircraft_SimVars/Aircraft_RadioNavigation_Variables.htm
- https://docs.flybywiresim.com/aircraft/a32nx/a32nx-api/a32nx-flightdeck-api/
