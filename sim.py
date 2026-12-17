"""World housekeeping: collisions and despawning. All values in SI units."""


def merge_pair(bodies, i, j):
    """Perfectly inelastic merge of bodies[i] and bodies[j].

    Mass and momentum are conserved, volume is conserved for the radius.
    The heavier body survives and is edited in place, so anything that
    follows or inspects it keeps working. A star swallowing a planet
    keeps its own radius.
    """
    a, b = bodies[i], bodies[j]
    big, small = (a, b) if a.mass >= b.mass else (b, a)

    total = big.mass + small.mass
    if total > 0:
        big.vel = (big.vel * big.mass + small.vel * small.mass) / total
        big.pos = (big.pos * big.mass + small.pos * small.mass) / total
    if not big.is_star:
        big.radius = (big.radius ** 3 + small.radius ** 3) ** (1.0 / 3.0)
    big.is_star = big.is_star or small.is_star
    big.mass = total
    big.min_px = max(big.min_px, small.min_px)

    return [x for x in bodies if x is not small]


def remove_far_bodies(bodies, despawn_distance):
    """Drop non-star bodies farther than despawn_distance (m) from the most massive body."""
    if not bodies:
        return bodies

    center = max(bodies, key=lambda b: b.mass).pos
    limit2 = despawn_distance * despawn_distance
    return [b for b in bodies if b.is_star or (b.pos - center).length_squared() < limit2]
