"""Conversion of exam results to points P (`points`)."""

import pytest

from rag.calculator import SYSTEMS, points, technik_points


def test_technik_single_result_is_taken_as_is():
    assert technik_points([87]) == 87
    assert technik_points([72.5]) == 72.5


def test_technik_mean_is_rounded_up():
    assert technik_points([70, 71]) == 71
    assert technik_points([80, 90]) == 85
    assert technik_points([60, 61, 61]) == 61


def test_technik_exact_mean_is_not_rounded_up_by_float_noise():
    assert technik_points([70.1, 69.9]) == 70
    assert technik_points([100, 100, 100]) == 100


def test_technik_rejects_empty_and_out_of_range():
    with pytest.raises(ValueError, match="co najmniej jeden"):
        technik_points([])
    with pytest.raises(ValueError, match="poza zakresem"):
        technik_points([80, 120])


def test_matura_extended_and_basic():
    assert points("matura", 80) == 80
    assert points("matura", 80, poziom="rozszerzony") == 80
    assert points("matura", 80, poziom="podstawowy") == 40


def test_matura_rejects_out_of_range_and_missing():
    with pytest.raises(ValueError, match="poza zakresem"):
        points("matura", 101)
    with pytest.raises(ValueError, match="Podaj"):
        points("matura")
    with pytest.raises(ValueError, match="poziom"):
        points("matura", 50, poziom="średni")


def test_matura_2005_2006_weights_levels():
    assert points("matura_2005_2006", podstawowy=80, rozszerzony=50) == pytest.approx(62.0)


def test_matura_2005_2006_missing_extended_counts_as_zero():
    assert points("matura_2005_2006", podstawowy=80) == pytest.approx(32.0)


def test_bilingual_is_125_percent_capped_at_100():
    assert points("dwujezyczna", 80) == 100
    assert points("dwujezyczna", 60) == 75
    assert points("dwujezyczna", 95) == 100


@pytest.mark.parametrize(
    ("grade", "expected"),
    [("celujący", 100), ("bardzo dobry", 85), ("dobry", 70), ("dostateczny", 50)]
    + [("mierny", 30), ("dopuszczający", 30), (6, 100), (5, 85), (4, 70), (3, 50), (2, 30)],
)
def test_old_matura_six_point_scale(grade, expected):
    assert points("stara_matura", grade) == expected


@pytest.mark.parametrize(
    ("grade", "expected"),
    [("bardzo dobry", 100), ("dobry", 70), ("dostateczny", 30), (5, 100), (4, 70), (3, 30)],
)
def test_old_matura_four_point_scale(grade, expected):
    assert points("stara_matura", grade, skala=4) == expected


def test_old_matura_averages_written_and_oral_points():
    assert points("stara_matura", "bardzo dobry", ustna="dobry") == pytest.approx(77.5)


def test_old_matura_rejects_grade_missing_from_scale():
    with pytest.raises(ValueError, match="Nieznana ocena"):
        points("stara_matura", "celujący", skala=4)
    with pytest.raises(ValueError, match="Nieznana ocena"):
        points("stara_matura", "mierny", skala=4)
    with pytest.raises(ValueError, match="Skala"):
        points("stara_matura", 4, skala=5)  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    ("level", "grade", "expected"),
    [("HL", 7, 100), ("HL", 6, 86), ("HL", 5, 71), ("HL", 4, 57), ("HL", 3, 43)]
    + [("SL", 7, 60), ("SL", 6, 51), ("SL", 5, 43), ("SL", 4, 34), ("SL", 3, 26)],
)
def test_ib_rounds_to_integers(level, grade, expected):
    assert points("ib", grade, poziom=level) == expected


def test_ib_requires_level_and_valid_grade():
    with pytest.raises(ValueError, match="poziom"):
        points("ib", 5)
    with pytest.raises(ValueError, match="poza zakresem"):
        points("ib", 8, poziom="HL")


def test_eb_is_ten_times_the_grade():
    assert points("eb", 8.5) == 85
    with pytest.raises(ValueError, match="poza zakresem"):
        points("eb", 11)


def test_eastern_systems_take_the_result_as_is():
    assert points("wschodnia", 87) == 87


@pytest.mark.parametrize(
    ("grade", "level", "expected"),
    [("A*", "A", 100), ("a", "A", 90), ("B", "A", 75), ("E", "A", 30), ("A*", "AS", 50)],
)
def test_uk(grade, level, expected):
    assert points("uk", grade, poziom=level) == expected


def test_uk_default_level_is_a_level():
    assert points("uk", "C") == 60


@pytest.mark.parametrize(
    ("grade", "expected"),
    [("H1", 100), ("h2", 89), ("H8", 0), ("O1", 50), ("O3", 39.5), ("O7", 19.5)],
)
def test_ireland(grade, expected):
    assert points("irlandia", grade) == pytest.approx(expected)


def test_ireland_rejects_unknown_grades():
    with pytest.raises(ValueError, match="Nieznana ocena"):
        points("irlandia", "O8")
    with pytest.raises(ValueError, match="Nieznana ocena"):
        points("irlandia", "X1")


@pytest.mark.parametrize(
    ("grade", "level", "expected"),
    [("A", "rozszerzony", 100), ("(A+)", "rozszerzony", 100), ("B+", "rozszerzony", 87)]
    + [("A-", "rozszerzony", 94), ("D-", "rozszerzony", 30), ("B", "podstawowy", 64)]
    + [("A", "podstawowy", 80), ("C-", "podstawowy", 43.2)],
)
def test_usa(grade, level, expected):
    assert points("usa", grade, poziom=level) == pytest.approx(expected)


def test_usa_default_level_is_extended():
    assert points("usa", "B") == 80


def test_other_foreign_scales_to_100():
    assert points("inne_zagraniczne", 4, maks=5) == 80
    assert points("inne_zagraniczne", 17, maks=20) == pytest.approx(85)


def test_other_foreign_requires_a_maximum():
    with pytest.raises(ValueError, match="maks"):
        points("inne_zagraniczne", 4)
    with pytest.raises(ValueError, match="poza zakresem"):
        points("inne_zagraniczne", 6, maks=5)


@pytest.mark.parametrize("system", ["ib", "eb", "wschodnia", "inne_zagraniczne"])
def test_foreign_language_gets_100_in_systems_with_that_rule(system):
    assert points(system, jezyk_obcy=True) == 100


@pytest.mark.parametrize(("system", "grade"), [("uk", "C"), ("irlandia", "H5"), ("usa", "B")])
def test_foreign_language_is_converted_normally_in_uk_ireland_usa(system, grade):
    assert points(system, grade, jezyk_obcy=True) == points(system, grade)


def test_unknown_system_lists_the_available_ones():
    with pytest.raises(ValueError, match="Nieznany system") as error:
        points("matura_xyz")  # ty: ignore[invalid-argument-type]
    assert all(system in str(error.value) for system in SYSTEMS)
