"""ChatBot Digital Buho - captacion de prospectos.

Persistencia en PostgreSQL (Neon). La conversacion y los precios viven en
catalogo.py; la validacion en validacion.py; el acceso a datos en db.py.
"""

from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

import db
import exportar
from catalogo import SERVICIOS, Servicio
from conversacion import Conversacion
from validacion import ErrorValidacion, normalizar_nombre, normalizar_telefono

RAIZ = Path(__file__).resolve().parent

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
    handlers=[logging.FileHandler(RAIZ / "chatbot.log", encoding="utf-8"), logging.StreamHandler()],
)
log = logging.getLogger("chatbot")

AVISO_PRIVACIDAD = (
    "Autorizo a Digital Buho a almacenar mi nombre y telefono con la finalidad "
    "de ser contactado por un asesor comercial (Ley 29733)."
)


class ChatBotApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.conv: Conversacion | None = None

        # Las escrituras a Neon tardan ~200-400 ms. Ejecutarlas en el hilo de Tk
        # congelaria la ventana, asi que van a un hilo y regresan por esta cola.
        self._resultados: queue.Queue = queue.Queue()

        self._construir_ui()
        self.root.after(100, self._drenar_resultados)
        self.root.after(300, self._revisar_estado_inicial)

    # ------------------------------------------------------------------ UI --

    def _construir_ui(self) -> None:
        self.root.title("ChatBot Digital Buho")
        self.root.geometry("960x760")
        self.root.minsize(820, 640)
        self.root.configure(bg="#EAF4FF")
        # Se elimino attributes("-topmost", True): forzaba la ventana por encima
        # de todo el escritorio de forma permanente.
        self.root.protocol("WM_DELETE_WINDOW", self._al_cerrar)

        tk.Label(self.root, text="CHATBOT DIGITAL BUHO", font=("Segoe UI", 18, "bold"), bg="#EAF4FF").pack(pady=(12, 6))

        datos = tk.Frame(self.root, bg="#EAF4FF")
        datos.pack()

        tk.Label(datos, text="Nombre:", font=("Segoe UI", 9, "bold"), bg="#EAF4FF").grid(row=0, column=0, padx=2)
        self.nombre_entry = tk.Entry(datos, width=24, font=("Segoe UI", 10))
        self.nombre_entry.grid(row=0, column=1, padx=5)

        tk.Label(datos, text="Telefono:", font=("Segoe UI", 9, "bold"), bg="#EAF4FF").grid(row=0, column=2, padx=2)
        self.telefono_entry = tk.Entry(datos, width=24, font=("Segoe UI", 10))
        self.telefono_entry.grid(row=0, column=3, padx=5)

        self.btn_validar = tk.Button(datos, text="Ingresar al Chat", command=self._ingresar,
                                     bg="#007BFF", fg="white", font=("Segoe UI", 9, "bold"))
        self.btn_validar.grid(row=0, column=4, padx=10)

        # Consentimiento explicito: el original recolectaba datos personales sin pedirlo.
        self.consentimiento = tk.BooleanVar(value=False)
        marco_aviso = tk.Frame(self.root, bg="#EAF4FF")
        marco_aviso.pack(pady=(6, 0), padx=30, fill="x")
        self.chk_consent = tk.Checkbutton(
            marco_aviso, variable=self.consentimiento, text=AVISO_PRIVACIDAD,
            bg="#EAF4FF", wraplength=820, justify="left", font=("Segoe UI", 8), anchor="w",
        )
        self.chk_consent.pack(fill="x")

        self.chat = scrolledtext.ScrolledText(self.root, height=19, state="disabled",
                                              font=("Segoe UI", 10), wrap="word")
        self.chat.pack(pady=10, padx=20, fill="both", expand=True)
        self._decir("Bot", "Ingrese su nombre y telefono, acepte el aviso de privacidad "
                           "y presione 'Ingresar al Chat' para comenzar.")

        fila_chat = tk.Frame(self.root, bg="#EAF4FF")
        fila_chat.pack(fill="x", padx=20)
        self.entrada = tk.Entry(fila_chat, font=("Segoe UI", 11), state="disabled")
        self.entrada.pack(side="left", fill="x", expand=True, padx=(0, 6), ipady=3)
        self.entrada.bind("<Return>", lambda _e: self._enviar())
        self.btn_enviar = tk.Button(fila_chat, text="Enviar", command=self._enviar, width=14,
                                    bg="#28A745", fg="white", font=("Segoe UI", 9, "bold"), state="disabled")
        self.btn_enviar.pack(side="left")

        self.frame_servicios = tk.Frame(self.root, bg="#EAF4FF")
        self.frame_servicios.pack(pady=14)
        for i, servicio in enumerate(SERVICIOS.values()):
            tk.Button(self.frame_servicios, text=servicio.nombre, width=18, state="disabled",
                      font=("Segoe UI", 9), command=lambda s=servicio: self._elegir_servicio(s)
                      ).grid(row=0, column=i, padx=5)

        acciones = tk.Frame(self.root, bg="#EAF4FF")
        acciones.pack(pady=(0, 8))
        tk.Button(acciones, text="Exportar a Excel", command=self._exportar,
                  bg="#FD7E14", fg="white", font=("Segoe UI", 10, "bold"), width=22).grid(row=0, column=0, padx=6)
        tk.Button(acciones, text="Ver Prospectos", command=self._ver_leads,
                  bg="#17A2B8", fg="white", font=("Segoe UI", 10, "bold"), width=22).grid(row=0, column=1, padx=6)

        self.estado_var = tk.StringVar(value="Conectando a la base de datos...")
        tk.Label(self.root, textvariable=self.estado_var, anchor="w", bg="#D6E6F5",
                 font=("Segoe UI", 8), relief="sunken").pack(side="bottom", fill="x")

    def _decir(self, remitente: str, mensaje: str) -> None:
        self.chat.config(state="normal")
        self.chat.insert(tk.END, f"{remitente}: {mensaje}\n\n")
        self.chat.config(state="disabled")
        self.chat.see(tk.END)

    # ------------------------------------------------- trabajo en segundo plano --

    def _en_hilo(self, fn, on_ok, on_error) -> None:
        def worker():
            try:
                self._resultados.put((on_ok, fn()))
            except Exception as e:  # noqa: BLE001 - se reporta al usuario
                log.exception("Fallo en tarea de fondo")
                self._resultados.put((on_error, e))

        threading.Thread(target=worker, daemon=True).start()

    def _drenar_resultados(self) -> None:
        try:
            while True:
                callback, valor = self._resultados.get_nowait()
                callback(valor)
        except queue.Empty:
            pass
        self.root.after(100, self._drenar_resultados)

    def _revisar_estado_inicial(self) -> None:
        def tarea():
            db.inicializar_esquema()
            pendientes = db.hay_pendientes()
            enviados = 0
            if pendientes:
                enviados, _ = db.reintentar_pendientes()
            return db.contar_leads(), enviados

        def ok(res):
            total, reenviados = res
            extra = f" | {reenviados} pendiente(s) sincronizado(s)" if reenviados else ""
            self.estado_var.set(f"Conectado a Neon PostgreSQL | {total} prospecto(s) registrado(s){extra}")

        def error(e):
            self.estado_var.set(f"SIN CONEXION a la base de datos: {type(e).__name__}. Los prospectos se guardaran localmente.")

        self._en_hilo(tarea, ok, error)

    # ------------------------------------------------------------ conversacion --

    def _ingresar(self) -> None:
        try:
            nombre = normalizar_nombre(self.nombre_entry.get())
            telefono = normalizar_telefono(self.telefono_entry.get())
        except ErrorValidacion as e:
            messagebox.showwarning("Datos incompletos", str(e))
            return

        if not self.consentimiento.get():
            messagebox.showwarning(
                "Consentimiento requerido",
                "Debe aceptar el aviso de privacidad para que podamos registrar sus datos.",
            )
            return

        # El guion de la conversacion se comparte con la version web (conversacion.py).
        self.conv = Conversacion(nombre, telefono, self.consentimiento.get())

        for widget in (self.nombre_entry, self.telefono_entry, self.btn_validar, self.chk_consent):
            widget.config(state="disabled")
        self.entrada.config(state="normal")
        self.btn_enviar.config(state="normal")
        for boton in self.frame_servicios.winfo_children():
            boton.config(state="normal")

        self._decir("Bot", self.conv.saludo)
        self.entrada.focus_set()

    def _elegir_servicio(self, servicio: Servicio) -> None:
        if self.conv is None:
            return
        self._procesar(self.conv.elegir_servicio(servicio.codigo))

    def _enviar(self) -> None:
        if self.entrada["state"] == "disabled" or self.conv is None:
            return
        mensaje = self.entrada.get().strip()
        if not mensaje:
            return
        self.entrada.delete(0, tk.END)
        self._decir("Cliente", mensaje)
        self._procesar(self.conv.responder(mensaje))

    def _procesar(self, respuesta) -> None:
        self._decir("Bot", respuesta.texto)
        if respuesta.lead is not None:
            self._guardar_lead(respuesta.lead)

    def _guardar_lead(self, lead: db.Lead) -> None:
        def ok(res):
            lead_id, es_nuevo = res
            verbo = "registrado" if es_nuevo else "actualizado"
            self.estado_var.set(f"Prospecto {verbo} en Neon (id {lead_id}): {lead.plan_nombre}")

        def error(_e):
            # Un fallo de red no puede costar un prospecto ni dejar mudo al bot.
            db.encolar_pendiente(lead)
            self.estado_var.set(f"Sin conexion: prospecto guardado localmente ({db.hay_pendientes()} en cola).")

        self._en_hilo(lambda: db.registrar_lead(lead), ok, error)

    # ----------------------------------------------------------------- acciones --

    def _exportar(self) -> None:
        destino = filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            initialfile=exportar.nombre_por_defecto(),
            filetypes=[("Libro de Excel", "*.xlsx")],
            title="Guardar prospectos como",
        )
        if not destino:
            return

        def ok(ruta):
            self.estado_var.set(f"Exportado a {ruta}")
            messagebox.showinfo("Exportacion completa", f"Archivo generado:\n{ruta}")

        def error(e):
            messagebox.showerror("Error al exportar", f"No se pudo generar el archivo.\n\n{e}")

        self._en_hilo(lambda: exportar.exportar_leads(db.listar_leads(), destino), ok, error)

    def _ver_leads(self) -> None:
        def ok(filas):
            self._mostrar_tabla(filas)

        def error(e):
            messagebox.showerror("Error", f"No se pudieron leer los prospectos.\n\n{e}")

        self._en_hilo(db.listar_leads, ok, error)

    def _mostrar_tabla(self, filas: list[tuple]) -> None:
        ventana = tk.Toplevel(self.root)
        ventana.title(f"Prospectos registrados ({len(filas)})")
        ventana.geometry("1000x460")

        columnas = ("ID", "Fecha", "Nombre", "Telefono", "Servicio", "Plan", "Monto", "Periodo", "Estado")
        anchos = (50, 140, 180, 110, 130, 160, 80, 80, 90)

        contenedor = tk.Frame(ventana)
        contenedor.pack(fill="both", expand=True, padx=10, pady=10)

        tabla = ttk.Treeview(contenedor, columns=columnas, show="headings")
        for col, ancho in zip(columnas, anchos):
            tabla.heading(col, text=col)
            tabla.column(col, width=ancho, anchor="center" if col in ("ID", "Monto", "Estado") else "w")

        # El original no tenia scrollbar: con mas de ~15 filas eran inalcanzables.
        vsb = ttk.Scrollbar(contenedor, orient="vertical", command=tabla.yview)
        hsb = ttk.Scrollbar(contenedor, orient="horizontal", command=tabla.xview)
        tabla.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tabla.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        contenedor.rowconfigure(0, weight=1)
        contenedor.columnconfigure(0, weight=1)

        for fila in filas:
            id_, creado, nombre, tel, servicio, plan, monto, periodo, estado = fila
            tabla.insert("", tk.END, values=(
                id_, creado.strftime("%d/%m/%Y %H:%M"), nombre, tel, servicio, plan,
                f"{monto:,.2f}" if monto is not None else "-", periodo, estado,
            ))

    def _al_cerrar(self) -> None:
        log.info("Cerrando aplicacion")
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    ChatBotApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
