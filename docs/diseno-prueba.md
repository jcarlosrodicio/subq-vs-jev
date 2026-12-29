# Diseño de la prueba: SubQ Snap vs Jev

Documento de trabajo. Se congela antes de la ejecución completa; si algo cambia después del piloto, se anota aquí con el motivo.

## Qué queremos responder

1. **¿Importa el contexto largo?** SubQ admite unos 384K tokens; Jev rechaza a partir de unos 32.7K (`max_tokens_exceeded`, medido el 2026-10-10). ¿Mantiene SubQ el acierto al crecer el contexto? ¿Y basta con trocear el texto para Jev?
2. **¿Quién acierta más en igualdad de condiciones?** Hasta 30K, los dos reciben exactamente el mismo payload.
3. **¿Son de fiar sus probabilidades?** Los dos venden "confianza calibrada": cuando dicen 0.8, ¿aciertan el 80 % de las veces?
4. **¿Son robustos?** ¿Cambian de respuesta si se barajan las opciones, se reformula la pregunta o se niega?

## Los datos: el registro de una tienda inventada

Una tienda online ficticia, **Kettle & Co.**, genera un registro de eventos en texto plano, en inglés, con semilla fija. Una línea por evento:

```
2026-03-04 10:12  ORDER_PLACED    order=#48213 customer=C-0412 warehouse=Leeds total=€84.20
2026-03-05 08:40  SHIPPED         order=#48213 warehouse=Leeds
2026-03-19 17:02  RETURNED        order=#48213 reason=damaged
2026-03-21 09:15  REFUND          order=#48213 amount=€84.20
2026-04-02 11:30  ACCOUNT_CLOSED  customer=C-0412
2026-04-03 12:00  TICKET          customer=C-0412 severity=critical topic=billing
```

Son datos inventados de principio a fin: ningún modelo los ha visto al entrenar, y la respuesta correcta la calcula el código que genera el registro.

## Las preguntas (prueba A)

Seis familias, de menos a más difícil. Cada registro lleva 2 preguntas de cada familia (12 en total), enviadas en una sola llamada. Las dos APIs evalúan cada pregunta por separado.

| Id | Familia | Tipo | Ejemplo | Qué exige |
|---|---|---|---|---|
| L1 | Buscar | noul | Was order #48213 returned? | Encontrar una línea |
| L2 | Buscar | choice (5 almacenes) | Which warehouse shipped order #48213? | Encontrar una línea y leer un campo |
| X1 | Cruzar | noul | Did customer C-0412 place an order after closing their account? | Relacionar dos eventos alejados |
| X2 | Cruzar | noul | Was order #48213 refunded a different amount than was paid? | Comparar números en dos líneas |
| A1 | Agregar | choice (5 almacenes) | Which warehouse had the most returns? | Contar en todo el registro (el ganador saca al menos un 50 % de ventaja al segundo) |
| A2 | Agregar | score (None / One / Two or three / Four or more) | How many critical tickets did customer C-0412 open? | Contar y ordenar en una escala |

Reglas de generación:
- Las preguntas de sí o no salen al 50 % sí y al 50 % no.
- En L1, L2, X1 y X2, la línea clave se coloca al 10 %, al 50 % o al 90 % del registro, para detectar si el modelo pierde lo que está en el medio.
- Los textos de las preguntas son neutros y no se ajustan para ninguno de los dos modelos.

**Longitudes:** 2K, 8K, 16K, 30K (los dos modelos), y 64K, 128K, 256K y 360K (solo SubQ).
**Volumen:** 10 registros por longitud, 120 preguntas por longitud y modelo. En total, unas 960 respuestas de SubQ y 480 de Jev.

### Jev troceado (contexto largo sin ventana larga)

