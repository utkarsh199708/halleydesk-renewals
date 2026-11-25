"""HTTP routes. Every module in this package that defines ``router`` is included by ``app.main``.

To add routes, add a file here with ``router = APIRouter()``; never edit ``app/main.py``.
Route files import the engine and other late-built parts inside their handlers,
so a route file can exist before the part it calls does.
"""
