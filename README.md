# OpenVPN Manager

Panel web en desarrollo para administrar un servidor OpenVPN. El repositorio incluye una interfaz React/TypeScript y una API FastAPI.

## Estado actual

La interfaz y la API son un esqueleto de desarrollo. La ruta GET /api/health solo informa que la API responde. OpenVPN no está instalado ni configurado por este proyecto; no hay administración de clientes ni control de servicios todavía.

## Requisitos

- Debian 13 o compatible
- Python 3 con soporte para entornos virtuales
- Node.js 20.19+ o 22.12+

## Iniciar la API

    cd backend
    python3 -m venv .venv
    . .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

La documentación interactiva de desarrollo estará en http://127.0.0.1:8000/docs.

## Iniciar la interfaz

En otra terminal, desde la raíz del repositorio:

    cd frontend
    npm install
    npm run dev

Vite escucha en 127.0.0.1:5173 y reenvía las peticiones /api a la API local en el puerto 8000.

## Estructura

- backend/app/: API FastAPI.
- frontend/: interfaz React con TypeScript y Vite.
- docs/: documentación del proyecto.
- scripts/: utilidades de desarrollo.
