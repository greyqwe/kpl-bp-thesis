"""Display families, distinct BP identities and explicitly scoped local policies."""
import hashlib
import json
import re

CONFIG='config/hero_catalog_v6.json'


class Catalog:
    def __init__(self,root,roles):
        self.config=json.loads((root/CONFIG).read_text(encoding='utf-8'))
        self.roles={h:set(rs) for h,rs in roles.items()}
        assets=(root/'site/hero_assets.js').read_text(encoding='utf-8')
        extras=(root/'site/hero_assets_extra.js').read_text(encoding='utf-8')
        self.ids={h:int(i) for h,i in re.findall(r'"([^"]+)":"assets/heroes/(\d+)\.jpg"',assets)}
        self.ids.update({h:int(i) for h,i in re.findall(r"'([^']+)': 'assets/heroes/(\d+)\.jpg'",extras)})
        self.additions={r['name']:r for r in self.config['additions']}
        for h,row in self.additions.items():
            self.roles.setdefault(h,set()).update(row['roles']);self.ids[h]=row['bpId']
        self.family={h:f"hero:{self.ids[h]}" for h in self.roles}
        self.family_labels={}
        for group in self.config['families']:
            self.family_labels[group['id']]=group['label']
            for h in group['members']:self.family[h]=group['id']
        if len(self.roles)!=self.config['expectedEntries'] or set(self.roles)-self.ids.keys():
            raise ValueError('英雄目录与身份映射不完整')
        if len({self.ids[h] for h in self.roles})!=len(self.roles):raise ValueError('BP ID重复')
        for h in self.roles:
            if not (root/f'site/assets/heroes/{self.ids[h]}.jpg').is_file():raise ValueError(f'{h}头像缺失')
        self.fingerprint=hashlib.sha256((root/CONFIG).read_bytes()+json.dumps(
            {h:dict(id=self.ids[h],roles=sorted(rs)) for h,rs in self.roles.items()},sort_keys=True,ensure_ascii=False).encode()).hexdigest()

    def describe(self,h):
        extra=self.additions.get(h,{})
        return dict(name=h,roles=sorted(self.roles[h]),bpId=self.ids[h],familyId=self.family[h],
            familyName=self.family_labels.get(self.family[h],h),portrait=f'assets/heroes/{self.ids[h]}.jpg',
            competitionEligibility=extra.get('competitionEligibility','not_currently_verified'),
            newToCatalog=h in self.additions)

    def metadata(self):
        return dict(version=self.config['version'],checkedOn=self.config['checkedOn'],
            entries=len(self.roles),families=len(set(self.family.values())),
            portraitFiles=len(self.roles),fingerprint=self.fingerprint,source=self.config['officialSource'],
            additions=list(self.additions),groups=self.config['families'],policies=self.config['policies'],
            defaultNewSeriesPolicy=self.config['defaultNewSeriesPolicy'],limitations=self.config['limitations'])
