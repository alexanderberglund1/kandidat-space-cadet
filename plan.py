"""A flight plan: several burns in a row, each starting from the path the one before leaves behind.

Every burn has a leg, the path flown from the moment its engine starts. Joined
together, the legs are exactly what Flight then flies, so there is still only one
trajectory. Changing a burn recalculates its own leg and all legs after it.
"""

from predict import node_burn, propagate

MIN_DV = 0.05  # m/s, less than this counts as "no burn yet"


class Plan:
    def __init__(self, sim, horizon):
        self.sim = sim
        self.horizon = horizon
        self.reset()

    def reset(self, nodes=()):
        """Start again, empty or from a list of nodes in time order."""
        self.nodes = list(nodes)
        self.burns = [None] * len(self.nodes)
        self.legs = []            # finished legs, always for the first few burns without gaps
        self.whole = None         # the finished legs joined together
        self.selected = 0
        self._todo = 0 if self.nodes else None   # first leg that needs working out
        self._job = None          # (leg number, generator)

    def __len__(self):
        return len(self.nodes)

    @property
    def node(self):
        return self.nodes[self.selected] if self.nodes else None

    @property
    def burn(self):
        return self.burns[self.selected] if self.nodes else None

    @property
    def leg(self):
        """Where the selected burn takes us, if that is worked out."""
        return self.legs[self.selected] if self.selected < len(self.legs) else None

    @property
    def busy(self):
        return self._todo is not None or self._job is not None

    def before(self, k):
        """The path burn k is made on, or None if it isn't worked out."""
        if k == 0:
            return self.sim.path
        return self.legs[k - 1] if k <= len(self.legs) else None

    def craft(self, k):
        """The probe as it is before burn k, lighter by the fuel already used."""
        used = sum(b.fuel for b in self.burns[:k] if b is not None)
        return self.sim.probe.with_mass(self.sim.probe.mass - used)

    def end(self):
        """(path, time, probe) after the last burn: where the next one can be planned from."""
        if not self.nodes:
            return self.sim.path, self.sim.t, self.sim.probe
        return self.legs[-1], self.burns[-1].t_end, self.craft(len(self.nodes))

    # -- changing it ----------------------------------------------------------
    def add(self, node):
        """Put a burn in its place in time and select it. Burns without any push are dropped."""
        for k in reversed(range(len(self.nodes))):
            if self.nodes[k].dv < MIN_DV:
                self.remove(k)
        k = sum(n.t < node.t for n in self.nodes)
        self.nodes.insert(k, node)
        self.burns.insert(k, None)
        self._cut(k)
        self.selected = k
        self.changed(k)

    def remove(self, k):
        del self.nodes[k], self.burns[k]
        self._cut(k)
        self.selected = max(0, min(self.selected - (k < self.selected), len(self.nodes) - 1))
        if k < len(self.nodes):
            self.changed(k)

    def changed(self, k):
        """Burn k was edited: keep it between its neighbours and work out everything from there."""
        node, path = self.nodes[k], self.before(k)
        if path is not None:
            last = path.times[-1] - 1.0
            if k + 1 < len(self.nodes):
                last = min(last, self.nodes[k + 1].t - 1.0)
            node.t = max(min(node.t, last), self._free_from(k))
        if self._job is not None and self._job[0] > k:
            self._job = None
        self._todo = k if self._todo is None else min(self._todo, k)
        self._aim(k)

    def _free_from(self, k):
        b = self.burns[k - 1] if k else None
        return b.t_end if b is not None else self.sim.t

    def _cut(self, k):
        """Forget the legs from k on."""
        if self._job is not None and self._job[0] >= k:
            self._job = None
        if self._todo is not None and self._todo >= k:
            self._todo = None
        del self.legs[k:]
        self._join()

    def _join(self):
        self.whole = self.legs[0] if self.legs else None
        for leg in self.legs[1:]:
            self.whole = self.whole.joined(leg, leg.times[0])

    # -- working it out ---------------------------------------------------------
    def _aim(self, k):
        path, node = self.before(k), self.nodes[k]
        ok = path is not None and node.t <= path.times[-1]
        self.burns[k] = node_burn(self.craft(k), path, node) if ok else None

    def step(self):
        """Do a little of the calculation. False when there is nothing left to do."""
        if self._job is None:
            if self._todo is None:
                return False
            k = self._todo
            self._aim(k)
            if self.trouble(k) is not None:
                self._cut(k)      # later burns have nothing to start from
                self._todo = None
                self.burns[k + 1:] = [None] * (len(self.nodes) - k - 1)
                return True
            burn = self.burns[k]
            more = k + 1 < len(self.nodes)
            self._todo = k + 1 if more else None
            path = self.before(k)
            self._job = (k, propagate(path.eph, path.state_at(burn.t_start), burn, self.sim.target,
                                      horizon=self.horizon,
                                      at_least=self.nodes[k + 1].t + 2.0 if more else None))
            return True
        k, gen = self._job
        try:
            next(gen)
        except StopIteration as stop:
            self._job = None
            self.legs[k:] = [stop.value]
            self._join()
        return True

    def finish(self):
        while self.step():
            pass

    def trouble(self, k):
        """Why burn k can't be flown, in plain words, or None."""
        if self.nodes[k].dv < MIN_DV:
            return "Drag the burn marker, or use the buttons"
        burn = self.burns[k]
        if burn is None:
            return "Working it out..." if self.busy else "The path ends before this burn"
        if burn.fuel >= self.craft(k).fuel:
            return "Not enough fuel for this burn"
        if k == 0 and burn.t_start < self.sim.t:
            return "Too soon: move the burn later"
        if k and self.burns[k - 1] is not None and burn.t_start < self.burns[k - 1].t_end:
            return "Too close to the burn before it: move it later"
        return None

    def first_trouble(self):
        """(burn number from 0, why) for the first burn that can't be flown, or None."""
        for k in range(len(self.nodes)):
            why = self.trouble(k)
            if why is not None:
                return k, why
        return None

    def fuel_left(self):
        return self.craft(len(self.nodes)).fuel
