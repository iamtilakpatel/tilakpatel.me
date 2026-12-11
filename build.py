#!/usr/bin/env python3
"""
TILAK.DEV Static Site Generator
Usage:   python build.py
Output:  dist/  ← static HTML + assets, ready for GitHub Pages
"""

import json
import os
import shutil
import sys
from pathlib import Path
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from xml.sax.saxutils import escape as xml_escape

try:
    from jinja2 import Environment, FileSystemLoader, select_autoescape
except ImportError:
    raise SystemExit("❌  pip install jinja2")

try:
    import markdown
except ImportError:
    raise SystemExit("❌  pip install markdown")


# ── paths ──
ROOT = Path(__file__).parent.resolve()
CONTENT = ROOT / "content"
POSTS = CONTENT / "posts"
TEMPLATES = ROOT / "templates"
ASSETS = ROOT / "assets"
DIST_PATH = ROOT / "dist"
# Every page is written here first and swapped into place only after the whole
# build succeeds, so a failed or invalid build never deletes the last working
# output in dist/.
STAGE = ROOT / ".build-tmp"
# Rebound to STAGE while building; see use_output().
DIST = DIST_PATH

sys.path.insert(0, str(ROOT / "tools"))
from validate_opportunities import validate_dataset  # noqa: E402
from validate_scholarships import validate_dataset as validate_scholarship_dataset  # noqa: E402


# ── helpers ──
def use_output(path):
    """Point every writer at `path` (staging first, then the real dist/)."""
    global DIST
    DIST = path


def build_into_stage(data, posts, dataset, scholarships):
    """Render the whole site into .build-tmp, leaving dist/ untouched.

    On any failure the partial staging tree is removed and dist/ is never opened
    for writing, so the previously published local build survives.
    """
    use_output(STAGE)
    try:
        clean_dist()
        render_site(data, posts, dataset, scholarships)
        copy_assets()
    except BaseException:
        shutil.rmtree(STAGE, ignore_errors=True)
        raise
    finally:
        use_output(DIST_PATH)


def commit_output():
    """Swap the finished staging tree into place, preserving dist/ on failure.

    os.replace() cannot move a directory onto an existing non-empty directory
    (ENOTEMPTY on POSIX, EACCES on Windows), so dist/ cannot be replaced in one
    call. The previous build is moved aside first, then the staging tree is
    moved in; if that second step fails the previous build is moved back and the
    original exception is re-raised.
    """
    backup = ROOT / ".build-prev"
    if backup.exists():
        shutil.rmtree(backup)

    had_previous = DIST_PATH.exists()
    if had_previous:
        os.replace(DIST_PATH, backup)

    try:
        os.replace(STAGE, DIST_PATH)
    except BaseException:
        if backup.exists():
            shutil.rmtree(DIST_PATH, ignore_errors=True)
            os.replace(backup, DIST_PATH)
        raise

    if backup.exists():
        shutil.rmtree(backup)


def clean_dist():
    if DIST.exists():
        shutil.rmtree(DIST)

    DIST.mkdir(parents=True)
    (DIST / "assets" / "css").mkdir(parents=True)
    (DIST / "assets" / "js").mkdir(parents=True)

    shutil.copy2(ROOT / "CNAME", DIST / "CNAME")


def load_data():
    with open(CONTENT / "data.json", "r", encoding="utf-8") as f:
        return json.load(f)


def parse_frontmatter(text: str):
    """Parse simple --- yaml --- frontmatter from markdown."""
    if not text.startswith("---"):
        return {}, text

    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text

    fm_text, body = parts[1].strip(), parts[2].strip()
    fm = {}

    for line in fm_text.splitlines():
        if ":" not in line:
            continue

        key, val = line.split(":", 1)
        key, val = key.strip(), val.strip()

        # handle [a, b, c] lists
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1]
            val = [
                v.strip().strip('"')
                for v in inner.split(",")
                if v.strip()
            ]

        fm[key] = val

    return fm, body


def collect_posts():
    posts = []

    if not POSTS.exists():
        return posts

    for md_file in POSTS.glob("*.md"):
        raw = md_file.read_text(encoding="utf-8")
        fm, body = parse_frontmatter(raw)

        html_body = markdown.markdown(
            body,
            extensions=["extra", "fenced_code", "tables", "toc"],
        )

        posts.append({
            "slug": md_file.stem,
            "title": fm.get("title", md_file.stem),
            "date": fm.get("date", ""),
            "tags": fm.get("tags", []),
            "excerpt": fm.get("excerpt", ""),
            "body": html_body,
        })

    posts.sort(
        key=lambda p: (datetime.strptime(p["date"], "%B %Y"), p["slug"]),
        reverse=True,
    )

    return posts


