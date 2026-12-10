# Hand calculation for the synthetic pan blank (independent of the code)

Pan: outside 400 (X) x 250 (Y), four 90 deg flanges, outside height H = 50, T = 2, inside radius R = 2.
Recipe synthetic-a36-2mm v1: K = 0.44.

    OSSB = R + T = 4
    BA   = (pi/2)(R + K T) = 1.5707963 x 2.88 = 4.5238934
    BD   = 2 OSSB - BA = 3.4761066
    Blank X = L + 2H - 2BD = 400 + 100 - 6.9522132 = 493.0477868
    Blank Y = W + 2H - 2BD = 250 + 100 - 6.9522132 = 343.0477868
    Flange straight = H - OSSB = 46
    Corner notch (open relief) = (H - OSSB + BA) = 50.5238934 square at each corner
    Blank area = X*Y - 4 * 50.5238934^2 = 169136.4... - 10210.6... = 158928.297
    Bend lines on the flat sit at BA/2 = 2.2619467 outside the base flat region (392 x 242).

The code reaches the blank by unfolding rectangles with BA; this file reaches it with the
bend-deduction form. tests/test_sheetmetal.py compares both against the DXF that the worker writes.
A physically measured blank from Lawless is still pending (docs/hardware-checks.md).
