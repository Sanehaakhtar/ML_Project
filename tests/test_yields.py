from aabflow.data import yields

TEXT = """WHEAT AREA IN '000' ACRES
T.T. Singh              409                  409    417                  417
Jhang                   780      22        802    770      25        795
WHEAT PRODUCTION '000' TONNES
T.T. Singh               582.54                582.54    569.97                 569.97
Jhang                   1006.6   7.4      1014.0   904.4    8.5      912.9
WHEAT AV: YIELD IN MDS / ACRE
T.T. Singh              38.16               38.16   36.62               36.62
Jhang                   32.27    8.40      31.61   29.36    8.50      28.71
WHEAT AREA IN '000' HECT
T.T. Singh              165.52                165.52    168.75                168.75
Jhang                   315.66   8.90      324.56   311.61   10.12     321.73
WHEAT YIELD IN KGS / HECTARES
T.T. Singh              3520               3520    3378              3378
Jhang                   3189     830       3124    2901     840      2837
"""


def test_parse_takes_the_fifth_table_and_checks_it(tmp_path, monkeypatch):
    class R:
        stdout = TEXT

    monkeypatch.setattr(yields.subprocess, "run", lambda *a, **k: R())
    rows = yields.parse(tmp_path / "x.pdf", "2016-17")
    got = {(r["district_key"], r["season"]): r["yield_kg_ha"] for r in rows}
    assert got[("ttsingh", 2016)] == 3520
    assert got[("ttsingh", 2015)] == 3378
    assert got[("jhang", 2016)] == 3124  # total, although unirrigated yield is below 1000
    assert got[("jhang", 2015)] == 2837


def test_rows_that_disagree_with_production_over_area_are_dropped(tmp_path, monkeypatch):
    class R:
        stdout = TEXT.replace("3520               3520", "3520               4520")

    monkeypatch.setattr(yields.subprocess, "run", lambda *a, **k: R())
    got = {(r["district_key"], r["season"]) for r in yields.parse(tmp_path / "x.pdf", "2016-17")}
    assert ("ttsingh", 2016) not in got and ("ttsingh", 2015) in got
