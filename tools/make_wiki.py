"""Build the pages of the GitHub wiki from the manual, the README and CONTRIBUTING.md.

    python tools/make_wiki.py FOLDER

FOLDER is a clone of the wiki (https://github.com/Jellono/MicroView.wiki.git), or any other
folder. The script writes the pages there and does not use the network. It never deletes a
file and never commits. It ends with an error when a link or a picture does not work.

What it makes:
    - Each numbered section of docs/manual/README.md becomes one page. The headings go up one
      level, because the wiki shows the name of the page as the title.
    - Requirements.md comes from README.md, and Development.md from CONTRIBUTING.md.
    - Home.md, _Sidebar.md and _Footer.md come from the texts in this file and the list of pages.
Pictures stay in the repository, and the pages link to them there. Links between sections
become links between pages.

After a new section in the manual, add it to PAGES. Without an entry it still gets a page,
with a name and a description that come from its headings.

Author: David Libby
"""
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/Jellono/MicroView"
RAW = "https://raw.githubusercontent.com/Jellono/MicroView/main"
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".svg")
MANUAL, README, CONTRIBUTING = "docs/manual/README.md", "README.md", "CONTRIBUTING.md"

# The title of a manual section -> (page name, group in the sidebar, text in the list of pages).
START, USE, REFERENCE = "Get started", "Use the app", "Reference"
PAGES = {
    "Install and start": ("Install-and-Start", START, "Install, connect the microscope, get help in the app"),
    "The main window": ("The-Main-Window", START, "The parts of the window"),
    "Look at a part": ("Look-at-a-Part", START, "Focus, zoom, freeze, rotate"),
    "Improve the picture": ("Improve-the-Picture", USE, "Sliders, white balance, view styles, focus peaking"),
    "Calibrate": ("Calibrate", USE, "Calibrate with a ruler or a printed grid"),
    "Measure and mark": ("Measure-and-Mark", USE, "Distance, rectangle, circle, angle, area, edge snap, tolerance, "
                         "object count, lens correction"),
    "Save pictures and videos": ("Save-Pictures-and-Videos", USE, "Snapshots, video, time-lapse, focus stacking, "
                                 "height map, stitching"),
    "Inspect parts": ("Inspect-Parts", USE, "PASS / FAIL log, reports, code reader"),
    "Compare with a good part": ("Compare-with-a-Good-Part", USE,
                                 "Split, blend, difference, highlight, difference alarm"),
    "Projects": ("Projects", USE, "One file for the settings, pictures and videos of a job"),
    "Where your files are": ("File-Locations", USE, "Where your files are, and how to change the places"),
    "Themes": ("Themes", USE, "The colour themes"),
    "Keys and mouse": ("Keys-and-Mouse", REFERENCE, "All shortcuts"),
    "If something is wrong": ("Troubleshooting", REFERENCE, "What to do when something is wrong"),
}
SMALL_WORDS = {"a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with"}

HOME = """**Micro View** is a free, open-source app to view, measure and inspect parts with a USB microscope. \
It is released under the [MIT license]({repo}/blob/main/LICENSE).

![The Micro View main window]({raw}/docs/img/screen.png)

## Start here

1. On Windows, download the installer from the [releases page]({repo}/releases/latest). \
On other systems, read the [Requirements](Requirements).
2. Follow [Install and Start](Install-and-Start).
3. [Calibrate](Calibrate), so sizes show in real units.
4. [Measure and Mark](Measure-and-Mark) your part.

## All pages

| Page | Contents |
|---|---|
{pages}

## Microscope

{microscope}

## Status

- **Windows 10 and 11:** tested with a real microscope.
- **Linux and macOS:** the automated tests pass, but the app is not tested with a real microscope. \
Reports are welcome in the [issues]({repo}/issues).

Author: David Libby
"""
FOOTER = "Micro View · MIT license · [Repository]({repo}) · [Report a problem]({repo}/issues)\n"


class WikiError(Exception):
    """The wiki cannot be built. The message tells the user what to correct."""


