from datetime import datetime, timezone

from hmc_webcam_collector.solar import is_night, sun_elevation_deg

JUODKRANTE = (55.54596, 21.09948)


def ts(*args):
    return datetime(*args, tzinfo=timezone.utc).timestamp()


def test_december_noon_is_low_but_up():
    # 8 Dec, solar noon at 21.1 E is about 10:27 UTC; 90 - 55.5 - 22.7 = ~11.7
    elev = sun_elevation_deg(*JUODKRANTE, ts(2026, 12, 8, 10, 27))
    assert 11.0 < elev < 12.3


def test_december_evening_is_night():
    assert sun_elevation_deg(*JUODKRANTE, ts(2026, 12, 8, 20, 13)) < -30
    assert is_night(*JUODKRANTE, ts(2026, 12, 8, 20, 13), -3.0)


def test_midsummer_noon_and_white_night():
    # 21 Jun: noon about 90 - 55.5 + 23.4 = ~57.9; midnight sun only ~11 below horizon
    assert 57.0 < sun_elevation_deg(*JUODKRANTE, ts(2026, 6, 21, 10, 37)) < 58.5
    assert -12.5 < sun_elevation_deg(*JUODKRANTE, ts(2026, 6, 21, 22, 37)) < -10.0


def test_sunrise_near_zero():
    # Sunrise in Klaipeda area on 8 Dec is ~08:50 local (06:50 UTC)
    assert abs(sun_elevation_deg(*JUODKRANTE, ts(2026, 12, 8, 6, 53))) < 1.5
