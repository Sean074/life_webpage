from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Optional

_ROOT = Path(__file__).resolve().parents[2]

# Posts live on the persistent data volume: the site writes them (new/edit/delete),
# and anything written outside data/ is discarded when the container is replaced.
POSTS_DIR = str(_ROOT / "data" / "posts")
# The posts tracked in git. Only used to fill POSTS_DIR the first time it is created.
SEED_DIR = str(_ROOT / "content" / "posts")


def ensure_posts_dir() -> None:
    """Create POSTS_DIR on first run and copy the seed posts into it.

    Seeding happens only when the directory does not exist yet, so a post deleted
    or edited through the site is never brought back or overwritten by a deploy.
    """
    if os.path.isdir(POSTS_DIR):
        return
    os.makedirs(POSTS_DIR)
    if not os.path.isdir(SEED_DIR):
        return
    for fname in sorted(os.listdir(SEED_DIR)):
        if fname.endswith(".md"):
            shutil.copy2(os.path.join(SEED_DIR, fname), os.path.join(POSTS_DIR, fname))


# The delimiters are whole lines, so "---" inside a title cannot end the block early
# and drop the flags below it (`draft`, `restricted`).
_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*$", re.DOTALL | re.MULTILINE)


def _parse_frontmatter(raw: str) -> tuple:
    match = _FRONTMATTER.match(raw)
    if not match:
        return {}, raw
    fm: dict = {}
    for line in match.group(1).strip().splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        fm[key.strip()] = val.strip()
    return fm, raw[match.end():].strip()


def _flag(fm: dict, name: str) -> bool:
    return fm.get(name, "false").lower() == "true"


_ALLOWED_TAGS = {
    "p", "br", "hr", "blockquote", "pre", "code",
    "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li",
    "strong", "em", "del", "mark", "a", "img", "figure", "figcaption",
    "table", "thead", "tbody", "tr", "th", "td",
}
_SAFE_PROTOCOLS = ("http://", "https://", "mailto:", "/", "#")

MAX_BODY_CHARS = 200_000


def _allow_attr(tag: str, name: str, value: str) -> bool:
    if name in ("href", "src"):
        return value.lower().lstrip().startswith(_SAFE_PROTOCOLS)
    if tag == "img" and name == "loading":
        return value == "lazy"
    if name == "class":
        return tag in ("img", "figure") and value in _IMAGE_SIZE_CLASSES.values()
    return name in ("alt", "title")


# ![alt|small](url) — a size word after the alt text. "full" is the default and adds no class.
_IMAGE_SIZE_CLASSES = {"small": "img-small", "medium": "img-medium"}
_IMAGE_SIZE = re.compile(r"\s*\|\s*(small|medium|full)\s*$", re.IGNORECASE)


def _blog_extension():
    """Markdown additions for posts: ==highlight==, lazy-loaded images, sizes and captions.

    An image alone in a paragraph with a title — ![alt](url "caption") — becomes a
    <figure> with the title as its <figcaption>. A size word after the alt text —
    ![alt|small](url) — becomes a class on the image, or on its figure.
    """
    import xml.etree.ElementTree as etree

    from markdown.extensions import Extension
    from markdown.inlinepatterns import SimpleTagInlineProcessor
    from markdown.treeprocessors import Treeprocessor

    class _Images(Treeprocessor):
        @staticmethod
        def _prepare(img):
            img.set("loading", "lazy")
            alt = img.get("alt") or ""
            match = _IMAGE_SIZE.search(alt)
            if match:
                img.set("alt", alt[:match.start()])
                size_class = _IMAGE_SIZE_CLASSES.get(match.group(1).lower())
                if size_class:
                    img.set("class", size_class)

        def run(self, root):
            for parent in list(root.iter()):
                for index, child in enumerate(list(parent)):
                    if child.tag == "img":
                        self._prepare(child)
                    if not (child.tag == "p" and len(child) == 1 and child[0].tag == "img"):
                        continue
                    img = child[0]
                    caption = (img.get("title") or "").strip()
                    if (child.text or "").strip() or (img.tail or "").strip() or not caption:
                        continue
                    self._prepare(img)
                    img.attrib.pop("title")
                    img.tail = None
                    figure = etree.Element("figure")
                    if img.get("class"):
                        figure.set("class", img.attrib.pop("class"))
                    figure.append(img)
                    etree.SubElement(figure, "figcaption").text = caption
                    figure.tail = child.tail
                    parent.remove(child)
                    parent.insert(index, figure)

    class _BlogExtension(Extension):
        def extendMarkdown(self, md):
            # ==text== with no space just inside the markers, so "a == b" in prose is left alone.
            # Priority 55 sits below backticks, so == inside inline code is untouched.
            md.inlinePatterns.register(
                SimpleTagInlineProcessor(r"(==)(?!\s)(.+?)(?<!\s)==", "mark"), "blog_mark", 55)
            md.treeprocessors.register(_Images(md), "blog_images", 5)

    return _BlogExtension()


def _render_markdown(text: str) -> str:
    import bleach
    import markdown as md
    html = md.markdown(text, extensions=["fenced_code", "tables", _blog_extension()])
    return bleach.clean(html, tags=_ALLOWED_TAGS, attributes=_allow_attr, strip=True)


