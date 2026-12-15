"""Prior-day public history, independent of frozen ranking parameters."""
from collections import OrderedDict
from datetime import date
from .features_v8_1 import Snapshot
from .prediction_v8_1 import scope_games


class RollingHistory:
    def __init__(self, games, catalog, cache_size=6):
        self.games = games
        self.catalog = catalog
        self.cache = OrderedDict()
        self.cache_size = cache_size

    def snapshot(self, configuration, as_of):
        # Reject partial/non-ISO dates rather than accidentally including future data.
        if date.fromisoformat(as_of).isoformat() != as_of:
            raise ValueError('预测日期必须为YYYY-MM-DD。')
        key = (configuration['scope'], as_of, configuration.get('halflife',0), configuration.get('smoothing',15))
        if key not in self.cache:
            scoped = scope_games(self.games, configuration['scope'], '20260003')
            # Filter BEFORE Snapshot: even exposure denominators cannot see future
            # rows or later games in an inconsistent series record.
            earlier = [g for g in scoped if g['date'] < as_of]
            self.cache[key] = Snapshot(earlier, as_of, self.catalog, key[2], key[3])
            if len(self.cache) > self.cache_size:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        return self.cache[key]
