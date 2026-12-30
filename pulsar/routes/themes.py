"""Customize: your saved themes, Spicetify's theme gallery, and importing a theme."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..themes import Gallery, ThemeError, ThemeStore, read_import

router = APIRouter(prefix="/api/themes")


def _store(request: Request) -> ThemeStore:
    return ThemeStore(request.app.state.settings.data_dir)


def _gallery(request: Request) -> Gallery:
    g = getattr(request.app.state, "theme_gallery", None)
    if g is None:
        g = request.app.state.theme_gallery = Gallery(request.app.state.settings.data_dir)
    return g


class ImportBody(BaseModel):
    text: str = ""
    url: str = ""


@router.get("")
def list_themes(request: Request):
    return {"themes": _store(request).all()}


@router.post("")
def save_theme(body: dict, request: Request):
    try:
        return _store(request).save(body)
    except ThemeError as e:
        raise HTTPException(400, str(e))


@router.delete("/{tid}")
def delete_theme(tid: str, request: Request):
    if not _store(request).delete(tid):
        raise HTTPException(404, "That theme is already gone.")
    return {"ok": True}


@router.get("/gallery")
async def gallery(request: Request, refresh: bool = False):
    try:
        return {"themes": await _gallery(request).themes(refresh)}
    except ThemeError as e:
        raise HTTPException(502, str(e))


@router.post("/import")
async def import_theme(body: ImportBody, request: Request):
    """A pasted or dropped color.ini / share code, or a GitHub link: the themes in it (not saved yet)."""
    if len(body.text) > 200_000:
        raise HTTPException(413, "That file is too big to be a theme.")
    try:
        return {"themes": await read_import(body.text, body.url)}
    except ThemeError as e:
        raise HTTPException(400, str(e))


looks_router = APIRouter()


@looks_router.get("/api/looks")
async def looks(request: Request):
    from ..looks import Looks
    st = request.app.state
    if not hasattr(st, "looks"):
        st.looks = Looks(st)
    return {"looks": await st.looks.all()}
