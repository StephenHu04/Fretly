# Blind predictions, second round

Fretly's tabs for six single-note clips recorded on a different day from the
calibration, written and committed **before** the player's tabs were seen.
Files were recorded as New Recording 35-40 and renamed in that order to
`clip_a` - `clip_f`. Settings fixed beforehand: balanced style, `--max-fret 19`,
with and without the sound profile from 2026-11-26 (not recalibrated).

Generated with the code at commit fca9d8f by:

```
python scripts/make_tab.py ../samples/holdout/clip_X.m4a --max-fret 19 [--profile ../samples/calibration/profile.json]
```

## clip_a (no profile)

```
Notes: 29 detected, removed 2 octave ghosts, 9 low thumps, 5 quiet blips
  octave ghost: E3 at 6.63 s
  octave ghost: G3 at 8.69 s
  low thump: G2 at 5.37 s
  low thump: A2 at 6.82 s
  low thump: G2 at 8.65 s
  low thump: G2 at 10.13 s
  low thump: G2 at 11.69 s
  low thump: G2 at 14.42 s
  low thump: D2 at 14.61 s
  low thump: E2 at 18.61 s
  low thump: A2 at 18.69 s
  quiet blip: G2 at 0.52 s
  quiet blip: G2 at 1.17 s
  quiet blip: A#2 at 1.43 s
  quiet blip: A2 at 3.60 s
  quiet blip: B3 at 23.06 s
e|-------0-----8-5-----------|
B|---0-3---8-9-----9---3-0---|
G|-2-----------------9-------|
D|---------------------------|
A|-------------------------0-|
E|---------------------------|
```

## clip_a (with profile)

```
Notes: 29 detected, removed 2 octave ghosts, 9 low thumps, 5 quiet blips
  octave ghost: E3 at 6.63 s
  octave ghost: G3 at 8.69 s
  low thump: G2 at 5.37 s
  low thump: A2 at 6.82 s
  low thump: G2 at 8.65 s
  low thump: G2 at 10.13 s
  low thump: G2 at 11.69 s
  low thump: G2 at 14.42 s
  low thump: D2 at 14.61 s
  low thump: E2 at 18.61 s
  low thump: A2 at 18.69 s
  quiet blip: G2 at 0.52 s
  quiet blip: G2 at 1.17 s
  quiet blip: A#2 at 1.43 s
  quiet blip: A2 at 3.60 s
  quiet blip: B3 at 23.06 s
e|-------------8--------------|
B|-----3-5-8-9------9---3-----|
G|---------------14---9---4---|
D|-7-9------------------------|
A|--------------------------0-|
E|----------------------------|
```

## clip_b (no profile)

```
Notes: 29 detected, removed 3 octave ghosts, 6 low thumps, 3 shared onsets, 2 quiet blips
  octave ghost: D6 at 7.39 s
  octave ghost: E6 at 12.09 s
  octave ghost: B3 at 25.53 s
  low thump: G2 at 5.30 s
  low thump: E2 at 7.38 s
  low thump: G2 at 12.08 s
  low thump: G2 at 17.74 s
  low thump: G2 at 25.52 s
  low thump: G2 at 27.16 s
  shared onset: G2 at 3.77 s
  shared onset: D6 at 13.78 s
  shared onset: G3 at 13.78 s
  quiet blip: A2 at 28.18 s
  quiet blip: F#2 at 29.55 s
e|---------10-12-13-12-10-8---7-5-3-7-8-|
B|---12---------------------------------|
G|------17------------------------------|
D|--------------------------------------|
A|--------------------------------------|
E|-3------------------------3-----------|
```

## clip_b (with profile)

