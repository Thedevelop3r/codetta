"""Renaming a genre: only that genre changes, wherever it sits in the tag, and merging never doubles it."""

import pytest

from codetta.core.genres import check_name, rename_in


@pytest.mark.parametrize(("values", "expected"), [
    (["Hip-Hop"], ["Hip Hop"]),
    (["hip-hop"], ["Hip Hop"]),  # any case
    (["Hip-Hop; Trap"], ["Hip Hop; Trap"]),  # one value, several genres: the others and the separator stay
    (["Trap, Hip-Hop | Soul"], ["Trap, Hip Hop | Soul"]),
    (["Trap", "Hip-Hop"], ["Trap", "Hip Hop"]),  # separate values
    (["Hip-Hop", "Hip Hop"], ["Hip Hop"]),  # merging: the song had both, now it has one
    (["Hip Hop; Hip-Hop; Trap"], ["Hip Hop; Trap"]),
    (["Hip-Hop; Hip Hop; Trap"], ["Hip Hop; Trap"]),
    (["Experimental Hip-Hop"], None),  # another genre that only contains the name
    (["Rock"], None),
    ([], None),
])
def test_rename_in(values, expected):
    assert rename_in(values, "Hip-Hop", "Hip Hop") == expected


def test_only_the_spelling_of_case():
    assert rename_in(["hip hop; Trap"], "Hip Hop", "Hip Hop") == ["Hip Hop; Trap"]


@pytest.mark.parametrize("bad", ["", "   ", "Rap; Trap", "Rap, Trap", "Rap | Trap", "x" * 201])
def test_names_that_cant_be_a_genre(bad):
    with pytest.raises(ValueError):
        check_name(bad)


def test_names_are_tidied():
    assert check_name("  Hip   Hop ") == "Hip Hop"
