from kollabor_voice.spoken_form import spoken_form


def test_decimal_percent_is_said_in_words():
    assert spoken_form("The rate is 12.5%.") == "The rate is twelve point five percent."
    assert spoken_form("It is 0.36 % faster.") == "It is zero point thirty-six percent faster."