```
Notes: 29 detected, removed 3 octave ghosts, 6 low thumps, 3 shared onsets, 2 quiet blips
  octave ghost: D6 at 7.39 s
  octave ghost: E6 at 12.09 s
  octave ghost: B3 at 25.53 s
  low thump: G2 at 5.30 s
  low thump: E2 at 7.38 s
  low thump: G2 at 12.08 s
  low thump: G2 at 17.74 s
  low thump: G2 at 25.52 s
  low thump: G2 at 27.16 s
  shared onset: G2 at 3.77 s
  shared onset: D6 at 13.78 s
  shared onset: G3 at 13.78 s
  quiet blip: A2 at 28.18 s
  quiet blip: F#2 at 29.55 s
e|---------10-12-13-12-10-8---------3-------|
B|---12-13--------------------12------12-13-|
G|-------------------------------14---------|
D|------------------------------------------|
A|------------------------------------------|
E|-3------------------------3---------------|
```

## clip_c (no profile)

```
Notes: 26 detected, removed 2 octave ghosts, 6 quiet blips
  octave ghost: B3 at 9.50 s
  octave ghost: C4 at 28.59 s
  quiet blip: A2 at 21.38 s
  quiet blip: A2 at 31.52 s
  quiet blip: E2 at 34.63 s
  quiet blip: G2 at 34.64 s
  quiet blip: G2 at 34.87 s
  quiet blip: E3 at 34.92 s
e|-------------------------------------|
B|-------------------------------------|
G|-------------------------------------|
D|---------------0---2-2-3-------------|
A|-------0-2-3-3---0-------7-7-5-3-2-0-|
E|-3-3-3-------------------------------|
```

## clip_c (with profile)

```
Notes: 26 detected, removed 2 octave ghosts, 6 quiet blips
  octave ghost: B3 at 9.50 s
  octave ghost: C4 at 28.59 s
  quiet blip: A2 at 21.38 s
  quiet blip: A2 at 31.52 s
  quiet blip: E2 at 34.63 s
  quiet blip: G2 at 34.64 s
  quiet blip: G2 at 34.87 s
  quiet blip: E3 at 34.92 s
e|-------------------------------------|
B|-------------------------------------|
G|-------------------------------------|
D|-------------------2-2-3-2-----------|
A|---------2-3-3-5-0---------7-5-3-2---|
E|-3-3-3-5---------------------------5-|
```

## clip_d (no profile)

```
Notes: 34 detected, removed 2 octave ghosts, 4 low thumps, 5 shared onsets, 5 quiet blips
  octave ghost: G3 at 12.42 s
  octave ghost: E3 at 14.12 s
  low thump: G2 at 8.49 s
  low thump: G3 at 12.95 s
  low thump: G2 at 14.18 s
  low thump: G2 at 16.00 s
  shared onset: D6 at 12.42 s
  shared onset: G3 at 14.10 s
  shared onset: A2 at 14.12 s
  shared onset: F2 at 24.15 s
  shared onset: A3 at 29.53 s
  quiet blip: G2 at 1.01 s
  quiet blip: E2 at 1.66 s
  quiet blip: E2 at 6.91 s
  quiet blip: E2 at 23.85 s
  quiet blip: A3 at 25.88 s
e|-------0-3-0-----------------------3-|
B|---0-3-------3-0-------------0-0-----|
G|-2---------------2---------2-----0---|
D|-------------------3---3-------------|
A|-------------------------------------|
E|---------------------0---1-----------|
```

## clip_d (with profile)

```
Notes: 34 detected, removed 2 octave ghosts, 4 low thumps, 5 shared onsets, 5 quiet blips
  octave ghost: G3 at 12.42 s
  octave ghost: E3 at 14.12 s
  low thump: G2 at 8.49 s
  low thump: G3 at 12.95 s
  low thump: G2 at 14.18 s
  low thump: G2 at 16.00 s
  shared onset: D6 at 12.42 s
  shared onset: G3 at 14.10 s
  shared onset: A2 at 14.12 s
  shared onset: F2 at 24.15 s
  shared onset: A3 at 29.53 s
  quiet blip: G2 at 1.01 s
  quiet blip: E2 at 1.66 s
  quiet blip: E2 at 6.91 s
  quiet blip: E2 at 23.85 s
  quiet blip: A3 at 25.88 s
e|---------3-0-------------------------|
B|-------------3-0-------------------8-|
G|-2-4-7-9---------2-------------------|
D|-------------------3---3---7-9-9-5---|
A|-------------------------------------|
E|---------------------0---1-----------|
```

