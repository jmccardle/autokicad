"""SVG visualization of placement state.

Renders component rectangles color-coded by module, with labels,
board outline, and optional annotations.  No external dependencies.
"""

from __future__ import annotations

from pathlib import Path

from .model import BBox, BoardOutline, Component, ComponentPlacement
from .module_graph import ModuleGraph


# Module color palette — distinct, readable on white background
_COLORS = [
    "#4E79A7",  # steel blue
    "#F28E2B",  # orange
    "#E15759",  # red
    "#76B7B2",  # teal
    "#59A14F",  # green
    "#EDC948",  # gold
    "#B07AA1",  # purple
    "#FF9DA7",  # pink
    "#9C755F",  # brown
    "#BAB0AC",  # grey
]

_LOCKED_COLOR = "#666666"
_BOARD_COLOR = "#F5F5F0"
_BOARD_STROKE = "#333333"
_OVERLAP_COLOR = "rgba(255,0,0,0.25)"


def render_placement_svg(
    placements: list[ComponentPlacement],
    components: list[Component],
    outline: BoardOutline,
    graph: ModuleGraph | None = None,
    title: str = "",
    show_overlaps: bool = True,
    scale: float = 6.0,
    margin: float = 15.0,
) -> str:
    """Render placement state as an SVG string.

    Args:
        placements: Component positions.
        components: Full component list (for dimensions).
        outline: Board outline.
        graph: Module graph for color-coding (None = all grey).
        title: Title text above the board.
        show_overlaps: Highlight overlapping regions in red.
        scale: Pixels per mm.
        margin: SVG margin in pixels.
    """
    comp_map = {c.reference: c for c in components}
    board = outline.bbox

    # Build module→color and ref→module mappings
    ref_to_module: dict[str, str] = {}
    module_color: dict[str, str] = {}
    if graph:
        for i, mod in enumerate(graph.modules):
            color = _COLORS[i % len(_COLORS)]
            module_color[mod.name] = color
            for mc in mod.components:
                ref_to_module[mc.ref] = mod.name

    # SVG dimensions
    svg_w = board.w * scale + 2 * margin
    svg_h = board.h * scale + 2 * margin + (30 if title else 0)
    title_offset = 25 if title else 0

    def tx(x: float) -> float:
        return margin + (x - board.x) * scale

    def ty(y: float) -> float:
        return margin + title_offset + (y - board.y) * scale

    lines: list[str] = []
    lines.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{svg_w:.0f}" height="{svg_h:.0f}" '
        f'viewBox="0 0 {svg_w:.0f} {svg_h:.0f}">'
    )
    lines.append('<style>')
    lines.append('  text { font-family: monospace; }')
    lines.append('  .label { font-size: 9px; fill: white; text-anchor: middle; dominant-baseline: central; font-weight: bold; }')
    lines.append('  .label-dark { font-size: 9px; fill: #333; text-anchor: middle; dominant-baseline: central; font-weight: bold; }')
    lines.append('  .title { font-size: 14px; fill: #333; font-weight: bold; }')
    lines.append('  .legend { font-size: 10px; fill: #555; }')
    lines.append('  .dim { font-size: 8px; fill: #999; text-anchor: middle; }')
    lines.append('</style>')

    # Background
    lines.append(f'<rect width="{svg_w}" height="{svg_h}" fill="white"/>')

    # Title
    if title:
        lines.append(f'<text x="{margin}" y="18" class="title">{_esc(title)}</text>')

    # Board outline
    bx, by = tx(board.x), ty(board.y)
    bw, bh = board.w * scale, board.h * scale
    lines.append(
        f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" '
        f'fill="{_BOARD_COLOR}" stroke="{_BOARD_STROKE}" stroke-width="2" '
        f'stroke-dasharray="4,2"/>'
    )
    # Board dimensions
    lines.append(
        f'<text x="{bx + bw/2:.1f}" y="{by + bh + 12:.1f}" class="dim">'
        f'{board.w:.0f} × {board.h:.0f} mm</text>'
    )

    # Build rect data for overlap detection
    rects: list[tuple[str, float, float, float, float]] = []  # ref, x1, y1, x2, y2
    for p in placements:
        c = comp_map.get(p.reference)
        if c is None:
            continue
        if p.orientation in (90, 270):
            w, h = c.bbox_h, c.bbox_w
        else:
            w, h = c.bbox_w, c.bbox_h
        rects.append((p.reference, p.x - w/2, p.y - h/2, p.x + w/2, p.y + h/2))

    # Draw overlap regions
    if show_overlaps:
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                _, x1a, y1a, x2a, y2a = rects[i]
                _, x1b, y1b, x2b, y2b = rects[j]
                ox1 = max(x1a, x1b)
                oy1 = max(y1a, y1b)
                ox2 = min(x2a, x2b)
                oy2 = min(y2a, y2b)
                if ox2 > ox1 and oy2 > oy1:
                    lines.append(
                        f'<rect x="{tx(ox1):.1f}" y="{ty(oy1):.1f}" '
                        f'width="{(ox2-ox1)*scale:.1f}" height="{(oy2-oy1)*scale:.1f}" '
                        f'fill="{_OVERLAP_COLOR}" stroke="red" stroke-width="0.5"/>'
                    )

    # Draw components
    for p in placements:
        c = comp_map.get(p.reference)
        if c is None:
            continue
        if p.orientation in (90, 270):
            w, h = c.bbox_h, c.bbox_w
        else:
            w, h = c.bbox_w, c.bbox_h

        mod_name = ref_to_module.get(p.reference, "")
        color = module_color.get(mod_name, _LOCKED_COLOR)

        # Use lighter fill for small passives, full for anchors
        is_light = w * h < 10  # small components get lighter fill

        rx = tx(p.x - w/2)
        ry = ty(p.y - h/2)
        rw = w * scale
        rh = h * scale

        opacity = "0.7" if is_light else "0.85"
        lines.append(
            f'<rect x="{rx:.1f}" y="{ry:.1f}" width="{rw:.1f}" height="{rh:.1f}" '
            f'fill="{color}" fill-opacity="{opacity}" '
            f'stroke="{color}" stroke-width="1" rx="1"/>'
        )

        # Label
        label_class = "label" if not is_light else "label"
        cx_px = tx(p.x)
        cy_px = ty(p.y)
        # Truncate label if component is tiny
        label = p.reference
        if rw < 20:
            label = p.reference.replace("_", "")
        lines.append(
            f'<text x="{cx_px:.1f}" y="{cy_px:.1f}" class="{label_class}">'
            f'{_esc(label)}</text>'
        )

    # Legend
    if graph:
        ly = svg_h - margin + 5
        lx = margin
        # Only show if there's room below the board
        if ly < svg_h:
            pass  # Legend would go here if we add space

    lines.append('</svg>')
    return '\n'.join(lines)


def save_placement_svg(
    path: str | Path,
    placements: list[ComponentPlacement],
    components: list[Component],
    outline: BoardOutline,
    graph: ModuleGraph | None = None,
    title: str = "",
    **kwargs,
) -> str:
    """Render and save placement SVG to a file."""
    svg = render_placement_svg(placements, components, outline, graph, title, **kwargs)
    Path(path).write_text(svg)
    return str(path)


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
