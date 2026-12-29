"""The few Redis commands the sample store uses, in memory. test_samples runs against a real server too."""

from contextlib import nullcontext

from redis.exceptions import WatchError


class MemoryRedis:
    def __init__(self):
        self.data = {}
        self.interrupt = None  # called once between reading and writing, as another program would

    def mget(self, keys):
        return [self.data.get(k) for k in keys]

    def get(self, key):
        return self.data.get(key)

    def scan_iter(self, match, **options):
        return (k.encode() for k in list(self.data) if k.startswith(match.removesuffix("*")))

    def set(self, key, value):
        self.data[key] = value.encode() if isinstance(value, str) else value

    def delete(self, key):
        self.data.pop(key, None)

    def close(self):
        pass

    def pipeline(self):
        return nullcontext(Pipeline(self))


class Pipeline:
    def __init__(self, server):
        self.server, self.queued = server, []

    def watch(self, *keys):
        self.watched = {k: self.server.get(k) for k in keys}

    def mget(self, keys):
        return self.server.mget(keys)

    def multi(self):
        pass

    def set(self, *args):
        self.queued.append((self.server.set, args))

    def delete(self, *args):
        self.queued.append((self.server.delete, args))

    def execute(self):
        if self.server.interrupt:
            other, self.server.interrupt = self.server.interrupt, None
            other()
        if any(self.server.get(k) != v for k, v in self.watched.items()):
            raise WatchError
        for run, args in self.queued:
            run(*args)
