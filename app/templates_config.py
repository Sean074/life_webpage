import hashlib
from functools import lru_cache
from pathlib import Path

from fastapi.templating import Jinja2Templates
from app.services.quotes import random_quote
from app.services.gallery import random_gallery_thumbs

templates = Jinja2Templates(directory=Path(__file__).resolve().parent / "templates")
templates.env.globals["random_quote"] = random_quote
templates.env.globals["random_gallery_thumbs"] = random_gallery_thumbs


_STATIC_DIR = Path(__file__).resolve().parent / "static"


@lru_cache(maxsize=None)
def static_url(path: str) -> str:
    """URL of a file under app/static/ with a hash of its contents as ?v=.

    The URL changes whenever the file does, so a browser never keeps showing the
    stylesheet or script from before a deploy.
    """
    try:
        digest = hashlib.md5((_STATIC_DIR / path).read_bytes()).hexdigest()[:10]
    except OSError:
        return f"/static/{path}"
    return f"/static/{path}?v={digest}"


templates.env.globals["static_url"] = static_url