def collect_projects(data):
    """
    Convert the projects object in data.json into a renderable list.

    page_title and page_subtitle are page-level metadata, not projects.
    Page-level settings (index_kicker, index_intro, …) and any non-object
    value are skipped as well, so new page metadata can be added freely.
    Each project can optionally define its own slug. If omitted, the
    data.json key is converted from underscores to hyphens.
    """
    projects_data = data.get("projects", {})
    project_items = []

    for project_id, project in projects_data.items():
        if project_id in ("page_title", "page_subtitle"):
            continue
        if not isinstance(project, dict) or project_id.startswith("index_"):
            continue

        item = dict(project)
        item["id"] = project_id
        item["slug"] = project.get(
            "slug",
            project_id.replace("_", "-"),
        )

        project_items.append(item)

    return project_items


def copy_assets():
    if not ASSETS.exists():
        return

    for src in ASSETS.rglob("*"):
        if src.is_file():
            rel = src.relative_to(ASSETS)
            dst = DIST / "assets" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def write_discovery_files(posts, project_items):
    """List only indexed portfolio routes; Resources Hub stays unlisted."""
    origin = "https://" + (ROOT / "CNAME").read_text(encoding="utf-8").strip()
    routes = ["/", "/projects/", "/about.html", "/blog.html"]
    routes.extend(f"/projects/{project['slug']}/" for project in project_items)
    routes.extend(f"/{post['slug']}.html" for post in posts)
    urls = "\n".join(
        f"  <url><loc>{xml_escape(origin + route)}</loc></url>" for route in routes
    )
    (DIST / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}\n</urlset>\n',
        encoding="utf-8",
    )
    (DIST / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {origin}/sitemap.xml\n",
        encoding="utf-8",
    )


def load_opportunities():
    """Load and validate content/opportunities.json.

    Validation runs before the previous build is touched: invalid data stops the
    build instead of publishing a broken dataset, and dist/ keeps the last known
    good site.
    """
    path = CONTENT / "opportunities.json"

    try:
        with open(path, "r", encoding="utf-8") as f:
            dataset = json.load(f)
    except FileNotFoundError:
        raise SystemExit(f"❌  missing dataset: {path}")
    except json.JSONDecodeError as exc:
        raise SystemExit(f"❌  {path.name} is not valid JSON: {exc}")

    errors, warnings = validate_dataset(dataset)
    for warning in warnings:
        print(f"  ! {warning}")

    if errors:
        print(f"❌  {path.name} failed validation ({len(errors)} problem(s)):", file=sys.stderr)
        for error in errors[:25]:
            print(f"    - {error}", file=sys.stderr)
        if len(errors) > 25:
            print(f"    … and {len(errors) - 25} more", file=sys.stderr)
        raise SystemExit(1)

    return dataset


def json_for_script(value) -> str:
    """Serialise a dataset for a <script type="application/json"> payload.

    `<`, `>` and `&` are escaped so a record can never close the tag early, and
    the payload is emitted once by the build rather than assembled in a template.
    """
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def guard_private_repo_links(html: str, data: dict) -> str:
    """De-link any anchor that points to a non-public project repository.

    Driven purely by the data schema: a project entry with
    ``"repository_public": false`` has its ``repo_url`` suppressions applied to
    every generated page (including blog-post bodies). Setting the flag back to
    ``true`` (or removing it) restores the links on the next build.
    """
    import re

    private_urls = [
        p["repo_url"]
        for p in (data.get("projects") or {}).values()
        if isinstance(p, dict) and p.get("repo_url") and p.get("repository_public") is False
    ]
    for url in private_urls:
        pattern = r'<a\s+href="' + re.escape(url) + r'"[^>]*>(.*?)</a>'
        html = re.sub(
            pattern,
            lambda m: re.sub(r"\s*(?:→|↗|\u2192|\u2197)\s*$", "", m.group(1).strip()),
            html,
        )
    return html


def load_scholarships():
    """Load and validate content/scholarships.json before any output is written.

    Validation sits in front of the staged build for the same reason as the
    engineering dataset: an invalid or fictional record must stop the build while
    dist/ still holds the last valid site. An empty snapshot is valid — the page
    then renders its honest empty state.
    """
    path = CONTENT / "scholarships.json"

    try:
        with open(path, "r", encoding="utf-8") as f:
            dataset = json.load(f)
    except FileNotFoundError:
        raise SystemExit(f"❌  missing dataset: {path}")
    except json.JSONDecodeError as exc:
        raise SystemExit(f"❌  {path.name} is not valid JSON: {exc}")

    errors, warnings = validate_scholarship_dataset(dataset)
    for warning in warnings:
        print(f"  ! {warning}")

    if errors:
        print(f"❌  {path.name} failed validation ({len(errors)} problem(s)):", file=sys.stderr)
        for error in errors[:25]:
            print(f"    - {error}", file=sys.stderr)
        if len(errors) > 25:
            print(f"    … and {len(errors) - 25} more", file=sys.stderr)
        raise SystemExit(1)

    # Test and prototype records are never publishable, even if one were added to
    # the canonical file by mistake. The ids, tags and titles in tools/ are all
    # marked this way, so the guard is exact rather than heuristic.
    markers = ("fixture", "fictional", "prototype")
    for record in dataset.get("records", []):
        identifier = str(record.get("scholarship_id", "")).lower()
        title = str(record.get("title", "")).lower()
        tags = [str(tag).lower() for tag in record.get("tags", [])]
        if (
            identifier.startswith("fixture-")
            or any(m in title for m in ("fixture", "fictional"))
            or any(marker in tag for tag in tags for marker in markers)
        ):
            print(
                f"❌  fictional/test record in {path.name}: {record.get('scholarship_id')!r}",
                file=sys.stderr,
            )
            raise SystemExit(1)

    return dataset


