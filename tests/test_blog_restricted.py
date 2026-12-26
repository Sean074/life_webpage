"""Restricted posts and their images are visible only when logged in."""
import re
import sqlite3

import pytest

from app.auth import hash_password
from app.services import blog, blog_images

SECRET, SHARED, UNUSED, DRAFT = (c * 16 + ".jpg" for c in "abcd")


def _login(client, db_path, role="user"):
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT OR REPLACE INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                 (f"restricted-{role}", hash_password("a long password"), role))
    conn.commit()
    conn.close()
    token = re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', client.get("/login").text).group(1)
    r = client.post("/login", data={"username": f"restricted-{role}", "password": "a long password", "csrf_token": token})
    assert r.status_code == 303


@pytest.fixture
def site(client, monkeypatch):
    from app.main import app
    media = next(r.app for r in app.routes if getattr(r, "name", "") == "blog-media")
    monkeypatch.setattr(media, "all_directories", [blog_images.IMAGES_DIR])
    for name in (SECRET, SHARED, UNUSED, DRAFT):
        (blog_images.IMAGES_DIR / name).write_bytes(b"image " + name.encode())
    blog.create_post("private-note", "Zebra title", "2099-01-01", "zebratag",
                     f"Zebra body ![x](/blog-media/{SECRET}) ![y](/blog-media/{SHARED})", restricted=True)
    blog.create_post("open-note", "Open note", "2099-01-02", "", f"Hello ![y](/blog-media/{SHARED})")
    blog.create_post("wip", "Wip", "2099-01-03", "", f"![z](/blog-media/{DRAFT})")
    blog.update_post("wip", "Wip", "2099-01-03", "", f"![z](/blog-media/{DRAFT})", draft=True, restricted=True)
    return client


LISTINGS = ["/", "/blog", "/blog?q=", "/blog?q=note"]


def test_anonymous_sees_no_trace(site):
    for url in LISTINGS + ["/blog?q=zebratag"]:
        page = site.get(url)
        assert page.status_code == 200
        assert "private-note" not in page.text and "Zebra" not in page.text, url
    assert "open-note" in site.get("/blog").text
    hidden, missing = site.get("/blog/private-note"), site.get("/blog/no-such-post")
    assert hidden.status_code == missing.status_code == 404
    assert "Zebra" not in hidden.text and hidden.text == missing.text


@pytest.mark.parametrize("role", ["user", "admin"])
def test_logged_in_sees_it_labelled(site, app_env, role):
    _login(site, app_env, role)
    for url in ["/", "/blog", "/blog?q=", "/blog?q=zebratag"]:
        page = site.get(url).text
        assert "/blog/private-note" in page and "restricted" in page, url
    post = site.get("/blog/private-note")
    assert post.status_code == 200 and "Zebra body" in post.text
    assert site.get("/blog/wip").status_code == 404      # a restricted draft is still a draft


def test_images_follow_their_posts(site, app_env):
    def status(name):
        return site.get(f"/blog-media/{name}").status_code
    assert [status(n) for n in (SECRET, SHARED, UNUSED, DRAFT)] == [404, 200, 200, 404]
    assert site.head(f"/blog-media/{SECRET}").status_code == 404
    assert site.get(f"/blog-media/x/%2e%2e/{SECRET}").status_code == 404
    _login(site, app_env)
    assert [status(n) for n in (SECRET, SHARED, UNUSED, DRAFT)] == [200] * 4
    assert site.get(f"/blog-media/{SECRET}").headers["cache-control"] == "private, no-cache"
    site.get("/logout")
    assert status(SECRET) == 404


def test_checkbox_sets_keeps_and_clears_the_flag(site, app_env):
    _login(site, app_env, "admin")

    def token(url):
        page = site.get(url).text
        return page, re.search(r'name="csrf_token"\s+value="([0-9a-f]+)"', page).group(1)

    def checked(page):
        return "checked" in re.search(r'<input[^>]*name="restricted"[^>]*>', page).group(0)

    page, t = token("/blog/new")
    assert not checked(page)
    form = {"title": "Made here", "slug": "made-here", "date_str": "2099-02-02", "body": "Text", "restricted": "1"}
    bad = site.post("/blog/new", data={**form, "title": " ", "csrf_token": t})
    assert bad.status_code == 422 and checked(bad.text)  # survives a validation error
    _, t = token("/blog/new")
    assert site.post("/blog/new", data={**form, "csrf_token": t}).status_code == 303
    assert blog.get_post("made-here") is None

    page, t = token("/blog/made-here/edit")
    assert checked(page)
    form.pop("slug")
    assert site.post("/blog/made-here/edit", data={**form, "csrf_token": t}).status_code == 303
    assert blog.get_post("made-here") is None
    _, t = token("/blog/made-here/edit")
    form.pop("restricted")
    assert site.post("/blog/made-here/edit", data={**form, "csrf_token": t}).status_code == 303
    assert blog.get_post("made-here")["title"] == "Made here"


def test_dashes_in_title_do_not_drop_the_flag(site):
    blog.create_post("dashes", "Trip --- day 1", "2099-01-01", "", "Body\n\n---\n\nmore", restricted=True)
    assert blog.get_post("dashes") is None
    post = blog.get_post("dashes", include_restricted=True)
    assert post["title"] == "Trip --- day 1" and "<hr>" in post["body"] and "more" in post["body"]
