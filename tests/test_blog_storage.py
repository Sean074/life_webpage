"""Blog posts live on the data volume and are seeded from git exactly once (they used to reset on every deploy)."""
import os

from app.services import blog


def _dirs(monkeypatch, tmp_path):
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "hello.md").write_text("---\ntitle: Hello\ndate: 2026-01-01\ntags: a\ndraft: false\n---\n\nSeed body")
    (seed / "notes.txt").write_text("not a post")
    posts = tmp_path / "data" / "posts"
    monkeypatch.setattr(blog, "SEED_DIR", str(seed))
    monkeypatch.setattr(blog, "POSTS_DIR", str(posts))
    return seed, posts


def test_posts_dir_is_under_data_not_content():
    assert blog.POSTS_DIR.endswith(os.path.join("data", "posts"))
    assert blog.SEED_DIR.endswith(os.path.join("content", "posts"))


def test_first_run_seeds_markdown_only(monkeypatch, tmp_path):
    _, posts = _dirs(monkeypatch, tmp_path)
    blog.ensure_posts_dir()
    assert sorted(os.listdir(posts)) == ["hello.md"]
    assert blog.get_post("hello")["title"] == "Hello"


def test_redeploy_keeps_site_changes(monkeypatch, tmp_path):
    seed, posts = _dirs(monkeypatch, tmp_path)
    blog.ensure_posts_dir()

    # what the site does between deploys
    blog.create_post("written-on-site", "Written on site", "2026-02-02", "x", "Body")
    blog.update_post("hello", "Hello edited", "2026-01-01", "a", "Edited body", draft=False, restricted=False)

    # a deploy: the seed is fresh from git (even with a new post), the volume is as it was
    (seed / "new-in-git.md").write_text("---\ntitle: New\ndate: 2026-03-03\n---\n\nBody")
    blog.ensure_posts_dir()

    assert blog.get_post("written-on-site") is not None
    assert blog.get_post("hello")["title"] == "Hello edited"
    assert blog.get_post("new-in-git") is None          # the seed is never re-applied


def test_deleted_seed_post_stays_deleted(monkeypatch, tmp_path):
    _dirs(monkeypatch, tmp_path)
    blog.ensure_posts_dir()
    blog.delete_post("hello")
    blog.ensure_posts_dir()
    assert blog.get_post("hello") is None


def test_existing_posts_dir_is_not_seeded(monkeypatch, tmp_path):
    # e.g. posts rescued onto the volume before the first deploy of this change
    _, posts = _dirs(monkeypatch, tmp_path)
    posts.mkdir(parents=True)
    (posts / "rescued.md").write_text("---\ntitle: Rescued\ndate: 2026-04-04\n---\n\nBody")
    blog.ensure_posts_dir()
    assert sorted(os.listdir(posts)) == ["rescued.md"]


def test_no_seed_dir_still_creates_posts_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(blog, "SEED_DIR", str(tmp_path / "missing"))
    monkeypatch.setattr(blog, "POSTS_DIR", str(tmp_path / "data" / "posts"))
    blog.ensure_posts_dir()
    assert blog.get_all_posts() == []


def test_app_start_seeds_and_lists_posts(client, app_env):
    r = client.get("/blog")
    assert r.status_code == 200
    assert "building-this-site" in r.text
    assert os.path.isfile(os.path.join(blog.POSTS_DIR, "building-this-site.md"))
