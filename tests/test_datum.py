from datetime import datetime

from app.main import to_date_integer


def test_datum_integer_epoche():
    # 1.1.1970 00:00:00 = 719528 Tage seit dem 1.1.0000 (wie Java Datum.toDateInteger)
    assert to_date_integer(datetime(1970, 1, 1)) == 719528 * 86400


def test_datum_integer_jahr_2000_mit_uhrzeit():
    # LocalDate.of(2000,1,1).toEpochDay() = 10957
    assert to_date_integer(datetime(2000, 1, 1, 1, 2, 3)) == (10957 + 719528) * 86400 + 3723


def test_datum_integer_wird_nicht_als_jahr_56_angezeigt():
    # Rückrechnung wie in Datum.dateIntegerToLocalDateTime: Tage = d/86400, Sekunden = d%86400
    d = to_date_integer(datetime(2026, 12, 11, 8, 27, 34))
    tage, sek = divmod(d, 86400)
    assert (tage - 719528, sek) == ((datetime(2026, 12, 11) - datetime(1970, 1, 1)).days, 8 * 3600 + 27 * 60 + 34)
