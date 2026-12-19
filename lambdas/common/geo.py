"""Minimal geohash (precision 6 is roughly 1.2 km x 0.6 km)."""
BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"
LAT_STEP = 180 / 2 ** 15
LNG_STEP = 360 / 2 ** 15


def encode(lat, lng, precision=6):
    lat_r, lng_r = [-90.0, 90.0], [-180.0, 180.0]
    out, bits, ch, even = "", 0, 0, True
    while len(out) < precision:
        rng, val = (lng_r, lng) if even else (lat_r, lat)
        mid = (rng[0] + rng[1]) / 2
        hit = val >= mid
        rng[0 if hit else 1] = mid
        ch = ch * 2 + hit
        even = not even
        bits += 1
        if bits == 5:
            out, bits, ch = out + BASE32[ch], 0, 0
    return out


def neighbourhood(lat, lng):
    """The precision-6 cell containing the point and its 8 neighbours."""
    return sorted({encode(lat + i * LAT_STEP, lng + j * LNG_STEP)
                   for i in (-1, 0, 1) for j in (-1, 0, 1)})
