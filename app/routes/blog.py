import re
import secrets

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth import (
    CSRF_COOKIE_NAME,
    _CSRF_COOKIE_KWARGS,
    get_current_user,
    require_admin,
    require_auth,
    verify_csrf,
)
from app.services import blog as blog_svc
from app.services import blog_images
from app.services import today as today_service
from app.templates_config import templates

router = APIRouter()


class BlogMedia(StaticFiles):
    """Serves /blog-media/. An image used only by restricted posts is a 404 unless logged in."""

    async def get_response(self, path, scope):
        restricted = blog_svc.image_is_restricted(path.rsplit("/", 1)[-1])
        if restricted and not get_current_user(Request(scope)):
            raise StarletteHTTPException(status_code=404)
        response = await super().get_response(path, scope)
        if restricted:
            # Browsers may keep a copy but must check back first, so logging out takes effect.
            response.headers["Cache-Control"] = "private, no-cache"
        return response


@router.get("/blog", response_class=HTMLResponse)
async def blog_index(request: Request):
    user = get_current_user(request)
    q_param = request.query_params.get("q")  # None if not present, "" if ?q=
    if q_param is None:
        posts = blog_svc.get_recent_posts(3, include_restricted=bool(user))
        query = None
    elif q_param.strip():
        posts = blog_svc.search_posts(q_param, include_restricted=bool(user))
        query = q_param
    else:
        posts = blog_svc.get_all_posts(include_restricted=bool(user))
        query = ""
    return templates.TemplateResponse(request, "blog/index.html", {
        "user": user,
        "active": "blog",
        "posts": posts,
        "query": query,
    })


@router.get("/blog/new", response_class=HTMLResponse)
async def blog_new_get(request: Request, user=Depends(require_auth)):
    token = secrets.token_hex(16)
    resp = templates.TemplateResponse(request, "blog/new.html", {
        "user": user,
        "active": "blog",
        "csrf_token": token,
        "errors": {},
        "today": today_service.local_today().isoformat(),
    })
    resp.set_cookie(CSRF_COOKIE_NAME, token, **_CSRF_COOKIE_KWARGS)
    return resp


@router.post("/blog/new")
async def blog_new_post(
    request: Request,
    user=Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    title: str = Form(...),
    slug: str = Form(...),
    date_str: str = Form(...),
    tags: str = Form(""),
    body: str = Form(...),
    restricted: str = Form(""),
    csrf_token: str = Form(...),
):
    errors: dict = {}
    slug_clean = re.sub(r"[^a-z0-9-]", "", slug.lower().replace(" ", "-"))
    if not title.strip():
        errors["title"] = "Title is required."
    if not slug_clean:
        errors["slug"] = "Slug is required and must contain letters or numbers."
    if not body.strip():
        errors["body"] = "Post body is required."

    if errors:
        new_csrf = secrets.token_hex(16)
        resp = templates.TemplateResponse(request, "blog/new.html", {
            "user": user,
            "active": "blog",
            "csrf_token": new_csrf,
            "errors": errors,
            "values": {"title": title, "slug": slug, "date": date_str, "tags": tags, "body": body,
                       "restricted": bool(restricted)},
            "today": today_service.local_today().isoformat(),
        }, status_code=422)
        resp.set_cookie(CSRF_COOKIE_NAME, new_csrf, **_CSRF_COOKIE_KWARGS)
        return resp

    post_date = date_str or today_service.local_today().isoformat()
    try:
        blog_svc.create_post(slug_clean, title.strip(), post_date, tags, body.strip(), restricted=bool(restricted))
    except FileExistsError:
        errors["slug"] = "A post with this slug already exists."
        new_csrf = secrets.token_hex(16)
        resp = templates.TemplateResponse(request, "blog/new.html", {
            "user": user,
            "active": "blog",
            "csrf_token": new_csrf,
            "errors": errors,
            "values": {"title": title, "slug": slug, "date": date_str, "tags": tags, "body": body,
                       "restricted": bool(restricted)},
            "today": today_service.local_today().isoformat(),
        }, status_code=422)
        resp.set_cookie(CSRF_COOKIE_NAME, new_csrf, **_CSRF_COOKIE_KWARGS)
        return resp
    return RedirectResponse(f"/blog/{slug_clean}", status_code=303)


