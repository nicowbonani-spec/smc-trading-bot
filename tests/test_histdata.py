import numpy as np

from smcbot.data.histdata import parse


def test_parse_converts_fixed_est_to_utc_and_builds_ask():
    text = "20240715 083000;1.0900;1.0910;1.0895;1.0905;0\n20240115 083000;1.0900;1.0910;1.0895;1.0905;0\n"
    df = parse(text, "EURUSD")
    # 08:30 EST (fixed UTC-5) = 13:30 UTC in both summer and winter
    assert [t.strftime("%m-%d %H:%M") for t in df.index] == ["01-15 13:30", "07-15 13:30"]
    assert np.isclose(df["close_ask"].iloc[0] - df["close_bid"].iloc[0], 0.0001)
