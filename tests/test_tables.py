"""HTML tables turned into self-contained rows."""

import pytest
from docvortex.render._internal.common.html_table import HtmlTableError

from rag.ingestion.tables import table_rows


def table(*rows: str) -> str:
    return f"<table><tbody>{''.join(f'<tr>{row}</tr>' for row in rows)}</tbody></table>"


def test_two_level_header_section_title_and_dashes():
    html = table(
        '<td rowspan="2">Kierunki</td><td rowspan="2">MAT</td><td colspan="2">Do wyboru</td>',
        "<td>FIZ</td><td>GEO</td>",
        '<td colspan="4">Kierunki inżynierskie</td>',
        "<td>Biotechnologia</td><td>1,00</td><td>0,75</td><td>-</td>",
    )

    assert table_rows(html) == [
        "Kierunki inżynierskie",
        "Kierunki: Biotechnologia; MAT: 1,00; Do wyboru FIZ: 0,75",
    ]


def test_column_group_without_rowspan_has_names_in_the_second_row():
    html = table(
        '<td>Studia</td><td colspan="2">Liczba miejsc</td>',
        "<td>Kierunek</td><td>X 2026</td><td>II 2027</td>",
        "<td>Informatyka</td><td>80</td><td>60</td>",
    )

    assert table_rows(html) == [
        "Studia Kierunek: Informatyka; Liczba miejsc X 2026: 80; Liczba miejsc II 2027: 60"
    ]


def test_merged_cell_is_repeated_in_every_row():
    html = table(
        "<td>Kierunek</td><td>Zawód</td><td>W</td>",
        '<td rowspan="2">Elektronika</td><td>elektronik</td><td>1,00</td>',
        "<td>elektryk</td><td>0,75</td>",
    )

    assert table_rows(html) == [
        "Kierunek: Elektronika; Zawód: elektronik; W: 1,00",
        "Kierunek: Elektronika; Zawód: elektryk; W: 0,75",
    ]


def test_two_columns_are_properties_without_a_header():
    html = table(
        "<td>Język wykładowy</td><td>język  polski</td>",
        "<td>Limit miejsc</td><td>50</td>",
        "<td>Specjalność</td><td></td>",
    )

    assert table_rows(html) == ["Język wykładowy: język polski", "Limit miejsc: 50", "Specjalność"]


@pytest.mark.parametrize("html", ["bez tabeli", table("<td>a</td><td>b</td>", "<td>c</td>")])
def test_unreadable_table_raises(html):
    with pytest.raises(HtmlTableError):
        table_rows(html)
