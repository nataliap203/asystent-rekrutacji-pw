"""HTML tables (as parsed by MinerU) turned into self-contained text rows for embedding."""

from docvortex.render._internal.common.html_table import HtmlTableGrid, parse_html_tables

EMPTY_CELLS = ("", "-", "–", "—")


def _header_size(grid: HtmlTableGrid) -> int:
    """Number of header rows.

    MinerU writes header cells as `<td>`, so the size follows from the merged cells of the first
    row: a cell spanning n rows makes the header n rows deep, and a cell spanning several columns
    (a group name) needs a row with the names of these columns below it.
    """
    first = [cell for cell in grid.cells if cell.row == 0]
    depth = max(cell.rowspan for cell in first)
    grouped = len(first) > 1 and any(cell.colspan > 1 for cell in first)
    return max(depth, 2) if grouped else depth


def table_rows(html: str) -> list[str]:
    """Turns HTML tables into one text per row, readable without the rest of the table.

    - Merged cells are repeated in every row and column they cover.
    - A row becomes `"column: value; column: value"`; empty cells and dashes are skipped.
    - A two-column table becomes `"first: second"` in every row, since it is usually a list of
      properties without a header.
    - A cell spanning the whole table (a section title) is kept as it is.

    Args:
        html: HTML with at least one `<table>`.

    Returns:
        Texts of the rows, in order.

    Raises:
        HtmlTableError: If there is no table or its cells do not form a rectangle.
    """
    return [row for grid in parse_html_tables(html) for row in _grid_rows(grid)]


def _grid_rows(grid: HtmlTableGrid) -> list[str]:
    """Turns one table into texts, see `table_rows`."""
    width = grid.column_count
    values = [[""] * width for _ in range(grid.row_count)]
    for cell in grid.cells:
        text = " ".join(cell.tag.get_text(" ").split())
        for row in range(cell.row, cell.end_row + 1):
            for column in range(cell.column, cell.end_column + 1):
                values[row][column] = text
    titles = {cell.row for cell in grid.cells if cell.colspan == width}

    header_size = 0 if width <= 2 else _header_size(grid)
    header = (
        [
            " ".join(dict.fromkeys(filter(None, column)))  # a merged header cell is named once
            for column in zip(*values[:header_size], strict=True)
        ]
        or [""] * width
    )

    rows: list[str] = []
    for number, row in enumerate(values[header_size:], start=header_size):
        if number in titles:
            text = row[0]
        elif width == 2:
            text = ": ".join(value for value in row if value)
        else:
            text = "; ".join(
                f"{name}: {value}" if name else value
                for name, value in zip(header, row, strict=True)
                if value not in EMPTY_CELLS
            )
        if text:
            rows.append(text)
    return rows
