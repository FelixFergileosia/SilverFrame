"""Measurable layout checks from element boxes, not from a screenshot."""

FRAME_W = 1920
FRAME_H = 1080
SUBTITLE_Y = 930
MIN_OVERLAP = 64
# Below this effective opacity an element is a dimmed backdrop, not something the viewer reads.
FAINT = 0.35

CHECKED = ["collision", "subtitle_zone", "out_of_frame", "clipped_text", "pageerror"]
NOT_CHECKED = [
    "pacing",
    "whether the picture explains itself",
    "color, contrast, and glow",
    "facts and story",
]
SKIPPED = [
    f"elements with effective opacity below {FAINT} (dimmed backdrop)",
    "elements entirely outside the frame (off camera)",
    "elements inside [data-layout-ignore]",
]

COLLECT_JS = r"""
() => {
  const selector = [
    '.callout', '.card', '.artifact', '.head', 'h1', '.headline',
    '.node', '.badge', '.steps', '.step', '.step-panel', '#steps', '[data-layout]'
  ].join(',');
  const skip = new Set(['sub', 'subText', 'hdr', 'bar', 'wires', 'over']);
  const boxes = [];
  for (const el of document.querySelectorAll(selector)) {
    if (skip.has(el.id)) continue;
    if (el.closest('[data-layout-ignore]')) continue;
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') continue;
    let opacity = 1;
    for (let node = el; node && node.nodeType === 1; node = node.parentElement) {
      opacity *= parseFloat(getComputedStyle(node).opacity || '1');
    }
    if (opacity < 0.05) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) continue;
    const ancestors = [];
    let parent = el.parentElement;
    while (parent) {
      if (parent.id) ancestors.push(parent.id);
      parent = parent.parentElement;
    }
    boxes.push({
      id: el.id || '',
      cls: typeof el.className === 'string' ? el.className : '',
      tag: el.tagName,
      x: rect.x, y: rect.y, w: rect.width, h: rect.height,
      opacity,
      text: (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 80),
      scrollW: el.scrollWidth, clientW: el.clientWidth,
      scrollH: el.scrollHeight, clientH: el.clientHeight,
      overflowX: style.overflowX, overflowY: style.overflowY,
      ancestors
    });
  }
  return boxes;
}
"""


def _name(box: dict) -> str:
    if box.get("id"):
        return f"#{box['id']}"
    cls = (box.get("cls") or "").split()
    if cls:
        return f"{box.get('tag', 'el').lower()}.{cls[0]}"
    return box.get("tag", "el").lower()


def _contains(outer: dict, inner: dict, pad: float = 2) -> bool:
    return (
        outer["x"] <= inner["x"] + pad
        and outer["y"] <= inner["y"] + pad
        and outer["x"] + outer["w"] >= inner["x"] + inner["w"] - pad
        and outer["y"] + outer["h"] >= inner["y"] + inner["h"] - pad
    )


def _ancestor(a: dict, b: dict) -> bool:
    if a.get("id") and a["id"] in b.get("ancestors", []):
        return True
    if b.get("id") and b["id"] in a.get("ancestors", []):
        return True
    return False


def _in_frame(box: dict) -> bool:
    return box["x"] < FRAME_W and box["x"] + box["w"] > 0 and box["y"] < FRAME_H and box["y"] + box["h"] > 0


def _cut_by_edge(box: dict) -> bool:
    return box["x"] < -2 or box["y"] < -2 or box["x"] + box["w"] > FRAME_W + 2 or box["y"] + box["h"] > FRAME_H + 2


def classify(boxes: list[dict], pageerrors: list[dict] | None = None) -> list[dict]:
    issues = []
    for error in pageerrors or []:
        issues.append({
            "kind": "pageerror",
            "message": error.get("message", ""),
            "line": error.get("line"),
        })
    shown = [box for box in boxes if box.get("opacity", 1) >= FAINT and _in_frame(box)]
    for box in shown:
        if _cut_by_edge(box):
            issues.append({
                "kind": "out_of_frame",
                "element": _name(box),
                "text": box.get("text", ""),
                "box": [round(box["x"], 1), round(box["y"], 1), round(box["w"], 1), round(box["h"], 1)],
            })
        bottom = box["y"] + box["h"]
        if bottom - SUBTITLE_Y > 4:
            issues.append({
                "kind": "subtitle_zone",
                "element": _name(box),
                "text": box.get("text", ""),
                "y": round(box["y"], 1),
                "bottom": round(bottom, 1),
            })
        clipped_x = box.get("overflowX") in {"hidden", "clip", "scroll", "auto"} and box.get("scrollW", 0) > box.get("clientW", 0) + 2
        clipped_y = box.get("overflowY") in {"hidden", "clip", "scroll", "auto"} and box.get("scrollH", 0) > box.get("clientH", 0) + 2
        if box.get("text") and (clipped_x or clipped_y):
            issues.append({
                "kind": "clipped_text",
                "element": _name(box),
                "text": box.get("text", ""),
            })
    for i, left in enumerate(shown):
        for right in shown[i + 1:]:
            if _ancestor(left, right) or _contains(left, right) or _contains(right, left):
                continue
            x1 = max(left["x"], right["x"])
            y1 = max(left["y"], right["y"])
            x2 = min(left["x"] + left["w"], right["x"] + right["w"])
            y2 = min(left["y"] + left["h"], right["y"] + right["h"])
            if x2 - x1 > 0 and y2 - y1 > 0 and (x2 - x1) * (y2 - y1) >= MIN_OVERLAP:
                issues.append({
                    "kind": "collision",
                    "a": _name(left),
                    "b": _name(right),
                    "text_a": left.get("text", ""),
                    "text_b": right.get("text", ""),
                })
    return issues


def _subject(issue: dict) -> tuple:
    if issue["kind"] == "collision":
        return ("collision", issue["a"], issue["b"])
    if issue["kind"] == "pageerror":
        return ("pageerror", issue.get("message", ""), issue.get("line"))
    return (issue["kind"], issue.get("element", ""))


def group(issues_by_time: dict[float, list[dict]]) -> list[dict]:
    """One row per problem, with every time it was seen. The first box or text is kept."""
    rows: dict[tuple, dict] = {}
    for stamp in sorted(issues_by_time):
        for issue in issues_by_time[stamp]:
            key = _subject(issue)
            if key not in rows:
                rows[key] = {**issue, "times": []}
            rows[key]["times"].append(stamp)
    return sorted(rows.values(), key=lambda row: (row["times"][0], row["kind"]))


def report(times: list[float], issues_by_time: dict[float, list[dict]]) -> dict:
    grouped = group(issues_by_time)
    counts: dict[str, int] = {}
    for row in grouped:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    return {
        "times_checked": len(times),
        "problems": len(grouped),
        "by_kind": counts,
        "issues": grouped,
        "checked": list(CHECKED),
        "skipped": list(SKIPPED),
        "not_checked": list(NOT_CHECKED),
    }


def raw_report(times: list[float], issues_by_time: dict[float, list[dict]]) -> dict:
    flat = []
    for stamp in times:
        for issue in issues_by_time.get(stamp, []):
            flat.append({"t": stamp, **issue})
    return {"times": times, "issues": flat}
