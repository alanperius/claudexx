"""Attest the launcher used for each synthetic Claude event, not the observer's imports."""
import json
import os
from pathlib import Path
import stat

ORDER = ('0.3.0-beta.4', '0.3.0-beta.6') * 2
SOURCES = ('Previous Claudexx marketplace fixture', 'Claudexx marketplace fixture') * 2
ACTIONS = {'_mod-command': 'push', '_mod-return': 'pull', '_plugin-return-hook': 'receipt-hook',
           '_plugin-return-stop': 'stop-hook'}


def unique(pairs):
    result = dict(pairs)
    assert len(result) == len(pairs)
    return result


class Route:
    def __init__(self, home, index, attest):
        assert home.is_absolute() and home.resolve(strict=True) == home
        self.home = home
        self.version = ORDER[index]
        self.cache = home / 'plugins/cache/claudexx-local/claudexx' / self.version
        self.source = home.parent / SOURCES[index]
        self.name = ('beta4', 'phase4')[index % 2]
        self.executable = self.cache / 'bin/codexp'
        self.attest = attest
        self.fingerprint = self.identity()
        self.actions = []
        self.listings = 0

    def identity(self):
        self.attest(self.cache, self.version)
        result = []
        paths = [self.cache, self.executable]
        if self.name == 'phase4':
            paths.append(self.executable.with_suffix('.py'))
        for path in paths:
            assert path.resolve(strict=True) == path
            info = path.lstat()
            assert info.st_uid == os.geteuid()
            if path == self.cache:
                assert stat.S_ISDIR(info.st_mode)
            else:
                assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            result.append((info.st_dev, info.st_ino))
        return result

    def check(self, home, executable):
        assert home == self.home and executable == self.executable
        assert self.identity() == self.fingerprint
        return self.executable

    def listing(self, raw):
        listing = json.loads(raw, object_pairs_hook=unique)
        entry, = [item for item in listing['installed'] if item['pluginId'] == 'claudexx@claudexx-local']
        source = entry['marketplaceSource']
        assert entry['installed'] is True and entry['enabled'] is True and entry['version'] == self.version
        assert source['sourceType'] == 'local' and self.source.resolve(strict=True) == self.source
        assert Path(source['source']).resolve(strict=True) == self.source
        self.attest(self.source / 'plugins/claudexx', self.version)
        self.check(self.home, self.executable)
        self.listings += 1

    def label(self, home, command):
        self.check(home, command[0])
        assert self.listings == 1
        if len(command) == 2:
            action = ACTIONS[command[1]]
        else:
            assert len(command) == 6 and list(command[1::2]) == ['--profile-dir','--resume-codex','--refresh-context']
            action = 'refresh'
        self.actions.append(action)
        return self.name + '-' + action