@router.post("/blog/preview", response_class=HTMLResponse)
def blog_preview(
    user=Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    body: str = Form(""),
    csrf_token: str = Form(...),
):
    """Editor live preview: the body rendered and sanitised exactly as a published post."""
    try:
        return HTMLResponse(blog_svc.render_preview(body))
    except ValueError as exc:
        return HTMLResponse(str(exc), status_code=413)


@router.post("/blog/images")
def blog_image_upload(
    user=Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    file: UploadFile = File(...),
    csrf_token: str = Form(...),
):
    """Editor image upload. Returns the URL to embed, or an error message."""
    data = file.file.read(blog_images.MAX_FILE_BYTES + 1)
    try:
        return JSONResponse({"url": blog_images.save_image(data)})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.get("/blog/{slug}/edit", response_class=HTMLResponse)
async def blog_edit_get(slug: str, request: Request, user=Depends(require_admin)):
    post = blog_svc.get_post_raw(slug)
    if post is None:
        return RedirectResponse("/blog", status_code=303)
    token = secrets.token_hex(16)
    resp = templates.TemplateResponse(request, "blog/edit.html", {
        "user": user,
        "active": "blog",
        "post": post,
        "csrf_token": token,
        "errors": {},
    })
    resp.set_cookie(CSRF_COOKIE_NAME, token, **_CSRF_COOKIE_KWARGS)
    return resp


@router.post("/blog/{slug}/edit")
async def blog_edit_post(
    slug: str,
    request: Request,
    user=Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
    title: str = Form(...),
    date_str: str = Form(...),
    tags: str = Form(""),
    body: str = Form(...),
    draft: str = Form(""),
    restricted: str = Form(""),
    csrf_token: str = Form(...),
):
    errors: dict = {}
    if not title.strip():
        errors["title"] = "Title is required."
    if not body.strip():
        errors["body"] = "Post body is required."

    if errors:
        new_csrf = secrets.token_hex(16)
        post = blog_svc.get_post_raw(slug)
        resp = templates.TemplateResponse(request, "blog/edit.html", {
            "user": user,
            "active": "blog",
            "post": post,
            "csrf_token": new_csrf,
            "errors": errors,
            "values": {"title": title, "date": date_str, "tags": tags, "body": body, "draft": bool(draft),
                       "restricted": bool(restricted)},
        }, status_code=422)
        resp.set_cookie(CSRF_COOKIE_NAME, new_csrf, **_CSRF_COOKIE_KWARGS)
        return resp

    blog_svc.update_post(slug, title.strip(), date_str, tags, body.strip(), draft=bool(draft), restricted=bool(restricted))
    return RedirectResponse(f"/blog/{slug}", status_code=303)


@router.post("/blog/{slug}/delete")
async def blog_delete_post(
    slug: str,
    request: Request,
    user=Depends(require_admin),
    _csrf: None = Depends(verify_csrf),
):
    blog_svc.delete_post(slug)
    return RedirectResponse("/blog", status_code=303)


@router.get("/blog/{slug}", response_class=HTMLResponse)
async def blog_post(slug: str, request: Request):
    user = get_current_user(request)
    post = blog_svc.get_post(slug, include_restricted=bool(user))
    if post is None:
        return templates.TemplateResponse(request, "blog/post.html", {
            "user": user,
            "active": "blog",
            "post": None,
        }, status_code=404)
    token = secrets.token_hex(16)
    resp = templates.TemplateResponse(request, "blog/post.html", {
        "user": user,
        "active": "blog",
        "post": post,
        "csrf_token": token,
    })
    resp.set_cookie(CSRF_COOKIE_NAME, token, **_CSRF_COOKIE_KWARGS)
    return resp