A partir de 64K, el registro se parte en trozos de 30K y se le pregunta a Jev por cada trozo:
- **L1 y X2:** se toma el máximo, porque basta con que un trozo diga "sí".
- **L2:** se toma la respuesta del trozo con más confianza.
- **X1, A1 y A2:** no se pueden combinar bien, porque la información queda repartida entre trozos. Se ejecuta igual y se marca como "estructuralmente en desventaja".

Esto responde a la pregunta que se hará todo el mundo: *¿para qué quiero 384K si puedo trocear?*

## Robustez (prueba C)

Con registros de 8K (entran los dos modelos), los mismos 10 registros:

| Id | Prueba | Métrica |
|---|---|---|
| C1 | Barajar el orden de las opciones (3 permutaciones) en L2 y A1 | % de respuestas que cambian |
| C2 | Reformular la instrucción (3 redacciones) en las preguntas de sí o no | % que cruzan 0.5 y dispersión de la probabilidad |
| C3 | Negación: "Was X returned?" frente a "Was X NOT returned?" | \|p + p_neg − 1\| (0 = coherente) |
| C4 | Repetir la misma petición 3 veces | ¿Respuesta idéntica? (determinismo) |

## Métricas

- **Acierto:** sí o no con umbral 0.5, la opción más probable en choice, el nivel exacto en score (más el error medio en niveles). Con intervalo de confianza del 95 %.
- **Calibración:** Brier score, ECE y diagrama de fiabilidad.
- **Cobertura:** % de preguntas que el modelo puede contestar (límite de contexto).
- **Latencia:** p50 y p95 por longitud.
- **Coste:** por cada 1.000 decisiones, a partir de los tokens que devuelve cada API y el precio público.

## Reglas de juego limpio

- El payload es idéntico, byte a byte, para los dos modelos. Se guarda la versión exacta que devuelve cada API (`jev-1.13.0`, `subq-snap-preview`) y la fecha.
- Las peticiones van una a una, desde la misma máquina y la misma red, **alternando qué modelo va primero**.
- Los errores (429, 5xx) se reintentan como máximo 3 veces con espera creciente. Los fallos definitivos se publican, no se esconden.
- Todo va al repo: el generador, el ejecutor, las respuestas en bruto (JSONL) y los resultados. Se reproduce con un solo comando.
- **Piloto primero:** 1 registro por longitud, solo para comprobar que las respuestas correctas lo son y que la prueba no es ni trivial ni imposible. Después se congela este documento y se lanza la prueba completa.
- Aviso en la web: acceso gratuito de SubQ durante la preview; sin relación con ninguna de las dos empresas; sin logos.

## Riesgos y decisiones abiertas

- **Precio de salida de Jev:** devuelve tokens de salida (21 en la prueba) pero no he encontrado su precio publicado. SubQ no cobra la salida.
- **Latencias:** se miden desde España. Se publican como medidas por mí, no como absolutas.
- **SubQ es una preview:** el modelo puede cambiar. Los resultados llevan fecha.

## Cambios tras el piloto (2026-10-10) — diseño congelado

- **Calibración de tokens:** los registros ocupan unos 1.72 caracteres por token, no 2.9. Con la estimación inicial, el registro de "30K" medía 48K y Jev lo rechazaba; el de "360K" medía unos 610K y SubQ respondía `internal_error` en lugar de un error de límite. Se fija `CHARS_PER_TOKEN = 1.70`; ahora "30K" son 28.8K tokens y "360K" son 335K.
- **Motivos de devolución sin espacios** (`wrong-size`), porque rompían el formato `clave=valor`. Lo detectó la prueba de verdad.
- **Dificultad:** hasta 16K los dos modelos aciertan casi todo. No se endurece la prueba después de ver los resultados, para no ajustarla a favor o en contra de ninguno. Las diferencias aparecen al crecer el contexto.

## Segunda ejecución (2026-10-13), tras el anuncio de SubQ

