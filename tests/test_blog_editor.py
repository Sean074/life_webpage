"""Blog editor: highlight and image rendering, image upload, and the live preview endpoint."""
import io
import re
import sqlite3

import pytest
from PIL import Image

from app.auth import hash_password
from app.services import blog, blog_images


# --- rendering ----------------------------------------------------------------

def test_highlight_renders_as_mark():
    html = blog.render_preview("Some ==important **bold**== text.")
    assert "<mark>important <strong>bold</strong></mark>" in html


def test_highlight_leaves_comparisons_and_code_alone():
    html = blog.render_preview("if a == b and c == d then `x ==y== z`")
    assert "<mark>" not in html
    assert "<code>x ==y== z</code>" in html


def test_image_with_title_becomes_captioned_figure():
    html = blog.render_preview('![A cat](/blog-media/a.jpg "Asleep on the sofa")')
    assert '<figure><img alt="A cat" loading="lazy" src="/blog-media/a.jpg">' in html
    assert "<figcaption>Asleep on the sofa</figcaption></figure>" in html


def test_plain_and_inline_images_are_lazy_without_figure():
    html = blog.render_preview("![x](/blog-media/a.jpg)\n\nText ![y](/blog-media/b.png \"t\") more.")
    assert "<figure>" not in html
    assert html.count('loading="lazy"') == 2


def test_image_size_word_becomes_a_class_and_leaves_the_alt_text():
    html = blog.render_preview("![A cat|small](/blog-media/a.jpg)\n\n![Dog | MEDIUM ](/blog-media/b.jpg)")
    assert '<img alt="A cat" class="img-small" loading="lazy" src="/blog-media/a.jpg">' in html
    assert '<img alt="Dog" class="img-medium" loading="lazy" src="/blog-media/b.jpg">' in html


def test_full_size_and_unknown_size_words_add_no_class():
    html = blog.render_preview("![A cat|full](/blog-media/a.jpg)\n\n![A|huge](/blog-media/b.jpg)")
    assert "class=" not in html
    assert 'alt="A cat"' in html
    assert 'alt="A|huge"' in html                 # not a size word, so the alt text is untouched


def test_sized_image_with_caption_puts_the_class_on_the_figure():
    html = blog.render_preview('![A cat|medium](/blog-media/a.jpg "Asleep")')
    assert '<figure class="img-medium"><img alt="A cat" loading="lazy" src="/blog-media/a.jpg">' in html
    assert "<figcaption>Asleep</figcaption>" in html


def test_only_the_size_classes_survive_sanitising():
    html = blog.render_preview('<img class="evil" src="/a.jpg"><figure class="img-small x"></figure><p class="img-small">t</p>')
    assert "class=" not in html


def test_sanitiser_still_strips_scripts_and_unsafe_attributes():
    html = blog.render_preview(
        '<script>alert(1)</script><img src="javascript:alert(1)" onerror="x" loading="eager">'
        '<mark onclick="x" style="color:red">m</mark> ![x](javascript:alert(1))')
    assert "<script" not in html
    assert "javascript:" not in html
    assert "onerror" not in html and "onclick" not in html and "style=" not in html
    assert 'loading="eager"' not in html
    assert "<mark>m</mark>" in html


def test_preview_rejects_an_oversized_body():
    with pytest.raises(ValueError):
        blog.render_preview("x" * (blog.MAX_BODY_CHARS + 1))


def test_excerpt_drops_image_syntax_and_highlight_markers(monkeypatch, tmp_path):
    monkeypatch.setattr(blog, "POSTS_DIR", str(tmp_path))
    (tmp_path / "pic.md").write_text(
        "---\ntitle: Pic\ndate: 2026-12-01\n---\n\n![a](/blog-media/a.jpg \"cap\")\n\nHello ==world== there")
    assert blog.get_all_posts()[0]["excerpt"] == "Hello world there"


# --- image storage ------------------------------------------------------------

def _image_bytes(fmt="JPEG", size=(3200, 1600), exif=False, mode="RGB"):
    img = Image.new(mode, size, (200, 30, 30) if mode == "RGB" else None)
    buf = io.BytesIO()
    kwargs = {}
    if exif:
        data = Image.Exif()
        data[0x010F] = "SecretCameraMaker"     # Make
        data[0x0112] = 6                       # Orientation: rotate 90
        kwargs["exif"] = data
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


@pytest.fixture
def images_dir(monkeypatch, tmp_path):
    path = tmp_path / "blog-images"
    monkeypatch.setattr(blog_images, "IMAGES_DIR", path)
    return path


def test_save_image_resizes_and_strips_metadata(images_dir):
    url = blog_images.save_image(_image_bytes(exif=True))
    assert re.fullmatch(r"/blog-media/[0-9a-f]{16}\.jpg", url)
    stored = images_dir / url.rsplit("/", 1)[1]
    assert b"SecretCameraMaker" not in stored.read_bytes()
    with Image.open(stored) as img:
        assert img.size == (800, 1600)         # orientation applied, then longest side capped at 1600
        assert not img.getexif()


def test_save_image_keeps_png_and_small_images_as_they_are(images_dir):
    url = blog_images.save_image(_image_bytes("PNG", (400, 300)))
    assert url.endswith(".png")
    with Image.open(images_dir / url.rsplit("/", 1)[1]) as img:
        assert img.format == "PNG" and img.size == (400, 300)