def make_env(autoescape=False):
    """Jinja environment used by the build.

    The portfolio pages keep their existing (non-autoescaped) behaviour so that
    approved rich-text content is not altered. The Resources Hub opts in to
    autoescaping because every opportunity field is externally sourced.
    """
    return Environment(
        loader=FileSystemLoader(TEMPLATES),
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=select_autoescape(["html", "xml"]) if autoescape else False,
    )


def http_url(value):
    """Return `value` only when it is an absolute http(s) URL.

    The dataset validator already enforces this, but the template is the last
    line of defence: a malformed or hand-edited record must never become a
    `javascript:` href.
    """
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return value


def offset_date(value, days):
    """Shift an ISO date or timestamp by whole days; unusable input becomes "".

    The Resources Overview expresses "the last N days" relative to the
    snapshot's own `generated_at` date rather than the visitor's clock, so the
    server-rendered and script-rendered views use the same window and a card's
    classification ages with the dataset instead of claiming to be new forever.
    """
    if not isinstance(value, str) or len(value) < 10:
        return ""
    try:
        base = date.fromisoformat(value[:10])
        return (base + timedelta(days=int(days))).isoformat()
    except (TypeError, ValueError, OverflowError):
        return ""


def make_resources_env():
    """Jinja environment for the Resources pages.

    Autoescaping is on because every opportunity and scholarship field is
    externally sourced research text. Two filters carry the presentation rules:
    `safe_url` (absolute http(s) only) and `offset_date` (whole-day shifting for
    the Overview's time windows).
    """
    env = make_env(autoescape=True)
    env.filters["safe_url"] = http_url
    env.filters["offset_date"] = offset_date
    return env


def render_resources_html(env, ctx):
    """Render templates/resources.html with a context prepared by the build."""
    tmpl = env.get_template("resources.html")
    return tmpl.render(**ctx, page="resources")