- **20 registros por tamaño** en lugar de 10, para que la métrica de automatización con un 5 % de error sea menos ruidosa. Los registros 0-9 son idénticos a los de la primera ejecución.
- **SubQ admite como mucho 16 preguntas por petición** (el 10 de octubre aceptaba 36). Las 36 preguntas de robustez se envían en tres llamadas de 12 a los dos modelos. Las 40 llamadas rechazadas con el formato antiguo están en `results/run-2026-10-13/robust-36-questions-rejected.jsonl`.
- **Precio de SubQ:** 0.05 $ por millón de tokens de entrada (antes 0.09 $).
- La ejecución del 10 de octubre se conserva en `results/run-2026-10-10/`. Con las mismas peticiones, SubQ dio respuestas distintas (solo el 11 % idénticas byte a byte) y bajó su acierto hasta 30K del 96.7 % al 94.4 %. Jev no cambió.
- El ejecutor guarda por cada intento un `X-Request-ID` propio, la hora exacta de envío y los identificadores del servidor.

## Versiones de Jev (2026-12-17): 1.14.0 y 1.16.0

- La ejecución del 13 de octubre usó `jev-1.13.0`. Jev 1.14 salió al día siguiente y Jev 1.16, el 16 de diciembre. Se repiten todas las peticiones de Jev con `jev-1.14.0` y `jev-1.16.0`, con la versión fijada (`jev-latest` apunta a 1.14) y alternando cuál va primero.
- **Contexto largo:** los registros de 64K a 256K también se envían enteros, con la cabecera `TypeSafe-Danger-Zone-Long-Context: true`, que sube el límite a 262K tokens. Los de 360K (335K tokens) siguen sin caber.
- Ejecutor: `bench/run_jev_versions.py`. Comparación pareada (McNemar exacto, sin corregir que las 12 preguntas de un registro no son independientes): `bench/compare_jev_versions.py`. Datos: `results/jev-versions-2026-12-17/`.

## Tercera ejecución (2026-12-17): SubQ Snap 1.3 y Jev 1.16

- `subq-snap-preview` ya no está vigente; la versión actual es `subq-snap-1.3` (7 de diciembre). Se ejecuta completa contra `jev-1.16.0`, con las dos versiones fijadas y alternando el orden. Es la que muestra la web (`results/raw/`); la anterior pasa a `results/run-2026-10-13/`.
- **Mismas peticiones que en octubre**, salvo la cabecera de contexto largo de Jev. SubQ ya admite 256 preguntas por petición, pero las de robustez siguen en tres llamadas de 12 para poder comparar.
- **Calibración en registros largos:** se mide de 64K a 256K, los tamaños que los dos leen enteros. Antes incluía 360K y, en Jev, los trozos.
- **Posición de la línea clave:** con Snap 1.3 sí importa en registros largos (98,3 %, 94,4 % y 92,9 % al 10, 50 y 90 % del registro).
- **Precios:** 0,042 $ por millón en Jev (a mitad de precio hasta el 31 de diciembre) y 0,04 $ en SubQ según sus notas de versión; su página de modelos lo pone como gratis.

## Modelo de nan (2026-12-29): qwen4-35b-a3b-decide

- Mismas preguntas y registros que en la tercera ejecución. SubQ y Jev no se repiten: se comparan con sus respuestas del 17 de diciembre.
- **Endpoint:** `/v1/decisions`, el propio de nan, con las preguntas traducidas a su formato. `/v1/systemone` acepta el mismo cuerpo que SubQ y Jev, pero cobra el registro entero por cada pregunta, sin descuento de caché. Hasta 30K se envía por los dos para medir cuánto influye.
- **Contexto:** 262.144 tokens. Los registros de 64K a 256K van enteros; los de 360K, troceados como en Jev, de 4 en 4 (su latencia no vale para comparar).
- **Límites de la comparación:** la latencia se midió otro día, y nan no publica una versión fijada del modelo.
- Ejecutor: `bench/run_nan.py`. Comparación: `bench/compare_nan.py`. Datos: `results/nan-2026-12-29/`.
