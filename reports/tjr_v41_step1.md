# TJR 2026 v4.1, step1: 2019-01-01 bis 2023-12-31

**NICHT BESTANDEN**

| Regel | Ergebnis | OK |
| --- | --- | --- |
| Profitfaktor nach Kosten mindestens 1,3 | 0.77 | nein |
| Profitfaktor bei 1,5-fachen Kosten über 1,1 | 0.70 | nein |
| Mindestens 150 Trades | 661 | ja |
| Grösster Rückgang unter 10 % bei 0,5 % Risiko | 45.5 % | nein |
| Kein Jahr über 50 % des Gewinns | kein Gewinn | nein |
| Besser als mindestens 95 von 100 Zufallsläufen | 79 von 100 | nein |

Handelstage 1099, davon ohne genug Daten 170.
Trefferquote 32.4%, Schnitt -0.167R, Summe -110.5R. Median erstes Ziel 1.65R, Median Stop 12.9 Punkte.
Zufall: Median-Profitfaktor 0.70, 5 bis 95 %: 0.61 bis 0.86.

## Nach year

```
      trades  win_rate  avg_r  total_r  profit_factor
2019   108.0     0.333 -0.168  -18.170          0.767
2020   149.0     0.282 -0.290  -43.282          0.619
2021   154.0     0.357 -0.071  -10.972          0.894
2022   163.0     0.307 -0.223  -36.408          0.692
2023    87.0     0.356 -0.020   -1.710          0.971
```

## Nach symbol

```
        trades  win_rate  avg_r  total_r  profit_factor
NSXUSD   391.0     0.343 -0.117  -45.617          0.832
SPXUSD   270.0     0.296 -0.240  -64.926          0.677
```

## Nach side

```
    trades  win_rate  avg_r  total_r  profit_factor
-1   328.0     0.329 -0.149  -48.948          0.791
1    333.0     0.318 -0.185  -61.595          0.742
```

## Nach level

```
             trades  win_rate  avg_r  total_r  profit_factor
H1_high        42.0     0.310 -0.282  -11.846          0.614
H1_low         28.0     0.286 -0.115   -3.219          0.849
H4_high         2.0     0.500  0.254    0.509          1.480
H4_low          1.0     0.000 -1.052   -1.052          0.000
M5_high       155.0     0.316 -0.131  -20.255          0.820
M5_low        185.0     0.335 -0.144  -26.582          0.795
asia_high      26.0     0.346 -0.041   -1.070          0.941
asia_low       23.0     0.217 -0.500  -11.489          0.396
london_high   103.0     0.350 -0.158  -16.285          0.772
london_low     96.0     0.323 -0.201  -19.253          0.718
```

## Nach exit_reason

```
           trades  win_rate  avg_r  total_r  profit_factor
breakeven    60.0     1.000  0.885   53.124            inf
stop        445.0     0.000 -1.061 -472.183          0.000
time_exit    28.0     0.929  1.989   55.699         82.607
tp2         128.0     1.000  1.975  252.818            inf
```
## Nachprüfung nach dem Test (kein neuer Test, ändert das Ergebnis nicht)

| Kosten | Profitfaktor | Schnitt | Besser als Zufall |
| --- | --- | --- | --- |
| Annahme aus der Spec (0,5 / 2 Punkte) | 0,77 | -0,17R | 79 von 100 |
| Spread aus TJRs Broker im Video (0,16 / 0,88 Punkte) | 0,96 | -0,03R | 89 von 100 |
| ganz ohne Kosten | 1,17 | +0,11R | 85 von 100 |

Videotage: v4.1 findet alle vier Trades und lässt den 1. Juni aus. Mit den festen Stops und Zielen gewinnt der Bot zwei davon (28. und 29. Mai) und verliert zwei (26. und 27. Mai).
