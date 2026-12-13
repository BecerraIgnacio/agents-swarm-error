# Swarm Debugger

**Debugger visual de propagación de errores para sistemas multiagente.**

Cuando un equipo de agentes de IA se pasa datos entre sí, un error chico en un agente viaja y aparece mucho más adelante, lejos de donde nació.
Swarm Debugger graba cada evento real de la ejecución, rastrea el error hacia atrás hasta su origen y lo corrige re-ejecutando solo lo afectado,
sin tocar la ejecución original.

![Detección del error](docs/img/deteccion.png)

## Qué hace

| | |
|---|---|
| **Execution graph** | Un carril por agente, eje horizontal = tiempo. Cada nodo es un evento real (LLM, tool, mensaje, memoria, checkpoint, evaluación); las aristas son dependencias causales, también entre agentes. |
| **Propagación del error** | Distingue contaminación *potencial* (amarillo) de propagación *confirmada* (naranja) y la causa raíz *candidata* de la *confirmada* (rojo). |
| **Time travel** | Play / pausa / paso a paso / saltar al error, a la causa raíz o a un checkpoint; reconstruye el estado en cualquier punto. |
| **Backward tracing** | Recorre las dependencias hacia atrás cruzando agentes y sesiones, con hipótesis, evidencia y confianza. |
| **Rollback selectivo** | Muestra antes de ejecutar: checkpoint, eventos invalidados, agentes afectados y ahorro frente a reiniciar todo. |
| **Replay contrafactual** | Rama nueva con la corrección: qué se reutilizó, qué cambió y cómo cambió el resultado. La original no se modifica. |
| **Evaluación por agente** | Errores originados, recibidos, propagados, detectados y corregidos; costo de recuperación e impacto causal. |
| **Narración** | Cada evento se cuenta en una frase; un banner explica el diagnóstico en lenguaje llano y una guía marca el próximo paso. |

| Origen | Rastreo | Contrafactual |
|---|---|---|
| ![](docs/img/origen.png) | ![](docs/img/rastreo.png) | ![](docs/img/contrafactual.png) |

## Cómo funciona

1. Un runtime registra cada acción de los agentes como `Event` con sus dependencias causales (`parents`).
2. Cuando una evaluación falla, reporta los valores erróneos. El análisis los rastrea hacia atrás: los eventos cuya salida los contiene están **contaminados**; el primero sin padres contaminados es la **causa raíz candidata**.
3. El rollback re-ejecuta en una rama nueva solo los descendientes del evento corregido; el resto se reutiliza.
4. Si en esa rama la evaluación pasa, la causa raíz queda **confirmada**.

Todo llega al dashboard en vivo por SSE; nada está hardcodeado. El demo usa un LLM simulado determinista; para conectar LLMs reales se cambia solo el adaptador (`backend/app/runtime.py`).

## Correrlo

```sh
cd backend && uv run uvicorn app.main:app --port 8000
cd frontend && pnpm install && pnpm dev     # http://localhost:5173
```

Tocá **"Demo con error"** y seguí la guía de arriba: Ejecutar → Detectar → Rastrear → Corregir → Comparar.

Tests: `cd backend && uv run pytest -q`. Arquitectura, API y semántica: [`docs/CONTRACT.md`](docs/CONTRACT.md).

**Stack:** FastAPI · SSE · Pydantic · React · TypeScript · React Flow · zustand · Vite.

## Limitaciones conocidas

- Las corridas viven en memoria: se pierden al reiniciar el backend.
- El escenario demo usa un LLM simulado; la integración con LLMs reales está preparada pero no hecha.
