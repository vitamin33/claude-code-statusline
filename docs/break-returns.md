# Returns after more than an hour, 2026-10-20 to 2026-12-18

Output of `python3 analyze_breaks.py --since 2026-10-20 --until 2026-12-18`, run on 2026-12-21 on one user's Claude Code session files. Main conversations only. Dollars are list prices, and on a subscription none of it was billed. The session files have no usage record for the request that writes a compaction summary, so that cost is not in these numbers.

```
window 2026-10-20 to 2026-12-18, main conversations
sessions 1321, requests 223664, returns after >1h 1484
rebuilds 1337, cache-write cost $3,269.44

context before the break   returns  rebuilds  avg write   avg $   total $
under 100k                      34        31        69k    0.78     24.20
100k to 300k                   823       734       147k    1.47   1077.13
300k to 600k                   449       408       292k    2.88   1174.29
600k and more                  178       164       607k    6.06    993.82

requests after the return  rebuilds   total $   $ share
1                                39    129.58        4%
2 to 5                          199    618.02       19%
6 to 20                         406   1045.30       32%
21 to 100                       466   1017.94       31%
over 100                        227    458.60       14%
median requests after a rebuild: 22

compaction around the break   returns  rebuilds  avg write   avg $
none                             1061      1034       288k    2.85
in the 10 min before               82        77        93k    0.91
between break and return          342       226        62k    0.63

compaction between break and return   returns  avg write   avg $
auto, cache already cold                  262        58k    0.57
auto, cache still warm                     58        85k    0.91
manual, cache already cold                 17        63k    0.67
manual, cache still warm                    5        51k    0.41

context size when a compaction started (preTokens in the log)
trigger      n   under 200k  200k-300k  300k-400k  400k-600k  600k+   median   median after
auto       682           0        185        394         51     52     367k            25k
manual     158          14         57         43         31     13     312k            24k
compactions in window by trigger: {'auto': 682, 'manual': 158}
returns with a model switch: 11
```