def slug(heading):
    """Return the anchor that GitHub gives to a heading."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def split_code(text):
    """Yield (is_code, line) for each line. Code blocks must stay exactly as they are."""
    code = False
    for line in text.split("\n"):
        fence = line.lstrip().startswith("```")
        yield code or fence, line
        if fence:
            code = not code


def sections(text):
    """Return [(title, body)] for each heading of the second level."""
    out = []
    for code, line in split_code(text):
        if not code and line.startswith("## "):
            out.append((line[3:].strip(), []))
        elif out:
            out[-1][1].append(line)
    return [(t, "\n".join(body)) for t, body in out]


def cut_rule(body):
    """Return the body up to the line "---" that ends a section of the manual."""
    lines = []
    for code, line in split_code(body):
        if not code and line.strip() == "---":
            break
        lines.append(line)
    return "\n".join(lines).strip() + "\n"


def headings(body):
    """Return the titles of all headings in a text."""
    return [m.group(1).strip() for code, line in split_code(body) if not code
            for m in [re.match(r"#{2,6} (.+)", line)] if m]


def page_info(title, body):
    """Return (page name, group, description) for a section of the manual."""
    title = re.sub(r"\s*\([^)]*\)$", "", title)     # without "(Measure tab)"
    if title in PAGES:
        return PAGES[title]
    words = [w if i and w in SMALL_WORDS else w[:1].upper() + w[1:] for i, w in enumerate(title.split())]
    return re.sub(r"[^\w-]", "", "-".join(words)), USE, ", ".join(headings(body)) or title


class Links:
    """Changes the links of the source files into links for the wiki.

        anchors  (source file, anchor) -> the page of the wiki, with "#heading" when needed.
    """

    def __init__(self, root):
        """root is the top folder of the repository."""
        self.root, self.anchors = root, {}

    def add(self, source, anchor, target):
        """Note that an anchor of a source file is now at target, a page of the wiki."""
        self.anchors[source, anchor] = target

    def convert(self, body, source):
        """Return a text from the file "source" with all its links and pictures changed."""
        def markdown(m):
            """Change the target of a Markdown link."""
            return f"{m.group(1)}({self.target(m.group(2), source)})"

        def html(m):
            """Change the target in an HTML attribute (src or href)."""
            return f'{m.group(1)}"{self.target(m.group(2), source)}"'
        out = []
        for code, line in split_code(body):
            if not code:
                parts = re.split(r"(`[^`]*`)", line)      # nothing changes inside `code`
                for i in range(0, len(parts), 2):
                    parts[i] = re.sub(r"(\])\(([^)\s]+)\)", markdown, parts[i])
                    parts[i] = re.sub(r'(\b(?:src|href)=)"([^"]+)"', html, parts[i])
                line = "".join(parts)
            out.append(line)
        return "\n".join(out)

    def target(self, link, source):
        """Return the link for the wiki. Raises WikiError when the file or the heading does not exist."""
        if re.match(r"[a-z]+:", link):
            return link                   # a full address
        path, _, anchor = link.partition("#")
        file = posixpath.normpath(posixpath.join(posixpath.dirname(source), unquote(path))) if path else source
        if (file, anchor) in self.anchors:
            return self.anchors[file, anchor]
        real = self.root / file
        if file.startswith("..") or not real.exists():
            raise WikiError(f"{source}: the link '{link}' goes to a file that does not exist")
        if anchor and file.endswith(".md") and \
                anchor not in map(slug, headings(real.read_text("utf-8"))):
            raise WikiError(f"{source}: the link '{link}' goes to a heading that does not exist")
        if file.lower().endswith(PICTURES):
            return f"{RAW}/{quote(file)}"
        return f"{REPO}/{'tree' if real.is_dir() else 'blob'}/main/{quote(file)}" + (f"#{anchor}" if anchor else "")


def heading_up(body):
    """Move each heading up one level: ### becomes ##."""
    return "\n".join(line[1:] if not code and re.match(r"#{3,6} ", line) else line for code, line in split_code(body))


def around(names, i):
    """Return the line at the end of page i with links to the page before it, Home and the page after it."""
    def link(k, text):
        """Return a list with the link to page k, or an empty list when there is no such page."""
        return [f"[{text.format(names[k].replace('-', ' '))}]({names[k]})"] if 0 <= k < len(names) else []
    return "\n---\n\n" + " | ".join([*link(i - 1, "← {}"), "[Home](Home)", *link(i + 1, "{} →")]) + "\n"


