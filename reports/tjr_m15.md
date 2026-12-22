# TJR-Setup auf M15 und M5, 2019 bis 2023 (Erkundung, kein Beweis)

| Gruppe | Trades | Treffer | Profitfaktor | bei 1,5x Kosten | ohne Kosten | Schnitt | ohne Kosten | Rückgang | besser als Zufall | Zufall Median | bestanden |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| indizes | 389 | 31% | 0.61 | 0.55 | 0.80 | -0.274R | -0.128R | 42.0 % | 9 von 100 | 0.75 | nein |
| fx | 715 | 29% | 0.61 | 0.50 | 0.97 | -0.306R | -0.022R | 68.0 % | 75 von 100 | 0.56 | nein |
| gold | 617 | 32% | 0.64 | 0.55 | 1.04 | -0.260R | +0.027R | 55.7 % | 63 von 100 | 0.61 | nein |

## indizes

Handelstage 1099, ohne genug Daten: {'new_york': 133}. Median Stop in M15-ATR: 1.28, erstes Ziel 1.76R.

```
      trades  win_rate  avg_r  total_r  profit_factor
2019    74.0     0.351 -0.196  -14.510          0.710
2020    77.0     0.299 -0.266  -20.488          0.625
2021    86.0     0.314 -0.282  -24.286          0.594
2022    94.0     0.277 -0.324  -30.489          0.559
2023    58.0     0.345 -0.293  -16.983          0.547

        trades  win_rate  avg_r  total_r  profit_factor
NSXUSD   225.0     0.311 -0.276  -62.056          0.599
SPXUSD   164.0     0.317 -0.273  -44.700          0.615

          trades  win_rate  avg_r  total_r  profit_factor
new_york   389.0     0.314 -0.274 -106.756          0.606

    trades  win_rate  avg_r  total_r  profit_factor
-1   200.0     0.285 -0.370  -74.064          0.488
1    189.0     0.344 -0.173  -32.692          0.741

           trades  win_rate  avg_r  total_r  profit_factor
breakeven    19.0     1.000  0.718   13.649            inf
stop        250.0     0.000 -1.056 -263.954           0.00
time_exit    75.0     0.773  0.818   61.331           9.63
tp2          45.0     1.000  1.827   82.218            inf

```

## fx

Handelstage 1099, ohne genug Daten: {'london': 82, 'new_york': 98}. Median Stop in M15-ATR: 1.29, erstes Ziel 1.84R.

```
      trades  win_rate  avg_r  total_r  profit_factor
2019   163.0     0.282 -0.351  -57.167          0.559
2020   140.0     0.257 -0.468  -65.570          0.431
2021   150.0     0.340 -0.219  -32.864          0.695
2022   156.0     0.301 -0.240  -37.469          0.682
2023   106.0     0.283 -0.243  -25.723          0.703

        trades  win_rate  avg_r  total_r  profit_factor
EURUSD   359.0     0.318 -0.252  -90.451          0.670
GBPUSD   356.0     0.270 -0.361 -128.342          0.546

          trades  win_rate  avg_r  total_r  profit_factor
london     432.0     0.285 -0.288 -124.212          0.650
new_york   283.0     0.307 -0.334  -94.581          0.532

    trades  win_rate  avg_r  total_r  profit_factor
-1   343.0     0.289 -0.319 -109.390          0.596
1    372.0     0.298 -0.294 -109.403          0.617

           trades  win_rate  avg_r  total_r  profit_factor
breakeven    50.0     1.000  0.811   40.552            inf
stop        471.0     0.000 -1.153 -543.000          0.000
time_exit   120.0     0.717  1.027  123.261          9.751
tp2          74.0     1.000  2.167  160.394            inf

```

## gold

Handelstage 1099, ohne genug Daten: {'london': 65, 'new_york': 98}. Median Stop in M15-ATR: 1.22, erstes Ziel 1.65R.

```
      trades  win_rate  avg_r  total_r  profit_factor
2019   159.0     0.264 -0.462  -73.439          0.415
2020   124.0     0.363 -0.149  -18.483          0.771
2021   126.0     0.325 -0.180  -22.670          0.737
2022   125.0     0.352 -0.072   -9.040          0.893
2023    83.0     0.289 -0.440  -36.530          0.427

        trades  win_rate  avg_r  total_r  profit_factor
XAUUSD   617.0     0.318  -0.26 -160.161          0.637

          trades  win_rate  avg_r  total_r  profit_factor
london     291.0     0.271 -0.414 -120.541          0.491
new_york   326.0     0.359 -0.122  -39.620          0.806

    trades  win_rate  avg_r  total_r  profit_factor
-1   312.0     0.317 -0.267  -83.397          0.638
1    305.0     0.318 -0.252  -76.764          0.635

           trades  win_rate  avg_r  total_r  profit_factor
breakeven    49.0     1.000  0.908   44.474            inf
stop        384.0     0.000 -1.115 -428.138          0.000
time_exit   106.0     0.651  0.638   67.611          6.394
tp2          78.0     1.000  1.999  155.893            inf

```
