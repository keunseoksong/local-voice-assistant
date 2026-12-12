# -*- coding: utf-8 -*-
"""comtypes 에서 __del__ 을 가진 클래스가 어디에 있는지 전수 조사."""
import importlib
import pkgutil

import comtypes

print("comtypes", getattr(comtypes, "__version__", "?"), comtypes.__file__)

found = []
mods = []
for m in pkgutil.walk_packages(comtypes.__path__, "comtypes."):
    mods.append(m.name)

for name in ["comtypes"] + mods:
    try:
        mod = importlib.import_module(name)
    except Exception:
        continue
    for attr in dir(mod):
        try:
            cls = getattr(mod, attr)
        except Exception:
            continue
        if isinstance(cls, type) and "__del__" in getattr(cls, "__dict__", {}):
            found.append((name, attr))

print("총 __del__ 클래스:", len(found))
for n, a in found[:20]:
    print("  ", n, "->", a)

# unknwn 모듈 직접 확인
import comtypes._post_coinit.unknwn as u
print("unknwn 멤버:", [x for x in dir(u) if not x.startswith("__")][:20])
print("unknwn __del__ 보유:", [x for x in dir(u)
                            if isinstance(getattr(u, x), type)
                            and "__del__" in getattr(getattr(u, x), "__dict__", {})])
