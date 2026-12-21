"""Conversion of exam results to points P (`points`)."""

import pytest

from rag.calculator import (
    SYSTEMS,
    KwalifikacjaError,
    find_major,
    kwalifikacja,
    load_data,
    points,
    technik_points,
)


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


# --- kwalifikacja ---------------------------------------------------------------------------

STAC = "stacjonarne"


def pk(*args, **kwargs):
    return kwalifikacja(*args, **kwargs)


def test_data_files_are_consistent():
    majors = load_data()

    assert len(majors) == 78
    assert sum(len(m.zawody) for m in majors) == 311
    assert all({"MAT", "JO"} <= m.wagi.keys() for m in majors)


def test_c1_informatyka():
    result = pk("Informatyka", STAC, "Warszawa", {"MAT": 80, "FIZ": 60, "JO": 70})

    assert result.pk == 157.5
    assert result.wybrany == "FIZ"
    assert [s.nazwa for s in result.skladniki] == ["MAT", "FIZ", "JO"]
    assert result.zrodlo == (
        "Studia stacjonarne I stopnia oraz jednolite studia magisterskie 2026_2027.pdf#p20",
    )


def test_c2_basic_foreign_language_uses_points_from_points():
    jo = points("matura", 90, poziom="podstawowy")

    assert pk("Informatyka Stosowana", STAC, None, {"MAT": 90, "INF": 85, "JO": jo}).pk == 186.25


def test_c3_best_choice_subject_wins():
    result = pk("Mechatronika", STAC, None, {"MAT": 70, "FIZ": 50, "CHEM": 90, "JO": 80})

    assert (result.pk, result.wybrany) == (140, "FIZ")


def test_c4_tie_goes_to_the_better_result():
    result = pk("Biotechnologia", STAC, None, {"MAT": 75, "BIOL": 88, "CHEM": 60, "JO": 90})

    assert (result.pk, result.wybrany) == (185.5, "BIOL")


def test_c5_c6_non_standard_weights():
    assert (
        pk("Inżynieria i Analiza Danych", STAC, None, {"MAT": 80, "INF": 90, "JO": 100}).pk == 192.5
    )
    assert pk("Matematyka", STAC, None, {"MAT": 60, "FIZ": 70, "JO": 80}).pk == 145


def test_c7_licencjat_basic_math():
    wyniki = {"MAT": points("matura", 80, poziom="podstawowy"), "WOS": 70, "JO": 90}

    assert pk("Administracja Zarządcza", STAC, None, wyniki).pk == 150


def test_c8_geography_wins_on_spatial_planning():
    wyniki = {"MAT": 65, "GEO": 90, "FIZ": 70, "JO": 60}

    assert pk("Gospodarka Przestrzenna", STAC, None, wyniki).pk == 170


def test_c9_technician_diploma_wins():
    diploma = technik_points([86, 91, 77])
    result = pk(
        "Elektronika", STAC, None, {"MAT": 70, "FIZ": 60, "JO": 80}, ("Technik elektronik", diploma)
    )

    assert diploma == 85
    assert (result.pk, result.wybrany) == (175, "technik: Technik elektronik")
    assert result.zrodlo[1].endswith("#p22")


def test_c10_technician_weight_075():
    result = pk(
        "Budownictwo",
        STAC,
        "Warszawa",
        {"MAT": 70, "FIZ": 55, "JO": 60},
        ("technik budownictwa", technik_points([81, 88])),
    )

    assert (result.pk, result.wybrany) == (148.75, "technik: Technik budownictwa")


def test_c11_single_diploma_result_with_symbol():
    result = pk("Transport", STAC, None, {"MAT": 60, "GEO": 80, "JO": 70}, ("333107", 90))

    assert result.pk == 167.5


def test_diploma_not_chosen_when_subject_is_better():
    result = pk(
        "Elektronika", STAC, None, {"MAT": 70, "FIZ": 95, "JO": 80}, ("Technik elektronik", 85)
    )

    assert result.wybrany == "FIZ"
    assert len(result.zrodlo) == 1


def test_c12_ib():
    wyniki = {
        "MAT": points("ib", 6, poziom="HL"),
        "FIZ": points("ib", 5, poziom="HL"),
        "JO": points("ib", jezyk_obcy=True),
    }

    assert pk("Informatyka Stosowana", STAC, None, wyniki).pk == 182


def test_c14_european_baccalaureate():
    wyniki = {
        "MAT": points("eb", 8.5),
        "FIZ": points("eb", 7.2),
        "JO": points("eb", jezyk_obcy=True),
    }

    assert pk("Mechanika i Budowa Maszyn", STAC, "Warszawa", wyniki).pk == 182


def test_c15_bilingual_foreign_language_capped_at_100():
    wyniki = {"MAT": 80, "INF": 70, "JO": points("dwujezyczna", 84)}

    assert wyniki["JO"] == 100
    assert pk("Telekomunikacja", STAC, None, wyniki).pk == 175


def test_c17_old_matura_six_point_scale():
    wyniki = {
        "MAT": points("stara_matura", "bardzo dobry"),
        "FIZ": points("stara_matura", "celujący"),
        "JO": points("stara_matura", "dobry"),
    }

    assert pk("Fizyka Techniczna", STAC, None, wyniki).pk == 202.5


def test_c18_other_foreign_certificate():
    wyniki = {
        "MAT": points("inne_zagraniczne", 16, maks=20),
        "FIZ": points("inne_zagraniczne", 18, maks=20),
        "JO": points("inne_zagraniczne", jezyk_obcy=True),
    }

    assert pk("Energetyka", STAC, "Warszawa", wyniki).pk == 195