def build(root=ROOT):
    """Return all pages as {file name: text}. Raises WikiError when something in the sources is wrong."""
    root = Path(root)
    text = {f: (root / f).read_text("utf-8") for f in (MANUAL, README, CONTRIBUTING)}
    readme, links = dict(sections(text[README])), Links(root)
    for needed in ("Requirements", "Microscope", "macOS and Linux"):
        if needed not in readme:
            raise WikiError(f"README.md has no section '{needed}'")

    # First give each heading its place in the wiki. Then the links can be changed.
    manual = []                           # (page, group, description, body)
    for title, body in sections(text[MANUAL]):
        m = re.match(r"\d+\.\s+(.+)", title)
        if not m:
            continue                      # the table of contents: the sidebar takes its place
        body = cut_rule(body)
        page, group, about = page_info(m.group(1), body)
        manual.append((page, group, about, body))
        links.add(MANUAL, slug(title), page)
        for h in headings(body):
            links.add(MANUAL, slug(h), f"{page}#{slug(h)}")
    names = [m[0] for m in manual]
    if not manual or len(set(names)) < len(names):
        raise WikiError(f"{MANUAL}: there are no numbered sections, or two of them have the same page name")
    for title, page in (("Requirements", "Requirements"), ("macOS and Linux", "Requirements#macos-and-linux"),
                        ("Microscope", "Home#microscope")):
        links.add(README, slug(title), page)
    for h in headings(readme["Requirements"]):
        links.add(README, slug(h), f"Requirements#{slug(h)}")
    links.add(README, "", REPO)

    pages = {f"{page}.md": heading_up(links.convert(body, MANUAL)).rstrip() + "\n" + around(names, i)
             for i, (page, _, _, body) in enumerate(manual)}
    pages["Requirements.md"] = (
        "> **Windows:** the [installer](Install-and-Start) includes Python and all packages. The lists below are for a "
        "start from the source.\n\n" + heading_up(links.convert(readme["Requirements"], README)).strip()
        + "\n\n## macOS and Linux\n\n" + links.convert(readme["macOS and Linux"], README).strip() + "\n")
    pages["Development.md"] = (
        f"Micro View is open source under the [MIT license]({REPO}/blob/main/LICENSE). Contributions are welcome.\n\n"
        + "\n".join(f"## {t}\n{links.convert(b, CONTRIBUTING)}"
                    for t, b in sections(text[CONTRIBUTING])).strip() + "\n")

    entries = [("Requirements", START, "What each system needs"), *[m[:3] for m in manual],
               ("Development", REFERENCE, "Contribute, run the tests, the layout of the code")]
    rows = "\n".join(f"| [{p.replace('-', ' ')}]({p}) | {about} |" for p, _, about in entries)
    pages["Home.md"] = HOME.format(repo=REPO, raw=RAW, pages=rows,
                                   microscope=links.convert(readme["Microscope"], README).strip())
    bar = ["**[Micro View](Home)**"]
    for group in (START, USE, REFERENCE):
        bar += ["", f"**{group}**", *[f"- [{p.replace('-', ' ')}]({p})" for p, g, _ in entries if g == group]]
    pages["_Sidebar.md"] = "\n".join(bar) + "\n"
    pages["_Footer.md"] = FOOTER.format(repo=REPO)
    problems = check(pages, root)
    if problems:
        raise WikiError("\n".join(problems))
    return pages


def check(pages, root=ROOT):
    """Return a list of the links and pictures in the pages that do not work. It does not use the network."""
    anchors = {name[:-3]: {slug(h) for h in headings(text)} for name, text in pages.items()}
    problems = []
    for name, text in pages.items():
        plain = "\n".join(re.sub(r"`[^`]*`", "", line) for code, line in split_code(text) if not code)
        found = re.findall(r"\]\(([^)\s]+)\)", plain) + re.findall(r'\b(?:src|href)="([^"]+)"', plain)
        for link in found:
            for start in (f"{RAW}/", f"{REPO}/blob/main/", f"{REPO}/tree/main/"):
                if link.startswith(start) and not (Path(root) / unquote(link[len(start):].partition("#")[0])).exists():
                    problems.append(f"{name}: '{link}' does not exist in the repository")
            if re.match(r"[a-z]+:", link):
                continue
            page, _, anchor = link.partition("#")
            page = page or name[:-3]
            if page not in anchors or (anchor and anchor not in anchors[page]):
                problems.append(f"{name}: the link '{link}' goes to a page or a heading that does not exist")
    return problems


def main(args):
    """Write the pages to the folder in args. Returns the exit code."""
    if len(args) != 1 or args[0].startswith("-"):
        print(__doc__.split("\n\n")[1].strip(), file=sys.stderr)
        return 2
    try:
        pages = build()
    except (WikiError, OSError) as e:
        print(f"The wiki was not built:\n{e}", file=sys.stderr)
        return 1
    folder = Path(args[0])
    folder.mkdir(parents=True, exist_ok=True)
    changed = 0
    for name, text in pages.items():
        new, file = text.encode("utf-8"), folder / name
        if not file.is_file() or file.read_bytes().replace(b"\r\n", b"\n") != new:
            file.write_bytes(new)
            changed += 1
    print(f"{len(pages)} pages, {changed} changed. All links and pictures are correct.")
    old = sorted(p.name for p in folder.glob("*.md") if p.name not in pages)
    if old:
        print("These pages do not come from the manual. Delete them if they are old: " + ", ".join(old))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
