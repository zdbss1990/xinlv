"""Bounded, thread-safe process cache. Authority always stays in SQLite."""
from collections import OrderedDict
from copy import deepcopy
from threading import RLock
from time import monotonic

class LRUCache:
    def __init__(self, capacity=256, ttl=300, clock=monotonic):
        if capacity < 1 or ttl <= 0:
            raise ValueError("invalid cache bounds")
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self.items, self.lock = OrderedDict(), RLock()

    def get(self, key, loader):
        with self.lock:
            now = self.clock()
            entry = self.items.get(key)
            if entry and entry[0] > now:
                self.items.move_to_end(key)
                return deepcopy(entry[1])
            self.items.pop(key, None)
            value = loader()
            self.items[key] = (now+self.ttl, deepcopy(value))
            while len(self.items)>self.capacity:
                self.items.popitem(last=False)
            return deepcopy(value)

    def invalidate(self, predicate):
        with self.lock:
            for key in list(self.items):
                if predicate(key):
                    self.items.pop(key)

profile_cache = LRUCache()