def test_c13_competition_gives_100():
    result = pk(
        "Inżynieria Chemiczna i Procesowa",
        STAC,
        None,
        {"MAT": 75, "CHEM": 55, "JO": 80},
        konkurs=["chem"],
    )

    assert result.pk == 195


def test_c16_matura_2005():
    wyniki = {
        "MAT": points("matura_2005_2006", podstawowy=80, rozszerzony=60),
        "GEO": points("matura_2005_2006", podstawowy=80, rozszerzony=70),
        "JO": points("matura_2005_2006", podstawowy=90),
    }

    assert pk("Inżynieria Środowiska", STAC, "Warszawa", wyniki).pk == 151


def test_c19_plock():
    assert (
        pk(
            "Przemysłowe Zastosowania Informatyki", STAC, "Płock", {"MAT": 70, "INF": 90, "JO": 80}
        ).pk
        == 177.5
    )


def test_c20_part_time_management():
    wyniki = {"MAT": 50, "GEO": 60, "JO": 90}

    assert pk("Zarządzanie", "niestacjonarne", "Warszawa", wyniki).pk == 140


def test_missing_math_or_foreign_language():
    with pytest.raises(KwalifikacjaError, match="matematyki"):
        pk("Informatyka", STAC, None, {"FIZ": 60, "JO": 70})
    with pytest.raises(KwalifikacjaError, match="języka obcego"):
        pk("Informatyka", STAC, None, {"MAT": 60, "FIZ": 60})


def test_no_choice_subject_with_weight_lists_the_available_ones():
    with pytest.raises(KwalifikacjaError, match="przedmiotu do wyboru.*FIZ") as error:
        pk("Informatyka", STAC, None, {"MAT": 60, "WOS": 70, "JO": 70})
    assert "WOS" not in str(error.value).split("liczą się")[1]


def test_subject_without_weight_is_reported_as_skipped():
    result = pk("Informatyka", STAC, None, {"MAT": 60, "FIZ": 50, "WOS": 99, "JO": 70})

    assert result.pominiete == ("WOS",)


def test_profession_not_accepted_on_major():
    with pytest.raises(KwalifikacjaError, match="nie jest uwzględniany"):
        pk("Elektronika", STAC, None, {"MAT": 70, "FIZ": 60, "JO": 80}, ("Technik budownictwa", 80))
    with pytest.raises(KwalifikacjaError, match="nie liczy się dyplom"):
        pk(
            "Biotechnologia",
            STAC,
            None,
            {"MAT": 70, "BIOL": 60, "JO": 80},
            ("Technik analityk", 80),
        )


def test_invalid_subject_code_and_value():
    with pytest.raises(KwalifikacjaError, match="Nieznany przedmiot"):
        pk("Informatyka", STAC, None, {"MAT": 60, "XYZ": 60, "JO": 70})
    with pytest.raises(ValueError, match="poza zakresem"):
        pk("Informatyka", STAC, None, {"MAT": 160, "FIZ": 60, "JO": 70})


# --- major matching -------------------------------------------------------------------------


def test_matching_ignores_case_spaces_and_diacritics():
    assert (
        find_major("  informatyka   STOSOWANA ", STAC, "Warszawa").nazwa == "Informatyka Stosowana"
    )
    assert find_major("civil engineering", STAC).nazwa == "Civil Engineering"
    assert find_major("Inzynieria srodowiska", STAC, "Warszawa").miejsce == "Warszawa"


def test_english_major_has_the_same_weights_as_the_polish_one():
    polish = find_major("Budownictwo", STAC, "Warszawa")
    english = find_major("Civil Engineering")

    assert english.wagi == polish.wagi
    assert english.zrodlo == polish.zrodlo


def test_english_major_has_the_same_technician_professions():
    for polish, english in [("Budownictwo", "Civil Engineering"), ("Mechatronika", "Mechatronics")]:
        assert find_major(english, STAC).zawody == find_major(polish, STAC, "Warszawa").zawody
        assert find_major(english, STAC).zawody

    result = pk(
        "Civil Engineering",
        STAC,
        None,
        {"MAT": 70, "FIZ": 55, "JO": 60},
        ("Technik budownictwa", 85),
    )
    assert result.pk == 148.75


def test_ambiguous_major_returns_options_instead_of_guessing():
    with pytest.raises(KwalifikacjaError, match="niejednoznaczny") as error:
        find_major("Budownictwo")

    assert set(error.value.opcje) == {
        "Budownictwo (stacjonarne, Warszawa)",
        "Budownictwo (stacjonarne, Płock)",
        "Budownictwo (niestacjonarne, Warszawa)",
        "Budownictwo (niestacjonarne, Płock)",
    }
    with pytest.raises(KwalifikacjaError, match="niejednoznaczny"):
        find_major("Budownictwo", STAC)


def test_unknown_major_suggests_similar_names():
    with pytest.raises(KwalifikacjaError, match="Nie znaleziono") as error:
        find_major("Informatyka Stosowna", STAC)

    assert "Informatyka Stosowana" in error.value.opcje


def test_major_unavailable_in_given_form():
    with pytest.raises(KwalifikacjaError, match="nie jest dostępny") as error:
        find_major("Biotechnologia", "niestacjonarne")

    assert error.value.opcje == ("Biotechnologia (stacjonarne, Warszawa)",)


def test_architecture_is_not_found():
    with pytest.raises(KwalifikacjaError, match="Nie znaleziono"):
        find_major("Architektura")


def test_unknown_form_and_place():
    with pytest.raises(KwalifikacjaError, match="Nieznana forma"):
        find_major("Informatyka", "zaoczne")
    with pytest.raises(KwalifikacjaError, match="miejsce"):
        find_major("Informatyka", STAC, "Kraków")
