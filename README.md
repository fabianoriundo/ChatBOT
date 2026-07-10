# ChatBot Digital Búho

Captación de prospectos con persistencia en PostgreSQL (Neon).
Dos interfaces sobre la **misma** lógica: escritorio (Tkinter) y web (FastAPI).

## Puesta en marcha

```bash
cp .env.example .env        # coloque su cadena de conexión de Neon

# Escritorio
pip install -r requirements.txt
python chat_bot.py          # el esquema se crea solo en el primer arranque

# Web
pip install -r requirements-web.txt
uvicorn web.app:app --reload --port 8000
```

Para las pruebas:

```bash
pip install -r requirements-dev.txt
python -m pytest test_validacion.py -v
```

## Variables de entorno

| Variable | Obligatoria | Para qué |
|---|---|---|
| `DATABASE_URL` | sí | Cadena de conexión de Neon |
| `ADMIN_PASSWORD` | sí (web) | Sin ella, `/admin` responde 503 en vez de quedar abierto |
| `ADMIN_USER` | no | Usuario del panel (por defecto `admin`) |
| `SESSION_SECRET` | sí (web) | Firma las cookies de sesión |
| `COOKIE_SECURE` | no | `0` solo para pruebas locales sin HTTPS |

## Estructura

| Archivo | Responsabilidad |
|---|---|
| `catalogo.py` | Servicios, planes y **precios** (única fuente de verdad) |
| `conversacion.py` | Máquina de estados del guion, sin interfaz |
| `validacion.py` | Normalización de nombre/teléfono, detección de sí/no, saneo de Excel |
| `db.py` | Acceso a PostgreSQL, deduplicación y cola de respaldo |
| `exportar.py` | Generación del `.xlsx` |
| `schema.sql` | Definición de la tabla `leads` (idempotente) |
| `chat_bot.py` | Interfaz de escritorio (Tkinter) |
| `web/app.py` | Interfaz web (FastAPI) + panel `/admin` |

Para cambiar una tarifa se edita **solo** `catalogo.py`. Los menús y las
cotizaciones se generan a partir de él, en ambas interfaces.

## Despliegue

`render.yaml` está listo para [Render](https://render.com), plan gratuito:

1. En Render: *New → Blueprint* y apunte a este repositorio.
2. Cargue `DATABASE_URL` y `ADMIN_PASSWORD` cuando se lo pida.
   `SESSION_SECRET` se genera solo.

La versión de Python se fija en `.python-version`. No use `PYTHON_VERSION`:
exige el número de parche exacto y el build falla si esa compilación no está
disponible.

Para compartir en minutos sin desplegar, un túnel temporal a su máquina:

```bash
uvicorn web.app:app --port 8000
cloudflared tunnel --url http://localhost:8000
```

### Por qué no Vercel

Esta aplicación necesita un proceso que viva entre peticiones. En un entorno
serverless se rompen tres cosas:

- La cola de respaldo (`leads_pendientes.jsonl`) no puede escribirse: el
  sistema de archivos es de solo lectura salvo `/tmp`, que además es efímero
  y no se comparte entre instancias. Se perderían prospectos en silencio.
- `inicializar_esquema()` correría en cada arranque en frío, ejecutando DDL
  contra la base decenas de veces al día.
- El limitador de peticiones vive en memoria y dejaría de limitar.

`Dockerfile` y `Procfile` sirven para Fly.io o Railway, que sí ejecutan
procesos persistentes.

## Decisiones de diseño

**Los prospectos no se pierden.** Si Neon no responde, el lead se encola en
`leads_pendientes.jsonl` y se reintenta en el siguiente arranque. La versión
anterior dejaba que la excepción subiera, con lo que el bot enmudecía y el
prospecto desaparecía sin dejar rastro.

**Las escrituras no congelan la ventana.** Van en un hilo aparte y el
resultado regresa al hilo de Tk por una cola.

**Deduplicación.** Un mismo teléfono consultando el mismo plan actualiza su
fila (`ON CONFLICT`) en lugar de crear una nueva.

**Validación en dos capas.** `validacion.py` da mensajes útiles al cliente;
los `CHECK` de `schema.sql` son la última línea de defensa aunque otro programa
escriba en la tabla.

## Pendientes antes de producción

- [ ] **Rotar la contraseña de Neon.** La credencial original fue compartida en
      texto plano y debe considerarse comprometida.
- [ ] **Arreglar el repositorio Git.** Su raíz es `C:/Users/USUARIO` (toda la
      carpeta de usuario), sin `.gitignore`. Un `git add -A` publicaría `.ssh/`.
- [ ] Aviso de privacidad y política de retención formales (Ley 29733). La
      casilla de consentimiento se registra en `leads.consentimiento`, pero
      falta el texto legal revisado y un procedimiento de baja de datos.
- [ ] Restringir el acceso: hoy cualquiera que abra la app puede exportar toda
      la base de prospectos. No hay autenticación de personal.
