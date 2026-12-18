import numpy as np

from smcbot.data.histdata import parse


def test_parse_time_zone_and_ask():
    text = ("20240115 083000;1.0900;1.0910;1.0895;1.0905;0\n"   # winter: UTC-5
            "20240715 083000;1.0900;1.0910;1.0895;1.0905;0\n"   # EU summer: UTC-4
            "20240320 083000;1.0900;1.0910;1.0895;1.0905;0\n")  # US on DST, EU not: UTC-5
    df = parse(text, "EURUSD")
    assert [t.strftime("%m-%d %H:%M") for t in df.index] == ["01-15 13:30", "03-20 13:30", "07-15 12:30"]
    assert np.isclose(df["close_ask"].iloc[0] - df["close_bid"].iloc[0], 0.0001)
