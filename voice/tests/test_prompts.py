

def test_date_context_resolves_next_week_weekday():
    import datetime

    from prompts import date_context

    block = date_context("America/Chicago", datetime.date(2026, 12, 8))
    assert "Today is Tuesday, December 8th, 2026." in block
    assert "Wednesday 9th December = 2026-12-09 (tomorrow, this week)" in block
    assert "Wednesday 16th December = 2026-12-16 (next week)" in block
    assert "Never ask the caller for a date" in block


def test_build_prompt_includes_dates():
    from prompts import build_prompt

    assert "DATES\nToday is " in build_prompt(business_name="Acme", service_type="demo")
