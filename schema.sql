-- Esquema de captacion de prospectos - ChatBot Digital Buho
-- Idempotente: se puede ejecutar varias veces sin efectos secundarios.

CREATE TABLE IF NOT EXISTS leads (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    nombre           text        NOT NULL,
    telefono         text        NOT NULL,

    servicio_codigo  text        NOT NULL,
    servicio_nombre  text        NOT NULL,
    plan_codigo      text        NOT NULL,
    plan_nombre      text        NOT NULL,

    moneda           char(3)     NOT NULL DEFAULT 'PEN',
    monto            numeric(10, 2),
    periodicidad     text        NOT NULL,

    estado           text        NOT NULL DEFAULT 'nuevo',
    notas            text,

    -- Ley 29733 (Peru): consentimiento explicito del titular de los datos.
    consentimiento   boolean     NOT NULL DEFAULT false,

    creado_en        timestamptz NOT NULL DEFAULT now(),
    actualizado_en   timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT leads_nombre_valido   CHECK (char_length(btrim(nombre)) BETWEEN 2 AND 120),
    CONSTRAINT leads_telefono_valido CHECK (telefono ~ '^\+?[0-9]{9,15}$'),
    CONSTRAINT leads_monto_positivo  CHECK (monto IS NULL OR monto >= 0),
    CONSTRAINT leads_periodicidad    CHECK (periodicidad IN ('unico', 'mensual')),
    CONSTRAINT leads_estado          CHECK (estado IN ('nuevo', 'contactado', 'ganado', 'perdido', 'descartado'))
);

-- Un mismo telefono no genera filas repetidas para el mismo plan:
-- el registro se refresca en lugar de duplicarse (ver ON CONFLICT en db.py).
CREATE UNIQUE INDEX IF NOT EXISTS leads_telefono_plan_uniq ON leads (telefono, plan_codigo);

CREATE INDEX IF NOT EXISTS leads_creado_en_idx ON leads (creado_en DESC);
CREATE INDEX IF NOT EXISTS leads_estado_idx    ON leads (estado);

-- actualizado_en se mantiene solo, sin depender de que la aplicacion lo recuerde.
CREATE OR REPLACE FUNCTION leads_touch_actualizado_en()
RETURNS trigger AS $$
BEGIN
    NEW.actualizado_en := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS leads_set_actualizado_en ON leads;
CREATE TRIGGER leads_set_actualizado_en
    BEFORE UPDATE ON leads
    FOR EACH ROW EXECUTE FUNCTION leads_touch_actualizado_en();
