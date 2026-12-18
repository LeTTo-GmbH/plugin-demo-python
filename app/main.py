import os
import re
import math
import base64
import hashlib
import io
import asyncio
import logging
import httpx
import platform
import socket
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import FastAPI, APIRouter, Body
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field, ConfigDict
from PIL import Image, ImageDraw
from dataclasses import dataclass

# --------------------------
# CONFIGURATION
# --------------------------
# Der Servicepath muss in der nginx-Konfiguration auf den Docker-Container des Plugins gesetzt werden -> siehe proxy/plugindemopython.conf
CONF_STANDARD_SERVICEPATH = "/plugindemopython"
# Name des Plugin-Service
CONF_APPLICATION_NAME = "plugindemopython"
# Name des Services wie es am Setup registriert wird
CONF_PLUGIN_NAME = "letto-plugindemopython"
# Author des Plugins
CONF_PLUGIN_AUTHOR = "LeTTo GmbH"
# Lizenz des Plugins
CONF_PLUGIN_LICENSE = "OpenSource"
# Name des Plugins wie es in Letto erscheint
CONF_PLUGIN = "UhrPy"
# Version des Plugins
CONF_VERSION = "1.0.2"
# Java-Script function für die Initialisierung des Plugins wenn es im Java-Script modus laufen sollte
CONF_INIT_JS = "initPluginUhrPy"
# Java-Script function für die Konfiguration des Plugins wenn es im Java-Script konfiguriert werden sollte
CONF_CONFIG_JS = "configPluginUhrPy"
# Hilfe als HTML-Datei
CONF_HELPFILES = ["plugins/uhr/UhrPy.html"]
# Javascript Dateien die für dieses Plugin von LeTTo eingebunden werden müssen
CONF_JSLIBS = ["plugins/uhr/uhrPyScript.js", "plugins/uhr/uhrPyConfigScript.js"]
# Namen der Wiki-Seite wenn eine Doku am LeTTo-Wiki vorliegt
CONF_wikiHelp = "Plugins"
# Hilfe-URL für die Beschreibung des Plugins
CONF_helpUrl=""
# Gibt an ob die Standard-Plugin-Configuration verwendet werden soll
CONF_defaultPluginConfig = False
# Breite des zu erzeugenden Bildes
CONF_width = 500
# Höhe des zu erzeugenden Bildes
CONF_height = 500
# True wenn das Plugin CalcErgebnis und VarHash als JSON verarbeiten kann
CONF_math = False
# Plugin ist stateless und liefert bei gleicher Angabe immer das gleiche Verhalten
CONF_cacheable = True
# Gibt an ob im Plugin die Frage benötigt wird
CONF_useQuestion = True
# gibt an ob die Datensatz-Variable ohne Konstante benötigt werden
CONF_useVars = True
# gibt an ob die Datensatz-Variable mit Konstanten benötigt werden
CONF_useCVars = True
# gibt an ob die Maxima-Durchrechnungen ohne eingesetzte Datensätze benötigt werden
CONF_useMaximaVars = True
# gibt an ob die Maxima-Durchrechnungen mit eingesetzten Datensätzen benötigt werden
CONF_useMVars = True
# Standard-Konfigurations-Mode des Plugins: 0..String, 1..JSF, 2..Javascript, 3..Url (änderbar über den Parameter mode=...)
CONF_configurationMode = 2
# Gibt an, ob im Plugin-Konfig-Dialog Datensätze hinzugefügt werden können. => Button AddDataset in Fußzeile des umgebenden Dialogs, (nicht vom Plugin)
CONF_addDataSet = True
# Gibt an, ob das Plugin über den Browser direkt erreichbar ist
CONF_externUrl = False
# Gibt an ob im Plugin bei der Konfiguration die Maxima-Berechnung durchlaufen werden kann. => Button Maxima in Fußzeile des umgebenden Dialogs, (nicht vom Plugin)
CONF_calcMaxima = True
# URL des Plugin-Services für die direkte Kommunikation
CONF_pluginServiceURL = ""

# ----------------------------------
# Environment aus der yml-Datei
# ----------------------------------
LETTO_SETUP_URI = os.getenv("letto_setup_uri", os.getenv("LETTO_SETUP_URI", "http://letto-setup.nw-letto:8096")).rstrip(
    "/")
LETTO_SETUP_USER = "user"
LETTO_SETUP_PASSWORD = os.getenv("letto_user_user_password", os.getenv("LETTO_USER_USER_PASSWORD", ""))
PLUGIN_REGISTER_ON_READY = os.getenv("PLUGIN_REGISTER_ON_READY", "true").lower() == "true"
PLUGIN_REGISTER_RETRIES = int(os.getenv("PLUGIN_REGISTER_RETRIES", "30"))
PLUGIN_REGISTER_DELAY_SECONDS = float(os.getenv("PLUGIN_REGISTER_DELAY_SECONDS", "1.0"))
PLUGIN_REGISTER_PAUSE_SECONDS = float(os.getenv("PLUGIN_REGISTER_PAUSE_SECONDS", "60.0"))  # Pause nach einem fehlgeschlagenen Registrierungsdurchlauf
NW_LETTO_ADDRESS = os.getenv("network_letto_address", os.getenv("NETWORK_LETTO_ADDRESS", "letto-plugindemopython"))
DOCKER_CONTAINER_NAME = os.getenv("docker_container_name", os.getenv("DOCKER_CONTAINER_NAME", "letto-plugindemopython"))
LETTO_PLUGIN_URI_INTERN = os.getenv("letto_plugin_uri_intern",
                                    os.getenv("LETTO_PLUGIN_URI_INTERN", f"http://{NW_LETTO_ADDRESS}.nw-letto:8080"))
# Externe Basis-URI nur setzen, wenn das Plugin auf einem anderen Host als LeTTo läuft (dann sind CORS-Header nötig).
# Leer (Standard): das Plugin läuft hinter dem nginx des LeTTo-Servers, die Vorschau im Konfigurationsdialog verwendet
# eine relative URI, damit der Browser den Host nimmt, über den die Seite geöffnet wurde (Schul-Domains).
LETTO_PLUGIN_URI_EXTERN = os.getenv("letto_plugin_uri_extern", os.getenv("LETTO_PLUGIN_URI_EXTERN", "")).rstrip("/")
SERVERNAME = os.getenv("servername", os.getenv("SERVER_NAME", ""))
SETUP_ENDPOINT_REGISTER = "/config/auth/user/registerplugin"               # Endpoint im Setup, an dem die Registrierung erfolgt

# --------------------------
# Paths (match Java project)
# --------------------------
SERVICE_NAME = CONF_APPLICATION_NAME
SERVICEPATH = os.getenv("SERVICEPATH", CONF_STANDARD_SERVICEPATH).rstrip("/")  # external prefix used by reverse proxy
LOCAL_API = "/open"  # internal api base
EXTERN_OPEN = f"{SERVICEPATH}/api/open"  # external open base
PING = "/ping"
PINGOPEN = f"{SERVICEPATH}/open/ping"
INFO = "/info"
INFO_OPEN = f"{SERVICEPATH}/open/info"

# --------------------------
# Logging
# --------------------------
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

logging.basicConfig(
    level=logging.INFO,
    format=LOG_FORMAT,
    datefmt=DATE_FORMAT,
    force=True,
)

logger = logging.getLogger("plugin-registration")

IGNORE_PATHS = [
    "/open/pluginlist",
    "/open/generalinfolist",
    "/version",
    "/ping",
]

class HealthcheckFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not any(path in msg for path in IGNORE_PATHS)

access_logger = logging.getLogger("uvicorn.access")
access_logger.addFilter(HealthcheckFilter())

# httpx-Request-Zeilen unterdrücken
logging.getLogger("httpx").setLevel(logging.WARNING)

# --------------------------
# Utilities
# --------------------------
def get_system_info():
    # OS
    os_name = platform.system()
    os_version = platform.version()

    # IP - ohne Default-Route schlägt connect fehl, dann über den Hostnamen auflösen
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
    except OSError:
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except OSError:
            ip = ""

    return {
        "bs": f"{os_name} {os_version}",
        "ip": ip
    }


def parse_time_seconds(s: str) -> float:
    """
    Java Datum.parseTime:
      - HH:MM
      - HH:MM:SS
      - HH:MM:SS.mmm...
    -> seconds (float)
    """
    s = (s or "").strip()
    m = re.match(r"^(\d+):(\d+)$", s)
    if m:
        h = float(m.group(1))
        mi = float(m.group(2))
        return h * 3600.0 + mi * 60.0
    m = re.match(r"^(\d+):(\d+):(\d+\.?\d*)$", s)
    if m:
        h = float(m.group(1))
        mi = float(m.group(2))
        sec = float(m.group(3))
        return h * 3600.0 + mi * 60.0 + sec
    raise ValueError("invalid time format")


