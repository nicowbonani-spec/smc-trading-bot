# TJR 2026, step1: 2019-01-01 bis 2023-12-31

**NICHT BESTANDEN**

| Regel | Ergebnis | OK |
| --- | --- | --- |
| Profitfaktor nach Kosten mindestens 1,3 | 0.71 | nein |
| Profitfaktor bei 1,5-fachen Kosten über 1,1 | 0.62 | nein |
| Mindestens 150 Trades | 194 | ja |
| Grösster Rückgang unter 10 % bei 0,5 % Risiko | 18.0 % | nein |
| Kein Jahr über 50 % des Gewinns | kein Gewinn | nein |
| Besser als mindestens 95 von 100 Zufallsläufen | 21 von 100 | nein |

Handelstage 1099, davon ohne genug Daten 191.
Trefferquote 35.6%, Schnitt -0.194R, Summe -37.6R. Median erstes Ziel 1.35R, Median Stop 18.1 Punkte.
Zufall: Median-Profitfaktor 0.80, 5 bis 95 %: 0.63 bis 0.98.

## Nach year

```
      trades  win_rate  avg_r  total_r  profit_factor
2019    28.0     0.357 -0.244   -6.834          0.632
2020    43.0     0.372 -0.095   -4.088          0.853
2021    41.0     0.366 -0.158   -6.468          0.753
2022    46.0     0.326 -0.278  -12.802          0.598
2023    36.0     0.361 -0.206   -7.404          0.689
```

## Nach symbol

```
        trades  win_rate  avg_r  total_r  profit_factor
NSXUSD    96.0     0.333 -0.210  -20.167          0.692
SPXUSD    98.0     0.378 -0.178  -17.430          0.722
```

## Nach side

```
    trades  win_rate  avg_r  total_r  profit_factor
-1   101.0     0.386 -0.102  -10.272          0.840
1     93.0     0.323 -0.294  -27.324          0.572
```

## Nach level

```
             trades  win_rate  avg_r  total_r  profit_factor
H1_high        12.0     0.417 -0.075   -0.900          0.877
H1_low          8.0     0.375 -0.278   -2.227          0.568
H4_high         1.0     0.000 -1.060   -1.060          0.000
asia_high      13.0     0.231 -0.581   -7.558          0.275
asia_low       14.0     0.214 -0.531   -7.435          0.309
london_high    75.0     0.413 -0.010   -0.754          0.983
london_low     71.0     0.338 -0.249  -17.662          0.631
```

## Nach exit_reason

```
           trades  win_rate  avg_r  total_r  profit_factor
breakeven    20.0       1.0  0.649   12.983            inf
stop        123.0       0.0 -1.037 -127.565          0.000
time_exit    10.0       0.8  1.101   11.008         18.225
tp2          41.0       1.0  1.609   65.978            inf
```
## Nachprüfung nach dem Test (kein neuer Test, ändert das Ergebnis nicht)

- Ganz ohne Kosten: Profitfaktor 0,96 (Zufall ohne Kosten, Median aus 20 Läufen: 0,98).
- Stop nur hinter dem letzten Rücklauf statt hinter dem Extrem seit der M5-Umkehr (128 von 391 Signalen anders): Profitfaktor 0,71 mit Kosten, 0,96 ohne Kosten.
- 191 von 1099 Handelstagen fehlen, vor allem 2023 (Datenlücken) und 2019 beim S&P 500 (ruhige Minuten ohne Kurs).

## Abgleich mit den Videotagen (26. Mai bis 1. Juni 2026)

Spec v4 findet keinen der vier Trades aus dem Video und am 1. Juni wie TJR keinen Trade. Das Ergebnis oben gilt darum für diese Fassung der Regeln, nicht sicher für TJRs Strategie. Gründe je Tag: https://claude.ai/artifact/4qw4USsUoqiev2DKri1nsc. Diese fünf Tage (und die Kurse vom Mai 2026 davor als Vorlauf) sind für spätere Tests verbraucht.