def render_preview(text: str) -> str:
    """Render editor text exactly as a published post would be (same sanitiser)."""
    if len(text) > MAX_BODY_CHARS:
        raise ValueError("Post is too long to preview.")
    return _render_markdown(text)


_EXCERPT_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")


def _excerpt(body: str, length: int = 250) -> str:
    """Opening text for post lists, without image syntax or highlight markers."""
    text = _EXCERPT_IMAGE.sub("", body).replace("==", "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:length].rstrip() + ("…" if len(text) > length else "")


def _parse_tags(raw: str) -> list[str]:
    raw = raw.strip()
    if raw.startswith("["):
        raw = raw.strip("[]")
    return [t.strip() for t in raw.split(",") if t.strip()]


def _load_post(path: str, render_body: bool = False) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return None

    fm, body = _parse_frontmatter(raw)
    if _flag(fm, "draft"):
        return None

    slug = os.path.basename(path)[:-3]  # strip .md
    tags = _parse_tags(fm.get("tags", ""))
    excerpt = _excerpt(body)

    return {
        "slug": slug,
        "title": fm.get("title", slug),
        "date": fm.get("date", ""),
        "tags": tags,
        "restricted": _flag(fm, "restricted"),
        "excerpt": excerpt,
        "body": _render_markdown(body) if render_body else None,
    }


# Restricted posts are for logged-in users only. Every read below leaves them out unless
# the caller passes include_restricted=True, so forgetting to ask hides a post, not leaks it.

def get_all_posts(include_restricted: bool = False) -> list[dict]:
    if not os.path.isdir(POSTS_DIR):
        return []
    posts = []
    for fname in os.listdir(POSTS_DIR):
        if not fname.endswith(".md"):
            continue
        post = _load_post(os.path.join(POSTS_DIR, fname))
        if post and (include_restricted or not post["restricted"]):
            posts.append(post)
    posts.sort(key=lambda p: p["date"], reverse=True)
    return posts


def get_recent_posts(n: int = 3, include_restricted: bool = False) -> list[dict]:
    return get_all_posts(include_restricted)[:n]


def get_post(slug: str, include_restricted: bool = False) -> Optional[dict]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        return None
    path = os.path.join(POSTS_DIR, f"{slug}.md")
    post = _load_post(path, render_body=True)
    if post and post["restricted"] and not include_restricted:
        return None
    return post


def image_is_restricted(name: str) -> bool:
    """True when a restricted post uses this image and no published public post does.

    An image that no post uses stays public, as does one shared with a public post.
    """
    if not os.path.isdir(POSTS_DIR):
        return False
    restricted = False
    for fname in os.listdir(POSTS_DIR):
        if not fname.endswith(".md"):
            continue
        try:
            with open(os.path.join(POSTS_DIR, fname), encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            continue
        if name.lower() not in raw.lower():
            continue
        fm, _ = _parse_frontmatter(raw)
        if _flag(fm, "restricted"):
            restricted = True
        elif not _flag(fm, "draft"):
            return False
    return restricted


def search_posts(query: str, include_restricted: bool = False) -> list[dict]:
    q = query.lower().strip()
    if not q:
        return []
    results = []
    for post in get_all_posts(include_restricted):
        if (
            q in post["title"].lower()
            or q in post["excerpt"].lower()
            or any(q in tag.lower() for tag in post["tags"])
        ):
            results.append(post)
    return results


def create_post(slug: str, title: str, date: str, tags: str, body: str, restricted: bool = False) -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise ValueError(f"Invalid slug: {slug!r}")
    os.makedirs(POSTS_DIR, exist_ok=True)
    path = os.path.join(POSTS_DIR, f"{slug}.md")
    if os.path.exists(path):
        raise FileExistsError(slug)
    tags_clean = ", ".join(t.strip() for t in tags.split(",") if t.strip())
    content = f"---\ntitle: {title}\ndate: {date}\ntags: {tags_clean}\ndraft: false\nrestricted: {str(restricted).lower()}\n---\n\n{body}"
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def get_post_raw(slug: str) -> Optional[dict]:
    """Load post for editing — includes drafts, returns raw (un-rendered) body."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        return None
    path = os.path.join(POSTS_DIR, f"{slug}.md")
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return None
    fm, body = _parse_frontmatter(raw)
    return {
        "slug": slug,
        "title": fm.get("title", slug),
        "date": fm.get("date", ""),
        "tags": fm.get("tags", ""),
        "draft": _flag(fm, "draft"),
        "restricted": _flag(fm, "restricted"),
        "body": body,
    }


def update_post(slug: str, title: str, date: str, tags: str, body: str, draft: bool, restricted: bool) -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise ValueError(f"Invalid slug: {slug!r}")
    path = os.path.join(POSTS_DIR, f"{slug}.md")
    if not os.path.exists(path):
        raise FileNotFoundError(f"Post not found: {slug!r}")
    tags_clean = ", ".join(t.strip() for t in tags.split(",") if t.strip())
    draft_val = "true" if draft else "false"
    content = f"---\ntitle: {title}\ndate: {date}\ntags: {tags_clean}\ndraft: {draft_val}\nrestricted: {str(restricted).lower()}\n---\n\n{body}"
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def delete_post(slug: str) -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise ValueError(f"Invalid slug: {slug!r}")
    path = os.path.join(POSTS_DIR, f"{slug}.md")
    if os.path.exists(path):
        os.remove(path)