CLOCK_CYCLE_SECONDS = 12 * 3600.0   # Zeiger stehen nach 12 Stunden wieder gleich
TOLERANZ_REF_SECONDS = 3600.0       # RELATIV: 100% entsprechen einer Stunde


def clock_diff_seconds(a: float, b: float) -> float:
    """
    Abstand zweier Uhrzeiten in Sekunden bezogen auf die Zeigerstellung:
    12- und 24-Stunden-Angaben (3:15 / 15:15) sind gleich, 11:59 und 0:01 liegen 2 Minuten auseinander.
    """
    diff = abs(a - b) % CLOCK_CYCLE_SECONDS
    return min(diff, CLOCK_CYCLE_SECONDS - diff)


def clock_equals_with_tolerance(a: float, b: float, toleranz: float, mode: str) -> bool:
    # mode: "ABSOLUT" -> Toleranz in Sekunden, "RELATIV" (default) -> Toleranz bezogen auf eine Stunde (0.01 = 36 s)
    if mode == "ABSOLUT":
        erlaubt = toleranz
    else:
        erlaubt = toleranz * TOLERANZ_REF_SECONDS
    return clock_diff_seconds(a, b) <= erlaubt


def read_resource_text(rel_path: str) -> str:
    """
    Reads from ./resources (project root) at runtime inside container.
    We keep it file-based (no pkg resources) to make copying easy.
    """
    base = os.getenv("RESOURCE_DIR", "/app/resources")
    path = os.path.join(base, rel_path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return f"@ERROR: resource not found: {rel_path}"


def draw_clock_png(size: int = 320, bgcolor: str = "white") -> bytes:
    """Zeichnet das Uhrblatt ohne Zeiger - die Zeiger werden im Browser von uhrPyScript.js gezeichnet."""
    # Background color mapping similar to Java (white, black, red, green, blue, yellow)
    bg_map = {
        "white": (255, 255, 255, 255),
        "black": (0, 0, 0, 255),
        "red": (255, 0, 0, 255),
        "green": (0, 255, 0, 255),
        "blue": (0, 0, 255, 255),
        "yellow": (255, 255, 0, 255),
    }
    bg = bg_map.get(bgcolor.lower(), (255, 255, 255, 255))

    img = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    cx, cy = size // 2, size // 2
    r = int(size * 0.45)

    # face fill + outline
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=bg, outline=(0, 0, 0, 255), width=max(2, size // 100))

    # Stundenstriche
    for i in range(1, 13):
        alpha = math.pi / 2 - 2 * math.pi / 12.0 * i
        x1 = cx + int(r * 0.90 * math.cos(alpha))
        y1 = cy - int(r * 0.90 * math.sin(alpha))
        x2 = cx + int(r * 1.00 * math.cos(alpha))
        y2 = cy - int(r * 1.00 * math.sin(alpha))
        d.line((x1, y1, x2, y2), fill=(0, 0, 255, 255), width=max(3, size // 90))

    # Mittelpunkt
    d.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=(0, 0, 0, 255))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def png_b64(png: bytes) -> str:
    return base64.b64encode(png).decode("ascii")


IMAGE_LIFETIME_MS = 365 * 24 * 3600 * 1000   # Gültigkeit eines gespeicherten Bildes wie in Java: ein Jahr


def save_plugin_image(png: bytes) -> tuple:
    """
    Speichert ein PNG in der Bildablage der Plugins und liefert (Dateiname, öffentliche URL, Fehlermeldung).
    Ablage wie im Java-Plugin (BaseImageService):
      Datei: <letto_pathPlugins><SERVICEPATH>/<2 Zeichen>/<md5>.png
      URL:   https://<letto_webPathPlugins><SERVICEPATH>/<2 Zeichen>/<md5>.png
    Der Dateiname ist die MD5-Prüfsumme des Bildinhalts; vorhandene Dateien werden nicht neu geschrieben.
    Die Umgebungsvariablen werden bei jedem Aufruf gelesen, damit Tests sie setzen können.
    """
    filename = hashlib.md5(png).hexdigest() + ".png"
    subdir = filename[:2]
    local_base = os.getenv("letto_pathPlugins", "")
    web_base = os.getenv("letto_webPathPlugins", "")
    if not local_base or not web_base:
        return filename, "", "letto_pathPlugins bzw. letto_webPathPlugins ist nicht gesetzt"
    directory = os.path.join(local_base + SERVICEPATH, subdir)
    path = os.path.join(directory, filename)
    try:
        if not os.path.isfile(path):
            os.makedirs(directory, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(png)
            os.replace(tmp, path)
    except OSError as ex:
        return filename, "", f"Bild {filename} kann nicht gespeichert werden: {ex}"
    web = re.sub(r"^[a-zA-Z]+:/+", "", web_base.strip())
    url = "https://" + re.sub(r"/+", "/", f"{web}{SERVICEPATH}/{subdir}/{filename}")
    return filename, url, ""

# --------------------------
# DTOs (match Java field names)
# --------------------------

class JavascriptLibrary(BaseModel):
    model_config = ConfigDict(extra="ignore")
    library: Optional[str] = None
    name: Optional[str] = None
    globalName: Optional[str] = None
    local: Optional[str] = "LOCAL"
    js_code: Optional[str] = ""

class PluginGeneralInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = ""
    version: Optional[str] = "1.0"
    wikiHelp: Optional[str] = "Plugins"
    helpUrl: Optional[str] = ""
    help: Optional[str] = ""
    defaultPluginConfig: bool = False
    math: bool = False
    pluginType: Optional[str] = "python.PluginDemo"
    initPluginJS: Optional[str] = CONF_INIT_JS
    javaScript: bool = True
    javascriptLibraries: Optional[List[JavascriptLibrary]] = Field(default_factory=list)
    javascriptLibrariesLocal: Optional[List[JavascriptLibrary]] = Field(default_factory=list)
    inputElement: Optional[str] = "JAVASCRIPT"
    cacheable: bool = True
    useVars: bool = True
    useCVars: bool = True
    useVarsMaxima: bool = True
    useMVars: bool = True
    pluginServiceURL: Optional[str] = ""


class PluginGeneralInfoList(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pluginInfos: Optional[List[PluginGeneralInfo]] = Field(default_factory=list)


class ImageInfoDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    version: Optional[str] = ""
    pluginTyp: Optional[str] = ""     # Feldname wie in Java (ImageInfoDto.pluginTyp)
    filename: Optional[str] = ""
    url: Optional[str] = ""
    width: int = 0
    height: int = 0
    unit: Optional[str] = "none"     # Einheit none,px,pt,cm,percent,em
    imageWidth: int = 100
    style: Optional[str] = ""
    alternate: Optional[str] = "plugin image"
    title: Optional[str] = ""
    lifetime: int = 0


class ImageUrlDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    imageUrl: Optional[str] = None
    imageInfoDto: Optional[ImageInfoDto] = None   # Feldname wie in Java, wird vom LeTTo-Server gelesen
    error: Optional[str] = None


class ImageBase64Dto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    base64Image: Optional[str] = None
    imageInfoDto: Optional[ImageInfoDto] = None
    error: Optional[str] = None


class CalcErgebnisDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    string: Optional[str] = None
    json_value: Optional[str] = Field(default=None, alias="json")
    type: Optional[str] = "STRING"


class ToleranzDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    toleranz: float = 1e-10
    mode: Optional[str] = "RELATIV"


class CalcParamsDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    optmode: Optional[str] = None
    toleranz: Optional[ToleranzDto] = None
    rekursiv: bool = True
    symbolicMode: bool = False
    showpotenz: Optional[str] = "AUTO"           # AUTO, POW, SQRT
    calcmode: Optional[str] = "MAXIMA"           # MAXIMA, LOESUNG, EQUALS, VIEW
    ausmultiplizieren: bool = True
    herausheben: bool = True
    forceOpt: bool = True


class VarDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    calcErgebnisDto: Optional[CalcErgebnisDto] = None
    ze: Optional[str] = None
    cp: Optional[CalcParamsDto] = None

    def to_java_string(self) -> str:
        parts: List[str] = []

        if self.calcErgebnisDto is not None:
            parts.append(f"calcErgebnisDto={self.calcErgebnisDto}")
        if self.ze is not None:
            parts.append(f"ze={self.ze}")
        if self.cp is not None:
            parts.append(f"cp={self.cp}")

        return ",".join(parts)


class VarHashDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    vars: Optional[Dict[str, VarDto]] = Field(default_factory=dict)

    def to_java_string(self) -> str:
        if not self.vars:
            return ""

        parts: List[str] = []
        for name, var_dto in self.vars.items():
            parts.append(f"{name}={var_dto.to_java_string() if var_dto else 'null'}")

        return ",".join(parts)


class PluginSubQuestionDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: Optional[str] = None           # Name der SubQuestion
    points: float = 0.0                  # die erreichbare Punkteanzahl einer Teilfrage


class PluginQuestionDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int = 0
    name: Optional[str] = None
    maximaDefs: Optional[str] = None
    moodlemac: Optional[str] = None
    points: float = 0.0
    subQuestions: Optional[List[PluginSubQuestionDto]] = Field(default_factory=list)
    maxima: Optional[str] = None
    images: Optional[List[str]] = Field(default_factory=list)
    imagesContent: Optional[List[str]] = Field(default_factory=list)
    dsNr: int = 0
    vars: Optional[VarHashDto] = None
    cvars: Optional[VarHashDto] = None
    varsMaxima: Optional[VarHashDto] = None
    mvars: Optional[VarHashDto] = None


class PluginMaximaCalcModeDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    maxima: bool = False
    preCalc: bool = False


class PluginRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = None
    name: Optional[str] = ""
    config: Optional[str] = ""
    params: Optional[str] = ""
    q: Optional[PluginQuestionDto] = None
    pluginMaximaCalcMode: Optional[PluginMaximaCalcModeDto] = None


class PluginParserRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = ""
    name: Optional[str] = ""
    config: Optional[str] = ""
    vars: Optional[VarHashDto] = None
    cp: Optional[CalcParamsDto] = None
    p: Optional[List[CalcErgebnisDto]] = Field(default_factory=list)


class PluginEinheitRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = ""
    name: Optional[str] = ""
    config: Optional[str] = ""
    p: Optional[List[str]] = Field(default_factory=list)

class PluginAnswerDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ergebnis: Optional[CalcErgebnisDto] = None
    answerText: Optional[str] = ""
    ze: Optional[str] = ""

class PluginScoreInfoDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    schuelerErgebnis: Optional[CalcErgebnisDto] = None
    zielEinheit: Optional[str] = ""
    punkteIst: float = 0.0
    punkteSoll: float = 0.0
    status: Optional[str] = "FALSCH"    # NotScored,OK,FALSCH,TEILWEISE_OK,EINHEITENFEHLER,OK_Lehrer,FALSCH_Lehrer,TEILWEISE_OK_Lehrer,EINHEITENFEHLER_Lehrer,ANGABEFEHLER_EH,PARSERFEHLER_SYSTEM,NichtEntschieden,MEHRFACHANTWORT_OK,MEHRFACHANTWORT_OK_LEHRER,MEHRFACHANTWORT_TW_RICHTIG,MEHRFACHANTWORT_TW_RICHTIG_LEHRER
    htmlScoreInfo: Optional[str] = ""
    feedback: Optional[str] = ""

class PluginDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    imageUrl: Optional[str] = ""      # Url eines eingebetteten Bildes - meist base64 codiert
    pig: bool = False                 # True wenn das Plugin über ein PIG-Tag direkt in der Frage eingebunden ist
    result: bool = False              # True wenn Plugin in einer Subquestion definiert ist
    tagName: Optional[str] = ""       # Eindeutiger Bezeichner des PluginTags
    width: int = CONF_width           # Breite des Plugin-Bereiches in Pixel
    height: int = CONF_height          # Höhe des Plugin-Bereiches in Pixel
    params: Optional[Dict[str, str]] = Field(default_factory=dict)   # Parameter welche vom Plugin an Javascript weitergegeben werden sollen, wird von LeTTo nicht verwendet
    jsonData: Optional[str] = None    # JSON-String welcher vom Plugin an Javascript weitergegeben werden soll, wird von LeTTo nicht verwendet

class LoadPluginRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = None
    name: Optional[str] = ""
    config: Optional[str] = ""
    params: Optional[str] = ""
    q: Optional[PluginQuestionDto] = None
    nr: int = 0
    configurationID: Optional[str] = None


class PluginRenderLatexRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = None
    name: Optional[str] = ""
    config: Optional[str] = ""
    pluginDto: Optional[PluginDto] = None
    answer: Optional[str] = ""
    mode: Optional[str] = "default"


class PluginRenderResultRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = None
    name: Optional[str] = ""
    config: Optional[str] = ""
    tex: bool = False
    pluginDto: Optional[PluginDto] = None
    antwort: Optional[str] = ""
    toleranz: Optional[ToleranzDto] = None
    varsQuestion: Optional[VarHashDto] = None
    answerDto: Optional[PluginAnswerDto] = None
    grade: float = 1.0


class PluginRenderDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source: Optional[str] = ""
    images: Optional[Dict[str, str]] = Field(default_factory=dict)


class PluginScoreRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = None
    name: Optional[str] = ""
    config: Optional[str] = ""
    pluginDto: Optional[PluginDto] = None
    antwort: Optional[str] = ""
    toleranz: Optional[ToleranzDto] = None
    varsQuestion: Optional[VarHashDto] = None
    answerDto: Optional[PluginAnswerDto] = None
    grade: float = 1.0


class PluginAngabeRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = None
    name: Optional[str] = ""
    config: Optional[str] = ""
    text: Optional[str] = ""
    q: Optional[PluginQuestionDto] = None


class PluginUpdateJavascriptRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = ""            # Typ des Plugins
    name: Optional[str] = ""           # Name des Plugins in der Frage
    config: Optional[str] = ""         # Konfigurationsstring des Plugins
    pluginDef: Optional[str] = ""      # akt. Plugin-Definition
    jsResult: Optional[str] = ""       # Rückgabe von Javascript

class PluginDatasetDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: Optional[str] = ""
    bereich: Optional[str] = ""
    einheit: Optional[str] = ""
    useTemplate: bool = False

class PluginDatasetListDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    datasets: Optional[List[PluginDatasetDto]] = Field(default_factory=list)

class PluginConfigurationInfoRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = None
    name: Optional[str] = ""
    config: Optional[str] = ""
    configurationID: Optional[str] = None
    timeout: int = 300


class PluginConfigurationInfoDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    configurationID: Optional[str] = ""         # Konfigurations ID
    configurationMode: int = 0        # Konfigurations-Mode 0..String, 1..JSF, 2..Javascript, 3..Url
    useQuestion: bool = True          # Gibt an ob im Plugin für die Konfiguration die Frage benötigt wird
    useVars: bool = True              # Gibt an ob im Plugin für die Konfiguration der Vars Varhash benötigt wird
    useCVars: bool = True             # Gibt an ob im Plugin für die Konfiguration der cVars Varhash benötigt wird
    useMaximaVars: bool = True        # Gibt an ob im Plugin für die Konfiguration der MaximaVars Varhash benötigt wird
    useMVars: bool = True             # Gibt an ob im Plugin für die Konfiguration der MVars Varhash benötigt wird
    addDataSet: bool = False          # Gibt an, ob im Plugin-Konfig-Dialog Datensätze hinzugefügt werden können  => Button AddDataset in Fußzeile des umgebenden Dialogs, (nicht vom Plugin)
    calcMaxima: bool = False          # Gibt an ob im Plugin bei der Konfiguration die Maxima-Berechnung durchlaufen werden kann. => Button Maxima in Fußzeile des umgebenden Dialogs, (nicht vom Plugin)
    externUrl: bool = False           # Gibt an, ob das Plugin über den Browser direkt erreichbar ist
    javaScriptMethode: Optional[str] = None     # Java-Script-Methode, die beim Konfigurieren des Plugins aufgerufen wird.
    configurationUrl: Optional[str] = ""        # Konfigurations-URL für den Konfigurationsdialog im Mode CONFIGMODE_URL


class PluginConfigurationRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = ""
    configurationID: Optional[str] = ""

class PluginConfigDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = ""                                        # Typ des Plugins
    name: Optional[str] = ""                                       # Name des Plugins im Dialog
    config: Optional[str] = ""                                     # Konfigurationsstring
    tagName: Optional[str] = "plugintag"                           # Eindeutiger Bezeichner des PluginTags
    width: int = CONF_width                                        # Breite des Plugin-Bereiches in Pixel
    height: int = CONF_height                                      # Höhe des Plugin-Bereiches in Pixel
    configurationID: Optional[str] = ""                            # Configuration-ID
    errorMsg: Optional[str] = None                                 # Fehlermeldung wenn das DTO nicht korrekt erzeugt wurde
    pluginDto: Optional[PluginDto] = None                          # PluginDto für die Initialisierung des Plugins
    pluginDtoUri: Optional[str] = ""                               # Uri am Question-Service für das PluginDto
    pluginDtoToken: Optional[str] = ""                             # Token welcher an der pluginDtoUri benötigt wird
    params: Optional[Dict[str, Any]] = Field(default_factory=dict) # Parameter welche vom Plugin an Javascript weitergegeben werden sollen
    jsonData: Optional[str] = None                                 # JSON-String welcher vom Plugin an Javascript weitergegeben werden soll

class PluginSetConfigurationDataRequestDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    typ: Optional[str] = ""
    configurationID: Optional[str] = None
    configuration: Optional[str] = ""
    questionDto: Optional[PluginQuestionDto] = None


class AdminInfoDto(BaseModel):
    model_config = ConfigDict(extra="ignore")
    applicationname: Optional[str] = CONF_APPLICATION_NAME
    pid: int = 0
    applicationhome: Optional[str] = ""
    startupDate: int = 0
    uptime: int = 0
    version: Optional[str] = "python"
    servername: Optional[str] = ""
    system: Optional[str] = ""
    encoding: Optional[str] = ""
    javaVersion: Optional[str] = ""
    ip: Optional[str] = ""
    dockerName: Optional[str] = ""
    uriIntern: Optional[str] = ""
    uriInternEnabled: bool = True
    uriExtern: Optional[str] = ""
    uriExternEnabled: bool = True


class ServiceInfoDTO(BaseModel):
    model_config = ConfigDict(extra="ignore")
    serviceName: Optional[str] = CONF_APPLICATION_NAME
    version: Optional[str] = CONF_VERSION
    author: Optional[str] = "LeTTo"
    license: Optional[str] = ""
    endpoints: Optional[str] = ""
    jarfilename: Optional[str] = ""
    starttime: Optional[str] = ""
    adminInfoDto: Optional[AdminInfoDto] = None
    jarLibs: Optional[List[str]] = Field(default_factory=list)


# --------------------------
# Plugin: die eigentliche Pluginklasse
# --------------------------
class PluginDemo:
    VERSION = CONF_VERSION
    HELPFILES = CONF_HELPFILES
    JSLIBS = CONF_JSLIBS
    INIT_JS = CONF_INIT_JS
    CONFIG_JS = CONF_CONFIG_JS

    def __init__(self, name: str, params: str):
        self.name = name or ""
        self.config = params or ""
        # defaults
        self.bgcolor = "white"
        self.configMessage = ""
        # configuration modes from Java PluginConfigurationInfoDto
        self.CONFIGMODE_STRING = 0
        self.CONFIGMODE_JSF = 1
        self.CONFIGMODE_JAVASCRIPT = 2
        self.CONFIGMODE_URL = 3
        self.configurationMode = CONF_configurationMode

        # parse semicolon params like in Java
        for p in (self.config.split(";") if self.config else []):
            p = p.strip()
            if not p:
                continue
            key = p.replace(" ", "")
            if key == "mode=iframe":
                self.configurationMode = self.CONFIGMODE_URL
            elif key == "mode=string":
                self.configurationMode = self.CONFIGMODE_STRING
            elif key == "mode=jsf":
                self.configurationMode = self.CONFIGMODE_JSF
            elif key == "mode=js":
                self.configurationMode = self.CONFIGMODE_JAVASCRIPT
            else:
                self._parse_param(p)

    def _config_message(self, msg: str) -> None:
        self.configMessage = (self.configMessage + ", " if self.configMessage else "") + msg

    def _parse_param(self, p: str) -> None:
        # bgcolor=...
        m = re.match(r"^\s*bgcolor\s*=\s*([a-zA-Z]+)\s*$", p)
        if m:
            color = m.group(1).lower()
            allowed = {"white", "black", "red", "green", "blue", "yellow"}
            if color in allowed:
                self.bgcolor = color
            else:
                self._config_message(f"bgcolor {color} not allowed")

    def get_help(self) -> str:
        parts: List[str] = []
        for hf in self.HELPFILES or []:
            msg = read_resource_text(hf)
            if msg:
                parts.append(msg)
        help_text = "".join(parts).strip()
        if not help_text:
            help_text = "<h1>Plugin-Template</h1>Help ist noch nicht konfiguriert!"
        return help_text

    def plugin_general_info(self, typ: str) -> PluginGeneralInfo:
        # local JS libs are embedded as content in javascriptLibrariesLocal
        libs_local = []
        for lib in self.JSLIBS:
            libs_local.append(JavascriptLibrary(name=lib, local="JAVASCRIPT", js_code=read_resource_text(lib)))
        help_text = self.get_help()
        return PluginGeneralInfo(
            typ=typ,
            version=self.VERSION,
            wikiHelp=CONF_wikiHelp,
            helpUrl=CONF_helpUrl,
            help=help_text,
            defaultPluginConfig=CONF_defaultPluginConfig,
            math=CONF_math,
            pluginType="python.PluginDemo",
            initPluginJS=self.INIT_JS,
            javaScript=True,
            javascriptLibrariesLocal=libs_local,
            cacheable=CONF_cacheable,
            useVars=CONF_useVars,
            useCVars=CONF_useCVars,
            useVarsMaxima=CONF_useMaximaVars,
            useMVars=CONF_useMVars,
            pluginServiceURL=CONF_pluginServiceURL,
        )

    def get_image_base64(self, params: str, q: Optional[PluginQuestionDto]) -> ImageBase64Dto:
        png = draw_clock_png(320, bgcolor=self.bgcolor)
        return ImageBase64Dto(base64Image=png_b64(png), imageInfoDto=ImageInfoDto(filename="", url=""), error=self.configMessage)

    def get_image_url(self, params: str, q: Optional[PluginQuestionDto]) -> ImageUrlDto:
        """Speichert das Uhrblatt in der Bildablage und liefert seine öffentliche URL (Java: getImageUrl)."""
        size = 320
        png = draw_clock_png(size, bgcolor=self.bgcolor)
        filename, url, error = save_plugin_image(png)
        errors = ", ".join(e for e in (self.configMessage, error) if e)
        info = ImageInfoDto(
            version=self.VERSION,
            pluginTyp=CONF_PLUGIN,
            filename=filename,
            url=url,
            width=size,
            height=size,
            unit="percent",
            imageWidth=100,
            alternate="Plugin-Bild",
            title=f"{CONF_PLUGIN} {self.name}",
            lifetime=int(time.time() * 1000) + IMAGE_LIFETIME_MS,
        )
        return ImageUrlDto(imageUrl=url, imageInfoDto=info, error=errors)

    def get_html(self, params: str, q: Optional[PluginQuestionDto]) -> str:
        # keep it simple: LeTTo JS renders the image from PluginDto; still return a helpful HTML snippet
        return (
            '<div class="letto-plugin-uhr">'
            '<div class="letto-plugin-uhr-hint">Gib die Zeit im Format HH:MM ein.</div>'
            '</div>'
        )

    def get_angabe(self) -> str:
        return "Stelle die Uhr ab und gib die Zeit im Format HH:MM ein."

    def score(self, antwort: str, toleranz: Optional[ToleranzDto], answerDto: Optional[PluginAnswerDto],
              grade: float) -> PluginScoreInfoDto:
        ze = answerDto.ze if answerDto else ""
        correct_text = answerDto.answerText if answerDto else ""
        correct_erg  = answerDto.ergebnis.string if (answerDto and answerDto.ergebnis) else ""
        antwort = antwort.strip() if antwort else ""
        correct_text = correct_text.strip() if correct_text else ""
        correct_erg = correct_erg.strip() if correct_erg else ""

        logger.info("Score: antwort=%s, correct=%s, erg=%s, toleranz=%s, answerDto=%s, grade=%s", antwort, correct_text, correct_erg, toleranz, answerDto, grade)

        # default result = wrong
        info = PluginScoreInfoDto(
            schuelerErgebnis=CalcErgebnisDto(string=antwort),
            zielEinheit=ze,
            punkteIst=0.0,
            punkteSoll=float(grade),
            status="FALSCH",
            htmlScoreInfo=f"Wert:{antwort}",
            feedback=""
        )
        try:
            if antwort and correct_erg == antwort:
                info.punkteIst = float(grade)
                info.status = "OK"
            richtig = parse_time_seconds(correct_text or "")
            eingabe = parse_time_seconds(antwort or "")
            if toleranz is not None:
                t: float = float(toleranz.toleranz)
                mode: str = toleranz.mode or "RELATIV"
            else:
                t = 1e-10
                mode = "RELATIV"
            if clock_equals_with_tolerance(richtig, eingabe, t, mode  or ""):
                info.punkteIst  = float(grade)
                info.status  = "OK"
        except ValueError:
            pass
        return info


# --------------------------
# Plugin registry (like StartupConfiguration.registerPlugin)
# --------------------------
REGISTERED_PLUGINS: Dict[str, str] = {
    CONF_PLUGIN: "Plugin-Demo Python",
}

def create_plugin(typ: str, name: str, params: str) -> Optional[PluginDemo]:
    if typ == CONF_PLUGIN:
        return PluginDemo(name, params)
    return None


def _build_service_base_urls() -> dict:
    """
    Erzeugt die öffentlichen URLs, unter denen das Setup dieses Service erreicht.
    PLUGIN_PUBLIC_URL muss die aus dem Docker-Netz erreichbare URL sein,
    z.B. http://letto-plugindemopython.nw-letto:8080
    """
    base = LETTO_PLUGIN_URI_INTERN.rstrip("/")
    return {
        "root": base,
        "ping": f"{base}/ping",
        "pluginlist": f"{base}/open/pluginlist",
        "generalinfolist": f"{base}/open/generalinfolist",
        "generalinfo": f"{base}/open/generalinfo",
        "reloadplugindto": f"{base}{EXTERN_OPEN}/reloadplugindto",
        "info": f"{base}/info",
    }


async def _wait_until_service_is_ready() -> dict:
    """
    Wartet, bis das Service von außen wirklich erreichbar ist.
    Das Setup ruft direkt nach der Registrierung synchron weitere Endpoints auf.
    """
    urls = _build_service_base_urls()

    async with httpx.AsyncClient(timeout=3.0) as client:
        for attempt in range(1, PLUGIN_REGISTER_RETRIES + 1):
            try:
                ping_ok = (await client.get(urls["ping"])).status_code == 200
                pluginlist_ok = (await client.get(urls["pluginlist"])).status_code == 200
                generalinfolist_ok = (await client.get(urls["generalinfolist"])).status_code == 200
                generalinfo_ok = (
                                     await client.post(
                                         urls["generalinfo"],
                                         content="Uhr",
                                         headers={"Content-Type": "text/plain; charset=utf-8"},
                                     )
                                 ).status_code == 200

                if ping_ok and pluginlist_ok and generalinfolist_ok and generalinfo_ok:
                    logger.info("Service ist vollständig erreichbar und bereit für Setup-Registrierung")
                    return urls
            except Exception as ex:
                logger.info("Service noch nicht bereit (%s/%s): %s: %s", attempt, PLUGIN_REGISTER_RETRIES, type(ex).__name__, ex)

            await asyncio.sleep(PLUGIN_REGISTER_DELAY_SECONDS)

    raise RuntimeError("Service wurde vor der Registrierung nicht rechtzeitig erreichbar")


# --------------------------
# Plugin am Setup registrieren
# --------------------------
SERVICE_START_TIME = int(time.time())  # Unix-Sekunden des Starts (nur intern; im Payload als Datum-Integer)

# Tage vom 1.1.0000 bis 1.1.1970 (wie java.time.LocalDate.of(0,1,1) bis zur Epoche); Python kennt kein Jahr 0
_TAGE_0000_BIS_1970 = 719528


def to_date_integer(dt: datetime) -> int:
    """Datum-Integer von LeTTo: Sekunden seit dem 1.1.0000 (Ortszeit), wie at.letto.tools.Datum.toDateInteger.

    Das Setup zeigt serviceStartTime und lastRegistrationTime damit an. Unix-Sekunden würden dort als Jahr 0056 erscheinen.
    """
    tage = (dt.date() - datetime(1970, 1, 1).date()).days + _TAGE_0000_BIS_1970
    return tage * 86400 + dt.hour * 3600 + dt.minute * 60 + dt.second


def now_time_int() -> int:
    return to_date_integer(datetime.now())

def now_time_str() -> str:
    return datetime.now().strftime("%d.%m.%Y %H:%M:%S")


def _build_registration_payload(urls: dict, info: dict) -> dict:
    last_registration_time = now_time_int()
    htmlServiceStart_time = datetime.fromtimestamp(SERVICE_START_TIME).strftime("%d.%m.%Y %H:%M:%S")
    htmlLastRegistration_time = now_time_str()
    return {
        "name": CONF_PLUGIN_NAME,                # Name des Services
        "version": CONF_VERSION,                 # Version des Services
        "author": CONF_PLUGIN_AUTHOR,            # Information über den Autor des Services
        "license": CONF_PLUGIN_LICENSE,          # Information über die Lizenz des Services
        "bs": info.get("bs", ""),    # Betriebssystem auf dem das Service läuft
        "ip": info.get("ip", ""),    # IP des Services
        "encoding": "UTF-8",                     # Zeichen-Encoding
        "programmingLanguage": "python",         # Programmiersprache in der das Service Programmiert wurde
        "nwLettoAddress": NW_LETTO_ADDRESS,
        # Adresse innerhalb des Docker-Netzwerkes nw-letto, wenn das Service dort direkt erreichbar ist
        # Name des Docker-Containers, dieser muss eindeutig sein!!
        # Bei externen Services auf anderen Servcern gibt es keinen dockerName, dann muss die externe URI eindeutig sein
        "dockerName": DOCKER_CONTAINER_NAME,
        # interne URI mit der auf das Service ohne Authentifizierung zugegriffen werden kann.
        # die URI muss protokoll://adresse:port/basisendpunkt enthalten woran dann die Standard-Plugin-Endpoints angehängt werden.
        # Ist die uriIntern nicht gesetzt dann wird wenn extern=True ist auf der uriExtern verbunden.
        # Läuft das Service also auf einem Fremdserver muss Benutzername und Passwort angegeben sein um sich am Fremdserver zu authentifizieren oder alle Endpunkte müssen offen sein.
        "uriIntern": LETTO_PLUGIN_URI_INTERN + "/open",
        "extern": False,     # Service ist von Extern (Browser) direkt erreichbar
        # externe URI mit der vom Browser auf das Service zugegriffen werden kann (wenn extern=true)
        # Hier muss die gesamte absolute Basis-URI angegeben werden unter der die Plugin-Endpoints liegen
        "uriExtern": LETTO_PLUGIN_URI_EXTERN or (f"https://{SERVERNAME}" if SERVERNAME else ""),
        "plugin": True,      # Gibt an ob es sich bei dem Service um ein Plugin handelt
        "scalable": False,   # Gibt an ob das Service skalierbar (mehrfach vorkommen kann) ist
        "stateless": True,   # Gibt an ob das Service nur Stateless-Endpoints hat
        "username": "",      # Benutzername wenn das Service mit einer User-Authentifizierung am Plugin anmelden muss
        "password": "",      # Passwort wenn das Service mit einer User-Authentifizierung am Plugin anmelden muss
        "usePluginToken": False,
        # Wenn hier True steht, dann muss für das Plugin ein Token verwendet werden, der in der Schule gespeichert ist. Dieser Token muss für die Authentifizierung am Plugin verwendet werden. - Ist noch nicht implementiert.
        "serviceStartTime": to_date_integer(datetime.fromtimestamp(SERVICE_START_TIME)),  # Datum und Uhrzeit an der das Service gestartet wurde als DateInteger
        "lastRegistrationTime": last_registration_time,  # Datum und Uhrzeit der letzten Service-Registratur
        "params": {},  # zusätzliche nicht weiter definierte Parameter des Plugins
        "htmlServiceStartTime": htmlServiceStart_time,
        "htmlLastRegistrationTime": htmlLastRegistration_time
    }


async def register_plugin_in_setup() -> None:
    logger.info("waiting for registration process!")
    if not PLUGIN_REGISTER_ON_READY:
        logger.info("PLUGIN_REGISTER_ON_READY=false -> keine Registrierung")
        return

    if not LETTO_SETUP_URI:
        logger.warning("letto_setup_uri/LETTO_SETUP_URI ist nicht gesetzt -> Registrierung übersprungen")
        return

    urls = await _wait_until_service_is_ready()
    systeminfo = get_system_info()
    payload = _build_registration_payload(urls, systeminfo)
    register_url = f"{LETTO_SETUP_URI}{SETUP_ENDPOINT_REGISTER}"
    auth = httpx.BasicAuth(LETTO_SETUP_USER, LETTO_SETUP_PASSWORD)

    logger.info("trying to register plugin: %s", register_url)
    async with httpx.AsyncClient(timeout=10.0, auth=auth) as client:
        for attempt in range(1, PLUGIN_REGISTER_RETRIES + 1):
            try:
                response = await client.post(register_url, json=payload)
                if 200 <= response.status_code < 300:
                    logger.info("Plugin erfolgreich beim Setup registriert: %s", register_url)
                    return

                logger.warning(
                    "Registrierung fehlgeschlagen (%s/%s), HTTP %s: %s",
                    attempt,
                    PLUGIN_REGISTER_RETRIES,
                    response.status_code,
                    response.text,
                )
            except Exception as ex:
                logger.warning(
                    "Fehler bei Registrierung (%s/%s): %s: %s",
                    attempt,
                    PLUGIN_REGISTER_RETRIES,
                    type(ex).__name__,
                    ex,
                )

            await asyncio.sleep(PLUGIN_REGISTER_DELAY_SECONDS)

    raise RuntimeError("Plugin konnte nicht beim Setup registriert werden")


async def registration_loop() -> None:
    """
    Wiederholt die Registrierung so lange, bis sie erfolgreich war.
    Fehler werden geloggt, statt unbemerkt im Hintergrund-Task zu verschwinden.
    """
    while True:
        try:
            await register_plugin_in_setup()
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "Registrierung beim Setup fehlgeschlagen - neuer Versuch in %s s",
                PLUGIN_REGISTER_PAUSE_SECONDS,
            )
        await asyncio.sleep(PLUGIN_REGISTER_PAUSE_SECONDS)

# ------------------------------------------
# Zustandsverarbeitung für die Konfiguration
# ------------------------------------------
@dataclass
class PluginConfigurationState:
    configurationID: str                                                         # Konfigurations ID
    typ: str = ""                                                                # Typ des Plugins
    name: str = ""                                                               # Name des Plugins
    config: str = ""                                                             # Configurationsstring des Plugins
    pluginDemo: Optional[PluginDemo] = None                                      # Plugin das gerade bearbeitet wird
    pluginConfigurationInfoDto: Optional[PluginConfigurationInfoDto] = None      # Plugin Configurations-Information
    pluginConfigDto: Optional[PluginConfigDto] = None                            # PluginConfigDto welches aktuell gültig ist
    questionDto: Optional[PluginQuestionDto] = None                              # PluginQuestionDto der Frage welche zu dem Plugin gehört
    timeout: int = 300
    lastAccessTime: int = 0

    def touch(self) -> None:
        self.lastAccessTime = int(time.time())

    def is_expired(self) -> bool:
        if self.timeout <= 0:
            return False
        return (int(time.time()) - self.lastAccessTime) > self.timeout

CONFIG_STATES: Dict[str, PluginConfigurationState] = {}

def build_configuration_info(plugin_demo: PluginDemo, configuration_id: str) -> PluginConfigurationInfoDto:
    """Einzige Stelle, an der die Konfigurations-Information aus den CONF_*-Werten erzeugt wird."""
    return PluginConfigurationInfoDto(
        configurationID=configuration_id,
        configurationMode=plugin_demo.configurationMode,
        useQuestion=CONF_useQuestion,
        useVars=CONF_useVars,
        useCVars=CONF_useCVars,
        useMaximaVars=CONF_useMaximaVars,
        useMVars=CONF_useMVars,
        addDataSet=CONF_addDataSet,
        calcMaxima=CONF_calcMaxima,
        externUrl=CONF_externUrl,
        javaScriptMethode=plugin_demo.CONFIG_JS,
        configurationUrl="",  # URL-Mode ist hier nicht implementiert
    )

def cleanup_configuration_states() -> None:
    expired_ids = [cid for cid, state in CONFIG_STATES.items() if state.is_expired()]
    for cid in expired_ids:
        del CONFIG_STATES[cid]


def get_configuration_state(configuration_id: Optional[str]) -> Optional[PluginConfigurationState]:
    if not configuration_id:
        return None

    cleanup_configuration_states()
    state = CONFIG_STATES.get(configuration_id)
    if not state:
        return None

    if state.is_expired():
        del CONFIG_STATES[configuration_id]
        return None

    state.touch()
    return state

def create_or_update_configuration_state(
    configuration_id: str,
    typ: str = "",
    name: str = "",
    config: str = "",
    plugin_Demo: Optional[PluginDemo] = None,
    question_dto: Optional[PluginQuestionDto] = None,
    timeout: int = 300,
) -> PluginConfigurationState:
    cleanup_configuration_states()

    state = CONFIG_STATES.get(configuration_id)

    if state is None:
        state = PluginConfigurationState(
            configurationID=configuration_id,
            typ=typ or "",
            name=name or "",
            config=config or "",
            pluginDemo = plugin_Demo,
            timeout=timeout,
            lastAccessTime=int(time.time()),
        )
        CONFIG_STATES[configuration_id] = state
    if typ is not None:
        state.typ = typ or state.typ
    if name is not None:
        state.name = name or state.name
    if config is not None:
        state.config = config
    if plugin_Demo is not None:
        state.pluginDemo = plugin_Demo
    if question_dto is not None:
        state.questionDto = question_dto
    if timeout:
        state.timeout = timeout

    if state.pluginConfigDto is None:
        state.pluginConfigDto = PluginConfigDto()

    state.pluginConfigDto.configurationID = configuration_id
    state.pluginConfigDto.typ = state.typ
    state.pluginConfigDto.name = state.name
    state.pluginConfigDto.config = state.config
    state.pluginConfigDto.tagName = state.name or "plugintag"
    # ohne LETTO_PLUGIN_URI_EXTERN relativ (siehe oben)
    state.pluginConfigDto.pluginDtoUri = LETTO_PLUGIN_URI_EXTERN + EXTERN_OPEN + "/reloadplugindto"
    state.pluginConfigDto.pluginDtoToken = ""

    if state.pluginConfigDto.params is None:
        state.pluginConfigDto.params = {}

    state.pluginConfigDto.params["config"] = state.config

    if state.pluginDemo is not None:
        state.pluginConfigDto.params["help"] = state.pluginDemo.get_help()

        state.pluginConfigurationInfoDto = build_configuration_info(state.pluginDemo, configuration_id)

    if state.questionDto is not None:
        state.pluginConfigDto.params["vars"] = (
            state.questionDto.vars.to_java_string()
            if state.questionDto.vars is not None
            else "null"
        )

    state.touch()
    return state


# --------------------------
# FastAPI app
# --------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    registration_task = None
    if PLUGIN_REGISTER_ON_READY:
        registration_task = asyncio.create_task(registration_loop())

    yield

    if registration_task is not None and not registration_task.done():
        registration_task.cancel()


app = FastAPI(
    title="LeTTo Plugin Demo (Python)",
    version=CONF_VERSION,
    lifespan=lifespan,
    # API-Doku unter dem SERVICEPATH, damit sie über den Proxy erreichbar ist
    docs_url=f"{SERVICEPATH}/docs",
    redoc_url=None,  # ReDoc nicht benötigt - Swagger UI reicht
    openapi_url=f"{SERVICEPATH}/openapi.json",
    # Swagger UI: Endpoints innerhalb einer Gruppe alphabetisch nach Pfad (und Methode) sortieren
    swagger_ui_parameters={"operationsSorter": "alpha", "tagsSorter": "alpha"},
)


def reload_plugin_dto(req: LoadPluginRequestDto):
    effective_typ = req.typ or ""
    effective_name = req.name or ""
    effective_config = req.config or ""
    effective_question = req.q

    if req.configurationID:
        state = get_configuration_state(req.configurationID)
        if state is not None:
            effective_typ = state.typ or effective_typ
            effective_name = state.name or effective_name
            # Die im Request mitgeschickte Konfiguration (aktuelle Eingabe im Dialog) hat Vorrang
            if "config" in req.model_fields_set:
                state.config = effective_config
            else:
                effective_config = state.config or effective_config
            effective_question = state.questionDto or effective_question

    pi = create_plugin(effective_typ, effective_name, effective_config)
    if not pi:
        return PluginDto()

    img = pi.get_image_base64("", effective_question)
    tag_name = f"{(effective_question.id if effective_question else 0)}_{effective_name}_{req.nr or 0}"

    return PluginDto(
        tagName=tag_name or "",
        imageUrl="data:image/png;base64," + (img.base64Image or ""),
        width=CONF_width,
        height=CONF_height,
        params={"config": effective_config},
    )

def mount_internal_open(router_prefix: str) -> APIRouter:
    r = APIRouter(prefix=router_prefix)

    @r.get("/pluginlist")
    def plugin_list():
        return list(REGISTERED_PLUGINS.keys())

    @r.get("/generalinfolist", response_model=PluginGeneralInfoList)
    def general_info_list():
        lst = [create_plugin(t, "", "").plugin_general_info(t) for t in REGISTERED_PLUGINS.keys()]
        return PluginGeneralInfoList(pluginInfos=lst)

    @r.post("/generalinfo", response_model=PluginGeneralInfo)
    def general_info(plugintyp: str = Body(..., embed=False)):
        pi = create_plugin(plugintyp, "", "")
        if not pi:
            return PluginGeneralInfo(typ=plugintyp)
        return pi.plugin_general_info(plugintyp)

    @r.post("/gethtml", response_class=PlainTextResponse)
    def get_html(req: PluginRequestDto):
        pi = create_plugin(req.typ or "", req.name or "", req.config or "")
        return "" if not pi else pi.get_html(req.params or "", req.q)

    @r.post("/angabe", response_class=PlainTextResponse)
    def get_angabe(req: PluginRequestDto):
        pi = create_plugin(req.typ or "", req.name or "", req.config or "")
        return "" if not pi else pi.get_angabe()

    @r.post("/generatedatasets", response_model=PluginDatasetListDto)
    def generate_datasets(req: PluginRequestDto):
        return PluginDatasetListDto(datasets=[])

    @r.post("/maxima", response_class=PlainTextResponse)
    def maxima(req: PluginRequestDto):
        return ""

    @r.post("/image", response_model=ImageBase64Dto)
    def image(req: PluginRequestDto):
        pi = create_plugin(req.typ or "", req.name or "", req.config or "")
        return ImageBase64Dto(error="unknown plugin") if not pi else pi.get_image_base64(req.params or "", req.q)

    # Liefert eine öffentliche URL auf das Bild. Der LeTTo-Server ruft diesen Endpoint vor /image auf
    # und verwendet das Base64-Bild nur, wenn hier keine URL geliefert wird.
    @r.post("/imageurl", response_model=ImageUrlDto)
    def image_url(req: PluginRequestDto):
        pi = create_plugin(req.typ or "", req.name or "", req.config or "")
        return ImageUrlDto(imageUrl="", error="unknown plugin") if not pi else pi.get_image_url(req.params or "", req.q)

    @r.post("/imagetemplates")
    def image_templates(req: PluginRequestDto):
        # PluginUhr.getImageTemplates returns Vector<String[]>
        return [["default", "[PIG PluginVomTester \"\"]","Uhrblatt"]]

    @r.post("/parserplugin", response_model=CalcErgebnisDto)
    def parser_plugin(req: PluginParserRequestDto):
        # Java returns null; keep null-ish
        return CalcErgebnisDto(string=None, type="STRING")

    @r.post("/parserplugineinheit", response_class=PlainTextResponse)
    def parser_plugin_einheit(req: PluginEinheitRequestDto):
        return ""

    @r.post("/score", response_model=PluginScoreInfoDto)
    def score(req: PluginScoreRequestDto):
        pi = create_plugin(req.typ or "", req.name or "", req.config or "")
        if not pi:
            return PluginScoreInfoDto()
        return pi.score(req.antwort or "", req.toleranz, req.answerDto, req.grade)

    @r.post("/getvars")
    def get_vars(req: PluginRequestDto):
        # PluginUhr.getVars returns Vector<String> empty
        return []

    @r.post("/modifyangabe", response_class=PlainTextResponse)
    def modify_angabe(req: PluginAngabeRequestDto):
        return req.text

    @r.post("/modifyangabetextkomplett", response_class=PlainTextResponse)
    def modify_angabe_textkomplett(req: PluginAngabeRequestDto):
        return req.text

    @r.post("/updatepluginstringjavascript", response_class=PlainTextResponse)
    def update_pluginstring_javascript(req: PluginUpdateJavascriptRequestDto):
        return req.pluginDef or ""

    @r.post("/loadplugindto", response_model=PluginDto)
    def load_plugin_dto(req: LoadPluginRequestDto):
        pi = create_plugin(req.typ or "", req.name or "", req.config or "")
        if not pi:
            return PluginDto()
        # Mimic Java PluginDto constructor behavior: embed image (base64) as data url
        img = pi.get_image_base64(req.params or "", req.q)
        tag_name = f"{(req.q.id if req.q else 0)}_{req.name}_{req.nr}"
        return PluginDto(tagName=tag_name or "", imageUrl="data:image/png;base64," + (img.base64Image or ""), width=CONF_width, height=CONF_height)

    @r.post("/renderlatex", response_model=PluginRenderDto)
    def render_latex(req: PluginRenderLatexRequestDto):
        # keep empty like BasePlugin default
        return PluginRenderDto()

    @r.post("/renderpluginresult", response_model=PluginRenderDto)
    def render_plugin_result(req: PluginRenderResultRequestDto):
        # BasePlugin default: returns html showing image + input; we provide minimal html.
        pi = create_plugin(req.typ or "", req.name or "", req.config or "")
        if not pi:
            return PluginRenderDto(source="")
        if req.tex:
            return PluginRenderDto(source="")
        html = pi.get_html("", None)
        if req.antwort:
            html += f"<div>Wert:{req.antwort}</div>"
        return PluginRenderDto(source=html)

    # Liefert die Informationen welche notwendig sind um einen Konfigurationsdialog zu starten<br>
    # Ist die configurationID gesetzt wird eine Konfiguration gestartet und damit auch die restlichen Endpoints für die Konfiguration aktiviert.
    # LeTTo/Plugintester muss die configurationID für jeden Konfigurationsdialog eindeutig setzen, sie dient als Zustandsdefinition
    # Die Konfiguration ist NICHT stateless - der Zustand muss über die configurationID beidseitig gespeichert werden.
    # Nach längerer Untätigkeit sollte der Zustand der ConfigurationID wieder entfernt werden (z.B. über die timeout Angabe) damit es nicht zu einem Speicherüberlauf am Plugin-Service kommt<br>
    # Im Zustand müssen typ,name und config gespeichert werden<br>
    # Die Konfiguration kann über die configurationID jederzeit über open-Endpoints mit den restlichen Endpoints abgefragt und verändert werden<br>
    # Die configurationID wird also als Authentifizierung an den Open-Endpoints verwendet.<br>
    @r.post("/configurationinfo", response_model=PluginConfigurationInfoDto)
    def configuration_info(req: PluginConfigurationInfoRequestDto):
        pi = create_plugin(req.typ or "", req.name or "", req.config or "")
        if not pi:
            return PluginConfigurationInfoDto(
                configurationID=req.configurationID or "",
                configurationMode=0,
            )

        cid = req.configurationID or ""
        if cid:
            state = create_or_update_configuration_state(
                configuration_id=cid,
                typ=req.typ or "",
                name=req.name or "",
                config=req.config or "",
                plugin_Demo=pi,
                question_dto=None,
                timeout=req.timeout or 300,
            )
            return state.pluginConfigurationInfoDto

        return build_configuration_info(pi, cid)

    @r.post("/setconfigurationdata", response_model=PluginConfigDto)
    def set_configuration_data(req: PluginSetConfigurationDataRequestDto):
        state = get_configuration_state(req.configurationID)
        if state is None:
            return PluginConfigDto(
                configurationID=req.configurationID or "",
                typ=req.typ or "",
                errorMsg="configurationID unknown or expired",
            )

        updated_state = create_or_update_configuration_state(
            configuration_id=state.configurationID,
            typ=req.typ or state.typ,
            name=state.name,
            config=req.configuration if req.configuration is not None else state.config,
            plugin_Demo=state.pluginDemo,
            question_dto=req.questionDto if req.questionDto is not None else state.questionDto,
            timeout=state.timeout,
        )

        updated_state.pluginConfigDto.pluginDto = load_plugin_dto(
            LoadPluginRequestDto(
                typ=updated_state.typ or "",
                name=updated_state.name or "",
                config=updated_state.config or "",
                q=updated_state.questionDto or None,
                configurationID=updated_state.configurationID,
            )
        )

        return updated_state.pluginConfigDto

    @r.post("/getconfiguration", response_class=PlainTextResponse)
    def get_configuration(req: PluginConfigurationRequestDto):
        state = get_configuration_state(req.configurationID)
        if state is None:
            return ""
        return state.config or ""

    @r.post("/reloadplugindto", response_model=PluginDto)
    def reload_plugin_dto_intern(req: LoadPluginRequestDto):
        return reload_plugin_dto(req)

    return r


# Info endpoints (both internal and external convenience)
@app.get(PING, response_class=PlainTextResponse)
def ping():
    return "pong"


PING_SERVICEPATH: str = f"{SERVICEPATH}{PING}"
@app.get(PING_SERVICEPATH, response_class=PlainTextResponse)
def ping_servicepath() -> str:
    return "pong"


@app.get(PINGOPEN, response_class=PlainTextResponse)
def ping_open():
    return "pong"


@app.get(INFO, response_model=ServiceInfoDTO)
def info():
    return ServiceInfoDTO(
        serviceName=CONF_APPLICATION_NAME,
        version=CONF_VERSION,
        author="LeTTo",
        starttime=datetime.now().isoformat(),
        adminInfoDto=AdminInfoDto(applicationname=CONF_APPLICATION_NAME),
    )


@app.get(INFO_OPEN, response_model=ServiceInfoDTO)
def info_open():
    return info()

@app.get("/version", response_class=PlainTextResponse)
def version():
    return CONF_VERSION


# Statische Hilfeseite des Plugin-Services (resources/index.html), Links darin sind relativ zum SERVICEPATH
@app.get(f"{SERVICEPATH}/", response_class=HTMLResponse, include_in_schema=False)
@app.get(f"{SERVICEPATH}/index.html", response_class=HTMLResponse, include_in_schema=False)
@app.get(f"{SERVICEPATH}/help", response_class=HTMLResponse, include_in_schema=False)
def help_page():
    return read_resource_text("index.html")

# Mount internal open API at /open and (for proxy setups) also under {SERVICEPATH}/open
app.include_router(mount_internal_open(LOCAL_API))
app.include_router(mount_internal_open(f"{SERVICEPATH}/open"))

# External open controller forwards to internal reload/pluginlist etc in Java; we expose the same subset
extern_router = APIRouter(prefix=EXTERN_OPEN)

@extern_router.get("/pluginlist")
def extern_pluginlist():
    return list(REGISTERED_PLUGINS.keys())


@extern_router.get("/generalinfolist", response_model=PluginGeneralInfoList)
def extern_generalinfolist():
    lst = [create_plugin(t, "", "").plugin_general_info(t) for t in REGISTERED_PLUGINS.keys()]
    return PluginGeneralInfoList(pluginInfos=lst)


@extern_router.post("/generalinfo", response_model=PluginGeneralInfo)
def extern_generalinfo(plugintyp: str = Body(..., embed=False)):
    pi = create_plugin(plugintyp, "", "")
    if not pi:
        return PluginGeneralInfo(typ=plugintyp)
    return pi.plugin_general_info(plugintyp)


@extern_router.post("/reloadplugindto", response_model=PluginDto)
def extern_reload(req: LoadPluginRequestDto):
    return reload_plugin_dto(req)

app.include_router(extern_router)


# --------------------------
# OpenAPI: Links zur Referenz-Doku (Endpoints, DTOs, Enums) - die Python-Version implementiert dieselbe API
# --------------------------
DOC_BASE_URL = "https://doc.letto.at/wiki/Plugins/referenz-plugin-java/"
DOC_REST_URL = DOC_BASE_URL + "rest-schnittstelle/"
DOC_DTO_URL = DOC_BASE_URL + "dtos/"
DOC_ENUM_URL = DOC_BASE_URL + "enums/"
# Doku der Python-Version: Aufbau, eigenes Plugin, Unterschiede zur Java-Version
DOC_PYTHON_URL = "https://doc.letto.at/wiki/Plugins/referenz-plugin-python/"

# Pfad-Suffix der Plugin-API -> Doku-Seite des Endpoints (ApiController bzw. ApiExternOpenController)
DOC_API_ENDPOINTS = {
    "/angabe": "getAngabe",
    "/configurationinfo": "configurationInfo",
    "/generalinfo": "pluginGeneralInfo",
    "/generalinfolist": "pluginGeneralInfoList",
    "/generatedatasets": "generateDatasets",
    "/getconfiguration": "getConfiguration",
    "/gethtml": "getHtml",
    "/getvars": "getVars",
    "/image": "getImage",
    "/imageurl": "getImageUrl",
    "/imagetemplates": "getImageTemplates",
    "/loadplugindto": "loadPluginDto",
    "/maxima": "getMaxima",
    "/modifyangabe": "modifyAngabe",
    "/modifyangabetextkomplett": "modifyAngabeTextkomplett",
    "/parserplugin": "parserPlugin",
    "/parserplugineinheit": "parserPluginEinheit",
    "/pluginlist": "pluginList",
    "/reloadplugindto": "reloadPluginDto",
    "/renderlatex": "renderLatex",
    "/renderpluginresult": "renderPluginResult",
    "/score": "score",
    "/setconfigurationdata": "setConfigurationData",
    "/updatepluginstringjavascript": "updatePluginstringJavascript",
}

# Info-Endpoints -> Doku-Seite (InfoController)
DOC_INFO_ENDPOINTS = {
    PING: "InfoController/ping",
    PING_SERVICEPATH: "InfoController/ping",
    PINGOPEN: "InfoController/pingopen",
    INFO: "InfoController/info",
    INFO_OPEN: "InfoController/infoOpen",
    "/version": "InfoController/version",
}

# DTO-Felder, die in Java als Enum typisiert sind (hier als String übertragen) -> Enum-Doku-Seite
DOC_ENUM_FIELDS = {
    ("CalcErgebnisDto", "type"): "CALCERGEBNISTYPE",
    ("CalcParamsDto", "calcmode"): "CALCMODE",
    ("CalcParamsDto", "showpotenz"): "SHOWPOTENZ",
    ("ImageInfoDto", "unit"): "IMAGEUNIT",
    ("PluginGeneralInfo", "inputElement"): "InputElement",
    ("PluginScoreInfoDto", "status"): "Score",
    ("ToleranzDto", "mode"): "TOLERANZMODE",
}

# DTOs, die keine Doku-Seite haben (FastAPI-interne Fehler-Schemas)
DOC_SCHEMAS_WITHOUT_DOC = {"HTTPValidationError", "ValidationError"}


def endpoint_doc_url(path: str) -> Optional[str]:
    if path in DOC_INFO_ENDPOINTS:
        return DOC_REST_URL + DOC_INFO_ENDPOINTS[path] + "/"
    for prefix, controller in ((EXTERN_OPEN, "ApiExternOpenController"),
                               (f"{SERVICEPATH}/open", "ApiController"),
                               (LOCAL_API, "ApiController")):
        if path.startswith(prefix + "/"):
            page = DOC_API_ENDPOINTS.get(path[len(prefix):])
            if page:
                return f"{DOC_REST_URL}{controller}/{page}/"
    return None


def add_doc_links(schema: Dict[str, Any]) -> None:
    schema["info"]["description"] = (
        f"Python-Portierung des [Referenz-Plugins (Java)]({DOC_BASE_URL}). "
        f"Doku der Python-Version: [Referenz-Plugin (Python)]({DOC_PYTHON_URL}) · "
        f"[Unterschiede zur Java-Version]({DOC_PYTHON_URL}rest-schnittstelle/). "
        f"Gemeinsame Schnittstelle: [REST-Schnittstelle]({DOC_REST_URL}) · [DTOs]({DOC_DTO_URL}) · [Enums]({DOC_ENUM_URL})"
    )
    schema["externalDocs"] = {"description": "Referenz-Plugin (Python) – Dokumentation", "url": DOC_PYTHON_URL}
    for path, ops in schema.get("paths", {}).items():
        url = endpoint_doc_url(path)
        if url:
            for op in ops.values():
                op["externalDocs"] = {"description": "Doku zum Endpoint", "url": url}
    for name, dto in schema.get("components", {}).get("schemas", {}).items():
        if name in DOC_SCHEMAS_WITHOUT_DOC:
            continue
        dto["externalDocs"] = {"description": f"Doku zu {name}", "url": f"{DOC_DTO_URL}{name}/"}
        for (dto_name, field), enum in DOC_ENUM_FIELDS.items():
            if dto_name == name and field in dto.get("properties", {}):
                dto["properties"][field]["description"] = f"Enum [{enum}]({DOC_ENUM_URL}{enum}/)"


# --------------------------
# OpenAPI: Pfade und Schemas alphabetisch sortiert (Swagger UI und openapi.json)
# --------------------------
def sorted_openapi() -> Dict[str, Any]:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
    add_doc_links(schema)
    schema["paths"] = {
        path: dict(sorted(ops.items()))
        for path, ops in sorted(schema.get("paths", {}).items())
    }
    components = schema.get("components", {})
    if "schemas" in components:
        components["schemas"] = dict(sorted(components["schemas"].items(), key=lambda kv: kv[0].lower()))
    app.openapi_schema = schema
    return schema

app.openapi = sorted_openapi