def render_site(data, posts, dataset, scholarships):
    env = make_env()

    project_items = collect_projects(data)

    # Serialised once here (not in the template) so the embedded copy is escaped
    # for a <script> context and can never break out of it.
    dataset_json = (
        json.dumps(dataset, ensure_ascii=False, sort_keys=True, indent=2)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )

    ctx = {
        **data,
        "posts": posts,
        "project_items": project_items,
        "dataset": dataset,
        "dataset_json": dataset_json,
        # Used by the server-rendered fallback so an expired deadline is never
        # presented as an actionable upcoming date.
        "today": date.today().isoformat(),
    }

    # ── standard static pages ──
    for tmpl_name, out_name in [
        ("index.html", "index.html"),
        ("about.html", "about.html"),
        ("blog.html", "blog.html"),
    ]:
        tmpl = env.get_template(tmpl_name)
        html = tmpl.render(
            **ctx,
            page=out_name.replace(".html", ""),
        )

        html = guard_private_repo_links(html, data)
        (DIST / out_name).write_text(html, encoding="utf-8")
        print(f"  ✓ {out_name}")

    # ── projects index ──
    projects_tmpl = env.get_template("projects.html")
    projects_html = projects_tmpl.render(
        **ctx,
        page="projects",
    )

    # Keep the old URL working:
    # /projects.html
    (DIST / "projects.html").write_text(
        guard_private_repo_links(projects_html, data),
        encoding="utf-8",
    )
    print("  ✓ projects.html")

    # Also create the clean projects index:
    # /projects/
    projects_dir = DIST / "projects"
    projects_dir.mkdir(parents=True, exist_ok=True)

    (projects_dir / "index.html").write_text(
        guard_private_repo_links(projects_html, data),
        encoding="utf-8",
    )
    print("  ✓ projects/index.html")

    # ── individual project detail pages ──
    # Projects that opt into the approved case-study layout render through
    # templates/casestudy.html (+ its partials); everything else keeps the
    # legacy template unchanged until its own redesign is approved.
    for project in project_items:
        slug = project["slug"]

        output_dir = DIST / "projects" / slug
        output_dir.mkdir(parents=True, exist_ok=True)

        is_case_study = bool(project.get("case_study"))
        tmpl = env.get_template("casestudy.html" if is_case_study else "project.html")
        html = tmpl.render(
            **ctx,
            project=project,
            page="project",
            home_nav=is_case_study,
        )
        html = guard_private_repo_links(html, data)

        (output_dir / "index.html").write_text(
            html,
            encoding="utf-8",
        )

        print(f"  ✓ projects/{slug}/index.html")

    # ── blog posts ──
    post_tmpl = env.get_template("post.html")

    for i, post in enumerate(posts):
        html = post_tmpl.render(
            **ctx,
            post=post,
            page="post",
            # Chronological neighbors (posts are sorted newest-first).
            next_post=posts[i - 1] if i > 0 else None,
            prev_post=posts[i + 1] if i + 1 < len(posts) else None,
        )

        html = guard_private_repo_links(html, data)
        (DIST / f"{post['slug']}.html").write_text(
            html,
            encoding="utf-8",
        )

        print(f"  ✓ {post['slug']}.html")

    # ── student resources hub ──
    # /resources/ is unlisted (noindex, not in the global nav) but it is NOT
    # private: the page, its CSS/JS and the JSON below are all public.
    #
    # This page is the one place where autoescaping is enabled: every
    # opportunity field is externally sourced research data. The `safe_url`
    # filter additionally refuses anything that is not an absolute http(s) URL.
    resources_env = make_resources_env()
    resources_html = render_resources_html(resources_env, ctx)
    resources_html = guard_private_repo_links(resources_html, data)

    resources_dir = DIST / "resources"
    resources_dir.mkdir(parents=True, exist_ok=True)
    (resources_dir / "index.html").write_text(resources_html, encoding="utf-8")
    print("  ✓ resources/index.html")

    (resources_dir / "opportunities.json").write_text(
        json.dumps(dataset, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    print("  ✓ resources/opportunities.json")

    # ── scholarships (sibling page of the hub) ──
    # /resources/scholarships/ is unlisted and noindex, like the hub itself, but
    # it is not private. It is rendered from the canonical scholarship snapshot
    # only: the prototype records in prototype/ are never loaded here.
    #
    # Autoescaping is enabled for the same reason as the hub: every record field
    # is externally sourced research text, and the `safe_url` filter refuses
    # anything that is not an absolute http(s) URL.
    scholarship_ctx = {
        **ctx,
        "scholarships": scholarships,
        "scholarships_json": json_for_script(scholarships),
    }
    scholarships_html = resources_env.get_template("resources-scholarships.html").render(
        **scholarship_ctx,
        page="resources",
    )
    scholarships_html = guard_private_repo_links(scholarships_html, data)

    scholarships_dir = resources_dir / "scholarships"
    scholarships_dir.mkdir(parents=True, exist_ok=True)
    (scholarships_dir / "index.html").write_text(scholarships_html, encoding="utf-8")
    print("  ✓ resources/scholarships/index.html")

    (resources_dir / "scholarships.json").write_text(
        json.dumps(scholarships, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    print("  ✓ resources/scholarships.json")

    # ── unified personal tracker ──
    # A third sibling page. It embeds the same two public datasets only so it can
    # label saved records; personal data is read from localStorage in the
    # browser and is never rendered into the page or written to dist/.
    tracker_html = resources_env.get_template("resources-tracker.html").render(
        **scholarship_ctx,
        page="resources",
    )
    tracker_html = guard_private_repo_links(tracker_html, data)

    tracker_dir = resources_dir / "tracker"
    tracker_dir.mkdir(parents=True, exist_ok=True)
    (tracker_dir / "index.html").write_text(tracker_html, encoding="utf-8")
    print("  ✓ resources/tracker/index.html")
    write_discovery_files(posts, project_items)


# ── main ──
def main():
    print("🔧  Building TILAK.DEV…")

    data = load_data()
    posts = collect_posts()
    project_items = collect_projects(data)

    # Validate both datasets before the previous build is touched.
    dataset = load_opportunities()
    scholarships = load_scholarships()

    print(f"📄  Found {len(posts)} blog post(s)")
    print(f"🤖  Found {len(project_items)} project(s)")
    print(f"🎓  Found {len(dataset['records'])} opportunity record(s)")
    print(f"💰  Found {len(scholarships['records'])} scholarship record(s)")

    build_into_stage(data, posts, dataset, scholarships)
    commit_output()

    print(f"\n🚀  Done. Output in: {DIST_PATH}/")
    print("    →  Deploy the 'dist/' folder to GitHub Pages.")


if __name__ == "__main__":
    main()
