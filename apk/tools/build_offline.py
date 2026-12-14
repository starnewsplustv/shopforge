"""Build one self-contained ShopForge viewer page with three.js inside.

python3 build_offline.py <viewer src dir> <three package dir> <out.html>
The viewer src dir holds template.html, core.js, main.js, fixtures.json.
The three package dir is the unpacked npm package of three (0.187.0).
"""
import json, pathlib, re, sys

src, pkg, out = (pathlib.Path(a) for a in sys.argv[1:4])
names = lambda s: [n.strip() for n in s.split(",") if n.strip()]

core = (pkg / "build/three.core.js").read_text()
mod = (pkg / "build/three.module.js").read_text()
orbit = (pkg / "examples/jsm/controls/OrbitControls.js").read_text()

def take(text, pattern):
    found = re.findall(pattern, text, flags=re.M | re.S)
    text = re.sub(pattern, "", text, flags=re.M | re.S)
    return text, found

core, ce = take(core, r"^export \{([^}]*)\};\s*$")
assert len(ce) == 1 and " as " not in ce[0]
mod, mi = take(mod, r"^import \{([^}]*)\} from '\./three\.core\.js';\s*$")
mod, mr = take(mod, r"^export \{([^}]*)\} from '\./three\.core\.js';\s*$")
mod, me = take(mod, r"^export \{([^}]*)\};\s*$")
orbit, oi = take(orbit, r"^import \{([^}]*)\} from 'three';\s*$")
orbit, oe = take(orbit, r"^export \{ OrbitControls \};\s*$")
assert len(mi) == len(mr) == len(me) == len(oi) == len(oe) == 1
for t in (core, mod, orbit):
    assert not re.search(r"^\s*(import|export)\b", t, flags=re.M)
    assert "import.meta" not in t and "</script" not in t.lower()

lic = (pkg / "package.json").read_text()
ver = json.loads(lic)["version"]
bundle = f"""/* three.js {ver}, MIT License, Copyright 2010-2026 three.js authors. Bundled for offline use. */
const THREE = (() => {{ "use strict";
const __core = (() => {{
{core}
return {{ {", ".join(names(ce[0]))} }};
}})();
const {{ {", ".join(names(mi[0]))} }} = __core;
{mod}
return Object.freeze(Object.assign({{}}, __core, {{ {", ".join(names(me[0]))} }}));
}})();
const OrbitControls = (() => {{ "use strict";
const {{ {", ".join(names(oi[0]))} }} = THREE;
{orbit}
return OrbitControls;
}})();
"""

t = (src / "template.html").read_text()
fx = json.dumps(json.loads((src / "fixtures.json").read_text()), separators=(",", ":")).replace("</", "<\\/")
sf = (src / "core.js").read_text().replace('if (typeof module !== "undefined") module.exports = SF;', "")
main = (src / "main.js").read_text()
main, imps = take(main, r"^import [^;]*;\s*$")
assert len(imps) == 2, imps
t, im = take(t, r'^<script type="importmap">.*?</script>\s*$')
assert len(im) == 1
t = t.replace('<script type="module">/*MAIN*/</script>',
              '<script>/*THREE*/</script>\n<script>(() => { "use strict";\n/*MAIN*/\n})();</script>')
for name in ("/*FIXTURES*/", "/*CORE*/", "/*MAIN*/", "/*THREE*/"):
    assert t.count(name) == 1, name
t = t.replace("The 3D library didn't load. Check the connection and reload the page.",
              "The 3D view didn't start. Close the app and open it again.")
t = t.replace("/*FIXTURES*/", fx).replace("/*CORE*/", sf).replace("/*MAIN*/", main).replace("/*THREE*/", bundle)
out.write_text(t)
print(out, len(t))