## clip_e (no profile)

```
Notes: 39 detected, removed 3 octave ghosts, 2 ringing open strings, 7 low thumps, 3 shared onsets, 3 quiet blips
  octave ghost: C4 at 3.94 s
  octave ghost: G3 at 21.55 s
  octave ghost: A3 at 31.12 s
  ringing open string: A2 at 9.91 s
  ringing open string: D3 at 16.82 s
  low thump: G2 at 16.02 s
  low thump: G2 at 23.06 s
  low thump: D3 at 23.08 s
  low thump: A2 at 23.25 s
  low thump: G2 at 25.99 s
  low thump: G2 at 28.86 s
  low thump: G2 at 31.19 s
  shared onset: D#2 at 1.08 s
  shared onset: D6 at 24.54 s
  shared onset: G3 at 24.55 s
  quiet blip: G#2 at 1.07 s
  quiet blip: E2 at 18.67 s
  quiet blip: E6 at 26.35 s
e|------------------------3-5-10-12-8--------|
B|----------------0-3-----------------10-5-5-|
G|------------0-------0----------------------|
D|-10-------2---0----------------------------|
A|----3-3-3----------------------------------|
E|----------------------3--------------------|
# unplayable: D#2 at 0.82 s
# unplayable: D2 at 3.14 s
```

## clip_e (with profile)

```
Notes: 39 detected, removed 3 octave ghosts, 2 ringing open strings, 7 low thumps, 3 shared onsets, 3 quiet blips
  octave ghost: C4 at 3.94 s
  octave ghost: G3 at 21.55 s
  octave ghost: A3 at 31.12 s
  ringing open string: A2 at 9.91 s
  ringing open string: D3 at 16.82 s
  low thump: G2 at 16.02 s
  low thump: G2 at 23.06 s
  low thump: D3 at 23.08 s
  low thump: A2 at 23.25 s
  low thump: G2 at 25.99 s
  low thump: G2 at 28.86 s
  low thump: G2 at 31.19 s
  shared onset: D#2 at 1.08 s
  shared onset: D6 at 24.54 s
  shared onset: G3 at 24.55 s
  quiet blip: G#2 at 1.07 s
  quiet blip: E2 at 18.67 s
  quiet blip: E6 at 26.35 s
e|----------------------------10-12-----------|
B|-1-------------0-3-----8-10-------13-10-----|
G|-----------0-------0--------------------9-9-|
D|---------2---0------------------------------|
A|---3-3-3------------------------------------|
E|---------------------3----------------------|
# unplayable: D#2 at 0.82 s
# unplayable: D2 at 3.14 s
```

## clip_f (no profile)

```
Notes: 19 detected, removed 1 octave ghost, 1 ringing open string, 2 low thumps
  octave ghost: E3 at 19.52 s
  ringing open string: A2 at 26.24 s
  low thump: G2 at 4.31 s
  low thump: G2 at 15.43 s
e|-----------3-5-1-0--------------|
B|--------------------------------|
G|-9-7---5-9----------------------|
D|-----7---------------10-9-7-7-7-|
A|-------------------0------------|
E|--------------------------------|
```

## clip_f (with profile)

```
Notes: 19 detected, removed 1 octave ghost, 1 ringing open string, 2 low thumps
  octave ghost: E3 at 19.52 s
  ringing open string: A2 at 26.24 s
  low thump: G2 at 4.31 s
  low thump: G2 at 15.43 s
e|-0-------0-3-5-----------------|
B|---3-----------6-5-------------|
G|-----2-5-------------5-4-2-2-2-|
D|-------------------------------|
A|-------------------------------|
E|-------------------5-----------|
```