def test_save_image_rejects_bad_input(images_dir):
    for bad in (b"", b"not an image at all", _image_bytes("GIF", (10, 10), mode="P")):
        with pytest.raises(ValueError):
            blog_images.save_image(bad)
    assert not images_dir.exists() or list(images_dir.iterdir()) == []


def test_save_image_rejects_oversized_file(images_dir, monkeypatch):
    monkeypatch.setattr(blog_images, "MAX_FILE_BYTES", 100)
    with pytest.raises(ValueError, match="limit"):
        blog_images.save_image(_image_bytes("PNG", (400, 300)))


# --- routes -------------------------------------------------------------------

def _login(client, db_path, username, role):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("INSERT OR REPLACE INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                     (username, hash_password("a long password"), role))
        conn.commit()
    finally:
        conn.close()
    page = client.get("/login")
    token = re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', page.text).group(1)
    r = client.post("/login", data={"username": username, "password": "a long password", "csrf_token": token})
    assert r.status_code == 303


def _editor_token(client):
    page = client.get("/blog/new")
    assert page.status_code == 200
    return page, re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', page.text).group(1)


def test_editor_page_has_toolbar_and_script(client, app_env):
    _login(client, app_env, "editoradmin", "admin")
    page, _ = _editor_token(client)
    for cmd in ("bold", "italic", "mark", "heading", "bullets", "numbers", "quote", "link", "code", "image", "size", "preview"):
        assert f'data-cmd="{cmd}"' in page.text
    assert '<textarea id="body" name="body"' in page.text
    assert "/static/js/blog-editor.js" in page.text
    assert client.get("/static/js/blog-editor.js").status_code == 200


def test_preview_endpoint_renders_like_a_post(client, app_env):
    _login(client, app_env, "editoradmin", "admin")
    _, token = _editor_token(client)
    r = client.post("/blog/preview", data={"csrf_token": token, "body": "==hi== <script>x</script>"})
    assert r.status_code == 200
    assert "<mark>hi</mark>" in r.text and "<script" not in r.text
    assert client.post("/blog/preview", data={"csrf_token": "wrong", "body": "x"}).status_code == 400


def test_image_upload_stores_file_and_returns_url(client, app_env):
    _login(client, app_env, "editoradmin", "admin")
    _, token = _editor_token(client)
    r = client.post("/blog/images", data={"csrf_token": token},
                    files={"file": ("photo.jpg", _image_bytes(size=(640, 480)), "image/jpeg")})
    assert r.status_code == 200
    url = r.json()["url"]
    assert (blog_images.IMAGES_DIR / url.rsplit("/", 1)[1]).is_file()

    bad = client.post("/blog/images", data={"csrf_token": token},
                      files={"file": ("notes.txt", b"hello", "text/plain")})
    assert bad.status_code == 400 and "error" in bad.json()

    no_csrf = client.post("/blog/images", data={"csrf_token": "wrong"},
                          files={"file": ("photo.jpg", _image_bytes(size=(64, 48)), "image/jpeg")})
    assert no_csrf.status_code == 400
    assert len(list(blog_images.IMAGES_DIR.iterdir())) == 1


def test_upload_and_preview_are_admin_only(client, app_env):
    files = {"file": ("photo.jpg", _image_bytes(size=(64, 48)), "image/jpeg")}
    client.cookies.set("csrf_token", "abc")

    # anonymous
    assert client.post("/blog/images", data={"csrf_token": "abc"}, files=files).status_code != 200
    assert client.post("/blog/preview", data={"csrf_token": "abc", "body": "x"}).status_code != 200

    # logged in, but not an admin
    _login(client, app_env, "editorviewer", "user")
    client.cookies.set("csrf_token", "abc")
    assert client.post("/blog/images", data={"csrf_token": "abc"}, files=files).status_code != 200
    assert client.post("/blog/preview", data={"csrf_token": "abc", "body": "x"}).status_code != 200
    assert not blog_images.IMAGES_DIR.exists() or list(blog_images.IMAGES_DIR.iterdir()) == []


def test_blog_media_is_mounted():
    from app.main import app
    assert any(getattr(route, "name", "") == "blog-media" and route.path == "/blog-media" for route in app.routes)


def test_static_urls_carry_a_content_hash(client):
    from app.templates_config import static_url

    css = static_url("css/main.css")
    assert re.fullmatch(r"/static/css/main\.css\?v=[0-9a-f]{10}", css)
    assert static_url("css/does-not-exist.css") == "/static/css/does-not-exist.css"

    page = client.get("/")
    assert f'href="{css}"' in page.text
    assert client.get(css).status_code == 200


def test_image_size_steps_differ_on_phones_and_desktop():
    """Guards the bug where every size was full width at phone widths."""
    from app.templates_config import _STATIC_DIR

    css = re.sub(r"\s+", " ", (_STATIC_DIR / "css" / "main.css").read_text())
    assert ".post-body .img-small { max-width: 33.333%; }" in css
    assert ".post-body .img-medium { max-width: 66.667%; }" in css
    phone = css[css.index("still different from each other."):]
    phone = phone[:phone.index(".post-body figcaption")]
    assert ".post-body .img-small { max-width: 50%; }" in phone
    assert ".post-body .img-medium { max-width: 75%; }" in phone
    assert "max-width: 100%" not in phone
