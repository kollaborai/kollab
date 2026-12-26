from kollabor_engine.phone_notify import first_sentence


def test_first_sentence_stops_before_closing_quote():
    assert first_sentence('"Login fixed." A second sentence follows.') == '"Login fixed."'
