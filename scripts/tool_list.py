"""Print the list of tools as Markdown (used in README.md)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import tools  # noqa: E402,F401
from server.registry import CATEGORIES, public_tools  # noqa: E402

ts = public_tools()
for cid, cname in CATEGORIES:
    if cid == "popular":
        continue
    items = [t for t in ts if t["category"] == cid]
    if not items:
        continue
    print(f"**{cname}** ({len(items)}): " + ", ".join(t["name"] for t in items) + "\n")
