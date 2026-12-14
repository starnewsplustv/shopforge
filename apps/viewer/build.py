import json, pathlib, sys
d = pathlib.Path(__file__).parent / "src"
t = (d / "template.html").read_text()
fx = json.dumps(json.loads((d / "fixtures.json").read_text()), separators=(",", ":")).replace("</", "<\\/")
core = (d / "core.js").read_text().replace('if (typeof module !== "undefined") module.exports = SF;', "")
main = (d / "main.js").read_text()
for name in ("/*FIXTURES*/", "/*CORE*/", "/*MAIN*/"):
    assert t.count(name) == 1
t = t.replace("/*FIXTURES*/", fx).replace("/*CORE*/", core).replace("/*MAIN*/", main)
assert "</script" not in core and "</script" not in main
out = pathlib.Path(__file__).parent / "index.html"
out.write_text(t)
print(out, len(t))
