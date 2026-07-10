"""ChatBot Digital Buho - version web.

Reutiliza catalogo.py, validacion.py, conversacion.py y db.py sin cambios.
La app de escritorio y esta comparten el mismo guion comercial.

Ejecutar en local:
    uvicorn web.app:app --reload --port 8000
"""

from __future__ import annotations

import io
import logging
import os
import secrets
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, URLSafeSerializer
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import exportar  # noqa: E402
from catalogo import SERVICIOS  # noqa: E402
from conversacion import Conversacion  # noqa: E402
from validacion import ErrorValidacion, normalizar_nombre, normalizar_telefono  # noqa: E402

log = logging.getLogger("web")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s | %(message)s")

AQUI = Path(__file__).resolve().parent

# SESSION_SECRET debe fijarse en produccion; si no, las sesiones se invalidan
# en cada reinicio (molesto, pero nunca inseguro).
SECRETO = os.getenv("SESSION_SECRET") or secrets.token_urlsafe(32)
CLAVE_ADMIN = os.getenv("ADMIN_PASSWORD", "").strip()
USUARIO_ADMIN = os.getenv("ADMIN_USER", "admin").strip()

serializador = URLSafeSerializer(SECRETO, salt="conversacion")
COOKIE = "buho_sesion"


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    try:
        db.inicializar_esquema()
        enviados, _restantes = db.reintentar_pendientes()
        if enviados:
            log.info("Sincronizados %d prospecto(s) pendientes", enviados)
    except Exception:
        # Arrancar igual: la cola local recoge los prospectos hasta que vuelva la base.
        log.exception("La base de datos no respondio al arrancar")
    if not CLAVE_ADMIN:
        log.warning("ADMIN_PASSWORD no definido: /admin devolvera 503")
    yield


app = FastAPI(title="ChatBot Digital Buho", docs_url=None, redoc_url=None, lifespan=ciclo_de_vida)


# --------------------------------------------------------------- rate limit --

_peticiones: dict[str, list[float]] = {}
_candado = threading.Lock()
_ultima_purga = 0.0
LIMITE, VENTANA_S = 40, 60


def _ip_cliente(request: Request) -> str:
    # request.client puede ser None (por ejemplo con TestClient o tras un proxy raro).
    reenviada = request.headers.get("x-forwarded-for", "")
    if reenviada:
        return reenviada.split(",")[0].strip()
    return request.client.host if request.client else "desconocida"


def limitar(request: Request) -> None:
    """Evita que un bot inunde la tabla de prospectos desde una sola IP.

    En memoria y por proceso: suficiente para un despliegue de un worker.
    Con varias instancias haria falta Redis.
    """
    global _ultima_purga
    ip = _ip_cliente(request)
    ahora = time.time()

    # Los endpoints corren en el threadpool de FastAPI (son `def`, no `async def`),
    # asi que varios hilos tocan este diccionario a la vez.
    with _candado:
        # Sin esta purga, cada IP vista queda en memoria para siempre.
        if ahora - _ultima_purga > VENTANA_S:
            for otra in [k for k, v in _peticiones.items() if not v or ahora - v[-1] > VENTANA_S]:
                del _peticiones[otra]
            _ultima_purga = ahora

        recientes = [t for t in _peticiones.get(ip, ()) if ahora - t < VENTANA_S]
        if len(recientes) >= LIMITE:
            _peticiones[ip] = recientes
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Demasiadas peticiones. Espere un momento.")
        recientes.append(ahora)
        _peticiones[ip] = recientes


# ------------------------------------------------------------------ sesiones --

def leer_sesion(request: Request) -> Conversacion | None:
    crudo = request.cookies.get(COOKIE)
    if not crudo:
        return None
    try:
        return Conversacion.restaurar(serializador.loads(crudo))
    except (BadSignature, KeyError, TypeError):
        return None


def escribir_sesion(response: Response, conv: Conversacion) -> None:
    response.set_cookie(
        COOKIE,
        serializador.dumps(conv.estado()),
        httponly=True,
        samesite="lax",
        secure=os.getenv("COOKIE_SECURE", "1") == "1",
        max_age=60 * 60 * 4,
    )


def guardar_lead(lead: db.Lead) -> None:
    """Un fallo de la base no puede costar un prospecto ni romper la respuesta."""
    try:
        db.registrar_lead(lead)
    except Exception:
        log.exception("Fallo al registrar lead; se encola localmente")
        db.encolar_pendiente(lead)


# ------------------------------------------------------------------- modelos --

class Ingreso(BaseModel):
    nombre: str = Field(max_length=200)
    telefono: str = Field(max_length=40)
    consentimiento: bool


class Mensaje(BaseModel):
    texto: str = Field(max_length=500)


class Servicio(BaseModel):
    codigo: str = Field(max_length=50)


# --------------------------------------------------------------------- rutas --

@app.get("/health")
def health():
    return {"ok": True}


@app.get("/api/servicios")
def servicios():
    return [{"codigo": s.codigo, "nombre": s.nombre} for s in SERVICIOS.values()]


