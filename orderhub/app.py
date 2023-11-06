import logging

from fastapi import FastAPI

from orderhub import __version__
from orderhub.config import settings

logging.basicConfig(level=settings.log_level)

app = FastAPI(title="orderhub", version=__version__)



@app.get("/healthz")
def healthz():
    return {"status": "ok"}