@app.post("/api/ingresar", dependencies=[Depends(limitar)])
def ingresar(datos: Ingreso):
    try:
        nombre = normalizar_nombre(datos.nombre)
        telefono = normalizar_telefono(datos.telefono)
    except ErrorValidacion as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))

    if not datos.consentimiento:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Debe aceptar el aviso de privacidad para continuar.")

    conv = Conversacion(nombre, telefono, True)
    respuesta = JSONResponse({"bot": conv.saludo})
    escribir_sesion(respuesta, conv)
    return respuesta


@app.post("/api/servicio", dependencies=[Depends(limitar)])
def elegir_servicio(datos: Servicio, request: Request):
    conv = leer_sesion(request)
    if conv is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sesion expirada. Recargue la pagina.")

    r = conv.elegir_servicio(datos.codigo)
    respuesta = JSONResponse({"bot": r.texto})
    escribir_sesion(respuesta, conv)
    return respuesta


@app.post("/api/mensaje", dependencies=[Depends(limitar)])
def mensaje(datos: Mensaje, request: Request):
    conv = leer_sesion(request)
    if conv is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sesion expirada. Recargue la pagina.")

    r = conv.responder(datos.texto)
    if r.lead is not None:
        guardar_lead(r.lead)

    respuesta = JSONResponse({"bot": r.texto, "finalizado": r.finalizado})
    escribir_sesion(respuesta, conv)
    return respuesta


# -------------------------------------------------------------------- admin --

seguridad = HTTPBasic(auto_error=False)


def solo_admin(credenciales: HTTPBasicCredentials | None = Depends(seguridad)) -> str:
    """Sin ADMIN_PASSWORD el panel queda cerrado.

    Un descuido de configuracion no debe dejar la base de prospectos abierta
    en internet; preferimos un 503 antes que un panel publico.
    """
    if not CLAVE_ADMIN:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Panel deshabilitado: falta definir ADMIN_PASSWORD.")
    if credenciales is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Autenticacion requerida",
                            headers={"WWW-Authenticate": "Basic"})

    usuario_ok = secrets.compare_digest(credenciales.username, USUARIO_ADMIN)
    clave_ok = secrets.compare_digest(credenciales.password, CLAVE_ADMIN)
    if not (usuario_ok and clave_ok):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciales invalidas",
                            headers={"WWW-Authenticate": "Basic"})
    return credenciales.username


@app.get("/admin", response_class=HTMLResponse)
def admin(_: str = Depends(solo_admin)):
    filas = db.listar_leads()
    celdas = "".join(
        "<tr>" + "".join(
            f"<td>{_escapar(c)}</td>" for c in (
                f[0], f[1].strftime("%d/%m/%Y %H:%M"), f[2], f[3], f[4], f[5],
                f"S/{f[6]:,.2f}" if f[6] is not None else "-", f[7], f[8],
            )
        ) + "</tr>"
        for f in filas
    )
    pendientes = db.hay_pendientes()
    aviso = f"<p class='aviso'>{pendientes} prospecto(s) en cola local sin sincronizar.</p>" if pendientes else ""
    return f"""<!doctype html><meta charset="utf-8"><title>Prospectos</title>
<style>
 body{{font-family:system-ui,sans-serif;margin:2rem;background:#f6f9fc}}
 h1{{color:#1f4e78}} .aviso{{background:#fff3cd;padding:.6rem;border-radius:6px}}
 table{{border-collapse:collapse;width:100%;background:#fff;box-shadow:0 1px 4px #0002}}
 th{{background:#1f4e78;color:#fff;padding:.6rem;text-align:left;position:sticky;top:0}}
 td{{padding:.5rem;border-bottom:1px solid #eee}} tr:hover td{{background:#eef5fb}}
 a.btn{{display:inline-block;margin:1rem 0;padding:.6rem 1rem;background:#fd7e14;color:#fff;
        text-decoration:none;border-radius:6px;font-weight:600}}
</style>
<h1>Prospectos registrados ({len(filas)})</h1>{aviso}
<a class="btn" href="/admin/export.xlsx">Descargar Excel</a>
<table><tr><th>ID<th>Fecha<th>Nombre<th>Telefono<th>Servicio<th>Plan<th>Monto<th>Periodo<th>Estado</tr>
{celdas}</table>"""


@app.get("/admin/export.xlsx")
def admin_export(_: str = Depends(solo_admin)):
    # En memoria: un temporal de nombre fijo hace que dos exportaciones
    # simultaneas se pisen el archivo entre si.
    datos = exportar.exportar_bytes(db.listar_leads())
    return StreamingResponse(
        io.BytesIO(datos),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{exportar.nombre_por_defecto()}"'},
    )


def _escapar(v: object) -> str:
    """Los nombres los escribe el cliente: nunca se interpolan crudos en HTML."""
    from html import escape
    return escape(str(v))


# El montaje va al final: las rutas declaradas arriba tienen prioridad sobre "/".
app.mount("/", StaticFiles(directory=AQUI / "static", html=True), name="static")
